"""
process_manager.py: llama-server.exe 的生命周期管理器
核心特性:
- 针对 RTX 4070 组装高吞吐低延迟参数 (-ngl 99, -fa, --cache-prompt)
- 基于 psutil 实现 Windows 树状递归杀进程，杜绝 8080 端口幽灵占用
- 输出实时重定向至独立日志文件，避免管道死锁
"""
import subprocess
import time
from pathlib import Path
from typing import Dict, Any, Optional
import psutil

from config import (
    LLAMA_SERVER_BIN, LOG_FILE_PATH, DEFAULT_HOST, DEFAULT_PORT,
    DEFAULT_GPU_LAYERS, DEFAULT_CTX_SIZE, ENABLE_FLASH_ATTN, ENABLE_PROMPT_CACHE
)


class LlamaProcessManager:
    def __init__(self, binary_path: Path = LLAMA_SERVER_BIN):
        self.bin_path = Path(binary_path)
        self.process: Optional[psutil.Process] = None
        self.current_model: Optional[str] = None
        self.port: int = DEFAULT_PORT

    def is_running(self) -> bool:
        """检查底层 llama-server 进程是否健康活着"""
        if self.process is None:
            return False
        try:
            return self.process.is_running() and self.process.status() != psutil.STATUS_ZOMBIE
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            self.process = None
            return False

    def check_port_conflict(self, port: int) -> Optional[int]:
        """检查端口是否被其他未受管的幽灵进程霸占，返回 PID"""
        for conn in psutil.net_connections(kind="inet"):
            if conn.laddr.port == port and conn.status == psutil.CONN_LISTEN:
                return conn.pid
        return None

    def kill_port_occupant(self, port: int):
        """强制清理霸占端口的残留进程 (Windows 特殊防护)"""
        conflict_pid = self.check_port_conflict(port)
        if conflict_pid:
            try:
                proc = psutil.Process(conflict_pid)
                print(f"[Warn] 发现端口 {port} 被进程 {proc.name()} (PID: {conflict_pid}) 占用，正在强制释放...")
                for child in proc.children(recursive=True):
                    child.kill()
                proc.kill()
                proc.wait(timeout=3)
            except Exception as e:
                print(f"[Error] 释放端口失败: {e}")

    def start(
        self,
        model_path: Path,
        mmproj_path: Optional[Path] = None,
        ctx_size: int = DEFAULT_CTX_SIZE,
        gpu_layers: int = DEFAULT_GPU_LAYERS,
        host: str = DEFAULT_HOST,
        port: int = DEFAULT_PORT
    ) -> bool:
        """组装参数并在 Windows 下安全拉起子进程"""
        if not self.bin_path.exists():
            raise FileNotFoundError(f"未找到 llama-server 可执行文件: {self.bin_path}")

        if not Path(model_path).exists():
            raise FileNotFoundError(f"模型文件不存在: {model_path}")

        if self.is_running():
            raise RuntimeError(f"已有服务在运行中 (PID: {self.process.pid})，请先执行 stop()")

        # 检查并清理端口霸占
        self.kill_port_occupant(port)

        # 1. 组装满血推理命令行参数
        cmd = [
            str(self.bin_path),
            "-m", str(model_path),
            "-c", str(ctx_size),
            "-ngl", str(gpu_layers),
            "--host", host,
            "--port", str(port),
        ]

        if ENABLE_FLASH_ATTN:
            cmd.extend(["-fa", "on"])
        if ENABLE_PROMPT_CACHE:
            cmd.append("--cache-prompt")

        if mmproj_path and Path(mmproj_path).exists():
            cmd.extend(["--mmproj", str(mmproj_path)])

        print(f"[Process] 启动指令: {' '.join(cmd)}")

        # 2. Windows 下以独立进程组启动，日志重定向到文件防死锁
        log_f = open(LOG_FILE_PATH, "w", encoding="utf-8")
        
        # CREATE_NEW_PROCESS_GROUP 保证 Windows 下进程树隔离
        raw_proc = subprocess.Popen(
            cmd,
            stdout=log_f,
            stderr=subprocess.STDOUT,
            creationflags=subprocess.CREATE_NEW_PROCESS_GROUP
        )

        self.process = psutil.Process(raw_proc.pid)
        self.current_model = Path(model_path).name
        self.port = port

        # 留 0.5s 初步嗅探是否秒退 (如 DLL 缺失或路径错误)
        time.sleep(0.5)
        if not self.is_running():
            print(f"[Error] llama-server 启动后立即退出，详情请查看: {LOG_FILE_PATH}")
            return False

        print(f"[Process] llama-server 成功拉起! PID: {self.process.pid}, 监听: http://{host}:{port}")
        return True

    def stop(self, timeout: float = 5.0) -> bool:
        """彻底干净地清理当前进程树与显存占用"""
        if not self.is_running():
            print("[Process] 当前没有正在运行的服务。")
            self.process = None
            return True

        print(f"[Process] 正在终止 llama-server (PID: {self.process.pid})...")
        try:
            # 必须递归清理所有子进程
            children = self.process.children(recursive=True)
            for child in children:
                child.terminate()
            
            self.process.terminate()
            
            # 优雅等待退出
            gone, alive = psutil.wait_procs(children + [self.process], timeout=timeout)
            
            # 若超时依然活着，强制 Kill
            for p in alive:
                print(f"[Warn] 进程 PID {p.pid} 未能在规定时间内响应 terminate，执行强制 kill")
                p.kill()

        except psutil.NoSuchProcess:
            pass
        except Exception as e:
            print(f"[Error] 停止进程异常: {e}")
            return False
        finally:
            self.process = None
            self.current_model = None

        print("[Process] 服务已安全关闭，显存与端口已释放。")
        return True

    def get_status(self) -> Dict[str, Any]:
        """获取当前服务的实时硬件与运行状态"""
        running = self.is_running()
        if not running:
            return {
                "status": "stopped",
                "pid": None,
                "model": None,
                "memory_mb": 0.0
            }

        try:
            mem_mb = round(self.process.memory_info().rss / (1024 * 1024), 2)
        except Exception:
            mem_mb = 0.0

        return {
            "status": "running",
            "pid": self.process.pid,
            "model": self.current_model,
            "memory_mb": mem_mb,
            "port": self.port
        }