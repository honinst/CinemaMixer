param([Parameter(Mandatory=$true)][string]$OutDir)
$ErrorActionPreference = 'Stop'
$compiler = (Get-Command cl.exe -CommandType Application -ErrorAction Stop | Select-Object -First 1).Source
$out = [IO.Path]::GetFullPath($ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($OutDir))
[IO.Directory]::CreateDirectory($out) | Out-Null
$scratch = Join-Path ([IO.Path]::GetTempPath()) ("CinemaMixer-VLC-" + [guid]::NewGuid().ToString('N'))
[IO.Directory]::CreateDirectory($scratch) | Out-Null
Push-Location -LiteralPath $scratch
try {
    foreach ($module in @(
        @{ Name = 'libkinomrx_plugin';   Source = 'filter.c' },
        @{ Name = 'libkinostart_plugin'; Source = 'start.c' }
    )) {
        $dest = Join-Path $out ($module.Name + '.dll')
        $src = Join-Path $PSScriptRoot $module.Source
        & $compiler /nologo /std:c11 /utf-8 /W3 /O2 /MT /LD /D_CRT_SECURE_NO_WARNINGS "/Fe:$dest" $src ole32.lib /link /INCREMENTAL:NO "/IMPLIB:$scratch\$($module.Name).lib"
        if ($LASTEXITCODE -ne 0) { throw "Failed to build $src" }
    }
} finally {
    Pop-Location
    foreach ($file in @('filter.obj','start.obj','libkinomrx_plugin.lib','libkinomrx_plugin.exp','libkinostart_plugin.lib','libkinostart_plugin.exp')) {
        $artifact = Join-Path $scratch $file
        if (Test-Path -LiteralPath $artifact -PathType Leaf) { Remove-Item -LiteralPath $artifact }
    }
    if (!(Get-ChildItem -LiteralPath $scratch -Force)) { Remove-Item -LiteralPath $scratch }
}
