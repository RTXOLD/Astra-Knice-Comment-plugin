$ErrorActionPreference = 'Stop'
Push-Location $PSScriptRoot
try {
    $cli = Get-Command astra-plugin.exe -ErrorAction SilentlyContinue | Select-Object -ExpandProperty Source -First 1
    if (!$cli -and (Test-Path .build/cli)) {
        $cli = (Get-ChildItem .build/cli -Filter astra-plugin.exe -Recurse | Select-Object -First 1).FullName
    }
    if (!$cli) { throw 'Install astra-plugin CLI 0.6.3 and add it to PATH.' }
    $python = if (Test-Path .venv/Scripts/python.exe) { '.\.venv\Scripts\python.exe' } else { 'python' }
    & $python -B -m unittest -v test_plugin test_detection
    if ($LASTEXITCODE) { throw 'Tests failed' }
    & $python -B tools/package.py --cli $cli
    if ($LASTEXITCODE) { throw 'Packaging failed' }
} finally { Pop-Location }
