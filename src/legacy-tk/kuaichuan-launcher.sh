#!/bin/bash
# 快传 · 启动器
# 从候选解释器里挑一个带 tkinter 的，优先 Tk 版本高的（8.6+ 才支持 Retina）。
# 供「启动快传.command」和「快传.app」共用。

set -u

SCRIPT="$0"
while [ -L "$SCRIPT" ]; do
    LINK="$(readlink "$SCRIPT")"
    case "$LINK" in
        /*) SCRIPT="$LINK" ;;
        *) SCRIPT="$(dirname -- "$SCRIPT")/$LINK" ;;
    esac
done
HERE="$(cd -- "$(dirname -- "$SCRIPT")" && pwd -P)"
GUI="${KC_GUI:-$HERE/kuaichuan-gui.py}"
if [ ! -f "$GUI" ]; then
    osascript -e 'display dialog "找不到 kuaichuan-gui.py，请把它放在启动器旁边。" buttons {"好"} default button 1 with icon caution' >/dev/null 2>&1
    exit 1
fi

CANDIDATES=()
[ -n "${KC_PYTHON:-}" ] && CANDIDATES+=("$KC_PYTHON")
CANDIDATES+=(
    /opt/homebrew/bin/python3.15
    /opt/homebrew/bin/python3.14
    /opt/homebrew/bin/python3.13
    /opt/homebrew/bin/python3.12
    /opt/homebrew/bin/python3
    /usr/local/bin/python3.13
    /usr/local/bin/python3.12
    /usr/local/bin/python3
)
# WorkBuddy 自带的解释器带 Tk 9.0，作为次优选择
for p in "$HOME"/.workbuddy/binaries/python/versions/*/bin/python3; do
    [ -x "$p" ] && CANDIDATES+=("$p")
done
CANDIDATES+=(/usr/bin/python3)

BEST=""
BEST_TK=0
for PY in "${CANDIDATES[@]}"; do
    [ -n "$PY" ] || continue
    [ -x "$PY" ] || continue
    TK=$("$PY" -c 'import tkinter; print(int(tkinter.TkVersion * 10))' 2>/dev/null)
    [ -n "${TK:-}" ] || continue
    if [ "$TK" -gt "$BEST_TK" ]; then
        BEST="$PY"
        BEST_TK="$TK"
    fi
done

if [ -z "$BEST" ] || [ "$BEST_TK" -lt 86 ]; then
    osascript -e 'display dialog "没有找到 Tk 8.6 或更高版本的 Python。

任选一种装法：
  brew install python-tk@3.15      （推荐）
  或安装 python.org 的官方包

系统自带的 Tk 8.5 已弃用，界面会卡死，因此不再使用。" buttons {"好"} default button 1 with icon caution' >/dev/null 2>&1
    exit 1
fi

export TK_SILENCE_DEPRECATION=1
exec "$BEST" "$GUI" "$@"
