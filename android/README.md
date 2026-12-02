# Dreamina Studio Android 客户端

本目录是 Dreamina Studio 的完整 Android Studio 原生工程（基于 Capacitor 9 + 本地 OkHttp 反向代理 + 全面移动端 UI 适配），完整覆盖 Web 端全部 149 个后端接口与所有创作功能。

## 在 Android Studio 中打开并运行

1. 打开 **Android Studio**，选择 **Open**，选中本仓库中的 `android` 目录（`c:\code\DreaminaStudio\android`）。
2. 等待 Gradle Sync 完成（工程已配置 `local.properties` 与 Java 21 / Android SDK）。
3. 选择设备（例如已有的 `Pixel_9` 模拟器，或连接 USB 调试真机），点击顶部 **Run (`Shift+F10`)** 启动应用。

## 前端更新同步到 Android

修改 `src/` 中的前端代码或样式后，在仓库根目录执行：

```powershell
npm run android:sync
```

该命令会自动执行 `vite build` 并将构建产物同步到 `android/app/src/main/assets/public`。

重新生成自适应启动图标与启动页（基于 `public/icons/`）：

```powershell
npm run android:icons
```

命令行直接编译 Debug APK：

```powershell
$env:JAVA_HOME = "C:\Program Files\Android\Android Studio\jbr"
$env:ANDROID_HOME = "$env:LOCALAPPDATA\Android\Sdk"
Set-Location android
.\gradlew.bat :app:assembleDebug
```

输出路径：`android/app/build/outputs/apk/debug/app-debug.apk`。

## 后端服务器切换（免跨域）

Android 端内置了仅绑定 `127.0.0.1:41937` 的轻量级 OkHttp 反向代理（`LocalProxyServer.java`），支持流式 SSE、AI 导演流式输出、200MB 参考素材分块上传与视频 Range 拖拽播放，并避免一切跨域问题：

- **默认**：线上服务器 `https://dreaminastudio.xyz`（自动走 `/api` 前缀）。
- **本地开发联调**：在登录页右上角/底部点「服务器」，或登录后在「个人中心 → 客户端与服务器」中，一键切换到：
  - `http://10.0.2.2:8000`（Android 模拟器访问本机 `uvicorn`）
  - 或输入同一局域网内开发机 IP（如 `http://192.168.1.100:8000`），点「测试连接」自动识别接口路径。

## 已集成的 Android 原生能力

- **沉浸式状态栏 / 导航栏**：自动跟随 Dreamina 浅色（`#f6f6f4`）/ 深色（`#171716`）主题切换与系统安全区适配。
- **物理/手势返回键栈**：按优先级依次退出全屏视频 → 关闭大图预览 / 底部弹层 / 弹窗 → 关闭找灵感 / 资产库 / AI 导演 → 返回创作页 → 双击退出应用。
- **原生全屏视频播放**：支持 `<video>` 原生全屏横竖屏切换。
- **原生保存到相册 / 下载目录**：单视频/单图由 OkHttp 直接流式写入系统 MediaStore（`Movies/Dreamina Studio`、`Pictures/Dreamina Studio`），多文件 ZIP 写入 `Download/Dreamina Studio`。
- **原生系统分享 & 外部链接**：通过 `FileProvider` 调起系统分享菜单，外部链接（充值页、B 站/抖音原链接等）自动通过 Chrome Custom Tabs 打开。
- **软键盘避让**：软键盘弹起时自动隐藏底部导航栏并释放视口空间，便于在创作台、AI 导演、登录页和个人中心舒适输入。
- **应用内自动检查与安装更新**：启动时静默检测最新 Android 版本，也支持在「个人中心 → 客户端与服务器」手动检查更新；支持实时进度条下载、SHA-256 完整性校验、Android 8+ 未知来源安装权限引导与返回后自动续装、强制更新控制及浏览器下载兜底。

## 发布新版本与签名配置

Android 覆盖安装新版本时，**新旧 APK 必须使用同一套签名证书**，否则系统会提示签名冲突而拒绝升级。

### 1. 生成永久正式签名证书（仅首次需要）

在 `android/` 目录下执行（请妥善备份生成的 `.jks` 文件，切勿提交到 Git）：

```powershell
& "C:\Program Files\Android\Android Studio\jbr\bin\keytool.exe" -genkeypair `
  -v -keystore android\dreamina-release.jks `
  -alias dreamina -keyalg RSA -keysize 2048 -validity 10000
```

随后创建 `android/keystore.properties`（已在 `android/.gitignore` 中忽略）：

```properties
storeFile=dreamina-release.jks
storePassword=你的密钥库密码
keyAlias=dreamina
keyPassword=你的私钥密码
```

### 2. 日常功能 / 界面更新：后台一键秒推热更新（OTA，无需打 APK）

对于所有前端页面、交互、模型与功能更新（未改动 `android/` 底层 Java 代码）：

1. 正常部署新版前端到线上服务器（`.\deploy_frontend.ps1 -ServerIp <IP>`）。
2. 在 Web 管理后台打开 **「系统配置 → Android 客户端自动化更新中心」**，点击 **「一键推送更新到所有 App」**（也可部署时附加 `-PublishOta` 自动推送）。
3. 后端直接从服务器已部署的前端目录打包 ~1 MB 轻量化热更包并校验 SHA-256，所有 `v1.1.0+` 手机端自动在后台静默下载，并在 App 内轻提示「新版本已就绪 · 点击立即刷新」（支持强制立即刷新与 2 次启动失败自动回滚）。

### 3. 底层原生代码更新：GitHub Actions 云端一键打签名 APK 并自动上架

已内置工作流 `.github/workflows/android-release.yml`：

- 在 GitHub 仓库 Settings → Secrets 配置：
  - `ANDROID_KEYSTORE_BASE64`（`[Convert]::ToBase64String([IO.File]::ReadAllBytes('android\dreamina-release.jks'))`）
  - `ANDROID_KEYSTORE_PASSWORD`、`ANDROID_KEY_ALIAS`、`ANDROID_KEY_PASSWORD`
  - `DREAMINA_RELEASE_UPLOAD_TOKEN`（与服务器 `backend/.env` 中同名值一致）
- 在服务器 `backend/.env` 配置 `DREAMINA_GITHUB_TOKEN`（具备 Actions 写入权限的 Fine-grained PAT）后，即可直接在管理后台点击 **「一键云端打包并推送 APK」**，约 2–3 分钟自动签名编译并上架。

### 4. 本地手动打包发布（备用）

```powershell
.\scripts\release_android.ps1 -VersionCode 3 -VersionName "1.2.0"
```

或在命令行附加 `-Upload -AdminToken "<管理员JWT>"` 直传后台。

> 生产环境部署时请确保 Nginx 配置（`dreamina_studio_tls.conf`）包含 `/api/admin/app-releases/android`（155 MiB 上传）和 `/api/app/android/ota/`、`backend/docker-compose.yml` 挂载 `/var/www/dreamina_studio:/app/web-dist:ro`。
