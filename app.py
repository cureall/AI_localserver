"""
app.py: 本地模型服务管理面板后端 (FastAPI)
- 驱动 Phase 1 & 2 沉淀的 scanner, process_manager, prober
- 提供 RESTful 接口与状态长轮询
- 退出时自动回收底层 llama-server 显存
"""
import atexit
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Optional
from pydantic import BaseModel
from fastapi import FastAPI, HTTPException
from fastapi.responses import HTMLResponse, FileResponse
import uvicorn

from config import (
    MODELS_ROOT_DIR, DEFAULT_HOST, DEFAULT_PORT,
    DEFAULT_GPU_LAYERS, DEFAULT_CTX_SIZE, LOG_FILE_PATH
)
from scanner import ModelScanner
from process_manager import LlamaProcessManager
from prober import ServerProber

# 实例化核心组件
scanner = ModelScanner(MODELS_ROOT_DIR)
manager = LlamaProcessManager()
prober = ServerProber(host=DEFAULT_HOST, port=DEFAULT_PORT)

# 确保 Python 异常退出时也能杀掉底层引擎
atexit.register(manager.stop)


@asynccontextmanager
async def lifespan(app: FastAPI):
    print("[LLM-Hub] 控制面板服务已启动...")
    yield
    print("[LLM-Hub] 正在关闭控制面板，清理底层模型进程...")
    manager.stop()


app = FastAPI(title="Local LlamaServer Manager", lifespan=lifespan)
HTML_PATH = Path(__file__).parent / "llm_dashboard.html"


class StartRequest(BaseModel):
    model_id: str
    ctx_size: int = DEFAULT_CTX_SIZE
    port: int = DEFAULT_PORT


class WarmupRequest(BaseModel):
    prompt: str = "请用一行 Python 代码反转字符串并输出。"
    max_tokens: int = 256
    mode: str = "test"  # "test": 完整推理测试; "warmup": 仅预热(极小请求激活模型)


@app.get("/", response_class=HTMLResponse)
async def serve_dashboard():
    """提供纯本地离线单页仪表盘"""
    if not HTML_PATH.exists():
        raise HTTPException(status_code=404, detail="llm_dashboard.html not found")
    return FileResponse(HTML_PATH)


@app.get("/api/models")
async def get_models():
    """实时扫描或刷新本地模型列表"""
    try:
        models = scanner.scan()
        return [
            {
                "id": m.id,
                "name": m.name,
                "size_gb": m.size_gb,
                "is_multimodal": m.is_multimodal,
                "mmproj_name": m.mmproj_path.name if m.mmproj_path else None
            }
            for m in models
        ]
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/api/status")
async def get_status():
    """聚合底层进程与 HTTP 端点的健康状态"""
    proc_status = manager.get_status()
    is_proc_running = proc_status["status"] == "running"

    endpoint_ready = False
    endpoint_status = "offline"

    if is_proc_running:
        health = prober.check_health()
        endpoint_ready = health.get("ready", False)
        endpoint_status = health.get("status", "unknown")

    return {
        "process": proc_status,
        "endpoint": {
            "status": endpoint_status,
            "ready": endpoint_ready,
            "url": f"http://{DEFAULT_HOST}:{manager.port}/v1"
        }
    }


@app.post("/api/start")
async def start_model(req: StartRequest):
    """启动或切换模型"""
    if manager.is_running():
        manager.stop()

    models = scanner.scan()
    target = next((m for m in models if m.id == req.model_id), None)
    if not target:
        raise HTTPException(status_code=404, detail=f"未找到指定的模型: {req.model_id}")

    # 更新 prober 的端口
    prober.port = req.port
    prober.base_url = f"http://{DEFAULT_HOST}:{req.port}"

    success = manager.start(
        model_path=target.model_path,
        mmproj_path=target.mmproj_path,
        ctx_size=req.ctx_size,
        port=req.port
    )
    if not success:
        raise HTTPException(status_code=500, detail="模型拉起失败，请检查控制台日志")
    return {"message": "正在载入模型显存...", "model": target.name}


@app.post("/api/stop")
async def stop_model():
    """停止服务并释放显存"""
    manager.stop()
    return {"message": "服务已停止，显存已释放"}


@app.post("/api/warmup")
async def trigger_warmup(req: WarmupRequest):
    """发送预热测试请求"""
    if not manager.is_running():
        raise HTTPException(status_code=400, detail="底层引擎尚未启动")
    
    health = prober.check_health()
    if not health.get("ready"):
        raise HTTPException(status_code=503, detail="模型仍在加载中，请稍后再试")

    if req.mode == "warmup":
        # 仅预热: 极小请求让模型完成首次推理加载，不产出完整回复
        res = prober.warmup(prompt="Hi", max_tokens=1)
    else:
        res = prober.warmup(prompt=req.prompt, max_tokens=req.max_tokens)
    return res


@app.get("/api/logs")
async def get_logs(lines: int = 50):
    """读取 llama_server.log 的末尾日志"""
    if not LOG_FILE_PATH.exists():
        return {"logs": "暂无日志文件。"}
    try:
        with open(LOG_FILE_PATH, "r", encoding="utf-8", errors="replace") as f:
            all_lines = f.readlines()
            return {"logs": "".join(all_lines[-lines:])}
    except Exception as e:
        return {"logs": f"读取日志异常: {str(e)}"}


if __name__ == "__main__":
    print(f"正在启动管理控制台: http://127.0.0.1:8090")
    uvicorn.run("app:app", host="127.0.0.1", port=8090, reload=False, log_level="warning")
    
    