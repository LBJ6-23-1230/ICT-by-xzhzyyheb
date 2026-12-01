# -*- coding: utf-8 -*-
"""把 chat_llm.llm_ready() 从"只看 DASHSCOPE_API_KEY"改成"看运行时配置"。

背景：
  服务器上的旧实现是
      def llm_ready() -> bool:
          return bool(os.getenv("DASHSCOPE_API_KEY", "").strip())
  换成华为云 MaaS（LLM_BASE_URL + LLM_API_KEY）后，这个判断恒为 False，
  于是出题工具一律返回 TOOL_UNAVAILABLE（"服务器未配置出题模型"）。

  只替换这一个函数体，不动文件其他部分——避免引入版本差异。

用法：
    python3 tools/patch_llm_ready.py --file /opt/zhixue/app/agent/chat_llm.py
    systemctl restart zhixue-mcp
"""

from __future__ import annotations

import argparse
import re
import shutil
import sys
from datetime import datetime
from pathlib import Path

OLD = '''def llm_ready() -> bool:
    return bool(os.getenv("DASHSCOPE_API_KEY", "").strip())
'''

NEW = '''def llm_ready() -> bool:
    """是否具备文本模型能力。

    不能只看 DASHSCOPE_API_KEY：换成华为云 MaaS 后用的是
    LLM_BASE_URL + LLM_API_KEY，旧判断会恒为 False，
    表现为出题工具一律返回 TOOL_UNAVAILABLE。
    """
    from app.services.llm_runtime import configuration
    return bool(configuration()[0])
'''


def patch(path: Path) -> int:
    text = path.read_text(encoding="utf-8")

    if "不能只看 DASHSCOPE_API_KEY" in text:
        print("· 补丁已存在，跳过")
        return 0

    if OLD in text:
        text = text.replace(OLD, NEW, 1)
        print("✓ 精确匹配，已替换")
    else:
        # 兜底：正则替换整个函数（缩进/空行可能不同）
        pattern = re.compile(
            r"def llm_ready\(\) -> bool:\s*\n(?:[ \t]+.*\n)+", re.MULTILINE)
        if not pattern.search(text):
            print("✗ 找不到 llm_ready 定义")
            return 1
        text = pattern.sub(NEW, text, count=1)
        print("✓ 正则匹配，已替换")

    backup = path.with_suffix(path.suffix + ".bak-" + datetime.now().strftime("%m%d%H%M"))
    shutil.copy2(path, backup)
    path.write_text(text, encoding="utf-8")
    print("已写入", path)
    print("备份：", backup)
    print("下一步：systemctl restart zhixue-mcp")
    return 0


def main() -> None:
    parser = argparse.ArgumentParser(description="修复 llm_ready 判断")
    parser.add_argument("--file", default="/opt/zhixue/app/agent/chat_llm.py")
    args = parser.parse_args()
    sys.exit(patch(Path(args.file)))


if __name__ == "__main__":
    main()
