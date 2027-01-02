#!/bin/sh
# AlphaLattice installer for macOS (Apple silicon, macOS 14 or later) and Linux.
#   curl -LsSf https://alphalattice.dev/install.sh | sh
# Trial switches, read from the environment:
#   ALPHALATTICE_SKIP_UV_INSTALL=1  refuse with a message instead of installing uv
#   ALPHALATTICE_SKIP_PATH_UPDATE=1 do not run `uv tool update-shell`
# The version is written by the release cut and matches the release's files.
set -eu
# A name before a Chinese character stands in braces: macOS's sh reads the character's bytes into the name.

VERSION=0.3.4.1
BASE=https://github.com/xinglin-li/alphalattice/releases/download/v$VERSION

case "${LC_ALL:-${LC_MESSAGES:-${LANG:-}}}" in
  zh*) CHINESE=1 ;;
  *) CHINESE=0 ;;
esac

# One language: Chinese where the terminal's is, English elsewhere.
say() {
  if [ "$CHINESE" = 1 ]; then printf '%s\n' "$2"; else printf '%s\n' "$1"; fi
}

# What went wrong, and what to do: each in English and in Chinese.
stop() {
  printf '\n' >&2
  if [ "$CHINESE" = 1 ]; then
    printf 'AlphaLattice 未能安装。%s\n%s\n' "$2" "$4" >&2
  else
    printf 'AlphaLattice was not installed. %s\n%s\n' "$1" "$3" >&2
  fi
  exit 1
}

# All of it is read before any of it runs, so a line cut short installs nothing.
main() {

say "Installing AlphaLattice $VERSION for this account." "正在为当前账户安装 AlphaLattice ${VERSION}。"

# 1. Mac and Linux: the platform the release is built for.
case "$(uname -s)" in
  Darwin)
    if [ "$(uname -m)" != arm64 ]; then
      stop "An Intel Mac cannot install AlphaLattice." "不支持 Intel 芯片的 Mac。" \
        "Use a Mac with Apple silicon. What a computer needs: https://alphalattice.dev/docs/guide/handbook/install/" \
        "请使用 Apple 芯片的 Mac。系统要求：https://alphalattice.dev/docs/zh/guide/handbook/install/"
    fi
    major=$(sw_vers -productVersion | cut -d. -f1)
    if [ "$major" -lt 14 ]; then
      stop "AlphaLattice needs macOS 14 or later." "需要 macOS 14 或更高版本。" \
        "Update macOS in System Settings, then run this line again." \
        "请在系统设置中更新 macOS，然后重新运行安装命令。"
    fi
    ;;
  Linux) ;;
  *)
    stop "This system is not supported by this installer." "此安装程序不支持当前系统。" \
      "On Windows, use the PowerShell line on the install page." \
      "Windows 用户请使用安装页中的 PowerShell 命令。"
    ;;
esac

# 2. uv: the one tool that brings Python and every package.
if ! command -v uv >/dev/null 2>&1; then
  if [ "${ALPHALATTICE_SKIP_UV_INSTALL:-}" = 1 ]; then
    stop "uv is not installed." "未找到 uv。" \
      "Install uv from https://docs.astral.sh/uv/getting-started/installation/ and run this line again." \
      "请先安装 uv（https://docs.astral.sh/uv/getting-started/installation/），然后重新运行安装命令。"
  fi
  say "uv is not installed. Installing it with uv's official installer (https://docs.astral.sh/uv/)." \
    "未找到 uv，正在通过其官方安装程序安装（https://docs.astral.sh/uv/）。"
  if ! curl -LsSf https://astral.sh/uv/install.sh | sh; then
    stop "uv's installer failed." "uv 安装失败。" \
      "Install uv yourself from https://docs.astral.sh/uv/getting-started/installation/, open a new terminal and run this line again." \
      "请手动安装 uv（https://docs.astral.sh/uv/getting-started/installation/），打开新终端后重新运行安装命令。"
  fi
  PATH="$HOME/.local/bin:$PATH"
  export PATH
  if ! command -v uv >/dev/null 2>&1; then
    stop "uv is installed but cannot be found." "uv 已安装，但当前终端无法找到。" \
      "Open a new terminal and run this line again." \
      "请打开新终端，重新运行安装命令。"
  fi
fi

# 3. A previous AlphaLattice tool: replaced only when it is older than this release.
force=
installed=$(uv tool list 2>/dev/null | sed -n 's/^alphalattice v\([^ ]*\).*/\1/p' | head -n 1)
if [ -n "$installed" ] && [ "$installed" != "$VERSION" ]; then
  older=$(printf '%s\n%s\n' "$installed" "$VERSION" | sort -V | head -n 1)
  if [ "$older" = "$VERSION" ]; then
    stop "A newer AlphaLattice ($installed) is already installed." "本机已安装更高版本（${installed}）。" \
      "Keep it, or remove it with the line below and run the install line again.
    uv tool uninstall alphalattice" \
      "可继续使用该版本；如需更换，请先运行下面这行，再重新运行安装命令。
    uv tool uninstall alphalattice"
  fi
  # Its program is replaced only while nothing runs from it.
  if pgrep -f "$(uv tool dir)/alphalattice/" >/dev/null 2>&1; then
    stop "AlphaLattice $installed is running." "AlphaLattice ${installed} 正在运行。" \
      "Stop it with Ctrl+C in its terminal, or with the line below. Give it up to half a minute to finish, then run the install line again.
    alphalattice --workspace \"<workspace>\" host stop" \
      "请先在其终端中按 Ctrl+C 停止，或运行下面这行；待其完全退出（最长约半分钟）后，重新运行安装命令。
    alphalattice --workspace \"<workspace>\" host stop"
  fi
  force=--force
fi

# 4. The release: PyPI's package with the release's locked requirements and overrides.
say "Installing alphalattice $VERSION with Python 3.14 (this downloads the packages once)." \
  "正在使用 Python 3.14 安装 alphalattice ${VERSION}（软件包仅需下载一次）。"
if ! uv tool install --python 3.14 "alphalattice==$VERSION" \
  --with-requirements "$BASE/alphalattice-runtime-requirements.txt" \
  --overrides "$BASE/alphalattice-runtime-overrides.txt" $force; then
  stop "uv could not install the release." "软件包安装失败。" \
    "Check the network and run this line again. The error above names the step that failed." \
    "请检查网络，然后重新运行安装命令。失败原因见上方信息。"
fi

# 5. The tool's folder on PATH, as uv puts it.
if [ "${ALPHALATTICE_SKIP_PATH_UPDATE:-}" != 1 ]; then
  say "Adding the tool folder to your PATH for new terminals (uv tool update-shell)." \
    "正在将程序目录加入 PATH（uv tool update-shell），在新终端中生效。"
  if ! uv tool update-shell; then
    stop "uv could not update PATH." "未能更新 PATH。" \
      "Run the line below, then open a new terminal.
    uv tool update-shell" \
      "请运行下面这行，然后打开新终端。
    uv tool update-shell"
  fi
fi

# 6. The installed command answers with the release version.
bin=$(uv tool dir --bin)
if ! answer=$("$bin/alphalattice" --version) || [ "$answer" != "alphalattice $VERSION" ]; then
  stop "The installed command did not answer with the release version." "安装后的程序未返回预期版本。" \
    "Run this line again; if it still fails, open an issue at https://github.com/xinglin-li/alphalattice/issues." \
    "请重新运行安装命令；如仍失败，请在 https://github.com/xinglin-li/alphalattice/issues 反馈。"
fi

printf '\n'
say "Installed: $answer" "已安装：$answer"
say "Open a new, empty folder in a new terminal and run:" "请在新终端中进入一个新的空文件夹，运行："
printf '    alphalattice serve\n'
say "It starts AlphaLattice in that folder and opens the Workbench. Ctrl+C stops it." \
  "该命令在此文件夹中启动 AlphaLattice 并打开工作台，按 Ctrl+C 停止。"
say "To remove it, run the line below. Your folders stay where they are." \
  "如需卸载，请运行下面这行。工作区与数据文件夹不受影响。"
printf '    uv tool uninstall alphalattice\n'
}

main
