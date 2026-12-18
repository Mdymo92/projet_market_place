# Smoke test de toute la plateforme sous Windows (Docker Desktop, Windows PowerShell 5.1 ou PowerShell 7).
# Memes controles que ci/smoke-test.sh (la reference de la CI), dans le meme ordre. A lancer depuis la racine du depot :
#   powershell -ExecutionPolicy Bypass -File ci\smoke-test.ps1
# Ecrit smoke-report.txt (ignore par git) avec chaque controle et les logs des conteneurs en echec ; sort en 1 si un controle echoue.
#
# Contrairement a la CI, ce script tourne en general sur une stack deja utilisee (demo, k6, lancements precedents) :
# les comptes sont compares a ce que PostgreSQL et MongoDB contiennent au moment du lancement, pas au seed
# (60 commandes, 594 lignes de stock, 198 souris), et chaque Idempotency-Key porte l'id du lancement.
# Ce fichier reste en ASCII : Windows PowerShell 5.1 lit un script sans BOM en ANSI.

$ErrorActionPreference = 'Continue'
Set-Location (Split-Path $PSScriptRoot -Parent)
# les commandes natives (docker) parlent UTF-8 : decoder et envoyer en UTF-8 (Windows PowerShell utilise la page de code OEM par defaut)
$OutputEncoding = [Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
$Report = Join-Path (Get-Location) 'smoke-report.txt'
Set-Content -Path $Report -Value "Market smoke test - $(Get-Date -Format s) - PowerShell $($PSVersionTable.PSVersion)" -Encoding UTF8
$Results = New-Object System.Collections.ArrayList
$RunId = [DateTimeOffset]::Now.ToUnixTimeSeconds()   # Idempotency-Keys de ce lancement : une stack utilisee connait deja smoke-0003
$GW = 'http://localhost:8000'

function Log([string]$m) { Write-Host $m; Add-Content -Path $Report -Value $m -Encoding UTF8 }
function Run([string]$title, [scriptblock]$cmd) {
    Log "`n### $title"
    $out = & $cmd 2>&1 | ForEach-Object { "$_" } | Out-String
    Add-Content -Path $Report -Value $out -Encoding UTF8
    return $out
}
function Check([string]$name, $actual, $expected) {
    $ok = "$actual" -eq "$expected"
    $line = "{0,-4} {1}  (expected {2}, got {3})" -f ($(if ($ok) { 'OK' } else { 'FAIL' }), $name, $expected, $actual)
    Log $line
    $null = $script:Results.Add([pscustomobject]@{ ok = $ok; name = $name })
}
function Http([string]$method, [string]$url, $headers = @{}, $body = $null) {
    try {
        $r = Invoke-WebRequest -UseBasicParsing -Method $method -Uri $url -Headers $headers -Body $body -ContentType 'application/json' -TimeoutSec 15
        # toujours UTF-8 : Windows PowerShell decode une reponse JSON sans charset en ISO-8859-1
        return [pscustomobject]@{ code = [int]$r.StatusCode; body = [Text.Encoding]::UTF8.GetString($r.RawContentStream.ToArray()) }
    } catch {
        if ($_.Exception.Response) { return [pscustomobject]@{ code = [int]$_.Exception.Response.StatusCode; body = "$($_.ErrorDetails.Message)" } }
        return [pscustomobject]@{ code = -1; body = $_.Exception.Message }
    }
}
# tableau JSON -> un element de pipeline par element. Windows PowerShell 5.1 passe tout le tableau de ConvertFrom-Json
# comme UN SEUL objet, donc @($body | ConvertFrom-Json).Count y vaut 1 : toujours passer par ici.
function JList([string]$json) {
    try { $v = ConvertFrom-Json $json } catch { return }
    foreach ($x in $v) { $x }
}
function JObj([string]$json) { try { ConvertFrom-Json $json } catch { $null } }
function WaitFor([string]$name, [scriptblock]$test, [int]$seconds = 240) {
    $t0 = Get-Date
    while (((Get-Date) - $t0).TotalSeconds -lt $seconds) {
        if (& $test) { Log "ready: $name after $([int]((Get-Date) - $t0).TotalSeconds) s"; return $true }
        Start-Sleep -Seconds 5
    }
    Log "TIMEOUT waiting for $name ($seconds s)"; return $false
}
function Login([string]$mail, [string]$pw) {
    $r = Http POST "$GW/v1/auth/login" @{} ("{""email"":""$mail"",""password"":""$pw""}")
    if ($r.code -ne 200) { Log "login $mail -> $($r.code) $($r.body)" }
    $t = (JObj $r.body).access_token
    return @{ Authorization = "Bearer $t" }
}
function Psql([string]$sql) { ((docker compose exec -T postgres psql -U $E.POSTGRES_USER -d market -tA -c $sql 2>&1 | ForEach-Object { "$_" } | Out-String).Trim()) }
# mongosh --eval : le JavaScript ne doit contenir aucun guillemet double. Windows PowerShell 5.1 n'echappe pas les guillemets doubles
# d'un argument passe a une commande native, donc "x" arrivait a mongosh comme x ("x is not defined") : ecrire les chaines avec '
function Mongo([string]$js, [string]$user = $E.MONGO_ROOT_USER, [string]$pw = $E.MONGO_ROOT_PASSWORD, [string]$authDb = 'admin') {
    $js = $js.Replace('"', "'")
    $out = docker compose exec -T mongo mongosh --quiet -u $user -p $pw --authenticationDatabase $authDb market --eval $js 2>&1 | ForEach-Object { "$_" } | Out-String
    Add-Content -Path $Report -Value "mongosh> $js`n$($out.Trim())" -Encoding UTF8
    return ($out.Trim() -split "`n")[-1].Trim()
}
function Offsets([string]$topic) {
    $sum = 0
    docker compose exec -T kafka /opt/kafka/bin/kafka-get-offsets.sh --bootstrap-server localhost:9092 --topic $topic 2>$null | ForEach-Object { if ("$_" -match ':(\d+)\s*$') { $sum += [long]$Matches[1] } }
    return $sum
}
function LakeLs([string]$zone) { (docker compose --profile data run --rm --no-deps minio-init ls $zone 2>&1 | ForEach-Object { "$_" }) -join "`n" }
function Missing([string]$listing, [string[]]$tables, [string]$prefix = '') {
    $m = @($tables | Where-Object { $listing -notmatch ('(?m)^' + [regex]::Escape("$prefix$_/_delta_log/")) } | ForEach-Object { "missing $_" })
    return (($m + 'done') -join ' ')
}

# ---------------------------------------------------------------- preparation
if (-not (Test-Path .env)) { Copy-Item .env.example .env; Log '.env created from .env.example' }
$E = @{}
Get-Content .env | Where-Object { $_ -match '^\s*([A-Z0-9_]+)=(.*)$' } | ForEach-Object { $E[$Matches[1]] = $Matches[2].Trim() }
Run 'docker version' { docker version --format '{{.Server.Version}}' } | Out-Null
Run 'git' { git log --oneline -1 } | Out-Null

# ---------------------------------------------------------------- 1. socle
Run '1. core: build and start (databases, Kafka, Kong, services)' { docker compose up -d --build } | Out-Null
WaitFor 'Kong' { (Http GET "$GW/v1/orders").code -eq 401 } 300 | Out-Null
# Kong repond 502/503 tant que le service auth demarre ; un 401 sur un mauvais login veut dire que auth repond
WaitFor 'auth service' { (Http POST "$GW/v1/auth/login" @{} '{"email":"x@x.x","password":"wrong-password"}').code -eq 401 } 180 | Out-Null
Run 'seed users' { docker compose exec -T auth-service python -m app.seed_users } | Out-Null

Log "`n### Security checks (volet 3)"
Check 'GET /v1/orders without token -> 401 (Kong)' (Http GET "$GW/v1/orders").code 401
Check 'login with wrong password -> 401' (Http POST "$GW/v1/auth/login" @{} '{"email":"analyst@market.local","password":"wrong-password"}').code 401
$login = Http POST "$GW/v1/auth/login" @{} ("{""email"":""analyst@market.local"",""password"":""$($E.SEED_ANALYST_PASSWORD)""}")
Check 'login analyst -> 200' $login.code 200
$A = @{ Authorization = 'Bearer ' + (JObj $login.body).access_token }
$ADM = Login 'admin@market.local' $E.SEED_ADMIN_PASSWORD
# un token signe avec le bon secret mais expire depuis une minute (HS256, memes claims que le service auth)
function B64Url([byte[]]$b) { [Convert]::ToBase64String($b).TrimEnd('=').Replace('+', '-').Replace('/', '_') }
$jh = B64Url ([Text.Encoding]::UTF8.GetBytes('{"alg": "HS256", "typ": "JWT"}'))
$jp = B64Url ([Text.Encoding]::UTF8.GetBytes(('{{"sub": "1", "roles": ["admin"], "iss": "{0}", "exp": {1}}}' -f $E.JWT_ISSUER, ([DateTimeOffset]::UtcNow.ToUnixTimeSeconds() - 60))))
$hmac = New-Object System.Security.Cryptography.HMACSHA256 (, [Text.Encoding]::UTF8.GetBytes($E.JWT_SECRET))
$EXPIRED = @{ Authorization = "Bearer $jh.$jp." + (B64Url $hmac.ComputeHash([Text.Encoding]::ASCII.GetBytes("$jh.$jp"))) }
Check 'GET /v1/orders with expired token -> 401 (Kong)' (Http GET "$GW/v1/orders" $EXPIRED).code 401
Check 'GET /v1/auth/me as analyst -> 200' (Http GET "$GW/v1/auth/me" $A).code 200
Check 'POST /v1/orders as analyst -> 403' (Http POST "$GW/v1/orders" ($A + @{ 'Idempotency-Key' = "smoke-$RunId-0001" }) '{"customer_id":1,"items":[{"product_id":1,"quantity":1}]}').code 403
Check 'GET /v1/admin/users as analyst -> 403' (Http GET "$GW/v1/admin/users" $A).code 403
Check 'GET /v1/admin/users as admin -> 200' (Http GET "$GW/v1/admin/users" $ADM).code 200
$all = Http GET "$GW/v1/orders" $A
Check 'GET /v1/orders as analyst -> 200 (all orders)' $all.code 200
$other = (JList $all.body | Where-Object { $_.customer_id -ne 36 } | Select-Object -First 1).id

Log "`n### Stock service (SQLAlchemy + Alembic)"
$LOG = Login 'logistics@market.local' $E.SEED_LOGISTICS_PASSWORD
$wh = Http GET "$GW/v1/warehouses" $LOG
Check 'GET /v1/warehouses as logistics -> 200' $wh.code 200
Add-Content -Path $Report -Value $wh.body -Encoding UTF8
# quels entrepots sont au-dessus de 90 % dans PostgreSQL maintenant : Marseille (93 %) sur une stack neuve, mais chaque test de charge vend
# des centaines d'unites, donc sur une stack utilisee il peut passer sous 90 % et alors aucun n'est proche de la saturation
function FullWarehouses { Psql "SELECT coalesce(string_agg(name, ',' ORDER BY id), '') FROM (SELECT w.id, w.name FROM inventory.warehouses w JOIN inventory.stock s ON s.warehouse_id = w.id GROUP BY w.id HAVING sum(s.quantity) > 0.9 * w.capacity_units) f" }
$full = FullWarehouses
Log "warehouses above 90 % in PostgreSQL: '$full' (Marseille Vitrolles on a fresh stack)"
Check 'warehouses near saturation (fill > 90%) = PostgreSQL' ((JList $wh.body | Where-Object { $_.status -eq 'near_saturation' } | ForEach-Object { $_.name }) -join ',') $full
Check 'PUT /v1/inventory/1 as analyst -> 403 (stock:write)' (Http PUT "$GW/v1/inventory/1" $A '{"warehouse_id":1,"quantity":5}').code 403

Log "`n### Catalog (GraphQL + MongoDB)"
# le catalogue tel que MongoDB le contient maintenant (une stack utilisee peut avoir plus de souris ou une archivee) : 198 sur une stack neuve
$mongoAll = Mongo 'db.catalog.countDocuments()'
$mongoActive = Mongo 'db.catalog.countDocuments({status: "active"})'
Log "MongoDB catalog: $mongoAll products, $mongoActive active (198 and 198 on a fresh stack)"
$g = Http POST "$GW/graphql" $A '{"query":"{ products(limit: 3) { total items { productId name priceCents category } } categories }"}'
Check 'GraphQL products query -> 200' $g.code 200
Add-Content -Path $Report -Value $g.body -Encoding UTF8
Check "catalog has the $mongoActive mice on sale" "$((JObj $g.body).data.products.total)" $mongoActive
$m = Http POST "$GW/graphql" $A '{"query":"mutation { archiveProduct(productId: 1) { productId } }"}'
Check 'GraphQL mutation as analyst is refused (FORBIDDEN)' ([bool]($m.body -match 'FORBIDDEN|forbidden')) $true

Log "`n### Customers (teacher's note: browse without account, log in to order)"
$pub = Http POST "$GW/graphql" @{} '{"query":"{ products(limit: 1) { total } }"}'
Check 'GraphQL catalog without token -> 200 (public)' $pub.code 200
Check "visitor sees the $mongoActive active mice" "$((JObj $pub.body).data.products.total)" $mongoActive
$mut = Http POST "$GW/graphql" @{} '{"query":"mutation { archiveProduct(productId: 1) { productId } }"}'
Check 'GraphQL mutation without token is refused (FORBIDDEN)' ([bool]($mut.body -match 'FORBIDDEN|forbidden')) $true
Check 'GraphQL with an expired token -> 401 (catalog service)' (Http POST "$GW/graphql" $EXPIRED '{"query":"{ categories }"}').code 401
$mail = "smoke-$RunId@example.com"
$reg = "{""email"":""$mail"",""password"":""smoke-password-123"",""name"":""Smoke""}"
$r = Http POST "$GW/v1/auth/register" @{} $reg
Check 'customer sign-up -> 201' $r.code 201
$NEW = @{ Authorization = 'Bearer ' + (JObj $r.body).access_token }
Check 'same email again -> 409' (Http POST "$GW/v1/auth/register" @{} $reg).code 409
$r = Http GET "$GW/v1/orders" $NEW
Check 'GET /v1/orders as the new customer -> 200' $r.code 200
Check 'new customer has no orders yet' @(JList $r.body).Count 0
# le compte de test est supprime a nouveau (ainsi que ceux des lancements precedents), pour que l'onglet 6 ne se remplisse pas de smoke-...@example.com
$me = JObj (Http GET "$GW/v1/auth/me" $NEW).body
Check 'admin deletes the test customer -> 204' (Http DELETE "$GW/v1/admin/users/$($me.id)" $ADM).code 204
Check 'deleted customer can no longer log in -> 401' (Http POST "$GW/v1/auth/login" @{} ("{""email"":""$mail"",""password"":""smoke-password-123""}")).code 401
$old = @(JList (Http GET "$GW/v1/admin/users" $ADM).body | Where-Object { $_.email -like 'smoke-*@example.com' })
foreach ($u in $old) { $null = Http DELETE "$GW/v1/admin/users/$($u.id)" $ADM }
if ($old.Count -gt 0) { Log "removed $($old.Count) test accounts left by older runs" }
$cl = Http POST "$GW/v1/auth/login" @{} ("{""email"":""client36@example.com"",""password"":""$($E.SEED_CUSTOMER_PASSWORD)""}")
Check 'login customer client36 -> 200' $cl.code 200
$CUS = @{ Authorization = 'Bearer ' + (JObj $cl.body).access_token }
$mine = Http GET "$GW/v1/orders?customer_id=1" $CUS
Check 'GET /v1/orders as customer -> 200' $mine.code 200
$o = @(JList $mine.body)
# 3 commandes du seed sur une stack neuve ; la liste en renvoie 50 au plus
$own = Psql 'SELECT least(count(*), 50) FROM orders.orders WHERE customer_id = 36'
Check "customer only gets their own $own orders" ("{0} {1}" -f $o.Count, (($o | ForEach-Object { $_.customer_id } | Sort-Object -Unique) -join ',')) "$own 36"
Check "GET another customer's order as customer -> 403" (Http GET "$GW/v1/orders/$other" $CUS).code 403
Check 'POST /v1/orders for another customer -> 403' (Http POST "$GW/v1/orders" ($CUS + @{ 'Idempotency-Key' = "smoke-$RunId-0002" }) '{"customer_id":1,"items":[{"product_id":1,"quantity":1}]}').code 403
Check 'GET /v1/warehouses as customer -> 403' (Http GET "$GW/v1/warehouses" $CUS).code 403
# le `up --build` ci-dessus vient peut-etre de recreer la dashboard API : Kong repond 502/503 jusqu'a ce qu'elle soit relancee
WaitFor 'dashboard API' { (Http GET "$GW/v1/dashboard/summary" $CUS).code -notin 502, 503 } 120 | Out-Null
Check 'GET /v1/dashboard/summary as customer -> 403' (Http GET "$GW/v1/dashboard/summary" $CUS).code 403

Log "`n### Databases (volet 1)"
$u = $E.POSTGRES_USER
Run 'warehouse fill rates' { docker compose exec -T postgres psql -U $u -d market -c "SELECT w.name, round(100.0*sum(s.quantity)/w.capacity_units,1) AS fill_pct FROM inventory.warehouses w JOIN inventory.stock s ON s.warehouse_id=w.id GROUP BY w.id ORDER BY w.id;" } | Out-Null
$iso = Run 'isolation: orders_svc reads inventory.stock (must fail)' { docker compose exec -T -e PGPASSWORD=$($E.ORDERS_DB_PASSWORD) postgres psql -h localhost -U orders_svc -d market -c 'SELECT 1 FROM inventory.stock LIMIT 1;' }
Check 'orders_svc cannot read inventory' ([bool]($iso -match 'permission denied')) $true
Check "mongo has the $mongoAll products" $mongoAll $(if ($mongoAll -match '^\d+$' -and [int]$mongoAll -ge 198) { $mongoAll } else { '198 or more' })
# le compteur ne fait que monter (un produit cree puis supprime garde son id) : jamais en retard sur le plus grand product_id
Check 'mongo product_id counter not behind the catalog (198 on a fresh stack)' (Mongo 'db.counters.findOne({_id: "product_id"}).seq >= db.catalog.find().sort({product_id: -1}).limit(1).next().product_id') 'true'
Check 'mongo catalog indexes' (Mongo 'db.catalog.getIndexes().map(i => i.name + (i.unique ? "(unique)" : "")).sort().join(",")') '_id_,category_1,name_text_description_text,product_id_1(unique)'
Check 'mongo validator rejects a product without price' (Mongo 'try { db.catalog.insertOne({product_id: NumberInt(9999), name: "x", category: "x", status: "active"}); "accepted" } catch (e) { e.code === 121 ? "rejected" : e.message }') 'rejected'
Check 'mongo refuses a duplicate product_id' (Mongo 'try { db.catalog.insertOne({product_id: NumberInt(1), name: "x", category: "x", price_cents: NumberInt(1), status: "active"}); "accepted" } catch (e) { e.code === 11000 ? "rejected" : e.message }') 'rejected'
Run 'kafka topics' { docker compose exec -T kafka /opt/kafka/bin/kafka-topics.sh --bootstrap-server localhost:9092 --list } | Out-Null

# ---------------------------------------------------------------- 2. data
Run '2. data profile: MinIO, Spark streaming, generator' { docker compose --profile data up -d --build } | Out-Null
WaitFor 'Spark writes the raw zone' { (LakeLs raw) -match '_delta_log' } 420 | Out-Null
Run 'minio-init' { docker compose --profile data logs --tail 5 minio-init } | Out-Null
Run 'generator' { docker compose --profile data logs --tail 5 generator } | Out-Null
Run 'spark-streaming' { docker compose --profile data logs --tail 25 spark-streaming } | Out-Null
$off = Run 'messages in topic clicks' { docker compose exec -T kafka /opt/kafka/bin/kafka-get-offsets.sh --bootstrap-server localhost:9092 --topic clicks }
Check 'generator is producing to Kafka' ([bool]($off -match 'clicks:\d+:[1-9]')) $true
$raw = LakeLs raw
Add-Content -Path $Report -Value (($raw -split "`n" | Select-Object -First 8) -join "`n") -Encoding UTF8
Check 'Spark wrote Delta files in raw' ([bool]($raw -match '_delta_log')) $true

Log "`n### Data quality: bad messages sent to Kafka on purpose (docs/qualite-donnees.md)"
# 3 messages qui cassent le contrat des expeditions, et un vrai message livre deux fois (Kafka est at least once) :
# raw_to_staging doit mettre les 3 en quarantaine avec leurs raisons et retirer la copie, sans perdre de ligne.
# Le vrai message est le DERNIER du topic : staging ne lit que les 2 derniers jours de raw, et sur une stack utilisee
# le premier message du topic est plus ancien (sa copie serait alors seule dans la fenetre, pas un doublon).
$kt = '/opt/kafka/bin'
$nowIso = (Get-Date).ToUniversalTime().ToString('yyyy-MM-ddTHH:mm:ssZ')
$last = docker compose exec -T kafka "$kt/kafka-get-offsets.sh" --bootstrap-server localhost:9092 --topic shipments 2>$null |
    ForEach-Object { if ("$_" -match '^shipments:(\d+):(\d+)') { [pscustomobject]@{ p = [int]$Matches[1]; o = [long]$Matches[2] } } } |
    Where-Object { $_.o -gt 0 } | Sort-Object o -Descending | Select-Object -First 1
$real = ''
if ($last) {
    $real = "$((docker compose exec -T kafka "$kt/kafka-console-consumer.sh" --bootstrap-server localhost:9092 --topic shipments --partition $last.p --offset ($last.o - 1) --max-messages 1 --timeout-ms 30000 2>$null) | Select-Object -First 1)"
}
$bad = @(
    '{"event_id": "smoke-broken-json", "event_type": ',
    ('{"event_id": "' + [guid]::NewGuid() + '", "event_type": "shipment_lost", "occurred_at": "' + $nowIso + '", "producer": "smoke-test", "payload": {"shipment_id": "smoke-1", "order_id": 1, "warehouse_id": 1, "units": 0}}'),
    ('{"event_id": "' + [guid]::NewGuid() + '", "event_type": "shipment_shipped", "occurred_at": "' + $nowIso + '", "producer": "smoke-test", "payload": {"shipment_id": "smoke-2", "order_id": 1, "units": 2}}'),
    $real
)
$bad | docker compose exec -T kafka "$kt/kafka-console-producer.sh" --bootstrap-server localhost:9092 --topic shipments 2>&1 | Out-Null
Check 'a real shipment message read back to send it twice' ([bool]($real -match '"event_id"')) $true

$jobs = [ordered]@{}
Log "`n### Lake batch: PostgreSQL -> raw (make lake-extract, role analytics_reader)"
$pgOrders = Psql 'SELECT count(*) FROM orders.orders'
$pgStock = Psql 'SELECT count(*) FROM inventory.stock'
$pgCustomers = Psql 'SELECT count(*) FROM orders.customers'
Log "PostgreSQL now: $pgOrders orders, $pgStock stock lines, $pgCustomers customers (60, 594 and 50 on a fresh stack)"
$sw = [Diagnostics.Stopwatch]::StartNew(); $batch = Run 'spark-batch' { docker compose --profile data --profile batch run --rm spark-batch }; $jobs['batch_postgres_to_raw'] = [int]$sw.Elapsed.TotalSeconds
Check 'batch job extracted every table' ([regex]::Match($batch, '\d+/\d+ tables extracted').Value) '8/8 tables extracted'
Check "raw has the $pgOrders orders of PostgreSQL" ([regex]::Match($batch, 'extracted orders\.orders: (\d+) rows').Groups[1].Value) $pgOrders
Check "raw has the $pgStock stock lines of PostgreSQL" ([regex]::Match($batch, 'extracted inventory\.stock: (\d+) rows').Groups[1].Value) $pgStock
Check 'raw/postgres holds Delta tables (orders, stock, runs log)' (Missing (LakeLs raw) @('orders/orders', 'inventory/stock', '_runs') 'postgres/') 'done'

Log "`n### Lake batch: MongoDB catalog -> raw (make lake-extract-catalog, user analytics_reader)"
$sw = [Diagnostics.Stopwatch]::StartNew(); $mbatch = Run 'batch_mongo_to_raw' { docker compose --profile data --profile batch run --rm spark-batch sh /app/spark/submit.sh batch_mongo_to_raw }; $jobs['batch_mongo_to_raw'] = [int]$sw.Elapsed.TotalSeconds
Check 'catalog extract finished' ([regex]::Match($mbatch, '\d+/\d+ collections extracted').Value) '1/1 collections extracted'
Check "raw has the $mongoAll catalog documents" ([regex]::Match($mbatch, 'extracted mongo market\.catalog: (\d+) documents').Groups[1].Value) $mongoAll
Check 'analytics_reader cannot write to MongoDB' (Mongo 'try { db.catalog.insertOne({product_id: NumberInt(9998)}); "accepted" } catch (e) { e.code === 13 ? "refused" : e.message }' 'analytics_reader' $E.ANALYTICS_DB_PASSWORD 'market') 'refused'

Log "`n### Lake staging: raw -> staging + quarantine (make lake-staging)"
$sw = [Diagnostics.Stopwatch]::StartNew(); $stage = Run 'raw_to_staging' { docker compose --profile data --profile batch run --rm spark-batch sh /app/spark/submit.sh raw_to_staging }; $jobs['raw_to_staging'] = [int]$sw.Elapsed.TotalSeconds
function Staged([string]$name, [string]$text = $stage) {
    $mm = [regex]::Match($text, "staged $([regex]::Escape($name)): read (\d+), valid (\d+), quarantined (\d+)(?:, duplicates (\d+))?")
    if (-not $mm.Success) { return $null }
    [pscustomobject]@{ read = [long]$mm.Groups[1].Value; valid = [long]$mm.Groups[2].Value; bad = [long]$mm.Groups[3].Value; dupes = [long]("0" + $mm.Groups[4].Value) }
}
# staging lit les 2 derniers jours de raw et garde le dernier snapshot de chaque jour : sur une stack extraite hier aussi,
# une table lit les lignes d'hier + celles d'aujourd'hui. Donc : rien en quarantaine, et au moins le snapshot du jour.
function SnapshotStaged([string]$name, $today) {
    $s = Staged $name
    if (-not $s) { return 'not staged' }
    return "{0} quarantined {1}" -f ($s.valid -ge [long]$today -and $s.read -eq $s.valid + $s.bad), $s.bad
}
Check 'staging job finished (6 topics + 8 tables + catalog)' ([regex]::Match($stage, '\d+ datasets staged').Value) '15 datasets staged'
Check "catalog staged ($mongoAll products), none quarantined" (SnapshotStaged 'mongo/catalog' $mongoAll) 'True quarantined 0'
Check "orders staged ($pgOrders), none quarantined" (SnapshotStaged 'postgres/orders/orders' $pgOrders) 'True quarantined 0'
Check "stock lines staged ($pgStock), none quarantined" (SnapshotStaged 'postgres/inventory/stock' $pgStock) 'True quarantined 0'
Check "customers staged ($pgCustomers, email hashed), none quarantined" (SnapshotStaged 'postgres/orders/customers' $pgCustomers) 'True quarantined 0'
Check 'generator clicks pass every contract check' "quarantined $((Staged 'events/clicks').bad)" 'quarantined 0'
# >= : les mauvais messages d'un lancement precedent du meme jour ou de la veille sont encore dans la fenetre de 2 jours
$sh = Staged 'events/shipments'
Check 'the 3 bad shipments in quarantine, the copy dropped (3 and 1 on a fresh stack, more after earlier runs)' ("{0} {1}" -f ($sh.bad -ge 3), ($sh.dupes -ge 1)) 'True True'
Check 'clicks staged' ((Staged 'events/clicks').valid -gt 0) $true
Check 'staging holds Delta tables (clicks, customers, runs log)' (Missing (LakeLs staging) @('events/clicks', 'postgres/orders/customers', '_runs')) 'done'

Log "`n### Lake curated and consumption (make lake-curated, make lake-consumption)"
$sw = [Diagnostics.Stopwatch]::StartNew(); $cur = Run 'staging_to_curated' { docker compose --profile data --profile batch run --rm spark-batch sh /app/spark/submit.sh staging_to_curated }; $jobs['staging_to_curated'] = [int]$sw.Elapsed.TotalSeconds
Check 'curated job built every table' ([regex]::Match($cur, '\d+/\d+ curated tables built').Value) '7/7 curated tables built'
Check "curated orders: the $pgOrders orders" ([regex]::Match($cur, '(?m)^curated orders: \d+ rows').Value) "curated orders: $pgOrders rows"
Check "curated products: the $mongoAll products" ([regex]::Match($cur, '(?m)^curated products: \d+ rows').Value) "curated products: $mongoAll rows"
$sw = [Diagnostics.Stopwatch]::StartNew(); $con = Run 'curated_to_consumption' { docker compose --profile data --profile batch run --rm spark-batch sh /app/spark/submit.sh curated_to_consumption }; $jobs['curated_to_consumption'] = [int]$sw.Elapsed.TotalSeconds
Check 'consumption job built every table' ([regex]::Match($con, '\d+/\d+ consumption tables built').Value) '6/6 consumption tables built'
Check 'souris similaires for every product of the catalog' ([regex]::Match($con, 'product_similarity: \d+ products').Value) "product_similarity: $mongoAll products"
Check 'every product sold is in the MongoDB catalog' ([regex]::Match($con, 'order lines vs catalog: (\d+)').Groups[1].Value) '0'
$pg = Psql "SELECT 'orders ' || count(*) FILTER (WHERE status IN ('paid','preparing','delivered')) || ', placed ' || count(*) || ', revenue_cents ' || sum(total_cents) FILTER (WHERE status IN ('paid','preparing','delivered')) FROM orders.orders"
Check "KPIs in the lake match PostgreSQL ($pg)" ([regex]::Match($con, 'kpis_daily totals: (.*)').Groups[1].Value.Trim()) $pg
Check 'consumption holds the 6 Delta tables' (Missing (LakeLs consumption) @('kpis_daily', 'orders_hourly', 'warehouse_fill_daily', 'top_products_daily', 'sales_by_category_daily', 'product_similarity')) 'done'

Log "`n### Data quality report (data/lake/tools/lake_quality.py, docs/qualite-donnees.md)"
$quality = (Get-Content -Raw -Encoding UTF8 data/lake/tools/lake_quality.py | docker compose exec -T dashboard-api python - --check 2>&1 | ForEach-Object { "$_" } | Out-String)
$qualityRc = $LASTEXITCODE
Log $quality
Check 'quality report: every objective met' ("$qualityRc " + [regex]::Match($quality, 'Objectifs atteints : \d+/\d+').Value) '0 Objectifs atteints : 5/5'
$missing = @('invalid_json', 'unknown_event_type', 'units_below_1', 'missing_warehouse_id') | Where-Object { $quality -notmatch [regex]::Escape("events/shipments`` | ``$_``") }
Check 'quality report lists the reasons of the bad shipments' ("$missing" -eq '') $true

Log "`n### Dashboard API on the lake (tabs 1 and 4)"
# tokens neufs : les jobs Spark ci-dessus durent plus que les 15 minutes de vie d'un token
$A = Login 'analyst@market.local' $E.SEED_ANALYST_PASSWORD; $LOG = Login 'logistics@market.local' $E.SEED_LOGISTICS_PASSWORD; $ADM = Login 'admin@market.local' $E.SEED_ADMIN_PASSWORD
$pgToday = Psql "SELECT count(*) FROM orders.orders WHERE status IN ('paid','preparing','delivered') AND (created_at AT TIME ZONE 'Europe/Paris')::date = (now() AT TIME ZONE 'Europe/Paris')::date"
$sum = Http GET "$GW/v1/dashboard/summary" $A
Check 'GET /v1/dashboard/summary as analyst -> 200' $sum.code 200
Add-Content -Path $Report -Value $sum.body -Encoding UTF8
Check "today's orders on the dashboard = PostgreSQL ($pgToday)" "$((JObj $sum.body).orders_today)" $pgToday
Check 'summary says when the lake computed it' ($null -ne (JObj $sum.body).data_as_of) $true
$r = Http GET "$GW/v1/dashboard/hourly-orders" $A
Check 'hourly orders: 24 points' ("{0} {1}" -f $r.code, @(JList $r.body).Count) '200 24'
Check 'daily history -> 200' (Http GET "$GW/v1/dashboard/daily?days=14" $A).code 200
$tp = @(JList (Http GET "$GW/v1/dashboard/top-products" $A).body)
Check 'top products have catalog names' (@($tp | Where-Object { -not $_.product_name }).Count -eq 0) $true
$ls = @(JList (Http GET "$GW/v1/dashboard/low-stock" $LOG).body)
$noName = @($ls | Where-Object { -not $_.product_name -or -not $_.warehouse })
if ($noName) { Log ("low stock lines without a name: " + (($noName | ForEach-Object { "product $($_.product_id) in warehouse $($_.warehouse_id) ($($_.quantity))" }) -join ', ')) }
Check 'low stock as logistics -> 200 with names' ($ls.Count -gt 0 -and $noName.Count -eq 0) $true
Check 'warehouses near saturation on the dashboard = PostgreSQL (Marseille on a fresh stack)' ((JList (Http GET "$GW/v1/dashboard/warehouses" $LOG).body | Where-Object { $_.near_saturation } | ForEach-Object { $_.warehouse }) -join ',') (FullWarehouses)
Check 'services health as analyst -> 403' (Http GET "$GW/v1/dashboard/services-health" $A).code 403
$CUS = Login 'client36@example.com' $E.SEED_CUSTOMER_PASSWORD
$sim = Http GET "$GW/v1/dashboard/products/1/similar?limit=4" $CUS
Check 'souris similaires as customer -> 200' $sim.code 200
$simItems = @((JObj $sim.body).items)
Check 'souris similaires: 4 other mice, scores in 0..1, with reasons' ("{0} {1}" -f $simItems.Count, (@($simItems | Where-Object { $_.product_id -ne 1 -and $_.score -ge 0 -and $_.score -le 1 -and @($_.reasons).Count -gt 0 }).Count -eq $simItems.Count)) '4 True'

Log "`n### Performance of the pipelines (docs/performance.md)"
foreach ($j in $jobs.Keys) { Log ("batch job {0}: {1} s (container start, Spark start, job)" -f $j, $jobs[$j]) }
$total = ($jobs.Values | Measure-Object -Sum).Sum
Log "batch chain (make lake): $total s"
foreach ($l in (($batch, $mbatch, $stage, $cur, $con) -join "`n") -split "`n") { if ($l -match '^(extracted|staged|curated|consumption) .* in [0-9.]+s') { Log "  $($l.Trim())" } }
Check 'lake batch chain under 15 minutes' ($total -lt 900) $true
function Latency([string]$name, $headers, [string]$url, $body = $null) {
    $t = 1..20 | ForEach-Object { $sw = [Diagnostics.Stopwatch]::StartNew(); $null = Http $(if ($body) { 'POST' } else { 'GET' }) $url $headers $body; $sw.Elapsed.TotalMilliseconds } | Sort-Object
    $med = [math]::Round(($t[9] + $t[10]) / 2); $p95 = [math]::Round($t[18])
    Log "API ${name}: median $med ms, p95 $p95 ms over 20 calls"
    return $med
}
$med = Latency 'GET /v1/dashboard/summary (lake)' $A "$GW/v1/dashboard/summary"
$null = Latency 'GET /v1/dashboard/top-products (lake)' $A "$GW/v1/dashboard/top-products"
$null = Latency 'GET /v1/dashboard/hourly-orders (lake)' $A "$GW/v1/dashboard/hourly-orders"
$null = Latency 'GET /v1/dashboard/warehouses (Stock API, live)' $LOG "$GW/v1/dashboard/warehouses"
$null = Latency 'POST /graphql products (MongoDB)' $A "$GW/graphql" '{"query":"{ products(limit: 20) { total items { productId name } } }"}'
Check 'dashboard summary answers in under 300 ms (median)' ($med -lt 300) $true

Log "`n### Real time: Spark streaming KPIs and alerts (spark-alerts)"
WaitFor 'spark-alerts started' { [bool]((docker compose --profile data logs spark-alerts 2>$null | ForEach-Object { "$_" }) -match 'streaming_alerts started') } 420 | Out-Null
Run 'spark-alerts' { docker compose --profile data logs spark-alerts 2>&1 | ForEach-Object { "$_" } | Where-Object { $_ -match 'startup|snapshot|started|Error|Exception' } | Select-Object -Last 8 } | Out-Null
function AlertsOf([string]$type) { (JList (Http GET "$GW/v1/dashboard/alerts?type=$type&limit=50" $LOG).body | ForEach-Object { $_.message }) -join ' | ' }
# une alerte par entrepot et par jour UTC ; le remplissage d'une stack utilisee peut etre un point sous les 93 % du seed
Check 'warehouse saturation alert (Marseille above 90 %, 93 % on a fresh stack)' ([bool]((AlertsOf 'warehouse_saturation') -match 'Marseille Vitrolles est plein . 9\d %')) $true
WaitFor 'KPIs per minute in the lake' { @(JList (Http GET "$GW/v1/dashboard/realtime?minutes=10" $A).body | Where-Object { $_.events -gt 0 }).Count -gt 0 } 240 | Out-Null
$rt = Http GET "$GW/v1/dashboard/realtime?minutes=10" $A
$rtm = @(JList $rt.body)
Check 'realtime KPIs per minute -> 200 with events' ("{0} {1}" -f $rt.code, (@($rtm | Where-Object { $_.events -gt 0 }).Count -gt 0)) '200 True'
if ($rtm.Count) { Log ("ingest latency (event to Kafka): avg {0:N0} ms, max {1:N0} ms over {2} minutes" -f ($rtm | Measure-Object avg_ingest_latency_ms -Average).Average, ($rtm | Measure-Object max_ingest_latency_ms -Maximum).Maximum, $rtm.Count) }
# alertes en direct : un client SSE (curl.exe, dans Windows 10 et plus) ecoute pendant que le generateur lance un black friday de 90 s
$curl = (Get-Command curl.exe -ErrorAction SilentlyContinue | Select-Object -First 1).Source
$sseFile = Join-Path $env:TEMP "smoke_sse_$RunId.txt"
$sse = $null
if ($curl) {
    $sse = Start-Process -FilePath $curl -PassThru -NoNewWindow -ArgumentList @('-sN', '--max-time', '240', '-o', "`"$sseFile`"", '-H', "`"Authorization: $($LOG.Authorization)`"", "$GW/v1/dashboard/alerts/stream")
} else { Log 'curl.exe not found: the SSE check below cannot run' }
docker rm -f market-black-friday 2>$null | Out-Null
docker compose --profile data run -d --rm --no-deps --name market-black-friday -e MODE=black_friday generator 2>&1 | Out-Null
Start-Sleep -Seconds 90
docker stop market-black-friday 2>&1 | Out-Null
WaitFor 'order spike alert' { (Http GET "$GW/v1/dashboard/alerts?type=order_spike" $LOG).body -match 'order_spike' } 180 | Out-Null
Check 'black friday raises an order_spike alert' ([bool]((AlertsOf 'order_spike') -match 'passages en caisse et commandes en une minute')) $true
Check 'abandoned carts of identified customers are detected' ([bool]((AlertsOf 'abandoned_cart') -match 'Le client \d+ a laiss')) $true
if ($sse -and -not $sse.HasExited) { Stop-Process -Id $sse.Id -Force -ErrorAction SilentlyContinue }
Start-Sleep -Seconds 1
$sseText = if (Test-Path $sseFile) { Get-Content -Raw -Encoding UTF8 $sseFile } else { '' }
Check 'SSE stream pushed live alerts through Kong' ([bool]("$sseText" -match '(?m)^event: alert')) $true
Add-Content -Path $Report -Value ("$sseText".Substring(0, [math]::Min(600, "$sseText".Length))) -Encoding UTF8
$al = @(JList (Http GET "$GW/v1/dashboard/alerts?limit=200" $LOG).body | Where-Object { $null -ne $_.latency_ms })
foreach ($grp in ($al | Group-Object type | Sort-Object Name)) {
    $v = @($grp.Group | ForEach-Object { $_.latency_ms / 1000 } | Sort-Object)
    $mid = if ($v.Count % 2) { $v[[int][math]::Floor($v.Count / 2)] } else { ($v[$v.Count / 2 - 1] + $v[$v.Count / 2]) / 2 }
    Log ("alert latency {0,-22} median {1,6:N1} s over {2} alerts (event time to alert)" -f $grp.Name, $mid, $v.Count)
}

# ---------------------------------------------------------------- 3. obs
Run '3. obs profile: Prometheus, Grafana, OTel, Jaeger, Loki' { docker compose --profile data --profile obs up -d } | Out-Null
WaitFor 'Prometheus' { (Http GET 'http://localhost:9090/-/ready').code -eq 200 } 120 | Out-Null
Start-Sleep -Seconds 20
Check 'Grafana health -> 200' (Http GET 'http://localhost:3000/api/health').code 200
Check 'Jaeger UI -> 200' (Http GET 'http://localhost:16686/').code 200
try {
    $t = Invoke-RestMethod 'http://localhost:9090/api/v1/targets' -TimeoutSec 15
    Log "`n### Prometheus targets"
    $t.data.activeTargets | ForEach-Object { Log ("{0,-16} {1,-28} {2} {3}" -f $_.labels.job, $_.labels.instance, $_.health, $_.lastError) }
    Check 'all service targets up' (@($t.data.activeTargets | Where-Object { $_.labels.job -eq 'services' -and $_.health -ne 'up' }).Count) 0
} catch { Check 'all service targets up' $_.Exception.Message 0 }
# l'onglet 5 lit le meme Prometheus via la Dashboard API (admin seulement)
$ADM = Login 'admin@market.local' $E.SEED_ADMIN_PASSWORD
$health = @(JList (Http GET "$GW/v1/dashboard/services-health" $ADM).body)
Check 'services health as admin: 7 services (2 orders instances), none down' ("{0} {1}" -f $health.Count, @($health | Where-Object { $_.status -eq 'down' }).Count) '7 0'
# KPI de performance : regles d'enregistrement de observability/prometheus/kpis.yml, tableau Grafana, route de l'onglet 5
function RulesOf([string]$group) { @((Invoke-RestMethod 'http://localhost:9090/api/v1/rules' -TimeoutSec 15).data.groups | Where-Object { $_.name -eq $group } | ForEach-Object { $_.rules }) }
try {
    $rules = RulesOf 'kpis'
    Check 'KPI recording rules loaded and evaluated without error' ("{0} {1}" -f ($rules.Count -ge 18), (@($rules | Where-Object { $_.health -ne 'ok' }).Count -eq 0)) 'True True'
} catch { Check 'KPI recording rules loaded and evaluated without error' $_.Exception.Message 'True True' }
# lag Kafka des requetes Spark streaming : Spark ne committe aucun offset dans Kafka, ses jobs les exposent (stream_metrics.py)
function PromQ([string]$q) { try { @((Invoke-RestMethod 'http://localhost:9090/api/v1/query' -Body @{ query = $q } -TimeoutSec 15).data.result) } catch { @() } }
function SparkQueries { $r = @(PromQ 'count(count by (query) (query_topic:spark_kafka_lag:sum))'); if ($r.Count) { $r[0].value[1] } else { 0 } }
WaitFor 'Spark offsets in Prometheus' { (SparkQueries) -eq '4' } 90 | Out-Null
PromQ 'query_topic:spark_kafka_lag:sum' | ForEach-Object { Log ("spark lag {0,-16} {1,-16} {2} messages" -f $_.metric.query, $_.metric.topic, $_.value[1]) }
Check 'Kafka lag measured for the 4 Spark streaming queries (kafka_to_raw + 3 alert queries)' (SparkQueries) 4
$gauth = 'Basic ' + [Convert]::ToBase64String([Text.Encoding]::ASCII.GetBytes("$($E.GRAFANA_ADMIN_USER):$($E.GRAFANA_ADMIN_PASSWORD)"))
Check 'Grafana has the KPI dashboard' (Http GET 'http://localhost:3000/api/dashboards/uid/market-kpis' @{ Authorization = $gauth }).code 200
Check 'Grafana has the per-role dashboard' (Http GET 'http://localhost:3000/api/dashboards/uid/market-roles' @{ Authorization = $gauth }).code 200
try {
    $roleRules = RulesOf 'roles'
    Check 'per-role recording rules loaded and evaluated without error' ("{0} {1}" -f ($roleRules.Count -ge 11), (@($roleRules | Where-Object { $_.health -ne 'ok' }).Count -eq 0)) 'True True'
} catch { Check 'per-role recording rules loaded and evaluated without error' $_.Exception.Message 'True True' }
function LakeTables { $r = @(PromQ 'count(table:lake_files:max)'); if ($r.Count) { $r[0].value[1] } else { 0 } }
WaitFor 'Delta file counts in Prometheus' { (LakeTables) -eq '3' } 120 | Out-Null
Check 'Delta files measured for the streaming and batch tables (analyst indicator)' (LakeTables) 3
# Prometheus vient de demarrer : un taux sur 1 min demande deux scrapes de Kong avec du trafic entre les deux (chaque appel ci-dessous en fait partie)
function GatewayRps { @((JObj (Http GET "$GW/v1/dashboard/performance?minutes=5" $ADM).body).indicators | Where-Object { $_.id -eq 'gateway_rps' -and $_.value -gt 0 }).Count -eq 1 }
WaitFor 'gateway traffic in the KPIs' { GatewayRps } 90 | Out-Null
$ind = @((JObj (Http GET "$GW/v1/dashboard/performance?minutes=5" $ADM).body).indicators)
# mesure = un taux au-dessus de 0 quelque part dans les 5 dernieres minutes : le dernier point seul est arrondi a 0,1/s et les quelques
# appels de ce script peuvent le laisser a 0 une seconde apres que l'attente ci-dessus a vu du trafic
$gwSeen = @($ind | Where-Object { $_.id -eq 'gateway_rps' } | ForEach-Object { $_.values } | Where-Object { $null -ne $_ -and $_ -gt 0 }).Count -gt 0
Check 'performance KPIs as admin: 11 indicators, gateway traffic measured' ("{0} {1}" -f $ind.Count, $gwSeen) '11 True'
Check 'performance KPIs as analyst -> 403' (Http GET "$GW/v1/dashboard/performance" $A).code 403

# ---------------------------------------------------------------- 4. Saga, charge, pannes
# Apres les controles du lake expres : ils comptent les commandes de PostgreSQL avant celles-ci.
Log "`n### Order Saga (reserve stock -> pay -> confirm, or compensate)"
$ADM = Login 'admin@market.local' $E.SEED_ADMIN_PASSWORD; $LOG = Login 'logistics@market.local' $E.SEED_LOGISTICS_PASSWORD
$CUS = Login 'client36@example.com' $E.SEED_CUSTOMER_PASSWORD; $A = Login 'analyst@market.local' $E.SEED_ANALYST_PASSWORD
function StockOf([int]$p) { Psql "SELECT coalesce(sum(quantity), 0) FROM inventory.stock WHERE product_id = $p" }
function SagaOf($id) { ((JObj (Http GET "$GW/v1/orders/$id" $ADM).body).saga | ForEach-Object { "$($_.step):$($_.outcome)" }) -join ' ' }
function Order($headers, [string]$key, [string]$body) { Http POST "$GW/v1/orders" ($headers + @{ 'Idempotency-Key' = "smoke-$RunId-$key" }) $body }
$s1 = [int](StockOf 1)
$r = Order $CUS '0003' '{"items":[{"product_id":1,"quantity":2}]}'
Check 'customer places their own order -> 201' $r.code 201
$o1 = JObj $r.body
Check 'the order is paid, for customer 36, at the catalog price' ("{0} {1} {2}" -f $o1.status, $o1.customer_id, $o1.total_cents) 'paid 36 7998'
Check 'Saga trace: reserve, pay, confirm' (SagaOf $o1.id) 'reserve_stock:ok pay:ok confirm:ok'
Check 'stock of product 1 went down by 2' ($s1 - [int](StockOf 1)) 2
$r = Order $CUS '0003' '{"items":[{"product_id":1,"quantity":2}]}'
Check 'same Idempotency-Key again -> 200, same order' ("{0} {1}" -f $r.code, (JObj $r.body).id) "200 $($o1.id)"
Check 'stock not taken twice' ($s1 - [int](StockOf 1)) 2
$s11 = StockOf 11
$r = Order $ADM '0004' '{"customer_id":5,"items":[{"product_id":11,"quantity":2}]}'
$o2 = JObj $r.body
Check 'order above 200 EUR -> 201 payment_failed' ("{0} {1}" -f $r.code, $o2.status) '201 payment_failed'
Check 'Saga trace: reserve, payment refused, stock released (compensation)' (SagaOf $o2.id) 'reserve_stock:ok pay:failed release_stock:compensated'
Check 'stock of product 11 back to where it was' (StockOf 11) $s11
Check 'more than the stock -> 409, order cancelled' (Order $ADM '0005' '{"customer_id":5,"items":[{"product_id":2,"quantity":20},{"product_id":2,"quantity":20},{"product_id":2,"quantity":20},{"product_id":2,"quantity":20}]}').code 409
Check 'payments of the refused order, as analyst -> 1 failed payment' ((JList (Http GET "$GW/v1/payments?order_id=$($o2.id)" $A).body | ForEach-Object { "$($_.status):$($_.failure_reason)" }) -join ',') 'failed:amount_above_limit'
Start-Sleep -Seconds 5
$evo = Offsets 'orders'; $evp = Offsets 'payments'; $evi = Offsets 'inventory'
Check 'order, payment and stock events are in Kafka' $(if ($evo -ge 5 -and $evp -ge 2 -and $evi -ge 3) { 'True' } else { "False (orders $evo, payments $evp, inventory $evi)" }) 'True'
try {
    $tr = Invoke-RestMethod 'http://localhost:16686/api/traces?service=orders-service&limit=200&lookback=1h' -TimeoutSec 15
    $ops = @($tr.data | ForEach-Object { $_.spans } | ForEach-Object { $_.operationName } | Sort-Object -Unique)
    Log "Jaeger: $(@($tr.data).Count) traces of orders-service, operations: $($ops -join ', ')"
    Check 'Jaeger has the Saga spans (orders -> stock, payment)' (@('saga reserve_stock', 'saga pay', 'saga confirm', 'saga release_stock' | Where-Object { $ops -notcontains $_ }).Count -eq 0) $true
} catch { Check 'Jaeger has the Saga spans (orders -> stock, payment)' $_.Exception.Message $true }

# Test de charge et test de failover : versions PowerShell de ci/load/run.sh et ci/load/failover.sh (k6 tourne dans un conteneur)
function WaitSagasDone([string]$since) {
    $left = ''
    foreach ($i in 1..40) {
        $left = Psql "SELECT (SELECT count(*) FROM orders.orders WHERE id > $since AND status = 'pending') + (SELECT count(*) FROM orders.outbox WHERE published_at IS NULL) + (SELECT count(*) FROM inventory.outbox WHERE published_at IS NULL) + (SELECT count(*) FROM payments.outbox WHERE published_at IS NULL)"
        if ($left -eq '0') { break }
        Start-Sleep -Seconds 3
    }
}
function Integrity([string]$since, [int]$hot, [string]$hotInitial) {
    $out = Get-Content -Raw ci/load/integrity.sql | docker compose exec -T postgres psql -U $E.POSTGRES_USER -d market -v since=$since -v hot=$hot -v hot_initial=$hotInitial -f - 2>&1 | ForEach-Object { "$_" } | Out-String
    $bad = 0
    foreach ($l in $out -split "`n") { if ($l -match '^ \d\d\.' -and ($l -split '\|').Count -ge 2) { $bad += [int](($l -split '\|')[1].Trim()) } }
    return "$out`nintegrity: $bad violations"
}
function K6Args($envs, [string]$script) {
    $a = @('compose', '--profile', 'load', 'run', '--rm')
    foreach ($k in $envs.Keys) { $a += @('-e', "$k=$($envs[$k])") }
    return $a + @('k6', 'run', '--quiet', $script)
}

Log "`n### Load test (k6): Saga and databases under load, then integrity checks (ci/load)"
# budgets de latence du smoke test de la CI (le portable fait aussi tourner Spark et toute la stack) : seul un blocage echoue ici ;
# `make load` seul garde 1 s / 500 ms. Les erreurs, la rupture de stock, le quota et les 11 regles d'integrite restent stricts.
$sw = [Diagnostics.Stopwatch]::StartNew()
$hot = 42; $hotStock = 60
$LOG = Login 'logistics@market.local' $E.SEED_LOGISTICS_PASSWORD
$load = New-Object System.Collections.ArrayList
foreach ($w in 1..3) {
    $q = if ($w -eq 1) { $hotStock } else { 0 }
    # le corps dans une variable : ecrits dans "...$(...)...", ses guillemets doubles etaient manges par la chaine exterieure (422)
    $body = '{"warehouse_id": ' + $w + ', "quantity": ' + $q + '}'
    $code = (Http PUT "$GW/v1/inventory/$hot" $LOG $body).code
    $null = $load.Add("stock of product $hot in warehouse $w set to ${q}: $code")
}
$since = Psql 'SELECT coalesce(max(id), 0) FROM orders.orders'
$null = $load.Add("orders after id $since belong to the test; 12 orders/s and 15 reads/s for 60s")
$k6out = & docker (K6Args ([ordered]@{ RATE = 12; READ_RATE = 15; DURATION = '60s'; HOT_PRODUCT = $hot; ORDERS_P95_MS = 10000; READS_P95_MS = 5000 }) '/scripts/orders.js') 2>&1 | ForEach-Object { "$_" } | Out-String
$k6rc = $LASTEXITCODE
$null = $load.Add($k6out); $null = $load.Add("k6 exit code: $k6rc (0 = every threshold met)")
WaitSagasDone $since
$null = $load.Add((Integrity $since $hot $hotStock))
$loadText = $load -join "`n"
Log $loadText
Log "load test took $([int]$sw.Elapsed.TotalSeconds) s"
# k6 tourne 60 s et toute l'etape environ 2 min : bien plus veut dire que la machine ou Docker Desktop etait en pause (veille)
# et que chaque conteneur etait fige, Prometheus compris : relancer avec le PC garde eveille
if ($sw.Elapsed.TotalSeconds -gt 600) { Log 'WARNING: the load test took more than 10 minutes: the PC or Docker Desktop was most likely asleep during it; the k6 and Prometheus checks below do not mean anything then' }
Check 'k6 thresholds met (p95, errors, sold out, gateway quota)' "k6 exit code: $k6rc" 'k6 exit code: 0'
Check 'integrity after the load test: 0 violations' ([regex]::Match($loadText, 'integrity: \d+ violations').Value) 'integrity: 0 violations'
# la meme charge vue en direct par Prometheus (onglet 5 et Grafana) : pics des 5 dernieres minutes
$ADM = Login 'admin@market.local' $E.SEED_ADMIN_PASSWORD
$ind = @((JObj (Http GET "$GW/v1/dashboard/performance?minutes=5" $ADM).body).indicators)
foreach ($i in $ind) {
    $known = @($i.values | Where-Object { $null -ne $_ })
    $peak = if ($known.Count) { ($known | Measure-Object -Maximum).Maximum } else { 'None' }
    Log ("live KPI {0,-20} peak {1,10} {2,-6} objective {3}" -f $i.id, $peak, $i.unit, $i.objective)
}
$ops = @($ind | Where-Object { $_.id -eq 'orders_per_s' } | ForEach-Object { $_.values } | Where-Object { $null -ne $_ })
Check 'Prometheus saw the load: more than 5 orders/s at the peak' ($ops.Count -gt 0 -and ($ops | Measure-Object -Maximum).Maximum -gt 5) $true
# la requete de KPI de spark-alerts a 1 a 3 min de retard : l'alerte peut arriver plus d'une minute apres le test de charge
if (-not (WaitFor 'payment_failure alert' { (Http GET "$GW/v1/dashboard/alerts?type=payment_failure" $LOG).body -match 'payment_failure' } 300)) {
    JList (Http GET "$GW/v1/dashboard/realtime?minutes=15" $A).body | Where-Object { $_.payments } | ForEach-Object { Log ("minute {0}: {1} payments, {2} failed" -f $_.window_start, $_.payments, $_.payments_failed) }
    Run 'spark-alerts' { docker compose --profile data logs spark-alerts 2>&1 | ForEach-Object { "$_" } | Where-Object { $_ -match 'batch|Exception|started' } | Select-Object -Last 25 } | Out-Null
}
Check 'refused payments under load raise a payment_failure alert' ([bool]((AlertsOf 'payment_failure') -match 'paiements ont .chou')) $true
Check 'the hot product selling out raises a low_stock alert' ([bool](AlertsOf 'low_stock')) $true

Log "`n### Failure test 1: payment service down during an order"
Run 'stop payment-service' { docker compose stop payment-service } | Out-Null
$sw = [Diagnostics.Stopwatch]::StartNew()
$r = Order $ADM '0006' '{"customer_id":6,"items":[{"product_id":12,"quantity":1}]}'
Check 'order while payment is down -> 503 (no hanging)' $r.code 503
Log "answered in $([int]$sw.Elapsed.TotalMilliseconds) ms: $("$($r.body)".Substring(0, [math]::Min(200, "$($r.body)".Length)))"
$o3 = Psql "SELECT order_id FROM orders.idempotency_keys WHERE key = 'smoke-$RunId-0006'"
Check 'the order is kept pending, stock reserved, failed step in its trace' ("{0} {1}" -f (JObj (Http GET "$GW/v1/orders/$o3" $ADM).body).status, (SagaOf $o3)) 'pending reserve_stock:ok pay:failed'
Run 'start payment-service' { docker compose start payment-service } | Out-Null
$sw = [Diagnostics.Stopwatch]::StartNew()
WaitFor 'Saga resumed by the recovery task' { (Http GET "$GW/v1/orders/$o3" $ADM).body -match '"status":\s*"paid"' } 180 | Out-Null
Log "order $o3 paid $([int]$sw.Elapsed.TotalSeconds) s after the payment service was started again"
Check 'after the restart the order ends paid, without a client retry' (JObj (Http GET "$GW/v1/orders/$o3" $ADM).body).status 'paid'
Check 'one payment only' (Psql "SELECT count(*) FROM payments.payments WHERE order_id = $o3") '1'

# ---------------------------------------------------------------- mutations du catalogue
# Apres les controles du lake expres : ils comptent les souris. Le produit 18 est dans 3 commandes du seed.
Log "`n### Catalog mutations (catalog_manager, GraphQL): create, update, archive, delete"
$CAT = Login 'catalog@market.local' $E.SEED_CATALOG_MANAGER_PASSWORD
function Gq($headers, [string]$q) {
    $r = Http POST "$GW/graphql" $headers (@{ query = $q } | ConvertTo-Json -Compress)
    $j = JObj $r.body
    if ($j) { return $j }
    return [pscustomobject]@{ data = $null; errors = @(@{ extensions = @{ code = "HTTP $($r.code)" } }) }
}
function ErrCode($g) { if ($g.errors) { $g.errors[0].extensions.code } else { 'none' } }
$ev0 = Offsets 'product_updated'
$g = Gq $CAT 'mutation { createProduct(input: {name: "Souris smoke", category: "Souris gamer filaire", priceCents: 4990, tags: ["smoke"], attributes: {dpi_max: 12000}}) { productId status priceCents } }'
$np = [int]$g.data.createProduct.productId
Check 'createProduct as catalog_manager -> new id after the 198 mice, active' ("{0} {1}" -f ($np -gt 198), $g.data.createProduct.status) 'True active'
Check 'the new product has an empty stock line in each of the 3 warehouses' (Psql "SELECT count(*) || ' ' || sum(quantity) FROM inventory.stock WHERE product_id = $np") '3 0'
Check 'a visitor sees the new product in the shop' (Gq @{} "{ product(productId: $np) { name } }").data.product.name 'Souris smoke'
Start-Sleep -Seconds 6  # le catalogue garde les totaux de stock 5 s
Check 'a visitor sees the total stock of a product, from the inventory service' ([string](Gq @{} '{ product(productId: 2) { stock } }').data.product.stock) (StockOf 2)
Check 'updateProduct changes the price' (Gq $CAT "mutation { updateProduct(productId: $np, input: {priceCents: 5490}) { priceCents } }").data.updateProduct.priceCents 5490
Check 'archiveProduct -> inactive' (Gq $CAT "mutation { archiveProduct(productId: $np) { status } }").data.archiveProduct.status 'inactive'
Check 'an archived product is hidden from visitors' ($null -eq (Gq @{} "{ product(productId: $np) { name } }").data.product) 'True'
Check 'deleteProduct of a product never ordered -> deleted' (Gq $CAT "mutation { deleteProduct(productId: $np) { deleted status } }").data.deleteProduct.deleted 'True'
Check 'it is gone from MongoDB' (Mongo "db.catalog.countDocuments({product_id: $np})") '0'
$g = Gq $CAT 'mutation { deleteProduct(productId: 18) { deleted status } }'
Check 'deleteProduct of an ordered product -> archived instead (orders API)' ("{0} {1}" -f $g.data.deleteProduct.deleted, $g.data.deleteProduct.status) 'False inactive'
Check 'product 18 back on sale' (Gq $CAT 'mutation { updateProduct(productId: 18, input: {status: active}) { status } }').data.updateProduct.status 'active'
Check 'negative price -> BAD_USER_INPUT' (ErrCode (Gq $CAT 'mutation { createProduct(input: {name: "x", category: "x", priceCents: -1}) { productId } }')) 'BAD_USER_INPUT'
Check 'catalog_manager cannot change stock itself -> 403 (the catalog uses its service account)' (Http PUT "$GW/v1/inventory/1" $CAT '{"warehouse_id":1,"quantity":5}').code 403
Start-Sleep -Seconds 3
Check '5 product_updated events in Kafka (create, update, archive, archive, back on sale)' ((Offsets 'product_updated') - $ev0) 5
Check 'no event left waiting in the MongoDB documents' (Mongo 'db.catalog.countDocuments({"outbox.0": {$exists: true}})') '0'

Log "`n### Service events in the lake: staging checks them against the contracts"
Start-Sleep -Seconds 15  # kafka_to_raw ecrit raw toutes les 10 s
$stage2 = (docker compose --profile data --profile batch run --rm spark-batch sh /app/spark/submit.sh raw_to_staging 2>&1 | ForEach-Object { "$_" }) -join "`n"
Add-Content -Path $Report -Value (($stage2 -split "`n" | Where-Object { $_ -match '^staged events' }) -join "`n") -Encoding UTF8
foreach ($topic in 'orders', 'payments', 'inventory', 'product_updated') {
    $s = Staged "events/$topic" $stage2
    Check "events/$topic staged, none quarantined" $(if ($s -and $s.valid -gt 0 -and $s.bad -eq 0) { 1 } else { 0 }) 1
}

Log "`n### Failure test 2: the whole Kafka cluster down (outbox)"
Run 'stop the 3 Kafka brokers' { docker compose stop kafka kafka-2 kafka-3 } | Out-Null
$ADM = Login 'admin@market.local' $E.SEED_ADMIN_PASSWORD
$r = Order $ADM '0007' '{"customer_id":7,"items":[{"product_id":13,"quantity":1}]}'
Check 'order while Kafka is down -> 201 paid (Kafka is not on the request path)' ("{0} {1}" -f $r.code, (JObj $r.body).status) '201 paid'
Start-Sleep -Seconds 3
$waiting = Psql 'SELECT count(*) FROM orders.outbox WHERE published_at IS NULL'
Check 'its events wait in the outbox' $(if ($waiting -match '^\d+$' -and [int]$waiting -ge 2) { 'True' } else { "False ($waiting)" }) 'True'
Run 'start the 3 Kafka brokers' { docker compose start kafka kafka-2 kafka-3 } | Out-Null
$sw = [Diagnostics.Stopwatch]::StartNew()
WaitFor 'outbox emptied after Kafka is back' { (Psql 'SELECT (SELECT count(*) FROM orders.outbox WHERE published_at IS NULL) + (SELECT count(*) FROM inventory.outbox WHERE published_at IS NULL) + (SELECT count(*) FROM payments.outbox WHERE published_at IS NULL)') -eq '0' } 180 | Out-Null
Log "outbox empty $([int]$sw.Elapsed.TotalSeconds) s after Kafka was started again"
Check 'every event published once Kafka is back' (Psql 'SELECT count(*) FROM orders.outbox WHERE published_at IS NULL') '0'

Log "`n### Failure test 2b: one Kafka broker of 3 down (replication, ci/load/kafka-failover.ps1)"
$kfo = (& powershell -NoProfile -ExecutionPolicy Bypass -File ci\load\kafka-failover.ps1 2>&1 | ForEach-Object { "$_" })
$kfoRc = $LASTEXITCODE
$kfo | ForEach-Object { Log $_ }
Check 'orders paid while broker 1 was down' @($kfo | Where-Object { $_ -match 'order \d+ -> 201 id \d+ paid' }).Count 5
Check 'no event left in the outboxes with broker 1 down' (@($kfo | Where-Object { $_ -match 'events still waiting in the outboxes: \d+' }) -replace '^.*(events still)', '$1' | Select-Object -First 1) 'events still waiting in the outboxes: 0'
Check 'broker 1 back in sync' @($kfo | Where-Object { $_ -match 'kafka back in sync after' }).Count 1
Check 'kafka failover test passed' $kfoRc 0

Log "`n### Failure test 3: an orders-service instance down under load (high availability, ci/load/failover.sh)"
# commandes via Kong pendant 90 s ; une instance est arretee puis redemarree, l'autre tuee puis redemarree.
# Budget de latence plus large que `make failover` (nouvelles tentatives du client comprises) ; echecs et integrite restent stricts.
$sw = [Diagnostics.Stopwatch]::StartNew()
$fo = New-Object System.Collections.ArrayList
function FoLog([string]$m) { $null = $fo.Add("[$(Get-Date -Format HH:mm:ss)] $m") }
# ce que Kong pense de chaque instance : "orders-1=HEALTHY orders-2=UNHEALTHY" (IP fixes de docker-compose.yml)
function KongHealth {
    $names = @{ '10.213.200.11:8000' = 'orders-1'; '10.213.200.12:8000' = 'orders-2' }
    try {
        $h = Invoke-RestMethod 'http://localhost:8001/upstreams/orders-upstream/health' -TimeoutSec 5
        return (@($h.data | ForEach-Object { '{0}={1}' -f $(if ($names[$_.target]) { $names[$_.target] } else { $_.target }), $_.health } | Sort-Object) -join ' ')
    } catch { return "Kong admin API: $($_.Exception.Message)" }
}
function WaitHealthy([int]$seconds) {
    $t0 = Get-Date
    while (((Get-Date) - $t0).TotalSeconds -lt $seconds) { if ((KongHealth) -eq 'orders-1=HEALTHY orders-2=HEALTHY') { return $true }; Start-Sleep -Seconds 1 }
    return $false
}
docker compose start orders-service orders-service-2 2>&1 | Out-Null
$returned = $false; $back = $false; $foRc = -1
if (-not (WaitHealthy 90)) { FoLog "instances not healthy before the test: $(KongHealth)" }
else {
    FoLog "before: $(KongHealth)"
    $fsince = Psql 'SELECT coalesce(max(id), 0) FROM orders.orders'
    $hotBefore = StockOf $hot
    FoLog "orders after id $fsince belong to the test"
    New-Item -ItemType Directory -Force ci/load/results | Out-Null
    $foOut = Join-Path (Get-Location) 'ci/load/results/failover-k6.txt'; $foErr = Join-Path (Get-Location) 'ci/load/results/failover-k6-warnings.txt'
    $T0 = Get-Date
    function At([int]$s) { while (((Get-Date) - $T0).TotalSeconds -lt $s) { Start-Sleep -Milliseconds 500 } }
    function Elapsed { [int]((Get-Date) - $T0).TotalSeconds }
    $k6 = Start-Process -FilePath docker -PassThru -NoNewWindow -RedirectStandardOutput $foOut -RedirectStandardError $foErr `
        -ArgumentList (K6Args ([ordered]@{ RATE = 5; READ_RATE = 2; DURATION = '90s'; ORDERS_P95_MS = 6000 }) '/scripts/failover.js')
    $null = $k6.Handle  # sans ca, Windows PowerShell peut perdre le code de sortie
    At 20; FoLog "t=$(Elapsed) s: docker compose stop orders-service (clean stop)"
    docker compose stop orders-service 2>&1 | Out-Null
    At 26; FoLog "t=$(Elapsed) s: Kong sees $(KongHealth)"
    At 35; FoLog "t=$(Elapsed) s: docker compose start orders-service"
    docker compose start orders-service 2>&1 | Out-Null
    # tuer l'autre pendant que celle-ci est encore arretee ne laisserait aucune instance : ce n'est plus un failover, on s'arrete la
    if (WaitHealthy 18) { $returned = $true; FoLog "t=$(Elapsed) s: back in the rotation: $(KongHealth)" }
    else { FoLog "t=$(Elapsed) s: FAIL orders-1 not back in the rotation 18 s after its start: $(KongHealth); orders-2 is not killed" }
    if ($returned) {
        At 55; FoLog "t=$(Elapsed) s: docker compose kill orders-service-2 (crash, SIGKILL)"
        docker compose kill orders-service-2 2>&1 | Out-Null
        At 61; FoLog "t=$(Elapsed) s: Kong sees $(KongHealth)"
        At 70; FoLog "t=$(Elapsed) s: docker compose start orders-service-2"
        docker compose start orders-service-2 2>&1 | Out-Null
    }
    $k6.WaitForExit(); $foRc = $k6.ExitCode
    $warn = @(Get-Content $foErr -ErrorAction SilentlyContinue)
    $null = $fo.Add(((Get-Content $foOut -ErrorAction SilentlyContinue) + ($warn | Where-Object { $_ -notmatch 'level=warn' })) -join "`n")
    $null = $fo.Add('client retries (time, call, what the gateway answered):')
    $warn | Where-Object { $_ -match 'level=warn' } | Select-Object -First 40 | ForEach-Object { if ($_ -match 'time="[^T]*T([0-9:]+)[^"]*".*msg="([^"]*)"') { $null = $fo.Add("  $($Matches[1]) $($Matches[2])") } }
    $null = $fo.Add("k6 exit code: $foRc (0 = every order answered, both instances used)")
    if (WaitHealthy 60) { $back = $true; FoLog "after: $(KongHealth)" } else { FoLog "an instance did not come back: $(KongHealth)" }
    WaitSagasDone $fsince
    $null = $fo.Add((Integrity $fsince $hot $hotBefore))
}
$foText = $fo -join "`n"
Log $foText
Log "failover test took $([int]$sw.Elapsed.TotalSeconds) s"
Check 'no order failed while an instance was stopped, then killed' ([regex]::Match($foText, 'FAILED \d+; reads FAILED \d+').Value) 'FAILED 0; reads FAILED 0'
Check 'Kong used both instances' ([regex]::Matches($foText, 'answers_by_instance\{instance:orders-[12]\} ok').Count) 2
Check "the stopped instance is back in Kong's rotation before the other is killed" $returned $true
Check 'both instances healthy again in Kong' $back $true
Check 'integrity after the failover test: 0 violations' ([regex]::Match($foText, 'integrity: \d+ violations').Value) 'integrity: 0 violations'
Check 'failover test passed (k6 exit code)' $foRc 0

# ---------------------------------------------------------------- resume
Run 'containers' { docker compose --profile data --profile obs ps -a --format 'table {{.Service}}\t{{.State}}\t{{.Status}}' } | Out-Null
$ps = docker compose --profile data --profile obs ps -a --format '{{.Service}}|{{.State}}|{{.Status}}'
foreach ($line in $ps) {
    $svc, $state, $status = "$line" -split '\|'
    $doneOk = $state -eq 'exited' -and $status -match 'Exited \(0\)'
    if (($state -ne 'running' -and -not $doneOk) -or $status -match 'unhealthy|Restarting') {
        Run "logs of $svc ($status)" { docker compose --profile data --profile obs logs --tail 60 $svc } | Out-Null
    }
}
$failed = @($Results | Where-Object { -not $_.ok })
Log "`n=== $($Results.Count - $failed.Count)/$($Results.Count) checks passed ==="
$failed | ForEach-Object { Log "FAIL: $($_.name)" }
Log "Report: $Report"
if ($failed.Count) { exit 1 }
