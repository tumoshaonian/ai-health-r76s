param(
    [string]$Serial,
    [ValidateSet('board','lab')][string]$Flavor='lab',
    [string]$AndroidSdk='D:/a-TuMo/AppData/Local/Android/SDK',
    [string]$OutputFile
)
$ErrorActionPreference='Stop'
$adb=Join-Path $AndroidSdk 'platform-tools/adb.exe'
if(!$Serial){
    $connected=@(& $adb devices | Where-Object {$_ -match '^\S+\s+device\s*$'} | ForEach-Object {($_ -split '\s+')[0]})
    if($connected.Count -ne 1){throw 'Pass -Serial for the installed test device.'}
    $Serial=$connected[0]
}
$targetPackage=if($Flavor -eq 'lab'){'com.familyhealth.edge.terminal.lab'}else{'com.familyhealth.edge.terminal'}
# The platform runner scans every dependency unless classes are explicit; that
# discovery alone can exceed Android process-start timeout in the Flutter APK.
$classes='com.familyhealth.edge.terminal.BoardOnDeviceTest,com.familyhealth.edge.terminal.FamilyOnDeviceTest'
$result=& $adb -s $Serial shell am instrument -w -e class $classes "$targetPackage.test/android.test.InstrumentationTestRunner"
$testExit=$LASTEXITCODE
if($OutputFile){$result | Set-Content -LiteralPath $OutputFile -Encoding UTF8}
$result | Write-Output
if($testExit -ne 0 -or ($result -join "`n") -notmatch 'OK \(6 tests\)'){throw 'Android device acceptance did not pass all six tests.'}
