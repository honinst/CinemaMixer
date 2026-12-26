# Run in an x64 Visual Studio Developer PowerShell.
param(
    [string]$OutDir = (Join-Path $PSScriptRoot 'build'),
    [switch]$Test
)
$ErrorActionPreference = 'Stop'
$null = Get-Command cl.exe -ErrorAction Stop
$null = New-Item -ItemType Directory -Path $OutDir -Force
$out = (Resolve-Path -LiteralPath $OutDir).Path
$flags = @('/std:c++17','/utf-8','/nologo','/EHsc','/O2','/MT','/W4','/DNOMINMAX','/DUNICODE','/D_UNICODE')
$intermediate = Join-Path ([IO.Path]::GetTempPath()) ('cm-mpv-' + [guid]::NewGuid().ToString('N'))
$null = New-Item -ItemType Directory -Path $intermediate
Push-Location -LiteralPath $intermediate
try {
    & cl.exe @flags /LD /Fe:cinemamixer.dll "$PSScriptRoot\cinemamixer.cpp" ole32.lib /link /MACHINE:X64
    if ($LASTEXITCODE -ne 0) {throw 'mpv plugin build failed'}
    if ($Test) {
        & cl.exe @flags /Fe:stream_test.exe "$PSScriptRoot\stream_test.cpp" ole32.lib /link /MACHINE:X64
        if ($LASTEXITCODE -ne 0) {throw 'mpv adapter test build failed'}
        & .\stream_test.exe
        if ($LASTEXITCODE -ne 0) {throw 'mpv adapter test failed'}
    }
    Copy-Item -LiteralPath .\cinemamixer.dll,"$PSScriptRoot\cinemamixer_keys.lua","$PSScriptRoot\mpv.conf" -Destination $out -Force
} finally {
    Pop-Location
    # Only remove the intermediate files belonging to this compilation.
    foreach ($file in @('cinemamixer.obj','cinemamixer.dll','cinemamixer.exp','cinemamixer.lib','stream_test.obj','stream_test.exe','stream_test.lib','stream_test.exp')) {
        Remove-Item -LiteralPath (Join-Path $intermediate $file) -Force -ErrorAction SilentlyContinue
    }
    if (-not (Get-ChildItem -LiteralPath $intermediate -Force)) {Remove-Item -LiteralPath $intermediate}
}
