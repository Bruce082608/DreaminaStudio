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
