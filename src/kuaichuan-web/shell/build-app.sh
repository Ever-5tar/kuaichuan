#!/bin/bash
# 构建自带后端与网页资源的 macOS 应用；默认只写入项目 build 目录。
set -euo pipefail
HERE="$(cd -- "$(dirname -- "$0")" && pwd -P)"
SOURCE="$(cd "$HERE/../.." && pwd -P)"
PROJECT="$(cd "$SOURCE/.." && pwd -P)"
APP="${1:-$PROJECT/build/快传.app}"
mkdir -p "$APP/Contents/MacOS" "$APP/Contents/Resources/backend/kuaichuan-web"
xcrun swiftc -O -swift-version 5 -module-cache-path "$PROJECT/build/swift-module-cache" \
    "$HERE/main.swift" -o "$APP/Contents/MacOS/kuaichuan"
cp "$HERE/Info.plist" "$APP/Contents/Info.plist"
cp "$HERE/app.icns" "$APP/Contents/Resources/app.icns"
cp "$SOURCE/kuaichuan-server.py" "$SOURCE/kuaichuan-mac.py" "$APP/Contents/Resources/backend/"
cp "$SOURCE/kuaichuan-web/"{index.html,styles.css,app.js,native.js} "$APP/Contents/Resources/backend/kuaichuan-web/"
codesign --force --deep --sign - "$APP"
codesign --verify --deep --strict "$APP"
echo "已构建：$APP"
