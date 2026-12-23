param([switch]$QA)
$ErrorActionPreference = "Stop"
Set-Location "$PSScriptRoot/.."
$project = if ($QA) {"agenthubqa"} else {"agenthub"}
$config = if ($QA) {".env.qa-admin"} else {".env.admin"}
if (!$QA -and !(Test-Path -LiteralPath $config)) {
    python deploy/init_admin.py
    if ($LASTEXITCODE) {throw 'Operator configuration failed'}
}
$line = Get-Content -LiteralPath $config | Where-Object { $_ -match '^ADMIN_DB_PASSWORD=' }
if ($line -cnotmatch '^ADMIN_DB_PASSWORD=[a-f0-9]{64}$' -or !$line) { throw 'Missing operator DB credential' }
$password = $line.Split('=')[1]
# Pipe SQL through stdin so that credentials never enter the command line.
$sql = Get-Content -Raw deploy/ops.sql
"\set ops_password '$password'`n$sql" | docker compose -p $project exec -T db psql -U postgres -d app -v ON_ERROR_STOP=1 -q
if ($LASTEXITCODE) {throw 'Failed to provision limited role'}
docker compose --env-file $config -p "$project-admin" -f compose.admin.yml up -d --build --wait
if ($LASTEXITCODE) {throw 'Operator deployment failed'}
