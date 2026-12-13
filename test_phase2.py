"""
test_phase2.py: 完整闭环测试 (附带全自动日志诊断输出)
"""
import time
from pathlib import Path
from config import MODELS_ROOT_DIR, DEFAULT_HOST, DEFAULT_PORT, LOG_FILE_PATH
from scanner import ModelScanner
from process_manager import LlamaProcessManager
from prober import ServerProber


def dump_server_log(lines: int = 30):
    """自动打印 llama_server.log 最后的输出供排查"""
    print("\n" + "=" * 30 + " [llama_server.log 最后日志] " + "=" * 30)
    if not Path(LOG_FILE_PATH).exists():
        print(f"日志文件不存在: {LOG_FILE_PATH}")
        return
    try:
        with open(LOG_FILE_PATH, "r", encoding="utf-8", errors="replace") as f:
            all_lines = f.readlines()
            for l in all_lines[-lines:]:
                print(l.rstrip())
    except Exception as e:
        print(f"读取日志失败: {e}")
    print("=" * 80 + "\n")


def main():
    print("=" * 60)
    print(">>> 1. 扫描可用模型")
    scanner = ModelScanner(MODELS_ROOT_DIR)
    models = scanner.scan()
    if not models:
        print("[ERROR] 未找到任何模型。")
        return

    # 选取 Gemma-12B
    target_model = None
    for m in models:
        if "gemma-4-12" in m.name.lower():
            target_model = m
            break
    if not target_model:
        target_model = models[0]

    print(f"选定测试模型: {target_model.name} ({target_model.size_gb} GB)")
    if target_model.is_multimodal:
        print(f"配套视觉投影层: {target_model.mmproj_path.name}")

    manager = LlamaProcessManager()
    prober = ServerProber(host=DEFAULT_HOST, port=DEFAULT_PORT)

    try:
        print("\n" + "=" * 60)
        print(">>> 2. 调起 llama-server")
        started = manager.start(
            model_path=target_model.model_path,
            mmproj_path=target_model.mmproj_path,
            ctx_size=8192
        )
        if not started:
            print("[ERROR] 启动进程失败！")
            dump_server_log()
            return

        print("\n" + "=" * 60)
        print(">>> 3. 开始端点探活 (轮询 /health)")
        # 联动 manager.is_running 避免进程崩掉后空等
        is_ready = prober.wait_until_ready(
            max_timeout=260.0,
            poll_interval=5.0,
            is_process_alive_fn=manager.is_running
        )

        if not is_ready:
            print("[ERROR] 服务未能按预期就绪！")
            dump_server_log(40)
            return

        print("\n" + "=" * 60)
        print(">>> 4. 执行首轮预热请求 (Warm-up)")
        warmup_res = prober.warmup(prompt="ping", max_tokens=5)
        if warmup_res["success"]:
            print(f"[OK] 预热成功！")
            print(f"  首字预热耗时: {warmup_res['latency_ms']} ms")
            print(f"  模型回复: \"{warmup_res['reply']}\"")
        else:
            print(f"[FAIL] 预热失败: {warmup_res['error']}")
            dump_server_log()
            return

        print("\n" + "=" * 60)
        print(">>> 5. 正式问答测试 (测试 Prompt Cache 与 RTX 4070 推理)")
        test_prompt = "请用一行 Python 代码反转字符串并输出。"
        chat_res = prober.warmup(prompt=test_prompt, max_tokens=512)
        if chat_res["success"]:
            print(f"[OK] 问答请求成功！")
            print(f"  推理耗时: {chat_res['latency_ms']} ms")
            print(f"  模型输出: \n{chat_res['reply']}")
        else:
            print(f"[FAIL] 问答失败: {chat_res['error']}")
            dump_server_log()

    finally:
        print("\n" + "=" * 60)
        print(">>> 6. 最终清理: 安全停机并释放显存")
        manager.stop()
        print("[OK] Phase 2 流程测试完毕。")


if __name__ == "__main__":
    main()