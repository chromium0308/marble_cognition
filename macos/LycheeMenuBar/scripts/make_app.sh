#!/bin/bash
# Wrap the release binary as LycheeMenuBar.app (menu-bar only, no Dock icon).
# Usage: scripts/make_app.sh [output-dir]   (default: .build/app)
# The repo path is baked into the app as LYCHEE_REPO (override at build time: LYCHEE_REPO=/path scripts/make_app.sh).
set -euo pipefail
PKG="$(cd "$(dirname "$0")/.." && pwd)"
REPO="${LYCHEE_REPO:-$(cd "$PKG/../.." && pwd)}"
OUT="${1:-$PKG/.build/app}"
APP="$OUT/LycheeMenuBar.app"

(cd "$PKG" && swift build -c release)
rm -rf "$APP"
mkdir -p "$APP/Contents/MacOS"
cp "$PKG/.build/release/LycheeMenuBar" "$APP/Contents/MacOS/LycheeMenuBar"
cat > "$APP/Contents/Info.plist" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>CFBundleIdentifier</key><string>dev.lychee.menubar</string>
  <key>CFBundleName</key><string>LycheeMenuBar</string>
  <key>CFBundleExecutable</key><string>LycheeMenuBar</string>
  <key>CFBundlePackageType</key><string>APPL</string>
  <key>CFBundleShortVersionString</key><string>0.1.0</string>
  <key>CFBundleVersion</key><string>1</string>
  <key>LSMinimumSystemVersion</key><string>13.0</string>
  <key>LSUIElement</key><true/>
  <key>LSEnvironment</key>
  <dict/>
</dict>
</plist>
PLIST
# plutil takes the value as an argument and escapes it itself (a path with & or < would break a heredoc).
plutil -replace LSEnvironment.LYCHEE_REPO -string "$REPO" "$APP/Contents/Info.plist"
plutil -lint "$APP/Contents/Info.plist"
# ad-hoc sign so macOS will launch it locally
codesign --force --sign - "$APP" >/dev/null 2>&1 || echo "warning: ad-hoc codesign failed"
echo "Built $APP (LYCHEE_REPO=$REPO)"
echo "Run: open \"$APP\""
