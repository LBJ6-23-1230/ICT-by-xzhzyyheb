# 课序 · 大学生复习规划智能体

> 华为 ICT 大赛 创新赛 · 赛题 2：基于华为云 AgentArts 智能体开发平台的 Agent 设计和应用
> 武汉理工大学 · 知行迭代队

课序把「学生今天该学什么」从"凭感觉"变成"有依据、可核验、会随做题结果自动调整"。

---

## 一句话看懂它做什么

```text
上传讲义 → 按资料出题 → 作答 → 确定性判分 → 掌握度变化
                                   ↓
                        错题入库 → 学情诊断 → 计划重排
```

学生真正的困难不是没有题做，而是：错题越攒越多却不知道补哪一块；计划排得漂亮，一遇作业和考试就崩；问 AI「我哪里薄弱」，得到的往往是通用建议，**没有一条能追到自己的数据**。

课序用 **AgentArts 多智能体**把这些串成闭环，并且让界面上的每个数字都能点开看依据。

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
│  ├ wf-diagnosis  学情诊断    │  │ 读：上下文/检索/证据/优先级 │
│  ├ wf-planner    学习规划    │  │ 算：预算裁剪/判分/计划差异  │
│  ├ wf-exercise   按资料出题  │  │ 写：存计划/更新掌握度/重排/ │
│  ├ wf-assessment 评估解读    │  │     记错题                 │
│  └ wf-fallback   兜底应答    │  │ 数据：SQLite               │
└─────────────────────────────┘  └───────────────────────────┘
```

### 核心主张：**模型只判断，不算数**

| 层 | 负责 | 不负责 |
|---|---|---|
| AgentArts | 理解意图、分派、组织语言、解释结果 | 算分数、算预算、改掌握度 |
| 网关 | 会话、事件翻译、聚合调用、降级 | 业务判断 |
| MCP 工具 | 所有确定性计算与数据读写 | 生成式表达 |

由此得到两个可验证的结果：同一份作答，任何人跑都得到同一个分数；平台模型不可用时，分数与解析仍然正确，只是少一句评语。

---

## 快速开始

### 1. 后端（网关 + MCP）

```bash
cd src/server/zhixue-agent-server

# Python 3.12（3.10 也可跑，依赖见 requirements.txt）
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install flask flask-cors python-dotenv openai pypdf pymupdf olefile

cp .env.example .env             # 按需填写
python run.py                    # 默认 http://127.0.0.1:5000
```

打开 `http://127.0.0.1:5000/demo` 即可看到工作台。

### 2. MCP 服务（平台要调的那部分）

```bash
cd src/server/zhixue-agent-server
python -m zhixue_mcp.server --check            # 查看工具清单（应 12 个）
python -m zhixue_mcp.server --host 0.0.0.0 --port 8443 \
  --cert cert.pem --key key.pem                # 起 HTTPS 服务
```

> MCP 必须**公网可达 + HTTPS + API Key**，平台才能连上。

### 3. 鸿蒙 App（可选）

`src/app/` 是 HarmonyOS 工程，用 DevEco Studio 打开；接口地址在 App 的「接口环境」页配置。

---

## 目录结构

```text
课序-AgentArts/
├── README.md                    ← 你正在看的
├── LICENSE
├── .gitignore
├── docs/
│   ├── 工程交接说明.md           工程构成、启动方式、验证范围
│   ├── 材料说明.txt              提交材料清单
│   ├── 平台接入说明.md           ★ MCP / 控制器 / 工作流怎么配（含踩坑）
│   ├── 演示脚本-三分钟.md        ★ 现场怎么演
│   └── SHA256SUMS.txt            提交包校验值
├── materials/                   初赛提交材料（视频因体积未入库）
│   ├── 作品信息收集表.docx
│   ├── 作品介绍-课序.pptx / .pdf
│   ├── 作品设计说明-课序.docx / .pdf
│   └── 团队合照.jpg
└── src/
    ├── app/                     HarmonyOS 工程
    ├── server/zhixue-agent-server/
    │   ├── app/                 网关（API / 服务 / agentarts 客户端）
    │   ├── zhixue_mcp/          MCP 服务（12 个工具 + 契约）
    │   ├── web/index.html       工作台（单文件，无构建链）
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
python ../../tools/verify_agentarts_s3.py           # MCP 端到端（需服务在跑）
```

---

## 环境变量（最小可用集）

```bash
# 网关
AGENTARTS_ENABLED=1
AGENTARTS_MODE=cloud
AGENTARTS_API_STYLE=runtime
AGENTARTS_ENDPOINT=<运行时访问域名>
AGENTARTS_RUNTIME_NAME=<运行时名称>
AGENTARTS_API_KEY=<工作负载身份 Key>
MCP_BASE_URL=https://127.0.0.1:8443
MCP_API_KEY=<MCP Key>
ZHIXUE_DB=sqlite:/abs/path/repository.sqlite

# 出题模型
DASHSCOPE_API_KEY=<百炼 Key>
LLM_MODEL=qwen-plus
```

> ⚠️ 所有凭据只放本地 `.env`，**不要提交到仓库**。`.gitignore` 已排除。

---

## 已知限制

| 项 | 说明 |
|---|---|
| 出题时延 | 2 道题约 8–60 秒，取决于模型；演示建议预生成 |
| 出题偶发失败 | 模型可能给出重复选项，服务端会重试一次，仍失败则如实返回"资料不足" |
| 多用户隔离 | 当前为演示单账号；正式版需接登录与租户隔离 |
| 效果评估 | 已有链路验收（14 项），缺标注集上的量化指标 |

---

## 相关文档

| 想了解 | 看这里 |
|---|---|
| 平台侧怎么配（MCP/控制器/工作流/常见故障） | [docs/平台接入说明.md](docs/平台接入说明.md) |
| 现场怎么演 | [docs/演示脚本-三分钟.md](docs/演示脚本-三分钟.md) |
| 工程怎么跑、验证了什么 | [docs/工程交接说明.md](docs/工程交接说明.md) |
| 提交材料清单 | [docs/材料说明.txt](docs/材料说明.txt) |

---

## 许可证

见 [LICENSE](LICENSE)。
