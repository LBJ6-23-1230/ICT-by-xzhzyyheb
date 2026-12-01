# -*- coding: utf-8 -*-
"""给旧版 chat_llm.py 补上视觉相关函数（缺则补，幂等）。

背景：
  服务器上的 chat_llm.py 是旧版，没有 vision_ready()/vision_model()。
  新版 study_import 判"能不能识别图片"会调 vision_ready()，于是 AttributeError。

  这里只**追加缺失的函数**，不动原有实现——比整份覆盖安全得多。

用法：
    python3 tools/patch_chat_llm_vision.py --file /opt/zhixue/app/agent/chat_llm.py
    systemctl restart zhixue-mcp zhixue-v3
"""

from __future__ import annotations

import argparse
import shutil
import sys
from datetime import datetime
from pathlib import Path

APPEND = '''

# ---------------------------------------------------------------- 视觉能力（补丁追加）
# 旧版没有这两个函数；视觉与文本可以是不同供应商（文本走 MaaS、图像走百炼）。
def vision_model() -> str:
    import os
    return os.getenv("LLM_VL_MODEL", "").strip() or "qwen-vl-plus"


def vision_ready() -> bool:
    """是否具备识图能力：只看视觉配置，不拿文本模型顶替。"""
    from app.services.llm_runtime import vision_configuration
    return bool(vision_configuration()[0])

'''


def patch(path: Path) -> int:
    text = path.read_text(encoding="utf-8")

    if "def vision_ready(" in text:
        print("· vision_ready 已存在，跳过")
        return 0
    if "def _call_llm_with_image" not in text:
        print("⚠ 这个文件里连 _call_llm_with_image 都没有，差异较大；")
        print("  建议整份覆盖仓库版本，而不是打补丁。")
        return 1

    text = text.rstrip("\n") + "\n" + APPEND
    backup = path.with_suffix(path.suffix + ".bak-" + datetime.now().strftime("%m%d%H%M"))
    shutil.copy2(path, backup)
    path.write_text(text, encoding="utf-8")
    print("✓ 已追加 vision_model / vision_ready")
    print("  备份：", backup)
    print("下一步：python3 -m py_compile → systemctl restart zhixue-mcp zhixue-v3")
    return 0


def main() -> None:
    parser = argparse.ArgumentParser(description="补 chat_llm 视觉函数")
    parser.add_argument("--file", default="/opt/zhixue/app/agent/chat_llm.py")
    args = parser.parse_args()
    sys.exit(patch(Path(args.file)))


if __name__ == "__main__":
    main()
