# Smoke test of the whole platform on Windows (Docker Desktop).
# Run from the repo root:  powershell -ExecutionPolicy Bypass -File ci\smoke-test.ps1
# Writes smoke-report.txt (git-ignored) with every check and the logs of failing containers.

$ErrorActionPreference = 'Continue'
Set-Location (Split-Path $PSScriptRoot -Parent)
$Report = Join-Path (Get-Location) 'smoke-report.txt'
Set-Content -Path $Report -Value "Market smoke test - $(Get-Date -Format s)" -Encoding UTF8
$Results = @()

function Log([string]$m) { Write-Host $m; Add-Content -Path $Report -Value $m -Encoding UTF8 }
function Run([string]$title, [scriptblock]$cmd) {
    Log "`n### $title"
    $out = & $cmd 2>&1 | Out-String
    Add-Content -Path $Report -Value $out -Encoding UTF8
    return $out
}
function Check([string]$name, $actual, $expected) {
    $ok = "$actual" -eq "$expected"
    $line = "{0,-4} {1}  (expected {2}, got {3})" -f ($(if ($ok) { 'OK' } else { 'FAIL' }), $name, $expected, $actual)
    Log $line
    $script:Results += [pscustomobject]@{ ok = $ok; name = $name }
}
function Http([string]$method, [string]$url, $headers = @{}, $body = $null) {
    try {
        $r = Invoke-WebRequest -UseBasicParsing -Method $method -Uri $url -Headers $headers -Body $body -ContentType 'application/json' -TimeoutSec 15
        return [pscustomobject]@{ code = [int]$r.StatusCode; body = $r.Content }
    } catch {
        if ($_.Exception.Response) { return [pscustomobject]@{ code = [int]$_.Exception.Response.StatusCode; body = '' } }
        return [pscustomobject]@{ code = -1; body = $_.Exception.Message }
    }
}
function WaitFor([string]$name, [scriptblock]$test, [int]$seconds = 240) {
    $t0 = Get-Date
    while (((Get-Date) - $t0).TotalSeconds -lt $seconds) {
        if (& $test) { Log "ready: $name after $([int]((Get-Date) - $t0).TotalSeconds) s"; return $true }
        Start-Sleep -Seconds 5
    }
    Log "TIMEOUT waiting for $name ($seconds s)"; return $false
}

# ---------------------------------------------------------------- setup
if (-not (Test-Path .env)) { Copy-Item .env.example .env; Log '.env created from .env.example' }
$E = @{}
Get-Content .env | Where-Object { $_ -match '^\s*([A-Z0-9_]+)=(.*)$' } | ForEach-Object { $E[$Matches[1]] = $Matches[2].Trim() }
Run 'docker version' { docker version --format '{{.Server.Version}}' } | Out-Null
Run 'git' { git log --oneline -1 } | Out-Null

# ---------------------------------------------------------------- 1. core
Run '1. core: build and start (databases, Kafka, Kong, services)' { docker compose up -d --build } | Out-Null
WaitFor 'Kong' { (Http GET 'http://localhost:8000/v1/orders').code -eq 401 } | Out-Null
# Kong answers 502/503 while the auth service is still starting; a 401 on a bad login means auth answers
WaitFor 'auth service' { (Http POST 'http://localhost:8000/v1/auth/login' @{} '{"email":"x@x.x","password":"wrong-password"}').code -eq 401 } | Out-Null
Run 'seed users' { docker compose exec -T auth-service python -m app.seed_users } | Out-Null

Log "`n### Security checks (volet 3)"
Check 'GET /v1/orders without token -> 401 (Kong)' (Http GET 'http://localhost:8000/v1/orders').code 401
Check 'login with wrong password -> 401' (Http POST 'http://localhost:8000/v1/auth/login' @{} '{"email":"analyst@market.local","password":"wrong-password"}').code 401
$login = Http POST 'http://localhost:8000/v1/auth/login' @{} ("{""email"":""analyst@market.local"",""password"":""$($E.SEED_ANALYST_PASSWORD)""}")
Check 'login analyst -> 200' $login.code 200
$A = @{ Authorization = 'Bearer ' + ($login.body | ConvertFrom-Json).access_token }
$adminLogin = Http POST 'http://localhost:8000/v1/auth/login' @{} ("{""email"":""admin@market.local"",""password"":""$($E.SEED_ADMIN_PASSWORD)""}")
$ADM = @{ Authorization = 'Bearer ' + ($adminLogin.body | ConvertFrom-Json).access_token }
Check 'GET /v1/auth/me as analyst -> 200' (Http GET 'http://localhost:8000/v1/auth/me' $A).code 200
Check 'POST /v1/orders as analyst -> 403' (Http POST 'http://localhost:8000/v1/orders' ($A + @{ 'Idempotency-Key' = 'smoke-0001' }) '{"customer_id":1,"items":[{"product_id":1,"quantity":1}]}').code 403
Check 'GET /v1/admin/users as analyst -> 403' (Http GET 'http://localhost:8000/v1/admin/users' $A).code 403
Check 'GET /v1/admin/users as admin -> 200' (Http GET 'http://localhost:8000/v1/admin/users' $ADM).code 200
$all = Http GET 'http://localhost:8000/v1/orders' $A
Check 'GET /v1/orders as analyst -> 200 (all orders)' $all.code 200
$other = (($all.body | ConvertFrom-Json) | Where-Object { $_.customer_id -ne 36 } | Select-Object -First 1).id

Log "`n### Stock service (SQLAlchemy + Alembic)"
$logLogin = Http POST 'http://localhost:8000/v1/auth/login' @{} ("{""email"":""logistics@market.local"",""password"":""$($E.SEED_LOGISTICS_PASSWORD)""}")
$LOG = @{ Authorization = 'Bearer ' + ($logLogin.body | ConvertFrom-Json).access_token }
$wh = Http GET 'http://localhost:8000/v1/warehouses' $LOG
Check 'GET /v1/warehouses as logistics -> 200' $wh.code 200
Check 'warehouses near saturation (fill > 90%)' ((($wh.body | ConvertFrom-Json) | Where-Object { $_.status -eq 'near_saturation' } | ForEach-Object { $_.name }) -join ',') 'Marseille Vitrolles'
Check 'PUT /v1/inventory/1 as analyst -> 403 (stock:write)' (Http PUT 'http://localhost:8000/v1/inventory/1' $A '{"warehouse_id":1,"quantity":5}').code 403

Log "`n### Catalog (GraphQL + MongoDB)"
$q = '{"query":"{ products(limit: 3) { total items { productId name priceCents category } } categories }"}'
$g = Http POST 'http://localhost:8000/graphql' $A $q
Check 'GraphQL products query -> 200' $g.code 200
Add-Content -Path $Report -Value $g.body -Encoding UTF8
try { Check 'catalog has 198 mice' ($g.body | ConvertFrom-Json).data.products.total 198 } catch { Check 'catalog has 198 mice' 'no data' 198 }
$m = Http POST 'http://localhost:8000/graphql' $A '{"query":"mutation { archiveProduct(productId: 1) { productId } }"}'
Check 'GraphQL mutation as analyst is refused (FORBIDDEN)' ([bool]($m.body -match 'FORBIDDEN|forbidden')) $true

Log "`n### Customers (teacher's note: browse without account, log in to order)"
$pub = Http POST 'http://localhost:8000/graphql' @{} '{"query":"{ products(limit: 1) { total } }"}'
Check 'GraphQL catalog without token -> 200 (public)' $pub.code 200
Check 'visitor sees the 198 active mice' (($pub.body | ConvertFrom-Json).data.products.total) 198
$mut = Http POST 'http://localhost:8000/graphql' @{} '{"query":"mutation { archiveProduct(productId: 1) { productId } }"}'
Check 'GraphQL mutation without token is refused (FORBIDDEN)' ([bool]($mut.body -match 'FORBIDDEN')) $true
$mail = "smoke-$([DateTimeOffset]::Now.ToUnixTimeSeconds())@example.com"
$reg = "{""email"":""$mail"",""password"":""smoke-password-123"",""name"":""Smoke""}"
Check 'customer sign-up -> 201' (Http POST 'http://localhost:8000/v1/auth/register' @{} $reg).code 201
Check 'same email again -> 409' (Http POST 'http://localhost:8000/v1/auth/register' @{} $reg).code 409
$cl = Http POST 'http://localhost:8000/v1/auth/login' @{} ("{""email"":""client36@example.com"",""password"":""$($E.SEED_CUSTOMER_PASSWORD)""}")
Check 'login customer client36 -> 200' $cl.code 200
$CUS = @{ Authorization = 'Bearer ' + ($cl.body | ConvertFrom-Json).access_token }
$mine = Http GET 'http://localhost:8000/v1/orders?customer_id=1' $CUS
Check 'GET /v1/orders as customer -> 200' $mine.code 200
$o = @($mine.body | ConvertFrom-Json)
Check 'customer only gets their own 3 orders' ("{0} {1}" -f $o.Count, (($o | ForEach-Object { $_.customer_id } | Sort-Object -Unique) -join ',')) '3 36'
Check "GET another customer's order as customer -> 403" (Http GET "http://localhost:8000/v1/orders/$other" $CUS).code 403
Check 'POST /v1/orders for another customer -> 403' (Http POST 'http://localhost:8000/v1/orders' ($CUS + @{ 'Idempotency-Key' = 'smoke-0002' }) '{"customer_id":1,"items":[{"product_id":1,"quantity":1}]}').code 403
Check 'POST /v1/orders as customer passes RBAC (501 = Saga not written yet)' (Http POST 'http://localhost:8000/v1/orders' ($CUS + @{ 'Idempotency-Key' = 'smoke-0003' }) '{"items":[{"product_id":1,"quantity":1}]}').code 501
Check 'GET /v1/warehouses as customer -> 403' (Http GET 'http://localhost:8000/v1/warehouses' $CUS).code 403
Check 'GET /v1/dashboard/summary as customer -> 403' (Http GET 'http://localhost:8000/v1/dashboard/summary' $CUS).code 403

Log "`n### Databases (volet 1)"
$u = $E.POSTGRES_USER
Run 'warehouse fill rates' { docker compose exec -T postgres psql -U $u -d market -c "SELECT w.name, round(100.0*sum(s.quantity)/w.capacity_units,1) AS fill_pct FROM inventory.warehouses w JOIN inventory.stock s ON s.warehouse_id=w.id GROUP BY w.id ORDER BY w.id;" } | Out-Null
$iso = Run 'isolation: orders_svc reads inventory.stock (must fail)' { docker compose exec -T -e PGPASSWORD=$($E.ORDERS_DB_PASSWORD) postgres psql -h localhost -U orders_svc -d market -c 'SELECT 1 FROM inventory.stock LIMIT 1;' }
Check 'orders_svc cannot read inventory' ([bool]($iso -match 'permission denied')) $true
$mc = Run 'mongo catalog count' { docker compose exec -T mongo mongosh --quiet -u $E.MONGO_ROOT_USER -p $E.MONGO_ROOT_PASSWORD --authenticationDatabase admin --eval 'db.getSiblingDB("market").catalog.countDocuments()' }
Check 'mongo has 198 products' ($mc.Trim() -split "`n")[-1].Trim() 198
function Mongo([string]$js) { ((docker compose exec -T mongo mongosh --quiet -u $E.MONGO_ROOT_USER -p $E.MONGO_ROOT_PASSWORD --authenticationDatabase admin market --eval $js 2>&1 | Out-String).Trim() -split "`n")[-1].Trim() }
Check 'mongo product_id counter at 198' (Mongo 'db.counters.findOne({_id: "product_id"}).seq') 198
Check 'mongo catalog indexes' (Mongo 'db.catalog.getIndexes().map(i => i.name + (i.unique ? "(unique)" : "")).sort().join(",")') '_id_,category_1,name_text_description_text,product_id_1(unique)'
Check 'mongo validator rejects a product without price' (Mongo 'try { db.catalog.insertOne({product_id: NumberInt(9999), name: "x", category: "x", status: "active"}); "accepted" } catch (e) { e.code === 121 ? "rejected" : e.message }') 'rejected'
Check 'mongo refuses a duplicate product_id' (Mongo 'try { db.catalog.insertOne({product_id: NumberInt(1), name: "x", category: "x", price_cents: NumberInt(1), status: "active"}); "accepted" } catch (e) { e.code === 11000 ? "rejected" : e.message }') 'rejected'
Run 'kafka topics' { docker compose exec -T kafka /opt/kafka/bin/kafka-topics.sh --bootstrap-server localhost:9092 --list } | Out-Null

# ---------------------------------------------------------------- 2. data
Run '2. data profile: MinIO, Spark streaming, generator' { docker compose --profile data up -d --build } | Out-Null
Log 'waiting 120 s for Spark to download its packages and start...'
Start-Sleep -Seconds 120
Run 'minio-init' { docker compose --profile data logs --tail 5 minio-init } | Out-Null
Run 'generator' { docker compose --profile data logs --tail 5 generator } | Out-Null
Run 'spark-streaming' { docker compose --profile data logs --tail 25 spark-streaming } | Out-Null
$off = Run 'messages in topic clicks' { docker compose exec -T kafka /opt/kafka/bin/kafka-get-offsets.sh --bootstrap-server localhost:9092 --topic clicks }
Check 'generator is producing to Kafka' ([bool]($off -match 'clicks:\d+:[1-9]')) $true
$raw = Run 'files in lake raw zone' { docker compose --profile data run --rm --no-deps minio-init ls raw }
Check 'Spark wrote Delta files in raw' ([bool]($raw -match '_delta_log')) $true

Log "`n### Data quality: bad messages sent to Kafka on purpose (docs/qualite-donnees.md)"
# 3 messages that break the shipment contract, and one real message delivered twice (Kafka is at least once):
# raw_to_staging must put the 3 in quarantine with their reasons and drop the copy, without losing a row
$kt = '/opt/kafka/bin'
$nowIso = (Get-Date).ToUniversalTime().ToString('yyyy-MM-ddTHH:mm:ssZ')
$real = ((docker compose exec -T kafka "$kt/kafka-console-consumer.sh" --bootstrap-server localhost:9092 --topic shipments --from-beginning --max-messages 1 --timeout-ms 30000 2>$null) | Select-Object -First 1)
$bad = @(
    '{"event_id": "smoke-broken-json", "event_type": ',
    ('{"event_id": "' + [guid]::NewGuid() + '", "event_type": "shipment_lost", "occurred_at": "' + $nowIso + '", "producer": "smoke-test", "payload": {"shipment_id": "smoke-1", "order_id": 1, "warehouse_id": 1, "units": 0}}'),
    ('{"event_id": "' + [guid]::NewGuid() + '", "event_type": "shipment_shipped", "occurred_at": "' + $nowIso + '", "producer": "smoke-test", "payload": {"shipment_id": "smoke-2", "order_id": 1, "units": 2}}'),
    $real
)
$bad | docker compose exec -T kafka "$kt/kafka-console-producer.sh" --bootstrap-server localhost:9092 --topic shipments 2>&1 | Out-Null
Check 'a real shipment message read back to send it twice' ([bool]("$real" -match '"event_id"')) $true

$jobs = [ordered]@{}
Log "`n### Lake batch: PostgreSQL -> raw (make lake-extract, role analytics_reader)"
$sw = [Diagnostics.Stopwatch]::StartNew(); $batch = (Run 'spark-batch' { docker compose --profile data --profile batch run --rm spark-batch }) -join "`n"; $jobs['batch_postgres_to_raw'] = [int]$sw.Elapsed.TotalSeconds
Check 'batch job extracted every table' ([regex]::Match($batch, '\d+/\d+ tables extracted').Value) '8/8 tables extracted'
Check 'raw has the 60 orders' ([regex]::Match($batch, 'extracted orders\.orders: (\d+) rows').Groups[1].Value) '60'
Check 'raw has the 594 stock lines' ([regex]::Match($batch, 'extracted inventory\.stock: (\d+) rows').Groups[1].Value) '594'

Log "`n### Lake batch: MongoDB catalog -> raw (make lake-extract-catalog, user analytics_reader)"
$sw = [Diagnostics.Stopwatch]::StartNew(); $mbatch = (Run 'batch_mongo_to_raw' { docker compose --profile data --profile batch run --rm spark-batch sh /app/spark/submit.sh batch_mongo_to_raw }) -join "`n"; $jobs['batch_mongo_to_raw'] = [int]$sw.Elapsed.TotalSeconds
Check 'catalog extract finished' ([regex]::Match($mbatch, '\d+/\d+ collections extracted').Value) '1/1 collections extracted'
Check 'raw has the 198 catalog documents' ([regex]::Match($mbatch, 'extracted mongo market\.catalog: (\d+) documents').Groups[1].Value) '198'
$ro = ((docker compose exec -T mongo mongosh --quiet -u analytics_reader -p $E.ANALYTICS_DB_PASSWORD --authenticationDatabase market market --eval 'try { db.catalog.insertOne({product_id: NumberInt(9998)}); "accepted" } catch (e) { e.code === 13 ? "refused" : e.message }' 2>&1 | Out-String).Trim() -split "`n")[-1].Trim()
Check 'analytics_reader cannot write to MongoDB' $ro 'refused'

Log "`n### Lake staging: raw -> staging + quarantine (make lake-staging)"
$sw = [Diagnostics.Stopwatch]::StartNew(); $stage = (Run 'raw_to_staging' { docker compose --profile data --profile batch run --rm spark-batch sh /app/spark/submit.sh raw_to_staging }) -join "`n"; $jobs['raw_to_staging'] = [int]$sw.Elapsed.TotalSeconds
function Staged([string]$name) { [regex]::Match($stage, "staged $([regex]::Escape($name)): (read \d+, valid \d+, quarantined \d+)").Groups[1].Value }
Check 'staging job finished (6 topics + 8 tables + catalog)' ([regex]::Match($stage, '\d+ datasets staged').Value) '15 datasets staged'
Check '198 catalog products staged, none quarantined' (Staged 'mongo/catalog') 'read 198, valid 198, quarantined 0'
Check '60 orders staged, none quarantined' (Staged 'postgres/orders/orders') 'read 60, valid 60, quarantined 0'
Check '594 stock lines staged' (Staged 'postgres/inventory/stock') 'read 594, valid 594, quarantined 0'
Check '50 customers staged (email hashed)' (Staged 'postgres/orders/customers') 'read 50, valid 50, quarantined 0'
Check 'generator clicks pass every contract check' ([regex]::Match((Staged 'events/clicks'), 'quarantined \d+').Value) 'quarantined 0'
Check 'the 3 bad shipments in quarantine, the copy dropped' ([regex]::Match($stage, 'staged events/shipments: .*?(quarantined \d+, duplicates \d+)').Groups[1].Value) 'quarantined 3, duplicates 1'

Log "`n### Lake curated and consumption (make lake-curated, make lake-consumption)"
$sw = [Diagnostics.Stopwatch]::StartNew(); $cur = (Run 'staging_to_curated' { docker compose --profile data --profile batch run --rm spark-batch sh /app/spark/submit.sh staging_to_curated }) -join "`n"; $jobs['staging_to_curated'] = [int]$sw.Elapsed.TotalSeconds
Check 'curated job built every table' ([regex]::Match($cur, '\d+/\d+ curated tables built').Value) '6/6 curated tables built'
Check 'curated orders: the 60 orders' ([regex]::Match($cur, 'curated orders: \d+ rows').Value) 'curated orders: 60 rows'
Check 'curated products: the 198 products' ([regex]::Match($cur, 'curated products: \d+ rows').Value) 'curated products: 198 rows'
$sw = [Diagnostics.Stopwatch]::StartNew(); $con = (Run 'curated_to_consumption' { docker compose --profile data --profile batch run --rm spark-batch sh /app/spark/submit.sh curated_to_consumption }) -join "`n"; $jobs['curated_to_consumption'] = [int]$sw.Elapsed.TotalSeconds
Check 'consumption job built every table' ([regex]::Match($con, '\d+/\d+ consumption tables built').Value) '5/5 consumption tables built'
Check 'every product sold is in the MongoDB catalog' ([regex]::Match($con, 'order lines vs catalog: (\d+)').Groups[1].Value) '0'
$pg = (docker compose exec -T postgres psql -U $E.POSTGRES_USER -d market -tA -c "SELECT 'orders ' || count(*) FILTER (WHERE status IN ('paid','preparing','delivered')) || ', placed ' || count(*) || ', revenue_cents ' || sum(total_cents) FILTER (WHERE status IN ('paid','preparing','delivered')) FROM orders.orders").Trim()
Check "KPIs in the lake match PostgreSQL ($pg)" ([regex]::Match($con, 'kpis_daily totals: (.*)').Groups[1].Value.Trim()) $pg

Log "`n### Data quality report (data/lake/tools/lake_quality.py, docs/qualite-donnees.md)"
# the report has accents: send and read UTF-8 (Windows PowerShell defaults to ASCII for native pipes)
$OutputEncoding = [Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
$quality = (Get-Content -Raw -Encoding UTF8 data/lake/tools/lake_quality.py | docker compose exec -T dashboard-api python - --check 2>&1 | Out-String)
$qualityRc = $LASTEXITCODE
Log $quality
Check 'quality report: every objective met' ("$qualityRc " + [regex]::Match($quality, 'Objectifs atteints : \d+/\d+').Value) '0 Objectifs atteints : 5/5'
$missing = @('invalid_json', 'unknown_event_type', 'units_below_1', 'missing_warehouse_id') | Where-Object { $quality -notmatch [regex]::Escape("events/shipments`` | ``$_``") }
Check 'quality report lists the reasons of the bad shipments' ("$missing" -eq '') $true

Log "`n### Dashboard API on the lake (tabs 1 and 4)"
function Login([string]$mail, [string]$pw) { $r = Http POST 'http://localhost:8000/v1/auth/login' @{} ("{""email"":""$mail"",""password"":""$pw""}"); @{ Authorization = 'Bearer ' + ($r.body | ConvertFrom-Json).access_token } }
$A = Login 'analyst@market.local' $E.SEED_ANALYST_PASSWORD; $LOG = Login 'logistics@market.local' $E.SEED_LOGISTICS_PASSWORD; $ADM = Login 'admin@market.local' $E.SEED_ADMIN_PASSWORD
$pgToday = (docker compose exec -T postgres psql -U $E.POSTGRES_USER -d market -tA -c "SELECT count(*) FROM orders.orders WHERE status IN ('paid','preparing','delivered') AND (created_at AT TIME ZONE 'Europe/Paris')::date = (now() AT TIME ZONE 'Europe/Paris')::date").Trim()
$sum = Http GET 'http://localhost:8000/v1/dashboard/summary' $A
Check 'GET /v1/dashboard/summary as analyst -> 200' $sum.code 200
Check "today's orders on the dashboard = PostgreSQL ($pgToday)" "$(($sum.body | ConvertFrom-Json).orders_today)" $pgToday
Check 'hourly orders: 24 points' (@((Http GET 'http://localhost:8000/v1/dashboard/hourly-orders' $A).body | ConvertFrom-Json).Count) 24
$wh = Http GET 'http://localhost:8000/v1/dashboard/warehouses' $LOG
Check 'warehouses: Marseille near saturation' ((($wh.body | ConvertFrom-Json) | Where-Object { $_.near_saturation } | ForEach-Object { $_.warehouse }) -join ',') 'Marseille Vitrolles'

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
$med = Latency 'GET /v1/dashboard/summary (lake)' $A 'http://localhost:8000/v1/dashboard/summary'
$null = Latency 'GET /v1/dashboard/top-products (lake)' $A 'http://localhost:8000/v1/dashboard/top-products'
$null = Latency 'GET /v1/dashboard/hourly-orders (lake)' $A 'http://localhost:8000/v1/dashboard/hourly-orders'
$null = Latency 'GET /v1/dashboard/warehouses (Stock API, live)' $LOG 'http://localhost:8000/v1/dashboard/warehouses'
$null = Latency 'POST /graphql products (MongoDB)' $A 'http://localhost:8000/graphql' '{"query":"{ products(limit: 20) { total items { productId name } } }"}'
Check 'dashboard summary answers in under 300 ms (median)' ($med -lt 300) $true

Log "`n### Real time: Spark streaming KPIs and alerts (spark-alerts)"
WaitFor 'spark-alerts started' { [bool]((docker compose --profile data logs spark-alerts 2>$null) -match 'streaming_alerts started') } 420
$wa = Http GET 'http://localhost:8000/v1/dashboard/alerts?type=warehouse_saturation' $LOG
Check 'warehouse saturation alert at start (Marseille 93 %)' ([bool]($wa.body -match 'Marseille Vitrolles est plein à 93 %')) $true
WaitFor 'KPIs per minute in the lake' { @((Http GET 'http://localhost:8000/v1/dashboard/realtime?minutes=10' $A).body | ConvertFrom-Json | Where-Object { $_.events -gt 0 }).Count -gt 0 } 240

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
} catch { Log "Prometheus targets: $($_.Exception.Message)" }
$ADM = Login 'admin@market.local' $E.SEED_ADMIN_PASSWORD
$health = Http GET 'http://localhost:8000/v1/dashboard/services-health' $ADM
Check 'services health as admin: 6 services, none down' ("{0} {1}" -f @($health.body | ConvertFrom-Json).Count, (@($health.body | ConvertFrom-Json) | Where-Object { $_.status -eq 'down' }).Count) '6 0'
# performance KPIs: recording rules of observability/prometheus/kpis.yml, Grafana dashboard, tab 5 route
try {
    $rules = @((Invoke-RestMethod 'http://localhost:9090/api/v1/rules' -TimeoutSec 15).data.groups | Where-Object { $_.name -eq 'kpis' } | ForEach-Object { $_.rules })
    Check 'KPI recording rules loaded and evaluated without error' ("{0} {1}" -f ($rules.Count -ge 18), (@($rules | Where-Object { $_.health -ne 'ok' }).Count -eq 0)) 'True True'
} catch { Check 'KPI recording rules loaded and evaluated without error' $_.Exception.Message 'True True' }
$gauth = 'Basic ' + [Convert]::ToBase64String([Text.Encoding]::ASCII.GetBytes("$($E.GRAFANA_ADMIN_USER):$($E.GRAFANA_ADMIN_PASSWORD)"))
Check 'Grafana has the KPI dashboard' (Http GET 'http://localhost:3000/api/dashboards/uid/market-kpis' @{ Authorization = $gauth }).code 200
# Prometheus has just started: a rate over 1 min needs two scrapes of Kong with traffic in between (each call below is some)
WaitFor 'gateway traffic in the KPIs' { @(((Http GET 'http://localhost:8000/v1/dashboard/performance?minutes=5' $ADM).body | ConvertFrom-Json).indicators | Where-Object { $_.id -eq 'gateway_rps' -and $_.value -gt 0 }).Count -eq 1 } 90 | Out-Null
$perf = Http GET 'http://localhost:8000/v1/dashboard/performance?minutes=5' $ADM
$ind = @(($perf.body | ConvertFrom-Json).indicators)
Check 'performance KPIs as admin: 11 indicators, gateway traffic measured' ("{0} {1}" -f $ind.Count, (@($ind | Where-Object { $_.id -eq 'gateway_rps' -and $_.value -gt 0 }).Count -eq 1)) '11 True'

# ---------------------------------------------------------------- catalog mutations
# At the end on purpose: the lake checks above count the 198 mice. Product 18 is in 3 seed orders.
Log "`n### Catalog mutations (catalog_manager, GraphQL): create, update, archive, delete"
$CAT = Login 'catalog@market.local' $E.SEED_CATALOG_MANAGER_PASSWORD
function Gq($headers, [string]$q) {
    $r = Http POST 'http://localhost:8000/graphql' $headers (@{ query = $q } | ConvertTo-Json -Compress)
    try { return $r.body | ConvertFrom-Json } catch { return [pscustomobject]@{ data = $null; errors = @(@{ extensions = @{ code = "HTTP $($r.code)" } }) } }
}
function ErrCode($g) { if ($g.errors) { $g.errors[0].extensions.code } else { 'none' } }
function Offsets([string]$topic) {
    $sum = 0
    docker compose exec -T kafka /opt/kafka/bin/kafka-get-offsets.sh --bootstrap-server localhost:9092 --topic $topic 2>$null | ForEach-Object { $sum += [int](($_ -split ':')[-1]) }
    return $sum
}
function Psql([string]$sql) { ((docker compose exec -T postgres psql -U $E.POSTGRES_USER -d market -tA -c $sql 2>&1 | Out-String).Trim()) }
$ev0 = Offsets 'product_updated'
$g = Gq $CAT 'mutation { createProduct(input: {name: "Souris smoke", category: "Souris gamer filaire", priceCents: 4990, tags: ["smoke"], attributes: {dpi_max: 12000}}) { productId status priceCents } }'
$np = [int]$g.data.createProduct.productId
Check 'createProduct as catalog_manager -> new id after the 198 mice, active' ("{0} {1}" -f ($np -gt 198), $g.data.createProduct.status) 'True active'
Check 'the new product has an empty stock line in each of the 3 warehouses' (Psql "SELECT count(*) || ' ' || sum(quantity) FROM inventory.stock WHERE product_id = $np") '3 0'
Check 'a visitor sees the new product in the shop' (Gq @{} "{ product(productId: $np) { name } }").data.product.name 'Souris smoke'
Check 'updateProduct changes the price' (Gq $CAT "mutation { updateProduct(productId: $np, input: {priceCents: 5490}) { priceCents } }").data.updateProduct.priceCents 5490
Check 'archiveProduct -> inactive' (Gq $CAT "mutation { archiveProduct(productId: $np) { status } }").data.archiveProduct.status 'inactive'
Check 'an archived product is hidden from visitors' ($null -eq (Gq @{} "{ product(productId: $np) { name } }").data.product) 'True'
Check 'deleteProduct of a product never ordered -> deleted' (Gq $CAT "mutation { deleteProduct(productId: $np) { deleted status } }").data.deleteProduct.deleted 'True'
Check 'it is gone from MongoDB' (Mongo "db.catalog.countDocuments({product_id: $np})") '0'
$g = Gq $CAT 'mutation { deleteProduct(productId: 18) { deleted status } }'
Check 'deleteProduct of an ordered product -> archived instead (orders API)' ("{0} {1}" -f $g.data.deleteProduct.deleted, $g.data.deleteProduct.status) 'False inactive'
Check 'product 18 back on sale' (Gq $CAT 'mutation { updateProduct(productId: 18, input: {status: active}) { status } }').data.updateProduct.status 'active'
Check 'negative price -> BAD_USER_INPUT' (ErrCode (Gq $CAT 'mutation { createProduct(input: {name: "x", category: "x", priceCents: -1}) { productId } }')) 'BAD_USER_INPUT'
Check 'catalog_manager cannot change stock itself -> 403 (the catalog uses its service account)' (Http PUT 'http://localhost:8000/v1/inventory/1' $CAT '{"warehouse_id":1,"quantity":5}').code 403
Start-Sleep -Seconds 3
Check '5 product_updated events in Kafka (create, update, archive, archive, back on sale)' ((Offsets 'product_updated') - $ev0) 5
Check 'no event left waiting in the MongoDB documents' (Mongo 'db.catalog.countDocuments({''outbox.0'': {$exists: true}})') '0'

# ---------------------------------------------------------------- catalog mutations
# At the end on purpose: the lake checks above count the 198 mice. Product 18 is in 3 seed orders.
Log "`n### Catalog mutations (catalog_manager, GraphQL): create, update, archive, delete"
$CAT = Login 'catalog@market.local' $E.SEED_CATALOG_MANAGER_PASSWORD
function Gq($headers, [string]$q) {
    $r = Http POST 'http://localhost:8000/graphql' $headers (@{ query = $q } | ConvertTo-Json -Compress)
    try { return $r.body | ConvertFrom-Json } catch { return [pscustomobject]@{ data = $null; errors = @(@{ extensions = @{ code = "HTTP $($r.code)" } }) } }
}
function ErrCode($g) { if ($g.errors) { $g.errors[0].extensions.code } else { 'none' } }
function Offsets([string]$topic) {
    $sum = 0
    docker compose exec -T kafka /opt/kafka/bin/kafka-get-offsets.sh --bootstrap-server localhost:9092 --topic $topic 2>$null | ForEach-Object { $sum += [int](($_ -split ':')[-1]) }
    return $sum
}
function Psql([string]$sql) { ((docker compose exec -T postgres psql -U $E.POSTGRES_USER -d market -tA -c $sql 2>&1 | Out-String).Trim()) }
$ev0 = Offsets 'product_updated'
$g = Gq $CAT 'mutation { createProduct(input: {name: "Souris smoke", category: "Souris gamer filaire", priceCents: 4990, tags: ["smoke"], attributes: {dpi_max: 12000}}) { productId status priceCents } }'
$np = [int]$g.data.createProduct.productId
Check 'createProduct as catalog_manager -> new id after the 198 mice, active' ("{0} {1}" -f ($np -gt 198), $g.data.createProduct.status) 'True active'
Check 'the new product has an empty stock line in each of the 3 warehouses' (Psql "SELECT count(*) || ' ' || sum(quantity) FROM inventory.stock WHERE product_id = $np") '3 0'
Check 'a visitor sees the new product in the shop' (Gq @{} "{ product(productId: $np) { name } }").data.product.name 'Souris smoke'
Check 'updateProduct changes the price' (Gq $CAT "mutation { updateProduct(productId: $np, input: {priceCents: 5490}) { priceCents } }").data.updateProduct.priceCents 5490
Check 'archiveProduct -> inactive' (Gq $CAT "mutation { archiveProduct(productId: $np) { status } }").data.archiveProduct.status 'inactive'
Check 'an archived product is hidden from visitors' ($null -eq (Gq @{} "{ product(productId: $np) { name } }").data.product) 'True'
Check 'deleteProduct of a product never ordered -> deleted' (Gq $CAT "mutation { deleteProduct(productId: $np) { deleted status } }").data.deleteProduct.deleted 'True'
Check 'it is gone from MongoDB' (Mongo "db.catalog.countDocuments({product_id: $np})") '0'
$g = Gq $CAT 'mutation { deleteProduct(productId: 18) { deleted status } }'
Check 'deleteProduct of an ordered product -> archived instead (orders API)' ("{0} {1}" -f $g.data.deleteProduct.deleted, $g.data.deleteProduct.status) 'False inactive'
Check 'product 18 back on sale' (Gq $CAT 'mutation { updateProduct(productId: 18, input: {status: active}) { status } }').data.updateProduct.status 'active'
Check 'negative price -> BAD_USER_INPUT' (ErrCode (Gq $CAT 'mutation { createProduct(input: {name: "x", category: "x", priceCents: -1}) { productId } }')) 'BAD_USER_INPUT'
Check 'catalog_manager cannot change stock itself -> 403 (the catalog uses its service account)' (Http PUT 'http://localhost:8000/v1/inventory/1' $CAT '{"warehouse_id":1,"quantity":5}').code 403
Start-Sleep -Seconds 3
Check '5 product_updated events in Kafka (create, update, archive, archive, back on sale)' ((Offsets 'product_updated') - $ev0) 5
Check 'no event left waiting in the MongoDB documents' (Mongo 'db.catalog.countDocuments({''outbox.0'': {$exists: true}})') '0'

# ---------------------------------------------------------------- summary
Run 'containers' { docker compose --profile data --profile obs ps -a --format 'table {{.Service}}\t{{.State}}\t{{.Status}}' } | Out-Null
$ps = docker compose --profile data --profile obs ps -a --format '{{.Service}}|{{.State}}|{{.Status}}'
foreach ($line in $ps) {
    $svc, $state, $status = $line -split '\|'
    $doneOk = $state -eq 'exited' -and $status -match 'Exited \(0\)'
    if (($state -ne 'running' -and -not $doneOk) -or $status -match 'unhealthy|Restarting') {
        Run "logs of $svc ($status)" { docker compose --profile data --profile obs logs --tail 60 $svc } | Out-Null
    }
}
$failed = @($Results | Where-Object { -not $_.ok })
Log "`n=== $($Results.Count - $failed.Count)/$($Results.Count) checks passed ==="
$failed | ForEach-Object { Log "FAIL: $($_.name)" }
Log "Report: $Report"
