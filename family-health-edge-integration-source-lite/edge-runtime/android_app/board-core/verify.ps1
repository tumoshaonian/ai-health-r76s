param([string]$JavaHome = 'D:/a-TuMo/enviroment/jdk21')
$ErrorActionPreference = 'Stop'
$cache = Join-Path $env:USERPROFILE '.gradle/caches/modules-2/files-2.1'
$dependencies = @(
    'com.google.code.gson/gson/2.10',
    'junit/junit/4.13.2',
    'org.hamcrest/hamcrest-core/1.3',
    'org.xerial/sqlite-jdbc/3.25.2'
)
$jars = foreach ($dependency in $dependencies) {
    $jar = Get-ChildItem -LiteralPath (Join-Path $cache $dependency) -Recurse -Filter '*.jar' | Where-Object { $_.Name -notmatch '(sources|javadoc)\.jar$' } | Select-Object -First 1
    if (!$jar) { throw "Missing cached test dependency: $dependency" }
    $jar.FullName
}
$classpath = $jars -join [IO.Path]::PathSeparator
$classes = Join-Path $PSScriptRoot 'build/test-classes'
$tempPath = Join-Path $PSScriptRoot 'build/test-tmp'
New-Item -ItemType Directory -Path $classes,$tempPath -Force | Out-Null
$sources = Get-ChildItem (Join-Path $PSScriptRoot 'src') -Recurse -Filter '*.java' | ForEach-Object FullName
& (Join-Path $JavaHome 'bin/javac.exe') --release 17 -encoding UTF-8 -cp $classpath -d $classes @sources
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
$tests = @(Get-ChildItem (Join-Path $PSScriptRoot 'src/test/java') -Recurse -Filter '*Test.java' | ForEach-Object { 'com.familyhealth.edge.core.' + $_.BaseName })
$testKeystore = Join-Path $tempPath ("tls-test-" + (Get-Date -Format 'yyyy-MM-dd') + '.p12')
if (!(Test-Path -LiteralPath $testKeystore)) {
    & (Join-Path $JavaHome 'bin/keytool.exe') -genkeypair -alias test-only -keyalg RSA -keysize 2048 -validity 2 -dname 'CN=localhost' -ext 'SAN=dns:localhost,ip:127.0.0.1' -storetype PKCS12 -keystore $testKeystore -storepass test-only -keypass test-only -noprompt 2>&1 | Out-Null
    if ($LASTEXITCODE -ne 0) { throw 'Unable to generate ephemeral TLS test fixture' }
}
& (Join-Path $JavaHome 'bin/java.exe') "-Djava.io.tmpdir=$tempPath" "-Dtest.keystore=$testKeystore" -cp "$classes$([IO.Path]::PathSeparator)$classpath" org.junit.runner.JUnitCore @tests
exit $LASTEXITCODE
