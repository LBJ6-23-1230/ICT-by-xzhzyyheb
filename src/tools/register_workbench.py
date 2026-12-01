# -*- coding: utf-8 -*-
"""在网关 app/__init__.py 里注册 workbench 蓝图（缺则补，幂等）。

背景：
  新版前端「导入课表/导入截止」的"预览"调用
      POST /api/v2/workbench/import-preview
  这个路由在 app/api/workbench.py 里。服务器上的网关是旧版：
  既没有这个文件，也没注册蓝图 → 前端显示 "resource not found"。

用法（服务器上，先确认 workbench.py 已上传）：
    python3 tools/register_workbench.py --root /opt/zhixue-v3/server/zhixue-agent-server
    systemctl restart zhixue-v3
"""

from __future__ import annotations

import argparse
import re
import shutil
import sys
from datetime import datetime
from pathlib import Path

BLOCK = '''    from app.api.workbench import workbench_api
    app.register_blueprint(workbench_api)
'''

# 注意：真实文件里注册语句是带缩进的（在 create_app 内部），
# 所以正则必须容忍前导空白，否则永远匹配不到。
ANCHOR_RE = re.compile(
    r"^([ \t]*)app\.register_blueprint\(agentarts_api\)[ \t]*$", re.MULTILINE)


def main() -> None:
    parser = argparse.ArgumentParser(description="注册 workbench 蓝图")
    parser.add_argument("--root", default="/opt/zhixue-v3/server/zhixue-agent-server")
    args = parser.parse_args()
    root = Path(args.root)

    api_file = root / "app/api/workbench.py"
    init_file = root / "app/__init__.py"

    if not api_file.exists():
        print("✗ 缺文件：", api_file)
        print("  请先上传 app/api/workbench.py")
        sys.exit(1)

    text = init_file.read_text(encoding="utf-8")
    if "workbench_api" in text:
        print("· 蓝图已注册，跳过")
        sys.exit(0)

    match = ANCHOR_RE.search(text)
    if not match:
        print("✗ 找不到 app.register_blueprint(agentarts_api) 这一行")
        sys.exit(1)

    insert_at = match.end() + 1
    text = text[:insert_at] + BLOCK + text[insert_at:]

    backup = init_file.with_suffix(".py.bak-" + datetime.now().strftime("%m%d%H%M"))
    shutil.copy2(init_file, backup)
    init_file.write_text(text, encoding="utf-8")
    print("✓ 已注册 workbench_api")
    print("  备份：", backup)
    print("下一步：python3 -m py_compile app/__init__.py && systemctl restart zhixue-v3")


if __name__ == "__main__":
    main()
