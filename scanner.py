"""
scanner.py: 递归扫描指定目录下的 GGUF 模型，并自动匹配视觉投影层 (mmproj)
"""
from dataclasses import dataclass
from pathlib import Path
from typing import List, Optional
import os


@dataclass
class ModelInfo:
    id: str                        # 相对路径作为唯一标识 (例如: google/gemma4-12B/gemma-4-12b...)
    name: str                      # 文件名
    model_path: Path               # 模型绝对路径
    size_gb: float                 # 模型体积 (GB)
    is_multimodal: bool            # 是否为多模态模型
    mmproj_path: Optional[Path]    # 配套视觉投影层路径 (若有)


class ModelScanner:
    def __init__(self, root_dir: Path):
        self.root_dir = Path(root_dir)

    def scan(self) -> List[ModelInfo]:
        """递归扫描所有 GGUF，分类基模与 mmproj 并完成自动绑定"""
        if not self.root_dir.exists():
            raise FileNotFoundError(f"模型根目录不存在: {self.root_dir}")

        all_gguf = list(self.root_dir.rglob("*.gguf"))
        
        # 1. 拆分常规模型与视觉投影文件 (mmproj)
        base_models: List[Path] = []
        mmproj_files: List[Path] = []

        for p in all_gguf:
            filename_lower = p.name.lower()
            if filename_lower.startswith("mmproj") or "mmproj" in filename_lower:
                mmproj_files.append(p)
            else:
                base_models.append(p)

        # 2. 对每个常规基模进行 mmproj 嗅探绑定
        results: List[ModelInfo] = []
        for model_path in base_models:
            matched_mmproj = self._find_matching_mmproj(model_path, mmproj_files)
            
            size_gb = round(os.path.getsize(model_path) / (1024 ** 3), 2)
            rel_path = model_path.relative_to(self.root_dir).as_posix()

            results.append(ModelInfo(
                id=rel_path,
                name=model_path.name,
                model_path=model_path,
                size_gb=size_gb,
                is_multimodal=matched_mmproj is not None,
                mmproj_path=matched_mmproj
            ))

        # 按相对路径字母序排序
        results.sort(key=lambda x: x.id)
        return results

    def _find_matching_mmproj(self, model_path: Path, mmproj_files: List[Path]) -> Optional[Path]:
        """
        匹配策略:
        1. 优先同目录下完全去除 'mmproj-' 前缀后同名的文件 (如 gemma-4-12b... 匹配 mmproj-gemma-4-12b...)
        2. 若同目录下只有一个 mmproj，则直接默认绑定
        """
        model_dir = model_path.parent
        sibling_mmprojs = [m for m in mmproj_files if m.parent == model_dir]

        if not sibling_mmprojs:
            return None

        # 策略 1: 前缀消除匹配
        target_name = f"mmproj-{model_path.name}".lower()
        for m in sibling_mmprojs:
            if m.name.lower() == target_name:
                return m

        # 策略 2: 同目录孤本回退
        if len(sibling_mmprojs) == 1:
            return sibling_mmprojs[0]

        return None