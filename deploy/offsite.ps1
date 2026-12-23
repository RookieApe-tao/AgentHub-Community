# Pull a fresh application dump over pinned SSH and verify a restore without exposing a database port.
param(
 [string]$HostName = $env:AGENTHUB_SSH_HOST,
 [string]$Identity = "$HOME\.ssh\id_ed25519",
 [string]$Directory = "$PSScriptRoot\..\.backups\offsite",
 [string]$RestoreFile
)
$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $true
$scope = [Security.Cryptography.DataProtectionScope]::CurrentUser
if (!$RestoreFile) {
    if (!$HostName -or $HostName.StartsWith('-')) { throw 'Specify -HostName user@host' }
    $dump = ssh -o BatchMode=yes -o StrictHostKeyChecking=yes -i $Identity $HostName 'cd /opt/agenthub && docker compose -p agenthub exec -T db pg_dump -U postgres -Fc app | base64 -w0'
    if (!$dump) { throw 'No dump received' }
    $sealed = [Security.Cryptography.ProtectedData]::Protect([Convert]::FromBase64String($dump),$null,$scope)
    $dump = $null
    $folder = New-Item -ItemType Directory -Force -Path $Directory
    $RestoreFile = Join-Path $folder.FullName ("app-"+[datetime]::UtcNow.ToString("yyyyMMddTHHmmssfffZ")+".dpapi")
    [IO.File]::WriteAllBytes($RestoreFile,$sealed)
    Write-Output $RestoreFile
}
$plain = [Security.Cryptography.ProtectedData]::Unprotect([IO.File]::ReadAllBytes((Resolve-Path -LiteralPath $RestoreFile).Path),$null,$scope)
$name = 'hub-drill-'+[guid]::NewGuid().ToString('N')
docker run -d --rm --network none --name $name --tmpfs /var/lib/postgresql/data -e POSTGRES_HOST_AUTH_METHOD=trust pgvector/pgvector:pg16 | Out-Null
try {
    for ($i=0; $i -lt 60; $i++) {
        if ((docker logs $name 2>&1 | Out-String) -match 'init process complete') { break }
        Start-Sleep -Seconds 1
    }
    docker exec $name psql -U postgres -v ON_ERROR_STOP=1 -c 'CREATE ROLE hub_user; CREATE ROLE hub_ops;'
    [Convert]::ToBase64String($plain) | docker exec -i $name sh -c 'tr -d "\\r" | base64 -d | pg_restore -U postgres --exit-on-error --single-transaction -d postgres'
    docker exec $name psql -U postgres -v ON_ERROR_STOP=1 -c 'SELECT version_num, (SELECT count(*) FROM account) accounts, (SELECT count(*) FROM task) tasks, (SELECT count(*) FROM message) messages, (SELECT coalesce(sum(length(content)),0) FROM chatfile) file_bytes FROM alembic_version;'
} finally {
    [array]::Clear($plain,0,$plain.Length)
    docker rm -f $name | Out-Null
}
