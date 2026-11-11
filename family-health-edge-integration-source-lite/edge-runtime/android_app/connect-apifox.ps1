param(
    [string]$Serial,
    [string]$AndroidSdk = 'D:/a-TuMo/AppData/Local/Android/SDK'
)
$ErrorActionPreference='Stop'
$adb=Join-Path $AndroidSdk 'platform-tools/adb.exe'
if(!(Test-Path -LiteralPath $adb)){throw 'Set -AndroidSdk to your Android SDK.'}
if(!$Serial){
    $devices=@(& $adb devices | Where-Object {$_ -match '^emulator-\d+\s+device\s*$'} | ForEach-Object {($_ -split '\s+')[0]})
    if($devices.Count -ne 1){throw 'Start the lab emulator. If several emulators are running, pass -Serial emulator-XXXX.'}
    $Serial=$devices[0]
}
if($Serial -notmatch '^emulator-\d+$'){throw 'This helper only forwards a local Android emulator.'}
& $adb -s $Serial forward tcp:18101 tcp:18101
if($LASTEXITCODE -ne 0){exit $LASTEXITCODE}
Write-Output 'Apifox base URL: http://127.0.0.1:18101'
Write-Output 'Open the lab main program, click Start API service, then pair using the code displayed in the app.'
