# Dreamina Studio 原生 Android 客户端 (`android-native`)

本目录是 **Dreamina Studio** 的全原生 Android 客户端工程，基于 **Jetpack Compose + Material 3 + Kotlin Coroutines / Flow + Retrofit / OkHttp + Media3 + Coil 3** 构建，采用 13 个模块化 Gradle 子工程架构，完整覆盖 Web 工作台全部核心创作、AI 导演、资产库、找灵感与个人中心能力，并与系统级能力（Android 13+ 通知权限、通知渠道、系统分享 `ACTION_SEND`、MediaStore 相册导出与 APK 应用内更新）深度集成。

---

## 1. 模块架构总览（13 个模块及职责）

| 模块 | 类型 | 核心职责 |
| --- | --- | --- |
| `:app` | Application | 应用入口（`DreaminaApplication`、`MainActivity`）、全局依赖容器（`AppContainer`）、会话与主导航壳层（`DreaminaNavHost`、`MainShellScreen`：底部四个标签、侧边栏 `StudioDrawerContent`、设置/找灵感/搜索子页）、全站公告条、未读角标、系统通知推送（`DreaminaSystemNotifier`）与外部分享意图解析（`PendingShareAction`）。 |
| `:core:designsystem` | Library | 浅色（页面 `#EFEFEF`、白色面板）/ 深色（页面 `#141414`）语义配色与排版规范（`DreaminaTheme`），页面骨架、侧边栏、标签栏、底部弹层、菜单、列表等通用 UI 组件，全 app 共用的动效（`StudioMotion`、`StudioStage`），以及一套单色细线图标（`StudioIcons`）。 |
| `:core:model` | Library | 强类型 Kotlin Serialization 协议模型与纯 Kotlin 业务引擎（`CreationEngine`、`ShareLinkExtractor`、`StudioContextEstimator`、`AgentModels`、`DirectorModels`、`EcosystemModels`、`AppUpdateModels`）。 |
| `:core:network` | Library | Retrofit `DreaminaApi`、动态域名与前缀拦截器（`DynamicBaseUrlInterceptor`）、Keystore 加密凭证存储（`AndroidKeystoreTokenStore`）、3 条 SSE 长连接客户端（任务进度、AI 导演流、通知与公告流）及各业务 Repository。 |
| `:core:media` | Library | Coil 3 鉴权图片加载、Media3 ExoPlayer 视频播放、双指缩放预览（`ZoomableImageViewer`）、基于 MediaStore / FileProvider 的图片视频导出与系统分享（`MediaExportManager`）。 |
| `:core:updater` | Library | 应用内更新管理器（`AppUpdateManager`）：检测 `/api/app/android/latest`、带进度条下载、SHA-256 完整性校验与 Android 8+ 未知来源安装权限引导。 |
| `:feature:auth` | Feature | 按服务器记住登录邮箱、可选的 Keystore 加密密码回填、邮箱验证码注册和找回密码、两步验证（2FA）登录，以及支持自动探测 `/api` 前缀的服务器配置面板（`ServerConfigBottomSheet`）。 |
| `:feature:create` | Feature | 原生创作台（`CreateScreen`、`CreateViewModel`、`CreateDraftReducer`）：视频/图像 8 大任务模式、动态参数约束、实时积分与人民币估值、多参考素材分块上传、首尾帧/多帧过渡编辑，以及资产引入/分镜载入/作品复用。 |
| `:feature:tasks` | Feature | 任务监控与作品管理（`TasksScreen`、`TasksViewModel`）：实时进度条、作品墙/文件夹双模式、分组重命名与移动、全屏图集/视频播放器、样片转正片与视频超分二创。 |
| `:feature:director` | Feature | AI 导演（`DirectorScreen`、`DirectorViewModel`、`VercelAiStreamParser`）：流式思维链与工具调用渲染、生成方案分镜编辑器、试拍（Takes）报价与版本切换、澄清问答、跨模块简报/资产引入与多会话管理。 |
| `:feature:assets` | Feature | 资产库（`AssetsScreen`、`AssetsViewModel`）：角色与场景分类筛选、批量上传、重命名、跨分类移动、上下排序、全屏缩放预览，以及「用于创作台」「发给 AI 导演」快捷联动。 |
| `:feature:inspiration` | Feature | 找灵感（`InspirationScreen`、`InspirationViewModel`）：B 站参考搜索、抖音/B 站分享文案自动识别或本地视频上传拆解、结构化时间线/洞察/创意报告，以及装配制作简报一键发送给 AI 导演。 |
| `:feature:profile` | Feature | 个人中心（`ProfileCenterScreen`、`ProfileCenterViewModel`）：头像上传、月度/存储用量面板、积分与兑换码/首充体验、通知中心、创作与导演预设、改密/2FA/登录设备管理、服务器切换、应用内更新与管理员 Web 后台入口。 |

---

## 2. 在 Android Studio 中打开与命令行编译调试

### 环境要求

- **JDK**: Java 21（推荐使用 Android Studio 内置 JBR：`C:\Program Files\Android\Android Studio\jbr`）
- **Android SDK**: `compileSdk = 37`、`minSdk = 26`、`targetSdk = 37`
- **构建工具链**: Gradle 9.4.1 / AGP 9.4.1（内置 Kotlin 2.2.10）

### Android Studio 运行

1. 打开 **Android Studio**，选择 **Open**，选中仓库中的 `android-native` 目录（`c:\code\DreaminaStudio\android-native`）。
2. 等待 Gradle Sync 完成。
3. 选择测试模拟器或已开启 USB 调试的真机，点击 **Run (`Shift+F10`)** 即可安装调试包。

### 命令行编译与测试（Windows PowerShell）

在 `c:\code\DreaminaStudio\android-native` 目录下执行：

```powershell
$env:JAVA_HOME = "C:\Program Files\Android\Android Studio\jbr"
$env:ANDROID_HOME = "$env:LOCALAPPDATA\Android\Sdk"

# 运行全量模块单元测试
.\gradlew.bat testDebugUnitTest --console=plain

# 编译 Debug APK
.\gradlew.bat :app:assembleDebug --console=plain

# 编译带版本信息的 Release APK
.\gradlew.bat :app:assembleRelease -PAPP_VERSION_CODE=100 -PAPP_VERSION_NAME="2.0.0" --console=plain
```

构建产物位置：
- Debug APK：`android-native/app/build/outputs/apk/debug/app-debug.apk`
- Release APK：`android-native/app/build/outputs/apk/release/app-release.apk`

---

### 登录与上传联调

- 登录成功后记住邮箱，勾选「记住密码」才保存加密密码。退出登录清除会话，取消勾选或改密后清除保存的密码。登录邮箱、密码按服务器地址和 API 前缀隔离。
- 找回密码需要部署后端的 `POST /auth/password-reset/code` 和 `POST /auth/password-reset`，沿用注册邮件的投递配置。腾讯云 SES 的正文模板应适用于注册和重置两种用途。重置成功会撤销旧会话，仍需使用原有两步验证登录。
- 旧官方域名会在构造请求前迁移到 `https://dreamer3.com/api`。测试迁移时请同时检查 `GET /auth/me`、`POST /agent/uploads` 和 `POST /agent/assets`，跨域重定向会导致鉴权头丢失。自定义地址应填写最终的 API 地址。

## 3. 签名配置（复用 `dreamina-release.jks` + `keystore.properties`）

Android 系统要求覆盖安装升级时 **包名（`applicationId = "xyz.dreaminastudio.app"`）与签名证书必须完全一致**，且新版 `versionCode` 必须严格大于设备上已安装版本。

`app/build.gradle.kts` 已内置与原工程一致的签名读取逻辑：自动检测根目录下的 `keystore.properties`（已被 `.gitignore` 忽略，不会提交到仓库）。

### 本地签名配置步骤

1. 将现有的正式签名证书 `dreamina-release.jks` 复制到 `android-native/dreamina-release.jks`。
2. 在 `android-native/keystore.properties` 创建配置文件：

```properties
storeFile=dreamina-release.jks
storePassword=你的密钥库密码
keyAlias=dreamina
keyPassword=你的私钥密码
```

3. 执行 `.\gradlew.bat :app:assembleRelease -PAPP_VERSION_CODE=<递增整数> -PAPP_VERSION_NAME="<版本号>"` 即可产出已签名的正式包。

---

## 4. 正式发布与 CI/CD 流水线（已接管官方 Android 发布）

`android-native/` 现已正式取代旧版 Java/Capacitor 壳工程（原 `android/` 已清理移除），成为 Dreamina Studio 的唯一官方 Android 发布工程，并与以下自动化流水线及本地脚本完成对接：

- **云端发布工作流（`.github/workflows/android-release.yml`）**：已移除 Node.js 与 Capacitor 前端同步步骤，直接基于 JDK 21 在 `android-native/` 中运行 `./gradlew testDebugUnitTest` 门禁测试，打包签名 Release APK，并通过 `apksigner verify` 校验签名后上传至服务端 `/api/admin/app-releases/android`。
- **持续集成门禁（`.github/workflows/ci.yml`）**：新增 `android-native` 任务，每次 push / PR 自动执行 `./gradlew testDebugUnitTest :app:assembleDebug`。
- **本地发布脚本（`scripts/release_android.ps1`）**：已切换至 `android-native/`，默认先运行 `testDebugUnitTest`，编译后自动调用 `apksigner.bat verify` 校验签名并支持 `-ReleaseToken` / `-AdminToken` 一键发布。

### 触发云端发布

1. **Web 管理后台触发**：登录管理后台 -> 「**一键云端打包并推送 APK**」（通过 `workflow_dispatch` 传入 `version_name`、`version_code`、`min_supported_version_code`、`force_update`、`release_notes`）。
2. **Git Tag 触发**：推送符合 `android-v*` 格式的标签即可自动触发云端打包与上架：
   ```bash
   git tag android-v2.0.0
   git push origin android-v2.0.0
   ```

### 本地打包与手动上传

在仓库根目录执行（或通过 `npm run android:release -- ...`）：

```powershell
# 仅本地打包并校验签名（需先配置 android-native/keystore.properties）
powershell -ExecutionPolicy Bypass -File scripts/release_android.ps1 -VersionCode 2 -VersionName "2.0.0"

# 打包并通过 Release Token 直接上传发布到线上服务器
powershell -ExecutionPolicy Bypass -File scripts/release_android.ps1 -VersionCode 2 -VersionName "2.0.0" -ReleaseNotes "- 全原生客户端升级" -Upload -ReleaseToken "<TOKEN>"
```

### 平滑覆盖安装与更新策略说明

- **版本与签名衔接**：原生工程保持 `applicationId = "xyz.dreaminastudio.app"` 并沿用同一个 `dreamina-release.jks`；新版的 `APP_VERSION_CODE` 必须 **大于** 线上 Capacitor 历史最大 `versionCode`（工作流留空 `version_code` 时会自动读取 `/api/app/android/latest` 并 `+1`），用户手机即可直接覆盖升级原有 App。
- **原生应用内更新**：原生客户端移除了 Capacitor WebView 轻量化 OTA 热更新通道，后续版本发布统一通过应用内原生更新器（`:core:updater`）从服务端拉取签名 APK、校验 SHA-256 并调起系统安装器完成升级。
- **首次切换迁移提示**：由于本地存储位置从 WebView `localStorage` 迁移至原生 `EncryptedSharedPreferences` / Keystore 与 `SharedPreferences`，老用户从旧版 Capacitor 覆盖升级后需重新登录一次（如使用自定义后端地址需在登录页重新确认），随后即可享受全原生持久化会话与后台 SSE 通知体验。
