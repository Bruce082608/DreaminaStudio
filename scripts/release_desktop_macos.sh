#!/usr/bin/env bash
set -euo pipefail

VERSION_CODE=2
VERSION_NAME="1.1.0"
MIN_SUPPORTED_VERSION_CODE=0
FORCE_UPDATE=false
RELEASE_NOTES=$'- 新增 macOS 通用版桌面客户端（Apple Silicon & Intel 原生支持）\n- 支持应用内静默热更新、自动检查新版本与本地文件直存\n- 还原极简桌面工作室体验，并与 Web / Windows / Android 实时同步'
SKIP_WEB_BUILD=false
SKIP_PUBLIC_COPY=false
UPLOAD=false
SERVER_URL="https://dreaminastudio.xyz"
API_PREFIX="/api"
ADMIN_TOKEN="${DREAMINA_ADMIN_TOKEN:-}"
RELEASE_TOKEN="${DREAMINA_RELEASE_UPLOAD_TOKEN:-}"

while [[ $# -gt 0 ]]; do
  case "$1" in
    --version-code) VERSION_CODE="$2"; shift 2 ;;
    --version-name) VERSION_NAME="$2"; shift 2 ;;
    --min-supported-version-code) MIN_SUPPORTED_VERSION_CODE="$2"; shift 2 ;;
    --force-update) FORCE_UPDATE=true; shift ;;
    --release-notes) RELEASE_NOTES="$2"; shift 2 ;;
    --skip-web-build) SKIP_WEB_BUILD=true; shift ;;
    --skip-public-copy) SKIP_PUBLIC_COPY=true; shift ;;
    --upload) UPLOAD=true; shift ;;
    --server-url) SERVER_URL="$2"; shift 2 ;;
    --api-prefix) API_PREFIX="$2"; shift 2 ;;
    --admin-token) ADMIN_TOKEN="$2"; shift 2 ;;
    --release-token) RELEASE_TOKEN="$2"; shift 2 ;;
    *)
      echo "Unknown option: $1" >&2
      exit 1
      ;;
  esac
done

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
MACOS_DIR="$REPO_ROOT/desktop/macos"
SRC_DIR="$MACOS_DIR/src"
BUILD_DIR="$MACOS_DIR/build"
DIST_OUT_DIR="$MACOS_DIR/dist"
APP_NAME="Dreamina Studio.app"
BIN_NAME="DreaminaStudio"
APP_BUNDLE="$BUILD_DIR/$APP_NAME"

mkdir -p "$BUILD_DIR" "$DIST_OUT_DIR"

if [[ "$(uname -s)" != "Darwin" ]]; then
  echo "ERROR: scripts/release_desktop_macos.sh must run on macOS (Darwin)." >&2
  exit 1
fi

cd "$REPO_ROOT"

echo "==> [1/6] 生成 macOS 应用图标 (AppIcon.icns)..."
ICONSET_DIR="$BUILD_DIR/AppIcon.iconset"
ICNS_PATH="$BUILD_DIR/AppIcon.icns"
rm -rf "$ICONSET_DIR" "$ICNS_PATH"
python3 "$REPO_ROOT/scripts/generate_desktop_icon.py" --macos-iconset "$ICONSET_DIR"
iconutil -c icns "$ICONSET_DIR" -o "$ICNS_PATH"

if [[ "$SKIP_WEB_BUILD" != "true" ]]; then
  echo "==> [2/6] 构建最新前端资源 (npm run build)..."
  npm run build
else
  echo "==> [2/6] 跳过前端重新构建，复用现有 dist/"
fi

WEB_DIST_DIR="$REPO_ROOT/dist"
if [[ ! -f "$WEB_DIST_DIR/index.html" ]]; then
  echo "ERROR: 未找到 dist/index.html，请先构建前端。" >&2
  exit 1
fi

echo "==> [3/6] 准备嵌入式前端资源..."
BUNDLED_WEB_DIR="$BUILD_DIR/web-dist"
rm -rf "$BUNDLED_WEB_DIR"
mkdir -p "$BUNDLED_WEB_DIR"
rsync -a \
  --exclude 'downloads/' \
  --exclude '*.map' \
  --exclude 'assets/auth-wallpaper-*.mp4' \
  "$WEB_DIST_DIR/" "$BUNDLED_WEB_DIR/"

SAFE_VER_ESC="$(printf '%s' "$VERSION_NAME" | sed 's/\\/\\\\/g; s/"/\\"/g')"
BUILD_VER_SWIFT="$BUILD_DIR/BuildVersion.swift"
cat > "$BUILD_VER_SWIFT" <<EOF
enum BuildVersion {
    static let versionName = "$SAFE_VER_ESC"
    static let versionCode = $VERSION_CODE
}
EOF

echo "==> [4/6] 编译 macOS Universal 原生二进制 (arm64 + x86_64)..."
SWIFT_FILES=(
  "$SRC_DIR/ConfigStore.swift"
  "$SRC_DIR/OtaManager.swift"
  "$SRC_DIR/UpdateManager.swift"
  "$SRC_DIR/LocalProxyServer.swift"
  "$SRC_DIR/AppDelegate.swift"
  "$SRC_DIR/main.swift"
  "$BUILD_VER_SWIFT"
)
SDK_PATH="$(xcrun --show-sdk-path)"
ARM_BIN="$BUILD_DIR/${BIN_NAME}-arm64"
X64_BIN="$BUILD_DIR/${BIN_NAME}-x86_64"
UNI_BIN="$BUILD_DIR/${BIN_NAME}"

swiftc -swift-version 5 -O -sdk "$SDK_PATH" -target arm64-apple-macosx12.0 "${SWIFT_FILES[@]}" -o "$ARM_BIN"
swiftc -swift-version 5 -O -sdk "$SDK_PATH" -target x86_64-apple-macosx12.0 "${SWIFT_FILES[@]}" -o "$X64_BIN"
lipo -create "$ARM_BIN" "$X64_BIN" -output "$UNI_BIN"
chmod +x "$UNI_BIN"

echo "==> [5/6] 组装 $APP_NAME 并签名..."
rm -rf "$APP_BUNDLE"
mkdir -p "$APP_BUNDLE/Contents/MacOS" "$APP_BUNDLE/Contents/Resources"
cp "$UNI_BIN" "$APP_BUNDLE/Contents/MacOS/$BIN_NAME"
cp "$ICNS_PATH" "$APP_BUNDLE/Contents/Resources/AppIcon.icns"
cp -R "$BUNDLED_WEB_DIR" "$APP_BUNDLE/Contents/Resources/web-dist"

cat > "$APP_BUNDLE/Contents/Info.plist" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>CFBundleDevelopmentRegion</key>
  <string>zh_CN</string>
  <key>CFBundleDisplayName</key>
  <string>Dreamina Studio</string>
  <key>CFBundleExecutable</key>
  <string>$BIN_NAME</string>
  <key>CFBundleIconFile</key>
  <string>AppIcon</string>
  <key>CFBundleIdentifier</key>
  <string>xyz.dreaminastudio.desktop</string>
  <key>CFBundleInfoDictionaryVersion</key>
  <string>6.0</string>
  <key>CFBundleName</key>
  <string>Dreamina Studio</string>
  <key>CFBundlePackageType</key>
  <string>APPL</string>
  <key>CFBundleShortVersionString</key>
  <string>$SAFE_VER_ESC</string>
  <key>CFBundleVersion</key>
  <string>$VERSION_CODE</string>
  <key>LSMinimumSystemVersion</key>
  <string>12.0</string>
  <key>NSHighResolutionCapable</key>
  <true/>
  <key>NSAppTransportSecurity</key>
  <dict>
    <key>NSAllowsArbitraryLoads</key>
    <true/>
  </dict>
</dict>
</plist>
EOF

SIGN_IDENTITY="${APPLE_SIGN_IDENTITY:--}"
codesign --force --deep --sign "$SIGN_IDENTITY" "$APP_BUNDLE"

echo "==> [6/6] 生成 Universal .dmg 安装映像..."
SAFE_VER_TOKEN="$(printf '%s' "$VERSION_NAME" | sed -E 's/[^A-Za-z0-9._-]+/-/g; s/^[.-]+//; s/[.-]+$//')"
if [[ -z "$SAFE_VER_TOKEN" ]]; then
  SAFE_VER_TOKEN="1.0.0"
fi
DMG_NAME="DreaminaStudio-v${SAFE_VER_TOKEN}-macos-universal.dmg"
DMG_PATH="$DIST_OUT_DIR/$DMG_NAME"
DMG_STAGE="$BUILD_DIR/dmg-stage"
rm -rf "$DMG_STAGE" "$DMG_PATH"
mkdir -p "$DMG_STAGE"
cp -R "$APP_BUNDLE" "$DMG_STAGE/"
ln -s /Applications "$DMG_STAGE/Applications"

hdiutil create -volname "Dreamina Studio" -srcfolder "$DMG_STAGE" -ov -format UDZO "$DMG_PATH" >/dev/null

FILE_SIZE="$(stat -f%z "$DMG_PATH")"
SHA256_HEX="$(shasum -a 256 "$DMG_PATH" | awk '{print $1}')"
NOW_UNIX="$(date +%s)"

if [[ "$SKIP_PUBLIC_COPY" != "true" ]]; then
  PUBLIC_DOWNLOADS="$REPO_ROOT/public/downloads"
  mkdir -p "$PUBLIC_DOWNLOADS"
  rm -f "$PUBLIC_DOWNLOADS"/DreaminaStudio-*-macos-*.dmg
  cp -f "$DMG_PATH" "$PUBLIC_DOWNLOADS/$DMG_NAME"

  python3 - "$PUBLIC_DOWNLOADS/desktop-macos-manifest.json" "$VERSION_CODE" "$VERSION_NAME" "$DMG_NAME" "$FILE_SIZE" "$SHA256_HEX" "$RELEASE_NOTES" "$NOW_UNIX" <<'PY'
import json, sys
out_path, ver_code, ver_name, file_name, file_size, sha256, notes, pub_at = sys.argv[1:9]
payload = {
    "versionCode": int(ver_code),
    "versionName": ver_name,
    "fileName": file_name,
    "fileSize": int(file_size),
    "sha256": sha256,
    "releaseNotes": notes,
    "downloadUrl": f"/downloads/{file_name}",
    "platform": "macos",
    "arch": "universal",
    "publishedAt": int(pub_at),
}
with open(out_path, "w", encoding="utf-8") as fh:
    json.dump(payload, fh, ensure_ascii=False, indent=4)
PY
fi

echo ""
echo "macOS 桌面端 .dmg 构建完成："
echo "  映像路径 : $DMG_PATH"
echo "  版本信息 : v$VERSION_NAME (Build $VERSION_CODE)"
echo "  文件大小 : $FILE_SIZE bytes"
echo "  SHA-256  : $SHA256_HEX"

if [[ "$UPLOAD" == "true" ]]; then
  BASE_URL="${SERVER_URL%/}"
  PREFIX="${API_PREFIX%/}"
  ENDPOINT="${BASE_URL}${PREFIX}/admin/app-releases/desktop/macos"
  echo "==> 上传并发布 macOS 桌面版到 $ENDPOINT ..."

  if [[ -n "$RELEASE_TOKEN" ]]; then
    AUTH_HEADER="X-Release-Token: $RELEASE_TOKEN"
  elif [[ -n "$ADMIN_TOKEN" ]]; then
    AUTH_HEADER="Authorization: Bearer $ADMIN_TOKEN"
  else
    echo "ERROR: 启用 --upload 时请传入 --admin-token / --release-token 或设置环境变量。" >&2
    exit 1
  fi

  curl --fail-with-body -sS -X POST \
    -H "$AUTH_HEADER" \
    -F "versionCode=$VERSION_CODE" \
    -F "versionName=$VERSION_NAME" \
    -F "minSupportedVersionCode=$MIN_SUPPORTED_VERSION_CODE" \
    -F "forceUpdate=$FORCE_UPDATE" \
    -F "arch=universal" \
    -F "releaseNotes=$RELEASE_NOTES" \
    -F "dmg=@${DMG_PATH};type=application/x-apple-diskimage" \
    "$ENDPOINT"
fi
