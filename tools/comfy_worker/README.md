# 本机 ComfyUI Worker

把网站上管理员提交的「Wan2.2 · 本地」任务拉到这台电脑上，用本机 ComfyUI 生成后回传。Worker 只主动连网站（HTTPS 出站），ComfyUI 继续只监听 127.0.0.1，不需要端口映射。

## 首次配置

1. 服务器 `backend/.env` 设置 `DREAMINA_COMFY_WORKER_TOKEN`（32 位以上随机串）和 `DREAMINA_PUBLIC_BASE_URL`，重启后端。
2. 本机安装依赖：
   ```powershell
   python -m venv tools\comfy_worker\.venv
   tools\comfy_worker\.venv\Scripts\python -m pip install httpx
   ```
3. 复制 `worker_config.example.json` 为 `worker_config.json`，填写网站地址（以 `/api` 结尾）和同一个 token。`worker_config.json` 已被 git 忽略。
4. 启动 ComfyUI，再运行 `powershell -File tools\comfy_worker\run_comfy_worker.ps1`。后台「服务配置」里本地通道显示在线即可。

## 日常使用

- 暂停接单：在本目录放一个名为 `PAUSE` 的空文件；删除即恢复。已在跑的任务会跑完。
- 开机自启：已注册计划任务 `DreaminaComfyWorker`（登录时触发，无窗口运行 `start_worker_background.ps1`，进程退出 30 秒后自动重启）。日志在 `logs\worker-<时间>.err.log`，保留最近 20 次。手动启停：`Start-ScheduledTask` / `Stop-ScheduledTask -TaskName DreaminaComfyWorker`。ComfyUI Desktop 需另行开启，Worker 会一直等到它可用。
- 只会执行 `templates/manifest.json` 白名单里的模板和参数（480×832 / 832×480 / 624×624、81 帧）。改了 ComfyUI 工作流后，用 ComfyUI 的「导出（API）」重新生成 `templates/*.json`，并核对 manifest 里的节点编号。

## 测试

```powershell
python -m unittest discover -s tools/comfy_worker
```
