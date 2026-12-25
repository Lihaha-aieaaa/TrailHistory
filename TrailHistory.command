#!/bin/bash
set -eu
cd "$(dirname "$0")"
export PATH="/opt/homebrew/bin:/usr/local/bin:$HOME/.local/bin:$PATH"
store="$HOME/.local/share/trail-history"
T="$HOME/.local/bin/trail-history"
if [ ! -f "$store/settings.json" ]; then
    echo "TrailHistory · 首次使用"
    echo "默认只记录本机选定的源码。不会开通 GitHub 同步或改动模型配置。"
    echo "需要模型会话和提示词时，请先参照 README.md 使用命令行安装。"
    python3 -c 'import sys;sys.exit(sys.version_info < (3,10))' || { echo "需要 Python 3.10 或更高版本"; exit 1; }
    command -v gitleaks >/dev/null || { echo "需要 Gitleaks。可通过 brew install gitleaks 安装。"; exit 1; }
    root=$(osascript -e 'POSIX path of (choose folder with prompt "选择要留档的单个项目")')
    echo "项目目录为 $root"
    echo "逐行输入顶层目录名或文件名，例如 src 或 package-lock.json。直接回车结束选择。"
    args=()
    while IFS= read -r line && [ -n "$line" ]; do
        args+=(--scope "$line")
    done
    [ "${#args[@]}" -gt 0 ] || exit 0
    printf '选中范围 %s\n' "${args[*]}"
    read -r -p "输入 YES 确认并启用本机后台留档，其他输入取消。 " answer
    [ "$answer" = YES ] || exit 0
    python3 -B setup.py install "$root" "${args[@]}"
fi
if [ ! -x "$T" ]; then
    echo "本机历史已保留，重新启用请运行 python3 setup.py restore"
    exit 0
fi
"$T" status
open "$store/latest.html"
