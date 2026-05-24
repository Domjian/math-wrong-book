#!/bin/bash
# 一键构建错题本 APK
# 需要安装 JDK 17+ 和 Android SDK

set -e

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
cd "$SCRIPT_DIR"

echo "📦 开始构建错题本 APK..."
echo "═══════════════════════════"

# 检查 Java
if ! command -v java &> /dev/null; then
    echo "❌ 未找到 Java，请安装 JDK 17+"
    echo "   Ubuntu: sudo apt install openjdk-17-jdk"
    echo "   macOS:  brew install openjdk@17"
    exit 1
fi
echo "✅ Java: $(java -version 2>&1 | head -1)"

# 检查 ANDROID_HOME
if [ -z "$ANDROID_HOME" ]; then
    echo "⚠️  未设置 ANDROID_HOME 环境变量"
    echo "   尝试使用默认路径..."
    export ANDROID_HOME=$HOME/Android/Sdk
fi

# 生成 Gradle Wrapper（如果没有）
if [ ! -f "gradlew" ]; then
    echo "🔧 生成 Gradle Wrapper..."
    gradle wrapper --gradle-version 8.5
fi

chmod +x gradlew

# 构建 APK
echo "🔨 构建中..."
./gradlew assembleDebug

APK_PATH="app/build/outputs/apk/debug/app-debug.apk"
if [ -f "$APK_PATH" ]; then
    SIZE=$(ls -lh "$APK_PATH" | awk '{print $5}')
    echo "═══════════════════════════"
    echo "✅ 构建成功！"
    echo "📱 APK 位置: $SCRIPT_DIR/$APK_PATH"
    echo "📦 大小: $SIZE"
    echo ""
    echo "安装到手机："
    echo "  adb install $APK_PATH"
else
    echo "❌ 构建失败，请检查错误信息"
    exit 1
fi