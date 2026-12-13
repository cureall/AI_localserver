"""
test_phase1.py: Phase 1 阶段功能验证脚本
1. 扫描 C:\prog\AICHAT\LM_Models
2. 打印扫描目录与多模态匹配情况
3. 调起第一项模型，保持 5 秒自检状态，然后安全停机
"""
import time
from config import MODELS_ROOT_DIR, LLAMA_SERVER_BIN
from scanner import ModelScanner
from process_manager import LlamaProcessManager


def main():
    print("=" * 60)
    print(">>> 1. 检查 llama-server.exe 二进制文件路径")
    print(f"路径: {LLAMA_SERVER_BIN}")
    if not LLAMA_SERVER_BIN.exists():
        print(f"[ERROR] 找不到可执行文件！请打开 config.py 修改 LLAMA_SERVER_BIN 路径。")
        return
    print("[OK] 可执行文件存在。")

    print("\n" + "=" * 60)
    print(">>> 2. 执行模型目录递归扫描与配对测试")
    scanner = ModelScanner(MODELS_ROOT_DIR)
    models = scanner.scan()

    if not models:
        print(f"[WARN] 目录 {MODELS_ROOT_DIR} 下没有扫描到任何 .gguf 模型。")
        return

    print(f"成功扫描到 {len(models)} 个可用模型:\n")
    for idx, m in enumerate(models):
        multimodal_tag = f"[多模态视觉 -> {m.mmproj_path.name}]" if m.is_multimodal else "[纯文本]"
        print(f"[{idx}] {m.id}")
        print(f"    体积: {m.size_gb} GB | 类型: {multimodal_tag}")

    print("\n" + "=" * 60)
    print(">>> 3. 选择试点模型拉起测试")
    # 优先选取带 mmproj 的 gemma，或者第 0 个模型测试
    target_model = None
    for m in models:
        if "gemma-4-12b" in m.name.lower():
            target_model = m
            break
    if not target_model:
        target_model = models[0]

    print(f"测试选定模型: {target_model.name}")
    if target_model.is_multimodal:
        print(f"挂载多模态投影: {target_model.mmproj_path}")

    manager = LlamaProcessManager()

    try:
        success = manager.start(
            model_path=target_model.model_path,
            mmproj_path=target_model.mmproj_path,
            ctx_size=4096  # 验证期间用较小 context 加快载入
        )

        if not success:
            print("[FAIL] 服务拉起失败，请检查 llama_server.log")
            return

        print("\n服务已运行，等待 5 秒观察稳定性并收集状态...")
        for _ in range(5):
            time.sleep(1)
            status = manager.get_status()
            print(f"  [实时状态] Status: {status['status']} | PID: {status['pid']} | RAM占用: {status['memory_mb']} MB")

    finally:
        print("\n" + "=" * 60)
        print(">>> 4. 触发安全终止流程")
        manager.stop()
        final_status = manager.get_status()
        print(f"停机后状态: {final_status['status']} (PID: {final_status['pid']})")
        print("[OK] Phase 1 阶段验证结束。")


if __name__ == "__main__":
    main()