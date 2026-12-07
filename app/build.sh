#!/bin/sh
# Builds build/adb-lazarus.apk with the SDK's own tools (no Gradle). Run it inside an Android SDK
# image, from this folder:
#   docker run --rm -v "$PWD":/app -w /app ghcr.io/cirruslabs/android-sdk:35 sh build.sh
set -eu
PKG_DIR=src/io/github/javier_lopez/adblazarus
BT=$(ls -d "$ANDROID_HOME"/build-tools/* | sort -V | tail -1)
PLAT=$(ls -d "$ANDROID_HOME"/platforms/android-* | sort -V | tail -1)
echo "build-tools: $BT"; echo "platform: $PLAT"
rm -rf build && mkdir -p build/classes build/dex
javac -source 11 -target 11 -Xlint:-options -classpath "$PLAT/android.jar" -d build/classes "$PKG_DIR"/*.java
"$BT/d8" --release --min-api 34 --lib "$PLAT/android.jar" --output build/dex $(find build/classes -name '*.class')
"$BT/aapt2" link --manifest AndroidManifest.xml -I "$PLAT/android.jar" \
  --min-sdk-version 34 --target-sdk-version 35 --version-code 2 --version-name 2.0 -o build/unsigned.apk
(cd build/dex && "$BT/aapt" add ../unsigned.apk classes.dex >/dev/null)
"$BT/zipalign" -f 4 build/unsigned.apk build/aligned.apk
# The signing key is made on the first build and stays out of git (signing.ks). Keep the file: a
# later build signed with the same key installs as an update and keeps the granted permissions,
# while a build signed with another key can only replace the app after an uninstall.
[ -f signing.ks ] || keytool -genkeypair -keystore signing.ks -storepass android -keypass android \
  -alias lazarus -keyalg RSA -keysize 2048 -validity 10000 -dname "CN=adb-lazarus" >/dev/null
"$BT/apksigner" sign --ks signing.ks --ks-pass pass:android --key-pass pass:android \
  --out build/adb-lazarus.apk build/aligned.apk
"$BT/apksigner" verify --print-certs build/adb-lazarus.apk | head -2
"$BT/aapt2" dump badging build/adb-lazarus.apk | grep -E "^(package|launchable-activity|uses-permission)" 
ls -l build/adb-lazarus.apk
