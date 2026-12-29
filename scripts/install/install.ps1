# AlphaLattice installer for Windows (PowerShell 5.1 and 7).
#   irm https://alphalattice.dev/install.ps1 | iex
# Trial switches, read from the environment:
#   ALPHALATTICE_SKIP_UV_INSTALL=1  refuse with a message instead of installing uv
#   ALPHALATTICE_SKIP_PATH_UPDATE=1 do not run `uv tool update-shell`
# The version is written by the release cut and matches the release's files.
function Install-AlphaLattice {
    $ErrorActionPreference = 'Continue'  # native output is read through $LASTEXITCODE
    $Version = '0.3.3'
    $Base = "https://github.com/xinglin-li/alphalattice/releases/download/v$Version"
    $Chinese = (Get-UICulture).Name -like 'zh*'

    function Say([string]$English, [string]$Zh) {
        Write-Host $English
        if ($Chinese) { Write-Host ([regex]::Unescape($Zh)) }
    }
    function Stop-Install([string]$English, [string]$Zh, [string]$Fix) {
        Write-Host ''
        Write-Host "AlphaLattice was not installed. $English" -ForegroundColor Red
        if ($Chinese) { Write-Host ([regex]::Unescape($Zh)) -ForegroundColor Red }
        Write-Host $Fix
        throw "AlphaLattice install stopped: $English"
    }

    Say "Installing AlphaLattice $Version for this Windows account." "\u4e3a\u8fd9\u4e2a Windows \u8d26\u6237\u5b89\u88c5 AlphaLattice $Version\u3002"

    # 1. uv: the one tool that brings Python and every package.
    if (-not (Get-Command uv -ErrorAction SilentlyContinue)) {
        if ($env:ALPHALATTICE_SKIP_UV_INSTALL -eq '1') {
            Stop-Install 'uv is not installed.' '\u6ca1\u6709\u627e\u5230 uv\u3002' 'Install uv from https://docs.astral.sh/uv/getting-started/installation/ and run this line again.'
        }
        Say 'uv is not installed. Installing it with uv''s official installer (https://docs.astral.sh/uv/).' '\u6ca1\u6709\u627e\u5230 uv\uff0c\u6b63\u5728\u7528\u5b83\u7684\u5b98\u65b9\u5b89\u88c5\u7a0b\u5e8f\u5b89\u88c5\uff08https://docs.astral.sh/uv/\uff09\u3002'
        $host_exe = (Get-Process -Id $PID).Path
        & $host_exe -NoProfile -ExecutionPolicy Bypass -Command 'irm https://astral.sh/uv/install.ps1 | iex'
        if ($LASTEXITCODE -ne 0) {
            Stop-Install 'uv''s installer failed.' 'uv \u7684\u5b89\u88c5\u7a0b\u5e8f\u5931\u8d25\u3002' 'Install uv yourself from https://docs.astral.sh/uv/getting-started/installation/, open a new PowerShell window and run this line again.'
        }
        $env:Path = (Join-Path $HOME '.local\bin') + ';' + $env:Path
        if (-not (Get-Command uv -ErrorAction SilentlyContinue)) {
            Stop-Install 'uv is installed but cannot be found.' 'uv \u5df2\u5b89\u88c5\uff0c\u4f46\u627e\u4e0d\u5230\u5b83\u3002' 'Open a new PowerShell window and run this line again.'
        }
    }

    # 2. A previous AlphaLattice tool: replaced only when it is older than this release.
    $installed = (uv tool list) | ForEach-Object { if ($_ -match '^alphalattice v(\S+)') { $Matches[1] } } | Select-Object -First 1
    $force = @()
    if ($installed) {
        if ([version]$installed -gt [version]$Version) {
            Stop-Install "A newer AlphaLattice ($installed) is already installed." "\u8fd9\u53f0\u7535\u8111\u4e0a\u5df2\u6709\u66f4\u65b0\u7684 AlphaLattice\uff08$installed\uff09\u3002" "Keep it, or remove it with 'uv tool uninstall alphalattice' and run this line again."
        }
        if ([version]$installed -lt [version]$Version) { $force = @('--force') }
    }

    # 3. The release: PyPI's package with the release's locked requirements and overrides.
    Say "Installing alphalattice $Version with Python 3.14 (this downloads the packages once)." "\u6b63\u5728\u7528 Python 3.14 \u5b89\u88c5 alphalattice $Version\uff08\u5305\u53ea\u4e0b\u8f7d\u8fd9\u4e00\u6b21\uff09\u3002"
    uv tool install --python 3.14 "alphalattice==$Version" --with-requirements "$Base/alphalattice-runtime-requirements.txt" --overrides "$Base/alphalattice-runtime-overrides.txt" @force
    if ($LASTEXITCODE -ne 0) {
        Stop-Install 'uv could not install the release.' 'uv \u65e0\u6cd5\u5b89\u88c5\u8fd9\u4e2a\u7248\u672c\u3002' 'Stop AlphaLattice if it is running, check the network, and run this line again. The error above names the step that failed.'
    }

    # 4. The tool's folder on PATH, as uv puts it.
    if ($env:ALPHALATTICE_SKIP_PATH_UPDATE -ne '1') {
        Say 'Adding the tool folder to your PATH for new windows (uv tool update-shell).' '\u628a\u5de5\u5177\u76ee\u5f55\u52a0\u5165 PATH\uff0c\u65b0\u7a97\u53e3\u53ef\u76f4\u63a5\u4f7f\u7528\uff08uv tool update-shell\uff09\u3002'
        uv tool update-shell
        if ($LASTEXITCODE -ne 0) {
            Stop-Install 'uv could not update PATH.' 'uv \u65e0\u6cd5\u66f4\u65b0 PATH\u3002' 'Run "uv tool update-shell" yourself, then open a new PowerShell window.'
        }
    }

    # 5. The installed command answers.
    $exe = Join-Path ((uv tool dir --bin).Trim()) 'alphalattice.exe'
    $answer = & $exe --version
    if ($LASTEXITCODE -ne 0 -or $answer -notmatch "^alphalattice $([regex]::Escape($Version))") {
        Stop-Install 'The installed command did not answer with the release version.' '\u5b89\u88c5\u597d\u7684\u547d\u4ee4\u6ca1\u6709\u8fd4\u56de\u8fd9\u4e2a\u7248\u672c\u3002' 'Run this line again; if it still fails, open an issue at https://github.com/xinglin-li/alphalattice/issues.'
    }

    Write-Host ''
    Say "Installed: $answer" "\u5df2\u5b89\u88c5\uff1a$answer"
    Say 'Open a new, empty folder in a new terminal and run:' '\u5728\u65b0\u7ec8\u7aef\u91cc\u6253\u5f00\u4e00\u4e2a\u65b0\u7684\u7a7a\u6587\u4ef6\u5939\uff0c\u7136\u540e\u8fd0\u884c\uff1a'
    Write-Host '    alphalattice serve'
    Say 'It starts AlphaLattice in that folder and opens the Workbench. Ctrl+C stops it.' '\u5b83\u4f1a\u5728\u8fd9\u4e2a\u6587\u4ef6\u5939\u91cc\u542f\u52a8 AlphaLattice \u5e76\u6253\u5f00\u5de5\u4f5c\u53f0\u3002\u6309 Ctrl+C \u505c\u6b62\u3002'
    Say 'To remove it: uv tool uninstall alphalattice. Your folders stay where they are.' '\u8981\u5378\u8f7d\uff1a\u8fd0\u884c uv tool uninstall alphalattice\u3002\u4f60\u7684\u6587\u4ef6\u5939\u4e0d\u4f1a\u88ab\u5220\u9664\u3002'
}

Install-AlphaLattice
