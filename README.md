# 知序方舟——基于华为云AgentArts的大学生学情诊断与动态复习规划智能体

> 华为 ICT 大赛 创新赛 · 赛题 2：基于华为云 AgentArts 智能体开发平台的 Agent 设计和应用
> 武汉理工大学 · TripleCore队

知序方舟把「学生今天该学什么」从"凭感觉"变成"有依据、可核验、会随做题结果自动调整"。

---

## 一句话看懂它做什么

```text
上传讲义 → 按资料出题 → 作答 → 确定性判分 → 掌握度变化
                                   ↓
                        错题入库 → 学情诊断 → 计划重排
```

学生真正的困难不是没有题做，而是：错题越攒越多却不知道补哪一块；计划排得漂亮，一遇作业和考试就崩；问 AI「我哪里薄弱」，得到的往往是通用建议，**没有一条能追到自己的数据**。

知序方舟用 **AgentArts 多智能体**把这些串成闭环，并在工作台展示学习证据、工具结果和运行记录。

---

## 公网试用

- [知序方舟工作台](https://47.117.30.108/demo)是默认入口，支持账号名注册和密码登录。新对话默认走 AgentArts。在 Chrome 或 Edge 中允许麦克风后，可先编辑转写稿，再发送给对话。
- Windows 下载项目后，双击根目录的 `open-workbench.cmd` 或直接运行 `src/start-all.ps1` 都会打开公网工作台。登录页底部的「本地游客体验」用于体验独立演示数据。
- 服务器运行 PostgreSQL，网关、两个后端实例和 MCP 共享该数据库。AgentArts 云端已联通，学习管家可以通过 MCP 读取当前账号的课程。
- 舟管家的课程录入和改期使用 AgentArts 专用工作流 `wf-course-entry`。改期先展示原日期和新日期，确认后由工作台保存。
- 登录页的「忘记密码？其他方式登录」浮窗提供通行密钥、人脸登录和手机号验证修改密码。通行密钥需要为登录来源完成配置，人脸登录依赖设备的生物识别功能，手机号找回需要配置华为云短信并预先验证绑定。
- 公网目前使用账号密码登录。华为账号登录、设备通行密钥和短信找回的启用条件见[配置与验证指南](docs/配置与验证指南.md#6-https通行密钥与短信)。
- [配置与验证指南](docs/配置与验证指南.md)包含服务器部署、PostgreSQL 迁移、AgentArts 工作流、模型接入和验收步骤。

## 界面截图

截图拍自公网工作台，使用独立验收账号录入的测试课程。

**对话工作台** · AgentArts 读回当前账号的课程与考试日期。

![知序方舟对话工作台](docs/screenshots/workbench.png)

**舟管家** · 识别改期指令后展示原日期和新日期，确认才保存。

![舟管家考试改期确认](docs/screenshots/study-butler.png)

**我的方舟** · 交互式 3D 船、知识点海面和方舟币装饰。

![我的方舟展示页](docs/screenshots/my-ark.png)

---

## 架构

```text
┌──────────────── Web 工作台（单页，浏览器）────────────────┐
│ 对话 / 执行记录 / 上传讲义 / 拍题 / 课程表 / DDL / 错题本   │
└──────────────────────────┬───────────────────────────────┘
                           │ SSE
┌──────────────────────────▼───────────────────────────────┐
│ Flask 网关                                               │
│  · 会话与会话引用（sessionRef）                            │
│  · 平台事件归一化（message / workflow / plugin → 内部事件） │
│  · 判分聚合（工具 → 掌握度 → 重排 → 平台点评）              │
│  · 降级分层（平台不可用时，数字与解析仍可用并显式标注）      │
└──────────────┬────────────────────────┬──────────────────┘
               │ Bearer（运行时）        │ X-API-Key
┌──────────────▼──────────────┐  ┌──────▼───────────────────┐
│ AgentArts 多智能体控制器     │  │ MCP 服务（12 个工具）      │
│  ├ wf-butler     学习管家    │  │ 读：上下文/检索/证据/优先级 │
│  ├ wf-diagnosis  学情诊断    │  │ 算：预算裁剪/判分/计划差异  │
│  ├ wf-planner    学习规划    │  │ 写：存计划/更新掌握度/重排/ │
│  ├ wf-exercise   按资料出题  │  │     记错题                 │
│  ├ wf-assessment 评估解读    │  │ 服务器数据：PostgreSQL      │
│  └ wf-fallback   兜底应答    │  │                            │
└─────────────────────────────┘  └───────────────────────────┘
```

> 默认工作流是 `wf-fallback`：它没有工具，只介绍能力并引导用户换问法，**绝不编造数据**。
> `wf-butler` 由意图精确命中，负责"我有哪些课程 / 近期截止"这类查现状的问题。

### 核心主张：**模型只判断，不算数**

| 层 | 负责 | 不负责 |
|---|---|---|
| AgentArts | 理解意图、分派、组织语言、解释结果 | 算分数、算预算、改掌握度 |
| 网关 | 会话、事件翻译、聚合调用、降级 | 业务判断 |
| MCP 工具 | 所有确定性计算与数据读写 | 生成式表达 |

由此得到两个可验证的结果：同一份作答，任何人跑都得到同一个分数；平台模型不可用时，分数与解析仍然正确，只是少一句评语。

---

## 本地开发

日常使用直接打开公网工作台。需要调试代码时，从仓库根目录运行 `powershell -ExecutionPolicy Bypass -File .\src\start-all.ps1 -Local`，或按下面步骤手工启动。

### 1. 后端（网关 + MCP）

```bash
cd src/server/zhixue-agent-server

# Python 3.12（依赖版本已锁定）
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
python -m pip install -r requirements.txt

cp .env.example .env             # 按需填写
python run.py                    # 默认 http://localhost:5000
```

在 Windows 上也可以从仓库根目录运行 `powershell -ExecutionPolicy Bypass -File .\src\start-backend.ps1 -Port 5000`。浏览器打开 `http://localhost:5000/` 后可注册空白账号。本机可用 SQLite，云端对话和平台分派需要配置 AgentArts。

登录后可从「个人中心 → 通行密钥」绑定设备，再从登录浮窗使用该密钥。设备系统提供人脸、指纹或 PIN 验证，工作台保存凭据公钥。在线部署将 `WEBAUTHN_ORIGIN` 设为工作台的 HTTPS 来源，绑定和登录使用同一网址。华为云短信配置成功后，已验证绑定手机号的账号可通过一次性验证码重置密码。

### 2. MCP 服务（平台要调的那部分）

```bash
cd src/server/zhixue-agent-server
python -m zhixue_mcp.server --check            # 查看工具清单（应 12 个）
python -m zhixue_mcp.server --host 0.0.0.0 --port 8443 \
  --cert cert.pem --key key.pem                # 起 HTTPS 服务
```

> MCP 必须**公网可达 + HTTPS + API Key**，平台才能连上。

### 3. HarmonyOS 基线参考

`src/app/` 保留了 HarmonyOS 基线工程。知序方舟学习工作台由浏览器直接访问。

---

## 目录结构

```text
ICT-by-xzhzyyheb/
├── README.md                    ← 你正在看的
├── LICENSE
├── .gitignore
├── docs/
│   ├── 工程交接说明.md           工程构成、启动方式、验证范围
│   ├── 00-材料说明.txt           提交材料清单
│   ├── 配置与验证指南.md          从本机启动到公网验收
│   ├── 平台接入说明.md           ★ MCP / 控制器 / 工作流怎么配（含踩坑）
│   ├── 演示脚本-三分钟.md        ★ 现场怎么演
│   └── SHA256SUMS.txt            提交包校验值
├── materials/                   初赛归档材料（沿用提交时文件名，视频未入库）
│   ├── 作品信息收集表.docx
│   └── 团队合照.jpg
└── src/
    ├── app/                     HarmonyOS 工程
    ├── server/zhixue-agent-server/
    │   ├── app/                 网关（API / 服务 / agentarts 客户端）
    │   ├── zhixue_mcp/          MCP 服务（12 个工具 + 契约）
    │   ├── web/                 工作台页面（无构建链）
    │   └── data/                题库等静态数据
    ├── contracts/               接口契约与 fixture
    ├── tools/                   自检与运维脚本
    └── verification/            浏览器复核脚本与截图
```

---

## 关键设计（改动前请先读）

1. **知识点是主键**：任何"说法"先归一成 `kpId`，**禁止拿名字当 ID**；简称有歧义时不猜。
2. **知识点必须属于课程**：`courses → knowledge_points.course → profiles.mastery`。
3. **未评估 ≠ 薄弱**：用户自填的知识点 `assessed=false`，诊断只能说"还没测过"。
4. **引文由服务端截取**：模型只给 `sourceIds`，避免润色原文导致整批题作废。
5. **判分只认服务端答案键**：不接受调用方传答案。
6. **降级必须显式标注**：平台不可用时写"本次不可用：<原因>"，不伪装成功。

---

## 自检

```bash
cd src/server/zhixue-agent-server

python -m zhixue_mcp.server --check                 # 12 个工具
python -m pytest tests -q                           # 单元测试
python -m pytest tests/test_mcp_tools.py tests/test_agentarts_gateway.py -q
```

---

## 环境变量

从[环境变量模板](src/server/zhixue-agent-server/.env.example)复制本机配置。服务器使用受权限保护的环境文件或密钥管理服务。

| 组件 | 配置 |
|---|---|
| 本机数据库 | `ZHIXUE_DB=sqlite` |
| 服务器数据库 | `ZHIXUE_DB=postgresql`，`DATABASE_URL` 使用 `postgresql+psycopg`，首次启动前运行 Alembic |
| AgentArts | `AGENTARTS_MODE=cloud`，`AGENTARTS_API_STYLE=runtime`，填写区域、运行时地址、名称、端点别名和工作负载 Key |
| MCP | 网关配置 `MCP_BASE_URL`，MCP 服务、网关及 AgentArts 使用同一个 `MCP_API_KEY` |
| 文本与视觉模型 | `LLM_BASE_URL`、`LLM_API_KEY`、`LLM_MODEL`，视觉模型可用 `LLM_VL_*` 单独配置 |
| 登录恢复 | `WEBAUTHN_ORIGIN` 填固定 HTTPS 来源，手机号验证填写 `HUAWEI_SMS_*` |

可复制的配置、部署顺序与故障排查见[配置与验证指南](docs/配置与验证指南.md)。

---

## 已知限制

| 项 | 说明 |
|---|---|
| 出题时延 | 2 道题约 8–60 秒，取决于模型；演示建议预生成 |
| 出题偶发失败 | 模型可能给出重复选项，服务端会重试一次，仍失败则如实返回"资料不足" |
| Web 账号 | 支持账号名注册和登录，课程、画像、对话和错题按账号归属读取 |
| 舟管家云端路由 | 已发布 `wf-course-entry`。若云端暂不可用，界面显示实际使用的备用来源 |
| 效果评估 | 已有链路验收（14 项），缺标注集上的量化指标 |

---

## 相关文档

| 想了解 | 看这里 |
|---|---|
| 服务器、数据库、模型、AgentArts、HTTPS 和验收 | [配置与验证指南](docs/配置与验证指南.md) |
| 平台侧怎么配（MCP/控制器/工作流/常见故障） | [docs/平台接入说明.md](docs/平台接入说明.md) |
| 赛题 2、功能清单与知学 Mate 差异 | [功能与基线对照](docs/赛题2功能与基线对照.md) |
| 现场怎么演 | [docs/演示脚本-三分钟.md](docs/演示脚本-三分钟.md) |
| 工程怎么跑、验证了什么 | [docs/工程交接说明.md](docs/工程交接说明.md) |
| 云端联调证据与队友待办 | [云端联调交接单](docs/云端联调交接单.md) |
| 提交材料清单 | [docs/材料说明.txt](docs/00-材料说明.txt) |

---

## 许可证

见 [LICENSE](LICENSE)。
