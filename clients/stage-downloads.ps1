# Stage only the two reviewed release binaries. Never copy the build directory.
$ErrorActionPreference = 'Stop'
$packages = Join-Path $PSScriptRoot '../.backups/packages'
$public = Join-Path $PSScriptRoot '../frontend/public/downloads'
$releases = @(
    @{ Source='AgentHub-6.apk'; Name='AgentHub-0.1.5.apk'; Hash='0e90f7d3ecc6899e2a2fb4688e1eaa10fb3b00485e546a561f433fdb5227e484' }
    @{ Source='AgentHub-win-x64.exe'; Name='AgentHub-0.1.1.0-x64.exe'; Hash='28e3ab80bb57f9f4c122ca5ff1ac1baabadc95fcce40f2bce7ed2e3ef9bb21d8' }
)
foreach ($release in $releases) {
    $file = Join-Path $packages $release.Source
    if ((Get-FileHash -Algorithm SHA256 -LiteralPath $file).Hash -ne $release.Hash) {
        throw "Unexpected client package: $file"
    }
}
New-Item -ItemType Directory -Path $public -Force | Out-Null
$lines = foreach ($release in $releases) {
    Copy-Item -LiteralPath (Join-Path $packages $release.Source) -Destination (Join-Path $public $release.Name)
    $release.Hash + '  ' + $release.Name
}
Set-Content -LiteralPath (Join-Path $public 'SHA256SUMS.txt') -Value $lines -Encoding ascii
