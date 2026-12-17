# Haute disponibilite de Kafka sous Windows (meme test que ci/load/kafka-failover.sh, voir docs/haute-disponibilite.md) :
# un broker sur les 3 est arrete, les commandes continuent d'etre payees et leurs evenements arrivent toujours dans Kafka,
# puis le broker revient et rattrape son retard. A lancer depuis la racine du depot, stack demarree :
#   powershell -ExecutionPolicy Bypass -File ci\load\kafka-failover.ps1
#   powershell -ExecutionPolicy Bypass -File ci\load\kafka-failover.ps1 -Broker kafka-2 -Orders 10
# Code de sortie 1 si une commande a echoue, si un evenement est reste dans une outbox, ou si le broker n'a pas rattrape.
# Ce fichier reste en ASCII (Windows PowerShell 5.1 lit un script sans BOM en ANSI).
param([ValidateSet('kafka', 'kafka-2', 'kafka-3')][string]$Broker = 'kafka', [int]$Orders = 5)

$ErrorActionPreference = 'Continue'
Set-Location (Split-Path (Split-Path $PSScriptRoot -Parent) -Parent)
$OutputEncoding = [Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
$E = @{}
Get-Content .env | Where-Object { $_ -match '^\s*([A-Z0-9_]+)=(.*)$' } | ForEach-Object { $E[$Matches[1]] = $Matches[2].Trim() }
$GW = 'http://localhost:8000'
$Boot = 'kafka:9092,kafka-2:9092,kafka-3:9092'
$Tools = if ($Broker -eq 'kafka-3') { 'kafka-2' } else { 'kafka-3' }   # les outils Kafka tournent dans un broker qui reste demarre
$script:Failed = $false

function Log([string]$m) { Write-Host ("[{0}] {1}" -f (Get-Date -Format 'HH:mm:ss'), $m) }
function Fail([string]$m) { Log "FAIL $m"; $script:Failed = $true }
function ShowReplicas { docker compose exec -T $Tools /opt/kafka/bin/kafka-topics.sh --bootstrap-server $Boot --describe --topic orders 2>$null | Where-Object { "$_" -match 'Partition:' } | ForEach-Object { '  ' + ("$_" -replace '^\s*Topic: orders\s*', '') } | Write-Host }
function UnderReplicated { @(docker compose exec -T $Tools /opt/kafka/bin/kafka-topics.sh --bootstrap-server $Boot --describe --under-replicated-partitions 2>$null | Where-Object { "$_" -match 'Partition:' }).Count }
function Offsets([string]$topic) {
    $sum = 0
    docker compose exec -T $Tools /opt/kafka/bin/kafka-get-offsets.sh --bootstrap-server $Boot --topic $topic 2>$null | ForEach-Object { if ("$_" -match ':(\d+)\s*$') { $sum += [long]$Matches[1] } }
    return $sum
}
function Waiting {
    $sql = 'SELECT (SELECT count(*) FROM orders.outbox WHERE published_at IS NULL) + (SELECT count(*) FROM inventory.outbox WHERE published_at IS NULL) + (SELECT count(*) FROM payments.outbox WHERE published_at IS NULL)'
    ((docker compose exec -T postgres psql -U $E.POSTGRES_USER -d market -tA -c $sql 2>&1 | ForEach-Object { "$_" } | Out-String).Trim())
}
function WaitUntil([scriptblock]$test, [int]$seconds) {
    $t0 = Get-Date
    while (((Get-Date) - $t0).TotalSeconds -lt $seconds) { if (& $test) { return $true }; Start-Sleep -Seconds 2 }
    return $false
}

# 0. les 3 brokers demarres et synchronises avant le test
docker compose start kafka kafka-2 kafka-3 2>&1 | Out-Null
WaitUntil { (UnderReplicated) -eq 0 } 120 | Out-Null
Log 'before: topic orders, 3 brokers up'; ShowReplicas
if ((UnderReplicated) -ne 0) { Log 'partitions under-replicated before the test, stop here'; exit 1 }

# 1. un broker tombe
$ev0 = Offsets 'orders'
Log "docker compose stop $Broker"
docker compose stop $Broker 2>&1 | Out-Null
$down = [Diagnostics.Stopwatch]::StartNew()
Start-Sleep -Seconds 5
Log "with $Broker down (leaders moved, Isr = 2 brokers):"; ShowReplicas

# 2. commandes via Kong pendant que le broker est arrete
$token = ''
try {
    $login = Invoke-RestMethod -Method POST -Uri "$GW/v1/auth/login" -ContentType 'application/json' -TimeoutSec 15 `
        -Body (@{ email = 'admin@market.local'; password = $E.SEED_ADMIN_PASSWORD } | ConvertTo-Json)
    $token = $login.access_token
} catch { Fail "admin login: $($_.Exception.Message)" }
$run = [DateTimeOffset]::Now.ToUnixTimeSeconds()
$ok = 0
for ($i = 1; $i -le $Orders; $i++) {
    $headers = @{ Authorization = "Bearer $token"; 'Idempotency-Key' = "kafka-failover-$run-$i" }
    $body = '{"customer_id":7,"items":[{"product_id":' + (20 + $i) + ',"quantity":1}]}'
    try {
        $r = Invoke-WebRequest -UseBasicParsing -Method POST -Uri "$GW/v1/orders" -Headers $headers -Body $body -ContentType 'application/json' -TimeoutSec 20
        $o = ConvertFrom-Json ([Text.Encoding]::UTF8.GetString($r.RawContentStream.ToArray()))
        Log ("order {0} -> {1} id {2} {3}" -f $i, [int]$r.StatusCode, $o.id, $o.status)
        if ([int]$r.StatusCode -eq 201 -and $o.status -eq 'paid') { $ok++ }
    } catch {
        $code = if ($_.Exception.Response) { [int]$_.Exception.Response.StatusCode } else { -1 }
        Log "order $i -> $code $($_.ErrorDetails.Message)"
    }
}
if ($ok -ne $Orders) { Fail "$($Orders - $ok) of $Orders orders not paid while $Broker was down" }

# 3. les relais outbox publient sur les 2 brokers restants (acks=all, min.insync.replicas=2)
WaitUntil { (Waiting) -eq '0' } 60 | Out-Null
$w = Waiting
Log "events still waiting in the outboxes: $w"
if ($w -ne '0') { Fail "$w events not published with $Broker down" }
$ev = (Offsets 'orders') - $ev0
Log "new events in topic orders while $Broker was down: $ev"
if ($ev -lt $Orders) { Fail "only $ev new events in topic orders for $Orders orders" }

# 4. le broker revient et recopie ce qu'il a manque
Log ("docker compose start {0} (down for {1} s)" -f $Broker, [int]$down.Elapsed.TotalSeconds)
docker compose start $Broker 2>&1 | Out-Null
$back = [Diagnostics.Stopwatch]::StartNew()
if (WaitUntil { (UnderReplicated) -eq 0 } 180) { Log ("{0} back in sync after {1} s" -f $Broker, [int]$back.Elapsed.TotalSeconds) }
else { Fail ("{0} partitions still under-replicated {1} s after the start" -f (UnderReplicated), [int]$back.Elapsed.TotalSeconds) }
Log 'after:'; ShowReplicas

if ($script:Failed) { Log 'kafka failover: FAILED'; exit 1 }
Log "kafka failover: PASSED ($ok/$Orders orders paid, 0 event lost, $Broker back in sync)"
exit 0
