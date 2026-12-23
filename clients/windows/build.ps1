$ErrorActionPreference = "Stop"
$root = Resolve-Path (Join-Path $PSScriptRoot "..\..")
$out = Join-Path $root ".backups\packages"
$env:DOTNET_CLI_HOME = Join-Path $root ".backups\client-build"
$env:NUGET_PACKAGES = Join-Path $env:DOTNET_CLI_HOME "nuget"
$env:DOTNET_CLI_TELEMETRY_OPTOUT = "1"
dotnet publish "$PSScriptRoot\AgentHub.csproj" -c Release --artifacts-path "$env:DOTNET_CLI_HOME\dotnet" -o "$env:DOTNET_CLI_HOME\win-publish"
if ($LASTEXITCODE) { throw "publish failed" }
New-Item -ItemType Directory -Force $out | Out-Null
Copy-Item -LiteralPath "$env:DOTNET_CLI_HOME\win-publish\AgentHub.exe" -Destination "$out\AgentHub-win-x64.exe"
