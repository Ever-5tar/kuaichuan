#!/bin/bash
# macOS 13+ / Apple Silicon。只复用已校验的 Python 运行时。
set -euo pipefail
HERE="$(cd -- "$(dirname -- "$0")" && pwd -P)"
SOURCE="$(cd "$HERE/../.." && pwd -P)"
PROJECT="$(cd "$SOURCE/.." && pwd -P)"
BUILD="$PROJECT/build"
APP="${1:-$BUILD/快传.app}"
mkdir -p "$BUILD" "$APP/Contents/MacOS" "$APP/Contents/Resources/backend/kuaichuan-web"
BASE=KuaiChuan-2.0.1-macOS-arm64.dmg
DIGEST=0c6dd991343a0c7115c95203159fcb500858b203fee6b99200f9a7069e9a8196
if [[ ! -f "$BUILD/$BASE" ]]; then
    curl -fL --retry 3 "https://github.com/Ever-5tar/kuaichuan/releases/download/v2.0.1/$BASE" -o "$BUILD/$BASE.partial"
    mv "$BUILD/$BASE.partial" "$BUILD/$BASE"
fi
(cd "$BUILD" && echo "$DIGEST  $BASE" | shasum -a 256 -c -)
MOUNT="$(mktemp -d "$BUILD/runtime.XXXXXXXX")"
hdiutil attach -quiet -readonly -nobrowse -mountpoint "$MOUNT" "$BUILD/$BASE"
trap 'hdiutil detach -quiet "$MOUNT"' EXIT
ditto --noextattr --noqtn "$MOUNT/快传.app/Contents/Resources/runtime" "$APP/Contents/Resources/runtime"
hdiutil detach -quiet "$MOUNT"
trap - EXIT

xcrun swiftc -O -swift-version 5 -target arm64-apple-macosx13.0 -module-cache-path "$BUILD/swift-module-cache" \
    "$HERE/main.swift" -o "$APP/Contents/MacOS/kuaichuan"
cp "$HERE/Info.plist" "$APP/Contents/Info.plist"
cp "$HERE/app.icns" "$APP/Contents/Resources/app.icns"
cp "$SOURCE/kuaichuan-server.py" "$SOURCE/kuaichuan-mac.py" "$APP/Contents/Resources/backend/"
cp "$SOURCE/kuaichuan-web/"{index.html,styles.css,app.js,native.js} "$APP/Contents/Resources/backend/kuaichuan-web/"
xattr -d com.apple.FinderInfo "$APP" 2>/dev/null || true
codesign --force --deep --sign - "$APP"
codesign --verify --deep --strict "$APP"
"$APP/Contents/Resources/runtime/bin/python3.12" -I -B "$PROJECT/tests/check_bundle.py" "$APP"
echo "已构建：$APP"
