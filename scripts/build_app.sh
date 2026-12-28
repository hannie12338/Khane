#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
APP_NAME="방사선사 채용 트래커.app"
DEST="$HOME/Desktop/$APP_NAME"
MAKE_ZIP=""
REMOTE_HOST=""
while [ $# -gt 0 ]; do
  case "$1" in
    --zip)
      MAKE_ZIP="${2:-$HOME/Desktop/방사선사_채용_트래커.app.zip}"
      [ "${2:-}" != "" ] && [[ "${2:-}" != --* ]] && shift
      ;;
    --to)
      REMOTE_HOST="${2:-}"
      [ -z "$REMOTE_HOST" ] && { echo "사용법: bash scripts/build_app.sh --to user@macbook.local"; exit 1; }
      shift
      ;;
    *)
      DEST="$1"
      ;;
  esac
  shift
done
trap 'echo "맥 앱 빌드 실패"; osascript -e "display notification \"위 터미널 기록을 확인해 주세요\" with title \"트래커 맥 앱 빌드 실패\"" >/dev/null 2>&1 || true' ERR
MACOS_DIR="$DEST/Contents/MacOS"
RES_DIR="$DEST/Contents/Resources"

mkdir -p "$MACOS_DIR" "$RES_DIR"

echo "Compiling native Swift Cocoa app..."
swiftc -O -target "$(uname -m)-apple-macos12.0" "$ROOT/src/native/AppMain.swift" -framework Cocoa -framework WebKit -o "$MACOS_DIR/RadTrackerApp"

if [ -f "$ROOT/assets/app_icon_1024.png" ] && [ ! -f "$RES_DIR/AppIcon.icns" ]; then
  ICONSET="$(mktemp -d)/AppIcon.iconset"
  mkdir -p "$ICONSET"
  for sz in 16 32 64 128 256 512; do
    sips -z "$sz" "$sz" "$ROOT/assets/app_icon_1024.png" --out "$ICONSET/icon_${sz}x${sz}.png" >/dev/null
    sz2=$((sz * 2))
    sips -z "$sz2" "$sz2" "$ROOT/assets/app_icon_1024.png" --out "$ICONSET/icon_${sz}x${sz}@2x.png" >/dev/null
  done
  iconutil -c icns "$ICONSET" -o "$RES_DIR/AppIcon.icns"
fi

cat > "$DEST/Contents/Info.plist" <<'PLIST'
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>CFBundleName</key><string>방사선사 채용 트래커</string>
  <key>CFBundleDisplayName</key><string>방사선사 채용 트래커</string>
  <key>CFBundleIdentifier</key><string>com.radtracker.desktop</string>
  <key>CFBundleVersion</key><string>2.0</string>
  <key>CFBundleShortVersionString</key><string>2.0</string>
  <key>CFBundleExecutable</key><string>RadTrackerApp</string>
  <key>CFBundleIconFile</key><string>AppIcon</string>
  <key>CFBundlePackageType</key><string>APPL</string>
  <key>LSMinimumSystemVersion</key><string>12.0</string>
  <key>NSHighResolutionCapable</key><true/>
  <key>NSAppTransportSecurity</key>
  <dict><key>NSAllowsLocalNetworking</key><true/></dict>
</dict>
</plist>
PLIST

xattr -cr "$DEST" 2>/dev/null || true
codesign --force --deep --sign - "$DEST"
echo "Installed: $DEST"

if [ -n "$MAKE_ZIP" ]; then
  rm -f "$MAKE_ZIP"
  ditto -c -k --sequesterRsrc --keepParent "$DEST" "$MAKE_ZIP"
  echo "Packaged zip: $MAKE_ZIP"
fi

if [ -n "$REMOTE_HOST" ]; then
  echo "Copying app to $REMOTE_HOST:~/Desktop/$APP_NAME ..."
  rsync -az --delete "$DEST/" "$REMOTE_HOST:~/Desktop/$APP_NAME/"
  ssh "$REMOTE_HOST" "xattr -cr \"\$HOME/Desktop/$APP_NAME\" 2>/dev/null || true"
  echo "Deployed to $REMOTE_HOST:~/Desktop/$APP_NAME"
fi
