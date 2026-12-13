# Project: Local LlamaServer Manager (LLM-Hub)

## 1. 项目定位与目标

本项目是一个面向 **Windows 本地原生环境** 的轻量级大模型推理服务管理器。

基于已验证的 `llama.cpp` 原生体系（`llama-server.exe` + CUDA 12.4 构建），通过 Python 构建进程守护与管理面板，将本地已下载的各类 GGUF 模型（包含文本与多模态模型）一键包装为标准的 **OpenAI 兼容 REST API（默认 `http://127.0.0.1:8080/v1`）**，供外部消费端（如 Pi、Zed / VSCode、Web 客户端等）提供高并发、低延迟的编程辅助与日常聊天服务。

---

## 2. 硬件与底层前置条件

* **宿主机环境**：Windows 10 / Intel i5-12600KF / 64GB DDR4
* **加速设备**：NVIDIA RTX 4070（12GB 显存，CUDA 计算能力 8.9）
* **底层引擎**：`llama.cpp` 原生编译版（`llama-server.exe`）及配套的 `cudart64_12.dll` 等依赖（已完成 GPU 问答验证）
* **模型资产基目录**：`C:\prog\AICHAT\LM_Models\`

---

## 3. 核心功能需求

### 3.1 模型资产管理与智能探测 (Model Scanner)
1. **自动递归遍历**：递归扫描 `C:\prog\AICHAT\LM_Models` 目录下的所有 `.gguf` 文件。
2. **多模态投影（mmproj）智能识别与配对**：
   * 自动过滤并标记 `mmproj-*.gguf`（视觉投影权重），不将其作为独立 LLM 展示。
   * 当用户选择视觉基模（如 `gemma-4-12b-it-qat-q4_0.gguf`）时，自动探测同目录下是否存在同名前缀的 `mmproj-*.gguf`，启动时自动追加 `--mmproj` 参数。
3. **初始试点模型**：
   * 纯文本极速模型：`C:\prog\AICHAT\LM_Models\Qwen3\Qwen3.5-4B-Draft\Qwen3.5-4B-Qwen3.8-27B-Draft-Q8_0.gguf`
   * 多模态主力模型：`C:\prog\AICHAT\LM_Models\google\gemma4-12B\gemma-4-12b-it-qat-q4_0.gguf`（配套 `mmproj-gemma-4-12b-it-qat-q4_0.gguf`）

### 3.2 进程生命周期与参数预设 (Process Supervisor)
1. **Windows 原生安全拉起与终结**：
   * 封装 `subprocess.Popen` 调用 `llama-server.exe`。
   * **反僵尸进程设计**：支持通过 PID 树或端口嗅探，在切换模型或退出服务时彻底 `taskkill /F /T` 杀死底层 C++ 引擎，防止 8080 端口被幽灵进程霸占。
2. **硬件级最佳实践参数模板（绑定 RTX 4070 12G）**：
   * 显存卸载：`-ngl 99`（层数全卸载到 GPU）。
   * 加速开关：`-fa`（开启 Flash Attention）。
   * 上下文缓存：`--cache-prompt`（代码编辑与多轮对话 KV 秒级复用）。
   * 动态上下文：默认 `-c 8192` 或 `-c 16384`（根据模型大小自适应）。
   * 监听地址：`--host 127.0.0.1 --port 8080`。

### 3.3 状态监控与服务预热 (Health Check & Warm-up)
1. **健康状态探测**：UI 面板实时轮询 `http://127.0.0.1:8080/health`，直观呈现服务状态（已离线 / 正在加载权重 / 运行就绪）。
2. **一键服务预热（Warm-up）**：
   * 服务启动就绪后，支持前端一键（或启动后自动）向 `/v1/chat/completions` 发送一条极短的 probe 请求（如 `ping` 或 `Hi`）。
   * 强制触发 CUDA 上下文初始化与首字缓存，避免第三方 IDE / 客户端接入首次调用时发生超时。

### 3.4 交互操作界面 (Python-based Dashboard)
* 方便直接读取本地绝对路径，无需复杂的跨域或文件上传限制。
* 包含模型下拉列表（分类分层展示）、运行参数微调（上下文长度、端口等）。
* 状态指示灯（在线/离线/加载中）、日志输出窗口（捕获 `llama-server` 的 stdout/stderr 便于定位爆显存等底层报错）。
* 提供服务控制按钮：【启动服务】、【停止服务】、【重启并切换】、【预热测试】。

---

## 4. 技术选型权衡与决策

| 模块 | 候选技术 | 选定方案 | 决策理由与避坑考量 |
| :--- | :--- | :--- | :--- |
| **底层推理核心** | Ollama / vLLM / llama.cpp | **`llama-server.exe`** | 1. 彻底规避 Windows 下 vLLM 兼容死锁与 Ollama 封装黑盒；<br>2. 纯 C++/CUDA 构建，对 RTX 4070 性能与 12G 显存利用率最高；<br>3. 原生支持 Flash Attention 与 Prompt 缓存。 |
| **GUI / Web 面板框架** | Streamlit / Gradio / NiceGUI / FastAPI+Vanilla | **FastAPI + 内嵌轻量 HTML**<br>*(或备选 NiceGUI)* | **绝对避开 Streamlit**：Streamlit 每次页面交互都会重跑整个脚本，极易导致 background process（子进程句柄）丢失或反复误杀重拉；<br>**选定理由**：FastAPI 提供稳定的生命周期（Lifespan）管理，子进程常驻后台，前端异步轮询状态，逻辑清晰且对 Windows 系统调用最安全。 |
| **进程与硬件管理** | `subprocess` + `psutil` | **`psutil` + `subprocess`** | Windows 平台杀死子进程容易残留孤儿 `llama-server.exe`。`psutil.Process(pid).children(recursive=True)` 能够确保在关停或重启时，显存与端口被 100% 干净释放。 |
| **预热与接口嗅探** | `requests` / `httpx` | **`httpx` (Async)** | 非阻塞异步探测 `/health` 端点与 `/v1/chat/completions`，确保 UI 界面在模型加载的 10~20 秒内不会出现无响应假死。 |

---

## 5. 系统整体架构图

```text
[ 用户本地浏览器 / UI ]
        │  (HTTP / WebSocket)
        ▼
┌────────────────────────────────────────────────────────┐
│  Python 守护进程 (FastAPI / 本地 Server)               │
│                                                        │
│  ├─ Model Scanner    : 递归索引 C:\prog\AICHAT\...     │
│  ├─ Process Manager  : 启停管理、Taskkill、防端口占用   │
│  └─ Health & Warm-up : 发起异步探测、预热调用          │
└────────────────────────────────────────────────────────┘
        │
        │ Subprocess (CLI 传参: -ngl 99 -fa --cache-prompt)
        ▼
┌────────────────────────────────────────────────────────┐
│  llama-server.exe (CUDA 12.4 硬件满血层)                │
│  GPU: RTX 4070 (Flash Attention 加速)                  │
└────────────────────────────────────────────────────────┘
        ▲
        │ OpenAI Compatible API (http://127.0.0.1:8080/v1)
        │
┌───────┴───────────────────────┐
│ 外部工具接入端                │
│ (Zed / VSCode / Pi / 网页)    │
└───────────────────────────────┘
```

---

## 6. 开发实施计划（Roadmap）

* [ ] **Phase 1: 扫描器与核心管理模块 (Core Engine)**
  * 实现 `scanner.py`：递归遍历 `C:\prog\AICHAT\LM_Models`，完成 GGUF 过滤与 `mmproj` 自动绑定的数据结构解析。
  * 实现 `process_manager.py`：安全拼装 `llama-server` 命令行启动参数，通过 `psutil` 实现可靠的启、停、杀、查（Status）。
* [ ] **Phase 2: 服务预热与 API 探活 (Probe & Warmup)**
  * 实现 `prober.py`：基于 `httpx` 实现 `/health` 轮询和向 `/v1/chat/completions` 发送单词 prompt 预热，捕获响应时延。
* [ ] **Phase 3: Web UI 面板集成**
  * 构建单文件/轻量 Web 控制台，集成模型选择下拉框、动态参数配置、服务启停按钮与实时日志流展示。
* [ ] **Phase 4: 多客户端联调验证**
  * 使用 Zed / 编程辅助插件接入 `http://127.0.0.1:8080/v1`，验证补全与多轮对话的 KV Cache 复用稳定性。
  
  