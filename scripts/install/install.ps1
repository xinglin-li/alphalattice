# AlphaLattice installer for Windows (PowerShell 5.1 and 7).
#   irm https://alphalattice.dev/install.ps1 | iex
# Trial switches, read from the environment:
#   ALPHALATTICE_SKIP_UV_INSTALL=1  refuse with a message instead of installing uv
#   ALPHALATTICE_SKIP_PATH_UPDATE=1 do not run `uv tool update-shell`
# The version is written by the release cut and matches the release's files.
function Install-AlphaLattice {
    $ErrorActionPreference = 'Continue'  # native output is read through $LASTEXITCODE
    $Version = '0.3.3.1'
    $Base = "https://github.com/xinglin-li/alphalattice/releases/download/v$Version"
    $Chinese = [System.Globalization.CultureInfo]::CurrentUICulture.Name -like 'zh*'

    # One language: Chinese where Windows is shown in Chinese, English elsewhere. The Chinese stands
    # as \u escapes, so the file reads the same in every PowerShell.
    function Say([string]$English, [string]$Zh) {
        if ($Chinese) { Write-Host ([regex]::Unescape($Zh)) } else { Write-Host $English }
    }
    function Stop-Install([string]$English, [string]$Zh, [string]$Fix, [string]$FixZh) {
        Write-Host ''
        if ($Chinese) {
            Write-Host ([regex]::Unescape("AlphaLattice \u672a\u80fd\u5b89\u88c5\u3002$Zh")) -ForegroundColor Red
            Write-Host ([regex]::Unescape($FixZh))
        } else {
            Write-Host "AlphaLattice was not installed. $English" -ForegroundColor Red
            Write-Host $Fix
        }
        throw "AlphaLattice install stopped: $English"
    }

    Say "Installing AlphaLattice $Version for this Windows account." "\u6b63\u5728\u4e3a\u5f53\u524d Windows \u8d26\u6237\u5b89\u88c5 AlphaLattice $Version\u3002"

    # 1. uv: the one tool that brings Python and every package.
    if (-not (Get-Command uv -ErrorAction SilentlyContinue)) {
        if ($env:ALPHALATTICE_SKIP_UV_INSTALL -eq '1') {
            Stop-Install 'uv is not installed.' '\u672a\u627e\u5230 uv\u3002' `
                'Install uv from https://docs.astral.sh/uv/getting-started/installation/ and run this line again.' `
                '\u8bf7\u5148\u5b89\u88c5 uv\uff08https://docs.astral.sh/uv/getting-started/installation/\uff09\uff0c\u7136\u540e\u91cd\u65b0\u8fd0\u884c\u5b89\u88c5\u547d\u4ee4\u3002'
        }
        Say 'uv is not installed. Installing it with uv''s official installer (https://docs.astral.sh/uv/).' '\u672a\u627e\u5230 uv\uff0c\u6b63\u5728\u901a\u8fc7\u5176\u5b98\u65b9\u5b89\u88c5\u7a0b\u5e8f\u5b89\u88c5\uff08https://docs.astral.sh/uv/\uff09\u3002'
        $host_exe = (Get-Process -Id $PID).Path
        & $host_exe -NoProfile -ExecutionPolicy Bypass -Command 'irm https://astral.sh/uv/install.ps1 | iex'
        if ($LASTEXITCODE -ne 0) {
            Stop-Install 'uv''s installer failed.' 'uv \u5b89\u88c5\u5931\u8d25\u3002' `
                'Install uv yourself from https://docs.astral.sh/uv/getting-started/installation/, open a new PowerShell window and run this line again.' `
                '\u8bf7\u624b\u52a8\u5b89\u88c5 uv\uff08https://docs.astral.sh/uv/getting-started/installation/\uff09\uff0c\u6253\u5f00\u65b0\u7684 PowerShell \u7a97\u53e3\u540e\u91cd\u65b0\u8fd0\u884c\u5b89\u88c5\u547d\u4ee4\u3002'
        }
        $env:Path = (Join-Path $HOME '.local\bin') + ';' + $env:Path
        if (-not (Get-Command uv -ErrorAction SilentlyContinue)) {
            Stop-Install 'uv is installed but cannot be found.' 'uv \u5df2\u5b89\u88c5\uff0c\u4f46\u5f53\u524d\u7a97\u53e3\u65e0\u6cd5\u627e\u5230\u3002' `
                'Open a new PowerShell window and run this line again.' `
                '\u8bf7\u6253\u5f00\u65b0\u7684 PowerShell \u7a97\u53e3\uff0c\u91cd\u65b0\u8fd0\u884c\u5b89\u88c5\u547d\u4ee4\u3002'
        }
    }

    # 2. A previous AlphaLattice tool: replaced only when it is older than this release.
    $installed = (uv tool list) | ForEach-Object { if ($_ -match '^alphalattice v(\S+)') { $Matches[1] } } | Select-Object -First 1
    $force = @()
    if ($installed) {
        if ([version]$installed -gt [version]$Version) {
            Stop-Install "A newer AlphaLattice ($installed) is already installed." "\u672c\u673a\u5df2\u5b89\u88c5\u66f4\u9ad8\u7248\u672c\uff08$installed\uff09\u3002" `
                "Keep it, or remove it with the line below and run the install line again.`n    uv tool uninstall alphalattice" `
                '\u53ef\u7ee7\u7eed\u4f7f\u7528\u8be5\u7248\u672c\uff1b\u5982\u9700\u66f4\u6362\uff0c\u8bf7\u5148\u8fd0\u884c\u4e0b\u9762\u8fd9\u884c\uff0c\u518d\u91cd\u65b0\u8fd0\u884c\u5b89\u88c5\u547d\u4ee4\u3002\n    uv tool uninstall alphalattice'
        }
        if ([version]$installed -lt [version]$Version) {
            # Its program is replaced only while nothing runs from it.
            $home_of_it = Join-Path ((uv tool dir).Trim()) 'alphalattice\'
            if (Get-Process | Where-Object { $_.Path -and $_.Path.StartsWith($home_of_it, [StringComparison]::OrdinalIgnoreCase) }) {
                Stop-Install "AlphaLattice $installed is running." "AlphaLattice $installed \u6b63\u5728\u8fd0\u884c\u3002" `
                    "Stop it with Ctrl+C in its terminal, or with the line below. Give it up to half a minute to finish, then run the install line again.`n    alphalattice --workspace `"<workspace>`" host stop" `
                    '\u8bf7\u5148\u5728\u5176\u7ec8\u7aef\u4e2d\u6309 Ctrl+C \u505c\u6b62\uff0c\u6216\u8fd0\u884c\u4e0b\u9762\u8fd9\u884c\uff1b\u5f85\u5176\u5b8c\u5168\u9000\u51fa\uff08\u6700\u957f\u7ea6\u534a\u5206\u949f\uff09\u540e\uff0c\u91cd\u65b0\u8fd0\u884c\u5b89\u88c5\u547d\u4ee4\u3002\n    alphalattice --workspace "<workspace>" host stop'
            }
            $force = @('--force')
        }
    }

    # 3. The release: PyPI's package with the release's locked requirements and overrides.
    Say "Installing alphalattice $Version with Python 3.14 (this downloads the packages once)." "\u6b63\u5728\u4f7f\u7528 Python 3.14 \u5b89\u88c5 alphalattice $Version\uff08\u8f6f\u4ef6\u5305\u4ec5\u9700\u4e0b\u8f7d\u4e00\u6b21\uff09\u3002"
    uv tool install --python 3.14 "alphalattice==$Version" --with-requirements "$Base/alphalattice-runtime-requirements.txt" --overrides "$Base/alphalattice-runtime-overrides.txt" @force
    if ($LASTEXITCODE -ne 0) {
        Stop-Install 'uv could not install the release.' '\u8f6f\u4ef6\u5305\u5b89\u88c5\u5931\u8d25\u3002' `
            'Check the network and run this line again. The error above names the step that failed.' `
            '\u8bf7\u68c0\u67e5\u7f51\u7edc\uff0c\u7136\u540e\u91cd\u65b0\u8fd0\u884c\u5b89\u88c5\u547d\u4ee4\u3002\u5931\u8d25\u539f\u56e0\u89c1\u4e0a\u65b9\u4fe1\u606f\u3002'
    }

    # 4. The tool's folder on PATH, as uv puts it.
    if ($env:ALPHALATTICE_SKIP_PATH_UPDATE -ne '1') {
        Say 'Adding the tool folder to your PATH for new windows (uv tool update-shell).' '\u6b63\u5728\u5c06\u7a0b\u5e8f\u76ee\u5f55\u52a0\u5165 PATH\uff08uv tool update-shell\uff09\uff0c\u5728\u65b0\u7a97\u53e3\u4e2d\u751f\u6548\u3002'
        uv tool update-shell
        if ($LASTEXITCODE -ne 0) {
            Stop-Install 'uv could not update PATH.' '\u672a\u80fd\u66f4\u65b0 PATH\u3002' `
                "Run the line below, then open a new PowerShell window.`n    uv tool update-shell" `
                '\u8bf7\u8fd0\u884c\u4e0b\u9762\u8fd9\u884c\uff0c\u7136\u540e\u6253\u5f00\u65b0\u7684 PowerShell \u7a97\u53e3\u3002\n    uv tool update-shell'
        }
    }

    # 5. The installed command answers.
    $exe = Join-Path ((uv tool dir --bin).Trim()) 'alphalattice.exe'
    $answer = & $exe --version
    if ($LASTEXITCODE -ne 0 -or $answer -notmatch "^alphalattice $([regex]::Escape($Version))") {
        Stop-Install 'The installed command did not answer with the release version.' '\u5b89\u88c5\u540e\u7684\u7a0b\u5e8f\u672a\u8fd4\u56de\u9884\u671f\u7248\u672c\u3002' `
            'Run this line again; if it still fails, open an issue at https://github.com/xinglin-li/alphalattice/issues.' `
            '\u8bf7\u91cd\u65b0\u8fd0\u884c\u5b89\u88c5\u547d\u4ee4\uff1b\u5982\u4ecd\u5931\u8d25\uff0c\u8bf7\u5728 https://github.com/xinglin-li/alphalattice/issues \u53cd\u9988\u3002'
    }

    Write-Host ''
    Say "Installed: $answer" "\u5df2\u5b89\u88c5\uff1a$answer"
    Say 'Open a new, empty folder in a new terminal and run:' '\u8bf7\u5728\u65b0\u7ec8\u7aef\u4e2d\u8fdb\u5165\u4e00\u4e2a\u65b0\u7684\u7a7a\u6587\u4ef6\u5939\uff0c\u8fd0\u884c\uff1a'
    Write-Host '    alphalattice serve'
    Say 'It starts AlphaLattice in that folder and opens the Workbench. Ctrl+C stops it.' '\u8be5\u547d\u4ee4\u5728\u6b64\u6587\u4ef6\u5939\u4e2d\u542f\u52a8 AlphaLattice \u5e76\u6253\u5f00\u5de5\u4f5c\u53f0\uff0c\u6309 Ctrl+C \u505c\u6b62\u3002'
    Say 'To remove it, run the line below. Your folders stay where they are.' '\u5982\u9700\u5378\u8f7d\uff0c\u8bf7\u8fd0\u884c\u4e0b\u9762\u8fd9\u884c\u3002\u5de5\u4f5c\u533a\u4e0e\u6570\u636e\u6587\u4ef6\u5939\u4e0d\u53d7\u5f71\u54cd\u3002'
    Write-Host '    uv tool uninstall alphalattice'
}

# A stop has said its reason and what to do; anything else is shown as PowerShell shows it.
try { Install-AlphaLattice } catch {
    if ("$_" -notlike 'AlphaLattice install stopped:*') { throw }
    $global:LASTEXITCODE = 1
}
