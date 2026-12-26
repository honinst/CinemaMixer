# Requires the x64 MSVC command line environment and Windows SDK.
[CmdletBinding()]
param(
    [Parameter(Position=0)][string] $OutDir = "$PSScriptRoot\build",
    [Parameter(Position=1)][ValidateSet('build','test')][string] $Mode = 'build',
    [switch] $Test
)
$ErrorActionPreference='Stop'
$compiler=(Get-Command cl.exe -CommandType Application).Source
$flags='/nologo','/O2','/MT','/std:c++17','/EHsc','/utf-8','/W4','/DUNICODE','/D_UNICODE','/DNOMINMAX','/D_CRT_SECURE_NO_WARNINGS'
$libs='/link','/MACHINE:X64','ole32.lib','oleaut32.lib','uuid.lib','strmiids.lib','user32.lib','gdi32.lib','comctl32.lib'
$target=New-Item -ItemType Directory -Force -Path $OutDir
$oldLang=$env:CINEMAMIXER_LANG
Push-Location -LiteralPath $target.FullName
try {
    & $compiler @flags /LD /Fe:KinoMRX.ax "$PSScriptRoot\kino.cpp" "$PSScriptRoot\dshow.cpp" "$PSScriptRoot\page.cpp" @libs
    if ($LASTEXITCODE) { throw 'DirectShow filter compilation failed' }
    & $compiler @flags /Fe:CinemaMixer.exe "$PSScriptRoot\panel.cpp" "$PSScriptRoot\page.cpp" @libs /SUBSYSTEM:WINDOWS
    if ($LASTEXITCODE) { throw 'Standalone panel build failed' }
    if ($Test -or $Mode -eq 'test') {
        & $compiler @flags /Fe:page_test.exe "$PSScriptRoot\page_test.cpp" @libs
        if ($LASTEXITCODE) { throw 'Property page test compilation failed' }
        & $compiler @flags /Fe:pincheck.exe "$PSScriptRoot\pincheck.cpp" "$PSScriptRoot\dshow.cpp" @libs
        if ($LASTEXITCODE) { throw 'DirectShow pin test compilation failed' }
        foreach ($lang in 'en','ru') {
            $env:CINEMAMIXER_LANG=$lang
            & .\page_test.exe "$($target.FullName)\KinoMRX.ax"
            if ($LASTEXITCODE) { throw "Property page test failed ($lang)" }
            & python.exe -I -B "$PSScriptRoot\test_panel.py" "$($target.FullName)\CinemaMixer.exe"
            if ($LASTEXITCODE) { throw "Standalone panel test failed ($lang)" }
        }
        & python.exe -I -B "$PSScriptRoot\test_profiles.py"
        if ($LASTEXITCODE) { throw 'Portable player profile tests failed' }
        # Two seconds of silence. pincheck seeks halfway and verifies exactly
        # one second of stereo 48 kHz frames passes through a null renderer.
        & python.exe -I -B -c "import wave; w=wave.open('cinemamixer-test.wav','wb'); w.setparams((2,2,48000,0,'NONE','')); w.writeframes(bytes(2*48000*4)); w.close()"
        if ($LASTEXITCODE) { throw 'Cannot create the silent test fixture' }
        & .\pincheck.exe "$($target.FullName)\cinemamixer-test.wav"
        if ($LASTEXITCODE) { throw 'DirectShow pin test failed' }
    }
} finally {
    $env:CINEMAMIXER_LANG=$oldLang
    Pop-Location
}
