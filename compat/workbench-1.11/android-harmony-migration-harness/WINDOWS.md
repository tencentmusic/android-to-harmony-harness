# Windows 本地运行

在本包目录使用 Python 3.9–3.12 和 Git：

```powershell
python scripts/bootstrap.py
.\.venv\Scripts\python.exe scripts/harness.py capabilities
.\.venv\Scripts\python.exe scripts/selftest.py
```

工作台 `.env` 的 `CLOUD_AGENT_HARNESS_ROOT` 填本包绝对路径，
`CLOUD_AGENT_HARNESS_PYTHON` 填本包 `.venv/Scripts/python.exe` 绝对路径。
含空格路径用引号包裹。配置变更后重启对应 Worker。

工作台调用无需全局技能注册。自检在临时目录创建合成 Git 项目，
不会连接真实设备、执行实际 DevEco 构建或认定业务交付通过。
