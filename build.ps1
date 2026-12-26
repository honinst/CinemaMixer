# Run in a standard PowerShell session on x64 Windows.
[CmdletBinding()]
param([switch]$SkipTests)
$ErrorActionPreference='Stop'
$vs=$env:CM_VSROOT
$programs=[Environment]::GetFolderPath('ProgramFilesX86')
if (!$vs) {
    $vswhere=Join-Path $programs 'Microsoft Visual Studio\Installer\vswhere.exe'
    $vs = & $vswhere -latest -products '*' -requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64 -property installationPath
}
if (!$vs) {throw 'Install Visual Studio Build Tools with Desktop development with C++'}
$vc=(Get-ChildItem -LiteralPath "$vs\VC\Tools\MSVC" -Directory | Where-Object {Test-Path -LiteralPath "$($_.FullName)\bin\Hostx64\x86\cl.exe"} | Sort-Object {[version]$_.Name} -Descending | Select-Object -First 1).FullName
$kit=Join-Path $programs 'Windows Kits\10'
$sdk=(Get-ChildItem -LiteralPath "$kit\Include" -Directory | Where-Object {
    $_.Name -match '^10\.' -and (Test-Path "$($_.FullName)\um\dshow.h") -and (Test-Path "$kit\Lib\$($_.Name)\um\x64\strmiids.lib")
} | Sort-Object {[version]$_.Name} -Descending | Select-Object -First 1).Name
if (!$sdk -or !$vc){throw 'Missing MSVC (x64 + x86) or Windows SDK'}
$old=@($env:PATH,$env:INCLUDE,$env:LIB)
Push-Location -LiteralPath $PSScriptRoot
try {
    foreach ($arch in 'x86','x64') {
        $env:PATH="$vc\bin\Hostx64\$arch;$env:SystemRoot\System32;$($old[0])"
        $env:INCLUDE="$vc\include;$kit\Include\$sdk\shared;$kit\Include\$sdk\um;$kit\Include\$sdk\ucrt;$kit\Include\$sdk\winrt"
        $env:LIB="$vc\lib\$arch;$kit\Lib\$sdk\um\$arch;$kit\Lib\$sdk\ucrt\$arch"
        & .\players\vlc\build.ps1 -OutDir "$PSScriptRoot\bin\vlc-$arch"
        if (!$SkipTests) {
            Push-Location -LiteralPath "$PSScriptRoot\bin\vlc-$arch"
            try {
                & cl.exe /nologo /EHsc /std:c++17 /MT /O2 /utf-8 /W4 /DNOMINMAX "$PSScriptRoot\tests\sync_test.cpp"
                if ($LASTEXITCODE) {throw "PCM test build failed ($arch)"}
                & .\sync_test.exe
                if ($LASTEXITCODE) {throw "PCM verification failed ($arch)"}
            } finally {Pop-Location}
        }
    }
    & .\players\directshow\build.ps1 -OutDir "$PSScriptRoot\bin\directshow" -Test:(!$SkipTests)
    if($LASTEXITCODE -ne 0){throw 'DirectShow build or test failed'}
    & .\players\mpv\build.ps1 -OutDir "$PSScriptRoot\bin\mpv" -Test:(!$SkipTests)
    $compiler=Join-Path $env:SystemRoot 'Microsoft.NET\Framework64\v4.0.30319\csc.exe'
    & $compiler /nologo /codepage:65001 /optimize+ /target:winexe /platform:x64 /reference:System.Windows.Forms.dll /reference:System.Drawing.dll /reference:System.Web.Extensions.dll /reference:System.IO.Compression.FileSystem.dll /out:bin\Setup.exe tools\Setup.cs
    if ($LASTEXITCODE) { throw 'Setup build failed' }
    if (!$SkipTests) {
        & .\bin\Setup.exe --test-ui | Out-Host
        if ($LASTEXITCODE) { throw 'Setup UI test failed' }
    }
} finally {
    $env:PATH=$old[0]
    $env:INCLUDE=$old[1]
    $env:LIB=$old[2]
    Pop-Location
}
