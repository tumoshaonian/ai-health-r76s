param(
    [string]$JavaHome = $(if ($env:JAVA_HOME) { $env:JAVA_HOME } else { 'D:/a-TuMo/enviroment/jdk21' }),
    [string]$AndroidSdk = $(if ($env:ANDROID_HOME) { $env:ANDROID_HOME } else { 'D:/a-TuMo/AppData/Local/Android/SDK' }),
    [string]$GradleExecutable,
    [ValidateSet("board", "lab")]
    [string]$Flavor = "board",
    [switch]$Online
)
$ErrorActionPreference = 'Stop'
if (!(Test-Path -LiteralPath (Join-Path $JavaHome 'bin/java.exe'))) { throw 'Set -JavaHome to a JDK 21 installation.' }
if (!(Test-Path -LiteralPath (Join-Path $AndroidSdk 'platforms/android-36/android.jar'))) { throw 'Android SDK platform 36 is required.' }
$env:JAVA_HOME = $JavaHome
$env:ANDROID_HOME = $AndroidSdk
$workspaceRoot = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '../../../..')).Path
$sdkLock = Get-Content -LiteralPath (Join-Path $PSScriptRoot '../configs/board_dependency_lock.json') -Encoding UTF8 -Raw | ConvertFrom-Json
foreach ($entry in $sdkLock.files) {
    $sdkFile = Join-Path $workspaceRoot $entry.path
    if (!(Test-Path -LiteralPath $sdkFile)) { throw "Missing SDK artifact: $($entry.path)" }
    if ((Get-FileHash -LiteralPath $sdkFile -Algorithm SHA256).Hash -ne $entry.sha256) { throw "SDK artifact differs from the recorded baseline: $($entry.path)" }
}
if (!$GradleExecutable) {
    $cached = Get-ChildItem -Path (Join-Path $env:USERPROFILE '.gradle/wrapper/dists/gradle-9.1.0-all/*/gradle-9.1.0/bin/gradle.bat') -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($cached) { $GradleExecutable = $cached.FullName }
    else { $GradleExecutable = Join-Path $PSScriptRoot 'android/gradlew.bat' }
}
$pubspec = Get-Content -LiteralPath (Join-Path $PSScriptRoot 'pubspec.yaml') -Raw
if ($pubspec -notmatch '(?m)^version:\s*([^+\s]+)\+(\d+)') { throw 'pubspec.yaml needs version: name+code' }
$versionName = $Matches[1]
$versionCode = $Matches[2]
$localFile = Join-Path $PSScriptRoot 'android/local.properties'
$local = Get-Content -LiteralPath $localFile -Raw
foreach ($setting in @(@('flutter.versionName', $versionName), @('flutter.versionCode', $versionCode))) {
    $pattern = '(?m)^' + [regex]::Escape($setting[0]) + '=.*$'
    $line = $setting[0] + '=' + $setting[1]
    if ($local -match $pattern) { $local = [regex]::Replace($local, $pattern, $line) }
    else { $local += "`n$line`n" }
}
Set-Content -LiteralPath $localFile -Value $local -NoNewline -Encoding UTF8
$arguments = @('--no-daemon', '--max-workers=2', '-p', (Join-Path $PSScriptRoot 'android'), $(if ($Flavor -eq 'lab') { '-Ptarget-platform=android-x64' } else { '-Ptarget-platform=android-arm64' }), "-Pflutter.versionName=$versionName", "-Pflutter.versionCode=$versionCode")
if (!$Online) { $arguments += '--offline' }
$variant = if ($Flavor -eq 'lab') { 'Lab' } else { 'Board' }
$arguments += @(":app:assemble$($variant)Debug", ":app:assemble$($variant)DebugAndroidTest", ':board-core:test')
& $GradleExecutable @arguments
exit $LASTEXITCODE
