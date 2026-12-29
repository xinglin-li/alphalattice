#!/bin/sh
# AlphaLattice installer for macOS (Apple silicon, macOS 14 or later) and Linux.
#   curl -LsSf https://alphalattice.dev/install.sh | sh
# Trial switches, read from the environment:
#   ALPHALATTICE_SKIP_UV_INSTALL=1  refuse with a message instead of installing uv
#   ALPHALATTICE_SKIP_PATH_UPDATE=1 do not run `uv tool update-shell`
# The version is written by the release cut and matches the release's files.
set -eu
# A name before a Chinese character stands in braces: macOS's sh reads the character's bytes into the name.

VERSION=0.3.3
BASE=https://github.com/xinglin-li/alphalattice/releases/download/v$VERSION

case "${LC_ALL:-${LC_MESSAGES:-${LANG:-}}}" in
  zh*) CHINESE=1 ;;
  *) CHINESE=0 ;;
esac

say() {
  printf '%s\n' "$1"
  if [ "$CHINESE" = 1 ] && [ -n "${2:-}" ]; then printf '%s\n' "$2"; fi
}

stop() {
  printf '\nAlphaLattice was not installed. %s\n' "$1" >&2
  if [ "$CHINESE" = 1 ] && [ -n "${2:-}" ]; then printf '%s\n' "$2" >&2; fi
  printf '%s\n' "$3" >&2
  exit 1
}

say "Installing AlphaLattice $VERSION for this account." "为这个账户安装 AlphaLattice ${VERSION}。"

# 1. Mac and Linux: the platform the release is built for.
case "$(uname -s)" in
  Darwin)
    if [ "$(uname -m)" != arm64 ]; then
      stop "An Intel Mac cannot install AlphaLattice." "Intel 版 Mac 无法安装 AlphaLattice。" \
        "Use a Mac with Apple silicon, or see https://alphalattice.dev/docs/guide/handbook/install/."
    fi
    major=$(sw_vers -productVersion | cut -d. -f1)
    if [ "$major" -lt 14 ]; then
      stop "AlphaLattice needs macOS 14 or later." "AlphaLattice 需要 macOS 14 或更高版本。" \
        "Update macOS in System Settings, then run this line again."
    fi
    ;;
  Linux) ;;
  *)
    stop "This system is not supported by this installer." "这个系统不受此安装程序支持。" \
      "On Windows, use the PowerShell line on the install page."
    ;;
esac

# 2. uv: the one tool that brings Python and every package.
if ! command -v uv >/dev/null 2>&1; then
  if [ "${ALPHALATTICE_SKIP_UV_INSTALL:-}" = 1 ]; then
    stop "uv is not installed." "没有找到 uv。" \
      "Install uv from https://docs.astral.sh/uv/getting-started/installation/ and run this line again."
  fi
  say "uv is not installed. Installing it with uv's official installer (https://docs.astral.sh/uv/)." \
    "没有找到 uv，正在用它的官方安装程序安装（https://docs.astral.sh/uv/）。"
  if ! curl -LsSf https://astral.sh/uv/install.sh | sh; then
    stop "uv's installer failed." "uv 的安装程序失败。" \
      "Install uv yourself from https://docs.astral.sh/uv/getting-started/installation/, open a new terminal and run this line again."
  fi
  PATH="$HOME/.local/bin:$PATH"
  export PATH
  if ! command -v uv >/dev/null 2>&1; then
    stop "uv is installed but cannot be found." "uv 已安装，但找不到它。" \
      "Open a new terminal and run this line again."
  fi
fi

# 3. A previous AlphaLattice tool: replaced only when it is older than this release.
force=
installed=$(uv tool list 2>/dev/null | sed -n 's/^alphalattice v\([^ ]*\).*/\1/p' | head -n 1)
if [ -n "$installed" ] && [ "$installed" != "$VERSION" ]; then
  older=$(printf '%s\n%s\n' "$installed" "$VERSION" | sort -V | head -n 1)
  if [ "$older" = "$VERSION" ]; then
    stop "A newer AlphaLattice ($installed) is already installed." "这台电脑上已有更新的 AlphaLattice（${installed}）。" \
      "Keep it, or remove it with 'uv tool uninstall alphalattice' and run this line again."
  fi
  force=--force
fi

# 4. The release: PyPI's package with the release's locked requirements and overrides.
say "Installing alphalattice $VERSION with Python 3.14 (this downloads the packages once)." \
  "正在用 Python 3.14 安装 alphalattice ${VERSION}（包只下载这一次）。"
if ! uv tool install --python 3.14 "alphalattice==$VERSION" \
  --with-requirements "$BASE/alphalattice-runtime-requirements.txt" \
  --overrides "$BASE/alphalattice-runtime-overrides.txt" $force; then
  stop "uv could not install the release." "uv 无法安装这个版本。" \
    "Stop AlphaLattice if it is running, check the network, and run this line again. The error above names the step that failed."
fi

# 5. The tool's folder on PATH, as uv puts it.
if [ "${ALPHALATTICE_SKIP_PATH_UPDATE:-}" != 1 ]; then
  say "Adding the tool folder to your PATH for new terminals (uv tool update-shell)." \
    "把工具目录加入 PATH，新终端可直接使用（uv tool update-shell）。"
  if ! uv tool update-shell; then
    stop "uv could not update PATH." "uv 无法更新 PATH。" \
      "Run 'uv tool update-shell' yourself, then open a new terminal."
  fi
fi

# 6. The installed command answers with the release version.
bin=$(uv tool dir --bin)
if ! answer=$("$bin/alphalattice" --version) || [ "$answer" != "alphalattice $VERSION" ]; then
  stop "The installed command did not answer with the release version." "安装好的命令没有返回这个版本。" \
    "Run this line again; if it still fails, open an issue at https://github.com/xinglin-li/alphalattice/issues."
fi

printf '\n'
say "Installed: $answer" "已安装：$answer"
say "Open a new, empty folder in a new terminal and run:" "在新终端里打开一个新的空文件夹，然后运行："
printf '    alphalattice serve\n'
say "It starts AlphaLattice in that folder and opens the Workbench. Ctrl+C stops it." \
  "它会在这个文件夹里启动 AlphaLattice 并打开工作台。按 Ctrl+C 停止。"
say "To remove it: uv tool uninstall alphalattice. Your folders stay where they are." \
  "要卸载：运行 uv tool uninstall alphalattice。你的文件夹不会被删除。"
