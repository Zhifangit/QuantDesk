#!/usr/bin/env bash
# QuantDesk WebView 壳 — 手工构建脚本（无需 Gradle / Android Studio）
#
# 用法：
#   1) 设置 ANDROID_HOME 指向你的 Android SDK（需含 platforms/android-34 与 build-tools/34.0.0）
#   2) 准备你自己的签名密钥（首次）：
#        keytool -genkeypair -v -keystore my.jks -alias quantdesk \
#          -keyalg RSA -keysize 2048 -validity 10000 -storepass YOUR_PASS -keypass YOUR_PASS \
#          -dname "CN=QuantDesk, O=Personal, C=CN"
#   3) 运行：
#        ANDROID_HOME=/path/to/sdk KS=/path/to/my.jks KS_ALIAS=quantdesk \
#        KS_PASS=YOUR_PASS KEY_PASS=YOUR_PASS ./tools/build.sh
#
# 产出：dist/QuantDesk-shell.apk （已 zipalign + 签名）
# 注意：本脚本不联网、不拉依赖；签名密钥绝不入库，请自行保管。
set -euo pipefail
cd "$(dirname "$0")/.."

: "${ANDROID_HOME:?请设置 ANDROID_HOME 指向 Android SDK}"
: "${KS:?请设置 KS 指向你的签名密钥 .jks 路径}"
: "${KS_ALIAS:=quantdesk}"
: "${KS_PASS:?请设置 KS_PASS keystore 密码}"
: "${KEY_PASS:=$KS_PASS}"

BT="$ANDROID_HOME/build-tools/34.0.0"
AJ="$ANDROID_HOME/platforms/android-34/android.jar"
[ -f "$AJ" ] || { echo "缺少 $AJ，请用 sdkmanager 安装 platforms;android-34"; exit 1; }
[ -x "$BT/aapt2" ] || { echo "缺少 $BT/aapt2，请安装 build-tools;34.0.0"; exit 1; }

WORK=$(mktemp -d)
trap 'rm -rf "$WORK"' EXIT
mkdir -p "$WORK/gen" "$WORK/classes" "$WORK/dex" "$WORK/out"

echo "[1/6] 编译资源..."
"$BT/aapt2" compile --dir app/src/main/res -o "$WORK/res.zip"

echo "[2/6] 链接资源 + 生成 R.java..."
"$BT/aapt2" link --auto-add-overlay -o "$WORK/base.apk" -I "$AJ" \
  --manifest app/src/main/AndroidManifest.xml -R "$WORK/res.zip" \
  --java "$WORK/gen" --min-sdk-version 21 --target-sdk-version 34 \
  --version-code 1 --version-name 1.0

echo "[3/6] 编译 Java..."
javac -source 8 -target 8 -bootclasspath "$AJ" -d "$WORK/classes" \
  app/src/main/java/com/quantdesk/app/MainActivity.java \
  "$WORK/gen/com/quantdesk/app/R.java" 2>/dev/null

echo "[4/6] 生成 dex..."
"$BT/d8" --lib "$AJ" --min-api 21 --output "$WORK/dex" $(find "$WORK/classes" -name '*.class')

echo "[5/6] 打包 + 对齐..."
( cd "$WORK/dex" && zip -q "$WORK/base.apk" classes.dex )
"$BT/zipalign" -f -p 4 "$WORK/base.apk" "$WORK/aligned.apk"

echo "[6/6] 签名..."
mkdir -p dist
"$BT/apksigner" sign --ks "$KS" --ks-key-alias "$KS_ALIAS" \
  --ks-pass "pass:$KS_PASS" --key-pass "pass:$KEY_PASS" \
  --v1-signing-enabled true --v2-signing-enabled true \
  --out dist/QuantDesk-shell.apk "$WORK/aligned.apk"

"$BT/apksigner" verify dist/QuantDesk-shell.apk
ls -lh dist/QuantDesk-shell.apk
echo "完成：dist/QuantDesk-shell.apk"
