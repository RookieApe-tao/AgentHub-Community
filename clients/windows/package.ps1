# Build in an isolated directory. Only signed builds are eligible for publication.
param(
    [Parameter(Mandatory)][uri]$BaseUrl,
    [Parameter(Mandatory)][version]$Version,
    [string]$Thumbprint,
    [switch]$ValidateOnly,
    [ValidateRange(0,255)][int]$CheckHours=12
)
$ErrorActionPreference='Stop'
$PSNativeCommandUseErrorActionPreference=$true
if ($BaseUrl.Scheme -ne 'https' -or $BaseUrl.UserInfo -or $BaseUrl.Query -or $BaseUrl.Fragment -or !$BaseUrl.AbsoluteUri.EndsWith('/')) {throw 'Use an HTTPS directory URL ending in /'}
if ($Version.Revision -lt 0 -or ($Version.Major,$Version.Minor,$Version.Build,$Version.Revision | Where-Object {$_ -gt 65535})) {throw 'Four 16-bit version components required'}
$exe = Get-Item -LiteralPath "$PSScriptRoot\..\..\.backups\packages\AgentHub-win-x64.exe"
if ([version]$exe.VersionInfo.FileVersion -ne $Version) {throw 'Rebuild AgentHub with the requested Version first'}
$sdk = Get-ChildItem "${env:ProgramFiles(x86)}\Windows Kits\10\bin\*\x64\makeappx.exe" | Sort-Object FullName -Descending | Select-Object -First 1
if (!$sdk) {throw 'Windows SDK required'}
$sign = Join-Path $sdk.DirectoryName 'signtool.exe'
$publisher='CN=AgentHub Packaging Test'
if (!$ValidateOnly) {
    if ($Thumbprint -notmatch '^[0-9a-fA-F]{40}$') {throw 'Specify the code signing certificate thumbprint'}
    $cert = Get-Item "Cert:\CurrentUser\My\$Thumbprint"
    $eku = $cert.Extensions | Where-Object { $_ -is [Security.Cryptography.X509Certificates.X509EnhancedKeyUsageExtension] }
    if (!$cert.HasPrivateKey -or !$cert.Verify() -or
        '1.3.6.1.5.5.7.3.3' -notin $eku.EnhancedKeyUsages.Value) {
        throw 'A trusted code signing certificate with a private key is required'
    }
    $publisher=[Security.SecurityElement]::Escape($cert.Subject)
}
$base=[Security.SecurityElement]::Escape($BaseUrl.AbsoluteUri)
$out=New-Item -Type Directory -Path "$PSScriptRoot\..\..\.backups\msix-$Version-$([guid]::NewGuid().ToString('N'))"
$stage=New-Item -Type Directory -Path "$out\stage"
Copy-Item "$PSScriptRoot\..\..\.backups\packages\AgentHub-win-x64.exe" "$stage\AgentHub.exe"
function Set-PackageSignature([string]$File) {
    & $sign sign /sha1 $Thumbprint /fd SHA256 /tr http://timestamp.digicert.com /td SHA256 $File
    & $sign verify /pa $File
}
if (!$ValidateOnly) {Set-PackageSignature "$stage\AgentHub.exe"}
Add-Type -AssemblyName System.Drawing
$icon=[Drawing.Icon]::new("$PSScriptRoot\AgentHub.ico",256,256)
foreach ($size in 44,50,150) {
    $bitmap=[Drawing.Bitmap]::new($icon.ToBitmap(),$size,$size)
    $bitmap.Save("$stage\logo$size.png",[Drawing.Imaging.ImageFormat]::Png)
    $bitmap.Dispose()
}
$icon.Dispose()
@"
<Package xmlns="http://schemas.microsoft.com/appx/manifest/foundation/windows10" xmlns:uap="http://schemas.microsoft.com/appx/manifest/uap/windows10" xmlns:rescap="http://schemas.microsoft.com/appx/manifest/foundation/windows10/restrictedcapabilities" IgnorableNamespaces="uap rescap">
 <Identity Name="AgentHub.Workspace" ProcessorArchitecture="x64" Publisher="$publisher" Version="$Version"/>
 <Properties><DisplayName>AgentHub</DisplayName><PublisherDisplayName>AgentHub</PublisherDisplayName><Logo>logo50.png</Logo></Properties>
 <Resources><Resource Language="zh-CN"/></Resources>
 <Dependencies><TargetDeviceFamily Name="Windows.Desktop" MinVersion="10.0.19041.0" MaxVersionTested="10.0.26100.0"/></Dependencies>
 <Applications><Application Id="Workspace" Executable="AgentHub.exe" EntryPoint="Windows.FullTrustApplication">
  <uap:VisualElements DisplayName="AgentHub" Description="AgentHub 工作台" Square150x150Logo="logo150.png" Square44x44Logo="logo44.png" BackgroundColor="transparent"/>
 </Application></Applications>
 <Capabilities><rescap:Capability Name="runFullTrust"/></Capabilities>
</Package>
"@ | Set-Content "$stage\AppxManifest.xml" -Encoding utf8
$file="AgentHub-$Version.msix"
& $sdk.FullName pack /d $stage.FullName /p "$out\$file" /o
if (!$ValidateOnly) {Set-PackageSignature "$out\$file"}
@"
<AppInstaller xmlns="http://schemas.microsoft.com/appx/appinstaller/2018" Version="$Version" Uri="${base}AgentHub.appinstaller">
 <MainPackage Name="AgentHub.Workspace" Publisher="$publisher" Version="$Version" ProcessorArchitecture="x64" Uri="$base$file"/>
 <UpdateSettings><OnLaunch HoursBetweenUpdateChecks="$CheckHours"/><AutomaticBackgroundTask/></UpdateSettings>
</AppInstaller>
"@ | Set-Content "$out\AgentHub.appinstaller" -Encoding utf8
[xml]$manifest=Get-Content "$out\AgentHub.appinstaller" -Raw
if ($ValidateOnly) {Write-Warning 'Unsigned packaging check only. Do not publish.'}
else {
    @{platform='windows';version=$Version.ToString()} | ConvertTo-Json -Compress |
        Set-Content "$out\windows.json" -Encoding utf8
}
Write-Output $out.FullName
