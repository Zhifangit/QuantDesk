# QuantDesk Android 壳（apk-shell）

一个**通用的 WebView 壳**：把 QuantDesk 网页版包装成安卓 App，全屏运行、独立图标。

> **本分支只提供"壳"，不含任何线上链接、鉴权参数或签名密钥。**
> 部署者需要填入**自己部署的 QuantDesk 后端地址**，自行构建与签名。

## 特性

- 全屏 WebView，隐藏地址栏，像原生 App。
- **运行时配置地址**：首次打开弹出输入框填写你的线上链接，存本地；长按页面可随时改。
- 保留网页版的双指缩放（页面自带 `zoom.js`）、主题、本地存储。
- Cookie 持久化：若你的后端靠 query 参数（如 `sharecode`）鉴权并种 cookie，App 内导航会保留。
- 返回键：页面内可回退，最外层退出。
- 构建脚本纯手工（aapt2/d8/apksigner），**不联网、不依赖 Gradle**。

## 一、准备 Android SDK

需要 `platforms/android-34` 和 `build-tools/34.0.0`。用 sdkmanager 安装：

```bash
sdkmanager "platforms;android-34" "build-tools;34.0.0"
```

设置环境变量：`export ANDROID_HOME=/path/to/sdk`

## 二、准备你自己的签名密钥

```bash
keytool -genkeypair -v -keystore my.jks -alias quantdesk \
  -keyalg RSA -keysize 2048 -validity 10000 \
  -storepass YOUR_PASS -keypass YOUR_PASS \
  -dname "CN=YourName, O=Personal, C=CN"
```

> 密钥请妥善保管，**不要提交到仓库**（`.gitignore` 已排除 `*.jks`）。

## 三、构建

```bash
ANDROID_HOME=/path/to/sdk KS=/path/to/my.jks KS_ALIAS=quantdesk \
KS_PASS=YOUR_PASS KEY_PASS=YOUR_PASS bash tools/build.sh
```

产出：`dist/QuantDesk-shell.apk`（已 zipalign + v1/v2 签名）。

## 四、安装与使用

1. 把 `dist/QuantDesk-shell.apk` 传到手机，允许"安装未知来源"后安装。
2. 首次打开，输入你自己的 QuantDesk 线上地址，例如：
   ```
   https://your-domain.example/?sharecode=你的分享码
   ```
   如果你的部署不需要鉴权参数，直接填根地址即可。
3. 点「打开」，App 全屏加载你的看板。之后启动直接用保存的地址。
4. 需要换地址：长按页面 → 重新输入 → 打开。

## 常见问题

- **白屏**：确认地址能在手机浏览器正常打开；若后端需要鉴权，确保链接里带了正确参数。
- **证书错误**：若你的后端用自签证书，WebView 会拒绝；请配置有效 HTTPS 证书。
- **缩放不生效**：页面需包含项目自带的 `zoom.js`；壳已关闭原生缩放以免冲突。
- **想改 App 名称/图标**：改 `app/src/main/res/values/strings.xml` 和 `res/mipmap-*/ic_launcher.png`。

## 目录结构

```
android-shell/
├── app/src/main/
│   ├── AndroidManifest.xml
│   ├── java/com/quantdesk/app/MainActivity.java   # 运行时配置 URL 的核心逻辑
│   └── res/                                       # 图标 + 主题 + 名称
├── tools/build.sh                                 # 构建脚本
└── README.md
```

本壳与 QuantDesk 主程序完全解耦：主程序部署在任意地址，壳只负责展示。二者版本可独立演进。
