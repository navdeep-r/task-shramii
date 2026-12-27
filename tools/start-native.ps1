$ErrorActionPreference = "Stop"
$project = Split-Path -Parent $PSScriptRoot
$state = Join-Path $project ".runtime/native"
$pgbin = "C:\Program Files\PostgreSQL\18\bin"
$mongod = "C:\Program Files\MongoDB\Server\8.0\bin\mongod.exe"
New-Item -ItemType Directory -Force "$state/mongo" | Out-Null
if (!(Test-Path "$state/pg/PG_VERSION")) {
    if (!(Test-Path "$state/password.txt")) {
        Set-Content -LiteralPath "$state/password.txt" -Value "repair" -Encoding ascii
    }
    & "$pgbin/initdb.exe" -D "$state/pg" -U repair -A scram-sha-256 --pwfile="$state/password.txt" --encoding=UTF8 --locale=C
    if ($LASTEXITCODE -ne 0) { throw "Could not initialize demo cluster. Create .runtime/native/password.txt containing repair before first use." }
}
& "$pgbin/pg_ctl.exe" -D "$state/pg" status | Out-Null
if ($LASTEXITCODE -ne 0) {
    & "$pgbin/pg_ctl.exe" -D "$state/pg" -l "$state/pg.log" -o "-p 55433 -h 127.0.0.1" start
    if ($LASTEXITCODE -ne 0) { throw "PostgreSQL startup failed" }
}
$listener = Get-NetTCPConnection -State Listen -LocalPort 57018 -ErrorAction SilentlyContinue
if (!$listener) {
    Start-Process $mongod -WorkingDirectory $state -ArgumentList "--dbpath mongo --port 57018 --bind_ip 127.0.0.1 --logpath mongo.log" -WindowStyle Hidden
}
Write-Output "Native demo ports: PostgreSQL 55433, MongoDB 57018."
