$ErrorActionPreference = "Stop"

$root = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$name = "sherpa-onnx-x-asr-960ms-streaming-zipformer-transducer-zh-en-punct-int8-2026-06-05"
$url = "https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models/$name.tar.bz2"
$expectedSha256 = "0A92B798BD6801C333C7CE8AEBF5BA769BFE7F3F3511699A67837B2288428603"
$modelRoot = Join-Path $root "models\sherpa"
$modelDir = Join-Path $modelRoot $name
$temporaryDir = Join-Path $root ".tmp\sherpa-model-download"
$archive = Join-Path $temporaryDir "$name.tar.bz2"

if (Test-Path (Join-Path $modelDir "encoder.int8.onnx")) {
    Write-Host "[OK] Model already exists: $modelDir"
    exit 0
}

[System.IO.Directory]::CreateDirectory($temporaryDir) | Out-Null
[System.IO.Directory]::CreateDirectory($modelRoot) | Out-Null

try {
    Write-Host "Downloading official model with BITS..."
    Start-BitsTransfer -Source $url -Destination $archive
    $actualSha256 = (Get-FileHash -Algorithm SHA256 -LiteralPath $archive).Hash
    if ($actualSha256 -ne $expectedSha256) {
        throw "Model SHA256 mismatch: $actualSha256"
    }
    tar -xjf $archive -C $modelRoot
    if ($LASTEXITCODE -ne 0) {
        throw "tar extraction failed with exit code $LASTEXITCODE"
    }
    foreach ($file in @("encoder.int8.onnx", "decoder.onnx", "joiner.int8.onnx", "tokens.txt")) {
        if (-not (Test-Path (Join-Path $modelDir $file))) {
            throw "Extracted model is missing $file"
        }
    }
    Write-Host "[OK] Model installed: $modelDir"
}
finally {
    if ([System.IO.File]::Exists($archive)) {
        [System.IO.File]::Delete($archive)
    }
    if ([System.IO.Directory]::Exists($temporaryDir) -and -not (Get-ChildItem -LiteralPath $temporaryDir -Force)) {
        [System.IO.Directory]::Delete($temporaryDir)
    }
}
