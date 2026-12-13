"""
prober.py: 服务端点探活与预热探针
修复点:
- 强制 trust_env=False, 严防请求被本地代理 (192.168.31.199:7890) 拦截
- 联动底层进程存活状态，底层一旦崩溃立刻秒退并报警
- 暴露完整异常信息，拒绝静默吞错
"""
import time
from typing import Dict, Any, Callable, Optional
import httpx


class ServerProber:
    def __init__(self, host: str = "127.0.0.1", port: int = 8080):
        self.host = host
        self.port = port
        self.base_url = f"http://{host}:{port}"

    def check_health(self, timeout: float = 2.0) -> Dict[str, Any]:
        """
        探测 /health 端点
        注意: 必须加 trust_env=False, 避免请求打到代理服务器
        """
        url = f"{self.base_url}/health"
        try:
            with httpx.Client(timeout=timeout, trust_env=False) as client:
                resp = client.get(url)
                if resp.status_code == 200:
                    return {"ready": True, "status": "ok", "code": 200}
                elif resp.status_code == 503:
                    return {"ready": False, "status": "loading", "code": 503}
                else:
                    return {"ready": False, "status": f"http_{resp.status_code}", "code": resp.status_code}
        except httpx.ConnectError:
            return {"ready": False, "status": "disconnected", "code": 0}
        except Exception as e:
            return {"ready": False, "status": "error", "error": f"{type(e).__name__}: {str(e)}", "code": -1}

    def wait_until_ready(
        self,
        max_timeout: float = 120.0,
        poll_interval: float = 3.0,
        is_process_alive_fn: Optional[Callable[[], bool]] = None
    ) -> bool:
        """
        轮询直至模型加载就绪
        is_process_alive_fn: 传入 process_manager.is_running 检查，防止子进程死了还在空等
        """
        start_time = time.time()
        print(f"[Prober] 正在等待模型载入显存 (最大超时: {max_timeout}s)...")

        while time.time() - start_time < max_timeout:
            # 1. 先查底层进程是否意外退出
            if is_process_alive_fn and not is_process_alive_fn():
                print("[Prober] [FATAL] 检测到底层 llama-server.exe 已意外崩溃退出！中止等待。")
                return False

            # 2. 探活请求
            health = self.check_health()
            status = health.get("status")

            if health.get("ready"):
                elapsed = round(time.time() - start_time, 2)
                print(f"[Prober] 模型已就绪并载入完毕！总耗时: {elapsed}s")
                return True
            
            if status == "loading":
                print("  ... 模型加载显存中 (HTTP 503 loading model)")
            elif status == "disconnected":
                print("  ... 端口尚未就绪，等待服务握手 (ConnectError)")
            elif status == "error":
                print(f"  ... [探活网络异常] {health.get('error')}")
            else:
                print(f"  ... 当前状态: {status}")

            time.sleep(poll_interval)

        print(f"[Prober] 超时！模型在 {max_timeout}s 内未能完成加载。")
        return False

    def warmup(self, prompt: str = "Hi", max_tokens: int = 256, timeout: float = 120.0) -> Dict[str, Any]:
        """向 OpenAI 兼容端点发送请求，兼容普通回答与带有 reasoning_content 的思考模型"""
        url = f"{self.base_url}/v1/chat/completions"
        payload = {
            "messages": [{"role": "user", "content": prompt}],
            "max_tokens": max_tokens,
            "temperature": 0.1
        }

        start_time = time.time()
        try:
            with httpx.Client(timeout=timeout, trust_env=False) as client:
                resp = client.post(url, json=payload)
                latency_ms = round((time.time() - start_time) * 1000, 2)

                if resp.status_code == 200:
                    data = resp.json()
                    choice = data["choices"][0]
                    msg = choice.get("message", {})
                    
                    # 兼容新版 OpenAI / llama.cpp 思考字段
                    content = msg.get("content") or ""
                    reasoning = msg.get("reasoning_content") or ""
                    finish_reason = choice.get("finish_reason", "unknown")
                    usage = data.get("usage", {})

                    return {
                        "success": True,
                        "latency_ms": latency_ms,
                        "reply": content.strip(),
                        "reasoning": reasoning.strip(),
                        "finish_reason": finish_reason,
                        "usage": usage,
                        "error": None
                    }
                else:
                    return {
                        "success": False,
                        "latency_ms": latency_ms,
                        "reply": "",
                        "reasoning": "",
                        "finish_reason": "error",
                        "error": f"HTTP {resp.status_code}: {resp.text}"
                    }
        except Exception as e:
            latency_ms = round((time.time() - start_time) * 1000, 2)
            return {
                "success": False,
                "latency_ms": latency_ms,
                "reply": "",
                "reasoning": "",
                "finish_reason": "exception",
                "error": f"{type(e).__name__}: {str(e)}"
            }
            