# -*- coding: utf-8 -*-
"""知序方舟 · 统一后端启动入口（联调收敛后为单一进程、单一端口）。

一个进程同时提供两层能力：

* 自然语言层 —— `POST /api/agent/chat`（LLM 意图识别 + 6 路子 Agent + Qwen-VL 识图）
* 结构化工作流层 —— `/api/v1/**`（真 Agent 循环 + 确定性判分 + 五因子决策 + trace）

启动::

    python run.py                 # 默认 http://0.0.0.0:5000
    $env:PORT=5001; python run.py # 换端口
    python run.py --check         # 只做自检并打印配置，不启动服务

环境变量（可写在同目录 `.env`，参考 `.env.example`）::

    LLM_API_KEY         OpenAI 兼容文本服务的 Key；百炼也可使用 DASHSCOPE_API_KEY
    LLM_BASE_URL        默认 https://dashscope.aliyuncs.com/compatible-mode/v1
    LLM_MODEL           默认 qwen3.8-flash（识图默认 qwen3-vl-plus）
	LLM_TIMEOUT_SECONDS LLM 请求超时秒数，默认 30
    PORT                默认 5000
"""

import argparse
import logging
import os
import sys
from pathlib import Path


def _load_env_file(path: str) -> None:
	"""极简 .env 解析：不覆盖已存在的真实环境变量。"""
	if not os.path.exists(path):
		# 没有 .env 是完全正常的（Key 未配置时聊天层走确定性兜底）。
		# 只在非安静模式下提示，避免污染联调输出。
		if not os.getenv("ZHIXUE_QUIET"):
			print(f"提示：未找到 {os.path.basename(path)}，将使用系统环境变量"
				f"（未配置 DASHSCOPE_API_KEY 时聊天层走确定性规则）")
		return
	from dotenv import load_dotenv
	load_dotenv(path, override=False, encoding="utf-8-sig")


_HERE = os.path.dirname(os.path.abspath(__file__))

_CONTRACT_HINT = "api-contract-v0.3"


def _banner(host, port, *, local_guest=False) -> None:
	from app import CONTRACT_VERSION
	from app.services.llm_runtime import configuration, vision_configuration
	key_ready = bool(configuration()[0])
	vision_ready = bool(vision_configuration()[0])
	from app.agentarts import AgentArtsConfig

	agentarts = AgentArtsConfig.from_env()
	print("=" * 72)
	print("  知序方舟 · 学习工作台后端")
	print("=" * 72)
	print(f"  契约版本   : {CONTRACT_VERSION}")
	print(f"  监听地址   : http://{host}:{port}")
	print(f"  聊天层     : POST /api/agent/chat   (GET /api/agent/health 探针)")
	print(f"  工作流层   : /api/v1/demo|workflows|profile|plans|exercises|traces|agent/proactive|experiments")
	print(f"  云端链路   : POST /api/v2/agent/chat  (mode={agentarts.mode})")
	if agentarts.mode == "cloud" and agentarts.ready():
		print(f"              agentId={agentarts.agent_id}  version={agentarts.agent_version or '（未指定，用最新发布版）'}")
	elif agentarts.mode == "cloud":
		print(f"              未就绪：{agentarts.blocking_reason()}")
	else:
		print(f"              未启用：{agentarts.blocking_reason()}")
	print(f"  文本模型   : {'凭据已配置，待调用验证' if key_ready else '缺少凭据，本地问答使用规则'}")
	print(f"  视觉模型   : {'凭据已配置，待调用验证' if vision_ready else '缺少凭据，题图识别暂不可用'}")
	print(f"  API Key 头 : X-API-Contract-Version: {_CONTRACT_HINT}")
	print("-" * 72)
	print(f"  网页入口   : http://localhost:{port}" + ("/demo?guest=local" if local_guest else "/"))
	print("=" * 72)


def _configure_local_guest():
	directory = Path(_HERE) / "data" / "local-guest"
	os.environ.update(
		PYTHON_DOTENV_DISABLED="1", APP_ENV="development", ZHIXUE_ENV="development",
		DEMO_ENABLED="1", ZHIXUE_ENABLE_DEV_TOOLS="0",
		ZHIXUE_DB="sqlite:" + str(directory / "repository.sqlite"),
		ZHIXUE_CHAT_DIR=str(directory / "chat"), FILE_STORAGE="local",
		FILE_STORAGE_DIR=str(directory / "files"),
		AGENTARTS_ENABLED="0", AGENTARTS_MODE="local", MCP_API_KEY="",
		LLM_API_KEY="", DASHSCOPE_API_KEY="", LLM_VL_API_KEY="",
	)


if __name__ == "__main__":
	parser = argparse.ArgumentParser(description="知序方舟学习工作台后端")
	parser.add_argument("--check", action="store_true", help="只做配置自检，不启动服务")
	parser.add_argument("--port", type=int)
	parser.add_argument("--local-guest", action="store_true", help="使用独立本地库启动本机游客工作台")
	parser.add_argument("--quiet", action="store_true",
		help="关闭 werkzeug 逐请求访问日志（供联调脚本使用，避免刷屏淹没检查结果）")
	args = parser.parse_args()

	if args.quiet:
		os.environ["ZHIXUE_QUIET"] = "1"
		logging.getLogger("werkzeug").setLevel(logging.ERROR)
	if args.local_guest:
		_configure_local_guest()
	else:
		_load_env_file(os.path.join(_HERE, ".env"))
	os.environ.setdefault("DEMO_ENABLED", "0")

	port = args.port if args.port is not None else int(os.getenv("PORT", "5000"))
	if not 1 <= port <= 65535:
		parser.error("port must be between 1 and 65535")
	os.environ["PORT"] = str(port)
	host = "127.0.0.1" if args.local_guest else "0.0.0.0"
	_banner(host, port, local_guest=args.local_guest)
	if args.check:
		sys.exit(0)

	from app import create_app
	application = create_app(local_guest=args.local_guest)
	application.run(host=host, port=port, debug=False)
