import os
import logging
from pathlib import Path

from dotenv import load_dotenv
load_dotenv(Path(__file__).resolve().parents[1] / ".env", override=False, encoding="utf-8-sig")

from flask import Flask, g, make_response, redirect, request
from flask_cors import CORS

from app.api.auth import auth_api, configure_auth_repository
from app.api.agentarts_api import agentarts_api, configure_agentarts
from app.api.demo import configure_demo_repository, demo_api, ensure_demo_data
from app.api.chat import chat_api, configure_chat_repository
from app.api.exercises import exercises_api
from app.api.experiments import experiments_api
from app.api.knowledge import configure_knowledge_repository, knowledge_api
from app.api.plans import plans_api
from app.api.partner_match import (
    configure_partner_match_repository,
    partner_match_api,
)
from app.api.partner_invite import (
    configure_partner_invite_repository,
    partner_invite_api,
)
from app.api.profile import profile_api
from app.api.proactive import proactive_api
from app.api.schedule_import import schedule_import_api
from app.api.traces import traces_api
from app.api.workflows import configure_workflows_repository, workflows_api
from app.api.wrong_book import configure_wrong_book_repository, wrong_book_api
from app.api.focus import configure_focus_repository, focus_api
from app.auth import service as auth_service
from app.repositories.factory import open_repository, repository_path as configured_repository_path

CONTRACT_VERSION = "api-contract-v0.3"

#: 允许的跨域来源（正则）。原先写的是裸 `CORS(app)` —— 那会**反射任意 Origin**，
#: 任何网站都能带着用户的凭据调本服务，是评审时的明确安全扣分点。
#:
#: 收紧后只放行本机开发与常见调试端口。注意**不能收得太死**：HarmonyOS 真机
#: 通过局域网 IP 访问（`http://192.168.x.x:5000`），桌面预览与浏览器调试
#: 又会用 `localhost` / `127.0.0.1` 的不同端口，把这三类都挡住会让联调直接失效。
#:
#: 需要额外放行（如把服务暴露到局域网给真机、或部署到测试机）时用环境变量覆盖：
#:
#: ```
#: ZHIXUE_CORS_ORIGINS=http://192.168.1.20:*,http://10.0.2.2:*
#: ```
#: 填 `*` 可临时恢复"反射任意 Origin"（**仅供本地排障，不要带进答辩现场**）。
_DEFAULT_CORS_ORIGINS = (
    r"http://localhost(:\d+)?",
    r"http://127\.0\.0\.1(:\d+)?",
    r"http://\[::1\](:\d+)?",
    # 私有网段：HarmonyOS 真机 / 模拟器访问开发机
    r"http://10\.\d{1,3}\.\d{1,3}\.\d{1,3}(:\d+)?",
    r"http://192\.168\.\d{1,3}\.\d{1,3}(:\d+)?",
    r"http://172\.(1[6-9]|2\d|3[01])\.\d{1,3}\.\d{1,3}(:\d+)?",
)


def _cors_origins() -> list[str]:
    """解析允许的跨域来源；环境变量优先。"""
    raw = (os.getenv("ZHIXUE_CORS_ORIGINS") or "").strip()
    if not raw:
        return list(_DEFAULT_CORS_ORIGINS)
    if raw == "*":
        return ["*"]
    return [item.strip() for item in raw.split(",") if item.strip()]


def _report_repository_state(path: Path, repository) -> None:
    """启动时把「账号库在哪个文件、里面有多少账号」打到控制台。

    为什么需要：`data/repository.json` 是**运行期状态** —— 它既在 `.gitignore` 里
    （第 23 行），也在交付打包的排除表里（`tools/build_submission_zip.py` 的
    `EXCLUDE_NAMES`）。也就是说：**换一份新检出的工程、或重新解压一次交付包，
    之前注册的账号就是不在的**，只能重新注册。

    这本身是有意为之（免得几十个联调测试账号被打进交付物），但现场完全看不出线索 ——
    实测反馈「把 DevEco Studio 和模拟器全部关掉再打开项目就要重新注册了」，
    排查时只能靠猜。把路径与账号数直接打在启动输出里，这种情况一眼可判：
    账号数是 0 就说明换库了；账号数不为 0 而 App 仍要重新登录，那就是
    模拟器侧的 preferences 被冷启动清掉了，方向完全不同。
    """
    try:
        users = repository.ids("users")
        sessions = repository.ids("sessions")
    except Exception as error:  # noqa: BLE001 - 诊断信息绝不影响启动
        print(f"  [数据] 无法读取账号库统计: {error}")
        return
    print(f"  [数据] 账号库   : {getattr(repository, 'path', path)}")
    print(f"  [数据] 已存账号 : {len(users)} 个 · 会话 {len(sessions)} 个"
          + ("   ← 空库：之前注册的账号不在这个文件里" if not users else ""))


def create_app(repository_path: str | Path | None = None, *, local_guest: bool = False) -> Flask:
    from app.settings import load_environment, validate_config, demo_enabled, production
    load_environment()
    validate_config()
    if local_guest and (production() or not demo_enabled() or
                        os.getenv("ZHIXUE_DB", "").partition(":")[0].strip().lower() != "sqlite"):
        raise RuntimeError("Local guest mode requires a local SQLite demo repository")
    event_logger = logging.getLogger("zhixue")
    event_logger.setLevel(logging.INFO)
    if not event_logger.handlers:
        event_logger.addHandler(logging.StreamHandler())
    app = Flask(__name__)
    app.config['MAX_CONTENT_LENGTH'] = 16 * 1024 * 1024
    if local_guest:
        app.config["TRUSTED_HOSTS"] = ["localhost", "127.0.0.1"]
    else:
        _origins = _cors_origins()
        CORS(app, resources={r"/*": {"origins": _origins if _origins != ["*"] else "*"}})
    # 数据文件优先级：显式入参 > 环境变量 `ZHIXUE_REPOSITORY` > 仓库内默认文件。
    #
    # 为什么需要环境变量这条路径：`integration/run_liantiao4.py` 会**真的启动
    # 后端并实跑 80+ 个 HTTP 检查**，其中包括注册账号、练习提交、工作流推进。
    # 这些都写进默认的 `data/repository.json`，于是每跑一次联调，交付包里就多
    # 十几个测试账号 —— 实测源后端包的 repository.json 被这样撑到 324 KB
    # （158 个 `u-xxxxxxxxxxxx` 测试用户 + 254 个会话），而干净演示基线只要 38 KB。
    # 让联调把数据写到临时文件，交付包才能保持干净。
    path = configured_repository_path(repository_path)
    repository = open_repository(path)
    app.extensions["repository"] = repository
    app.config["DEMO_ENABLED"] = demo_enabled()
    if getattr(repository, "durable_jobs", False):
        from sqlalchemy.exc import DBAPIError, TimeoutError as DatabaseTimeout
        def database_unavailable(error):
            event_logger.warning("database_request_failed request_id=%s", getattr(g, "request_id", ""))
            return {"errorCode": "SERVICE_UNAVAILABLE", "message": "服务暂时不可用，请稍后重试", "details": None}, 503
        app.register_error_handler(DBAPIError, database_unavailable)
        app.register_error_handler(DatabaseTimeout, database_unavailable)
    if not os.getenv("ZHIXUE_QUIET"):
        _report_repository_state(path, repository)
    configure_demo_repository(repository)
    if demo_enabled():
        ensure_demo_data()
    configure_workflows_repository(repository)
    configure_auth_repository(repository)
    configure_knowledge_repository(repository)
    # 对话层的画像落盘钩子：让"更新档案"意图真的写进 profiles
    # （此前 chat 层没有仓储，导致"已帮你更新信息"是无据可依的假成功）。
    configure_chat_repository(repository)
    configure_wrong_book_repository(repository)
    configure_focus_repository(repository)
    # 搭子邀请：真正跨账号的"发起 → 收到 → 接受 / 不接受 / 无视"。
    # 原先后端没有任何邀请实体，前端那个按钮只写本机内存（见 partner_invite.py 的模块文档）。
    configure_partner_invite_repository(repository)
    # 匹配接口需要读 `users` / `profiles` 才能把**真实账号**并进候选人列表 ——
    # 不注入的话候选人只剩 mock 的小红/小刚，两个真实用户永远匹配不到彼此。
    configure_partner_match_repository(repository)
    # AgentArts 网关：配置在启动时读取一次，缺项或未开启都**不阻塞启动** ——
    # 进程起不来比"云端未配置"更难排查。缺失会在 /api/v2 上返回 503 + 具体缺哪个变量。
    configure_agentarts(repository)
    app.register_blueprint(demo_api)
    app.register_blueprint(auth_api)
    app.register_blueprint(chat_api)
    # /api/v2/agent/*：AgentArts 主链路（云端智能体 + SSE）。与 /api/agent/chat 并存：
    # 后者是本地降级通道，前者才是比赛要展示的平台链路。
    app.register_blueprint(agentarts_api)
    from app.api.workbench import workbench_api
    app.register_blueprint(workbench_api)
    from app.api.workbench_auth import PUBLIC_PATHS, workbench_auth
    from app.api.workbench_huawei import PUBLIC_PATHS as HUAWEI_PUBLIC_PATHS, workbench_huawei
    app.register_blueprint(workbench_auth)
    app.register_blueprint(workbench_huawei)
    app.register_blueprint(profile_api)
    app.register_blueprint(plans_api)
    app.register_blueprint(partner_match_api)
    app.register_blueprint(partner_invite_api)
    app.register_blueprint(exercises_api)
    app.register_blueprint(experiments_api)
    app.register_blueprint(traces_api)
    app.register_blueprint(workflows_api)
    app.register_blueprint(proactive_api)
    app.register_blueprint(knowledge_api)
    app.register_blueprint(schedule_import_api)
    app.register_blueprint(wrong_book_api)
    from app.api.learning_upgrade import learning_upgrade_api
    app.register_blueprint(learning_upgrade_api)
    from app.api.learning_records import learning_records_api
    app.register_blueprint(learning_records_api)
    from app.api.partner_inbox import partner_inbox_api
    app.register_blueprint(partner_inbox_api)
    app.register_blueprint(focus_api)
    from app.api.reminders import reminders_api
    app.register_blueprint(reminders_api)
    from app.api.learning_data import learning_data_api
    app.register_blueprint(learning_data_api)
    from app.api.device_collaboration import device_collaboration_api
    app.register_blueprint(device_collaboration_api)
    from app.api.shared_focus import shared_focus_api
    app.register_blueprint(shared_focus_api)
    from app.api.study_tasks import study_tasks_api
    app.register_blueprint(study_tasks_api)

    @app.before_request
    def resolve_optional_identity():
        """无凭据可使用演示身份；无效或过期凭据不得降级为游客。"""
        g.current_user = None
        g.auth_token = ""
        if local_guest and request.path.startswith("/api/"):
            origin = request.headers.get("Origin")
            if origin is not None and origin != request.host_url.rstrip("/"):
                return {"errorCode": "FORBIDDEN", "message": "本地游客只接受本机工作台的请求"}, 403
            if request.path.startswith(("/api/v1/auth/", "/api/v2/workbench/auth/",
                                        "/api/v2/workbench/account")):
                return {"errorCode": "NOT_FOUND", "message": "本地游客无需账号"}, 404
            g.current_user = {"userId": auth_service.DEMO_USER_ID}
            return None
        token = auth_service.parse_bearer(request.headers.get("Authorization"))
        if request.method == "OPTIONS":
            return None
        if request.headers.get("Authorization") is not None and not token:
            return {"errorCode": "UNAUTHORIZED", "message": "invalid authorization", "details": None}, 401
        if token:
            user = auth_service.resolve_session(repository, token)
            if user is None:
                return {"errorCode": "UNAUTHORIZED", "message": "invalid or expired session", "details": None}, 401
            if user is not None:
                g.current_user = user
                g.auth_token = token
                if (auth_service.needs_password_setup(user) and request.path.startswith("/api/")
                        and request.path not in {"/api/v1/auth/me", "/api/v1/auth/logout",
                            "/api/v1/auth/change-password", "/api/v1/auth/account", "/api/v1/auth/status"}):
                    return {"errorCode": "PASSWORD_SETUP_REQUIRED", "message": "请先设置登录密码", "details": None}, 403
        if not demo_enabled() and request.path.startswith("/api/"):
            public = {"/api/status", "/api/agent/health", "/api/v1/auth/status", "/api/v1/auth/register",
                      "/api/v1/auth/login", "/api/v1/auth/phone/login", "/api/v1/auth/login-or-register",
                      "/api/v1/auth/send-code", "/api/v1/auth/verify-code", "/api/v1/auth/login-with-huawei"}
            if "/demo/" in request.path or request.path.startswith("/api/v1/experiments"):
                return {"errorCode": "NOT_FOUND", "message": "resource not found", "details": None}, 404
            public_paths = public | PUBLIC_PATHS | HUAWEI_PUBLIC_PATHS
            if not g.current_user and request.path not in public_paths:
                return {"errorCode": "UNAUTHORIZED", "message": "请先登录", "details": None}, 401

    @app.before_request
    def require_contract_version():
        """契约版本校验（api-contract-v0.3）。

        规则：`/api/v1/**` 只要带了 `X-API-Contract-Version` 头，就必须等于当前冻结版本；
        不带头则放行，便于用浏览器 / curl 手工抽查接口做答辩演示。

        `/api/agent/*`（聊天层与连通性探针）不做版本校验——否则前端在版本不匹配时
        会把「契约不一致」误读成「后端不可用」，把可诊断的问题变成不可诊断的问题。
        """
        if request.path.startswith("/api/v1"):
            supplied = request.headers.get("X-API-Contract-Version", "")
            if supplied and supplied != CONTRACT_VERSION:
                return {
                    "errorCode": "CONTRACT_VERSION_MISMATCH",
                    "message": f"请使用 X-API-Contract-Version: {CONTRACT_VERSION}",
                    "details": None,
                }, 409

    @app.get("/health")
    def health_check():
        return {"status": "ok"}

    @app.get("/ready")
    def readiness_check():
        try:
            if hasattr(repository, "check_ready"):
                repository.check_ready()
            else:
                repository.ids("users")
            return {"status": "ready"}
        except Exception:
            return {"status": "unavailable"}, 503

    @app.before_request
    def start_request_trace():
        import uuid
        g.request_id = uuid.uuid4().hex

    @app.after_request
    def attach_request_trace(response):
        response.headers["X-Request-ID"] = getattr(g, "request_id", "")
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Cache-Control"] = "no-store"
        return response

    @app.get("/")
    def service_index():
        preferred = request.accept_mimetypes.best_match(("text/html", "application/json"))
        response = make_response(service_status()) if preferred == "application/json" else redirect("/demo")
        response.vary.add("Accept")
        return response

    @app.get("/api/status")
    def service_status():
        """公开服务状态，方便部署和联调探测。"""
        from app.agent import chat_llm
        from app.agentarts import AgentArtsConfig

        agentarts = AgentArtsConfig.from_env()
        return {
            "service": "知序方舟 · 统一后端",
            "contractVersion": CONTRACT_VERSION,
            "layers": {
                "naturalLanguage": "/api/agent/chat",
                "workflow": "/api/v1/*",
                "auth": "/api/v1/auth/*",
                # 比赛主链路：云端 AgentArts 多智能体（SSE）
                "cloudAgent": "/api/v2/agent/chat",
            },
            "agentarts": {
                "mode": agentarts.mode,
                "ready": agentarts.ready(),
                "reason": agentarts.blocking_reason(),
            },
            "llm": {
                "ready": chat_llm.llm_ready(),
                "model": chat_llm.llm_model(),
            },
            "auth": {
                "mode": "bearer-or-demo" if demo_enabled() else "bearer",
                "localGuest": local_guest,
                "guestUserId": auth_service.DEMO_USER_ID if demo_enabled() else None,
                "note": "游客仅访问 demo-user；真实用户数据需要有效会话",
            },
        }

    @app.errorhandler(404)
    def handle_not_found(error):
        return {"errorCode": "NOT_FOUND", "message": "resource not found", "details": None}, 404

    @app.errorhandler(400)
    def handle_bad_request(error):
        return {"errorCode": "BAD_REQUEST", "message": "invalid request", "details": None}, 400

    @app.errorhandler(500)
    def handle_internal_error(error):
        return {"errorCode": "INTERNAL_ERROR", "message": "internal server error", "details": None}, 500

    # ---------------------------------------------------------------- 其余 HTTP 错误
    #
    # Flask 默认只把 404/400/500 交给我们上面注册的处理器；**方法不允许**（405）
    # 与 **URI 过长**（414）默认返回 HTML 错误页。而前端 `ApiResponseValidator`
    # 与联调脚本都按 `{errorCode, message, details}` 解析 JSON ——
    # 拿到 HTML 会直接解析失败，表现为"后端崩了"，实际只是用错了方法。
    #
    # 实测触发方式：
    #   · `GET /api/v1/workflows`（该端点只接受 POST）→ 405
    #   · 超长 query string 或超长路径 → 414
    @app.errorhandler(405)
    def handle_method_not_allowed(error):
        return {
            "errorCode": "BAD_REQUEST",
            "message": "method not allowed for this endpoint",
            "details": {"method": request.method, "path": request.path},
        }, 405

    @app.errorhandler(414)
    def handle_uri_too_long(error):
        return {
            "errorCode": "BAD_REQUEST",
            "message": "request URI too long",
            "details": {"pathLength": len(request.full_path or "")},
        }, 414

    @app.errorhandler(415)
    def handle_unsupported_media_type(error):
        return {
            "errorCode": "BAD_REQUEST",
            "message": "unsupported media type; use application/json",
            "details": {"contentType": request.content_type},
        }, 415

    @app.errorhandler(413)
    def handle_payload_too_large(error):
        return {
            "errorCode": "BAD_REQUEST",
            "message": "request payload too large",
            "details": None,
        }, 413

    return app
