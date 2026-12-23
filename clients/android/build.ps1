param([string]$SiteOrigin = "", [switch]$ValidateOnly)
$ErrorActionPreference = "Stop"
$root = Resolve-Path (Join-Path $PSScriptRoot "..\..")
$tools = Join-Path $root ".backups\client-build"
$out = Join-Path $root ".backups\packages"
$keys = Join-Path $root ".backups\client-signing"
$build = Join-Path $tools "android-$([guid]::NewGuid().ToString('N'))"
$bt = "$tools\build\android-15"
$env:JAVA_HOME = (Get-ChildItem "$tools\jdk" -Directory -Filter "jdk-17*" | Select-Object -First 1).FullName
$jdk = "$env:JAVA_HOME\bin"
$sdk = "$tools\sdk\android-35\android.jar"
$app = "$build\AgentHub-android.apk"
$src = $PSScriptRoot
New-Item -ItemType Directory -Force "$build\bin","$build\tests",$out | Out-Null
function Invoke-BuildTool {
    $File = $args[0]
    $Arguments = $args[1..($args.Length - 1)]
    & $File @Arguments
    if ($LASTEXITCODE -ne 0) { throw "$File returned $LASTEXITCODE" }
}
$siteSource = "$src\Site.java"
if ($SiteOrigin) {
    if ($SiteOrigin -cnotmatch '^https://[a-zA-Z0-9.-]+(:[0-9]{1,5})?$' -or -not [uri]::IsWellFormedUriString($SiteOrigin, [UriKind]::Absolute)) {
        throw 'Expected an HTTPS origin without paths, credentials or parameters.'
    }
    $java = Get-Content -LiteralPath $siteSource -Raw
    $java = $java.Replace('DEFAULT_ORIGIN = ""', ('DEFAULT_ORIGIN = "' + $SiteOrigin + '"'))
    $java = $java.Replace('UPDATE_ROOT = ""', ('UPDATE_ROOT = "' + $SiteOrigin + '/updates/"'))
    $siteSource = "$build\Site.java"
    Set-Content -LiteralPath $siteSource -Value $java -Encoding utf8NoBOM
}
Invoke-BuildTool "$jdk\javac.exe" -encoding UTF-8 -d "$build\tests" $siteSource "$src\SiteTest.java"
Invoke-BuildTool "$jdk\java.exe" -cp "$build\tests" app.agenthub.workspace.SiteTest
Invoke-BuildTool "$bt\aapt2.exe" compile --dir "$src\res" -o "$build\resources.zip"
Invoke-BuildTool "$bt\aapt2.exe" link -I $sdk --manifest "$src\AndroidManifest.xml" -o "$build\unsigned.apk" "$build\resources.zip"
Invoke-BuildTool "$jdk\javac.exe" -encoding UTF-8 -source 8 -target 8 -bootclasspath "$bt\core-lambda-stubs.jar;$sdk" -d "$build\bin" $siteSource "$src\MainActivity.java"
Invoke-BuildTool "$jdk\jar.exe" cf "$build\classes.jar" -C "$build\bin" .
Invoke-BuildTool "$jdk\java.exe" -Xmx512m "-XX:ActiveProcessorCount=2" -cp "$bt\lib\d8.jar" com.android.tools.r8.D8 --min-api 26 --lib $sdk --output $build "$build\classes.jar"
Invoke-BuildTool "$jdk\jar.exe" uf "$build\unsigned.apk" -C $build classes.dex
Invoke-BuildTool "$bt\zipalign.exe" -f 4 "$build\unsigned.apk" "$build\aligned.apk"
if ($ValidateOnly) {
    Invoke-BuildTool "$bt\zipalign.exe" -c 4 "$build\aligned.apk"
    Write-Output "$build\aligned.apk"
    return
}
if (!(Test-Path -LiteralPath $keys)) {
    New-Item -ItemType Directory -Path $keys | Out-Null
    $sid = [Security.Principal.WindowsIdentity]::GetCurrent().User.Value
    Invoke-BuildTool icacls.exe $keys /inheritance:r /grant:r "*${sid}:(OI)(CI)F"
}
$store = "$keys\workspace.p12"
$pass = "$keys\workspace.dpapi"
if (!(Test-Path -LiteralPath $store) -and ((Test-Path -LiteralPath $pass) -or (Test-Path "$out\AgentHub-android.apk"))) {
    throw "Existing signing key missing. Restore the original key before upgrading."
}
if (!(Test-Path -LiteralPath $pass)) {
    if (Test-Path -LiteralPath $store) {throw "Signing password missing"}
    $randomBytes = New-Object byte[] 36
    $rng = [Security.Cryptography.RandomNumberGenerator]::Create()
    $rng.GetBytes($randomBytes)
    $rng.Dispose()
    ConvertTo-SecureString ([Convert]::ToBase64String($randomBytes)) -AsPlainText -Force |
        ConvertFrom-SecureString | Set-Content -LiteralPath $pass
}
try {
    $secure = Get-Content -LiteralPath $pass | ConvertTo-SecureString
    $env:AGENTHUB_STORE_PASS = [Net.NetworkCredential]::new('', $secure).Password
    if (!(Test-Path -LiteralPath $store)) {
        Invoke-BuildTool "$jdk\keytool.exe" -genkeypair -keystore $store -storetype PKCS12 "-storepass:env" AGENTHUB_STORE_PASS -alias workspace -keyalg RSA -keysize 3072 -validity 10000 -dname "CN=AgentHub Workspace"
    }
    Invoke-BuildTool "$jdk\java.exe" -jar "$bt\lib\apksigner.jar" sign --ks $store --ks-pass env:AGENTHUB_STORE_PASS --v4-signing-enabled false --out $app "$build\aligned.apk"
} finally {
    Remove-Item Env:AGENTHUB_STORE_PASS -ErrorAction SilentlyContinue
}
function Get-AndroidSigner([string]$Path) {
    $lines = Invoke-BuildTool "$jdk\java.exe" -jar "$bt\lib\apksigner.jar" verify --verbose --print-certs $Path
    $cert = @($lines | Select-String '^Signer #\d+ certificate SHA-256 digest: [a-fA-F0-9]{64}$')
    if ($cert.Count -ne 1) { throw 'Expected a single APK signer' }
    return $cert[0].Line
}
$signer = Get-AndroidSigner $app
Write-Output $signer
Invoke-BuildTool "$bt\zipalign.exe" -c 4 $app
$previous = "$out\AgentHub-android.apk"
if ((Test-Path $previous) -and ((Get-AndroidSigner $previous) -ne $signer)) {
    throw 'Signing identity changed. Original APK preserved.'
}
[xml]$manifest = Get-Content "$src\AndroidManifest.xml" -Raw
$code = [int]$manifest.manifest.versionCode
if ($code -lt 1) { throw 'Invalid Android version code' }
Copy-Item -LiteralPath $app -Destination "$out\AgentHub-$code.apk"
Copy-Item -LiteralPath $app -Destination $previous
@{platform='android';code=$code} | ConvertTo-Json -Compress | Set-Content "$out\android.json" -Encoding utf8
