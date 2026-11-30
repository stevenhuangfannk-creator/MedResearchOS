# MedResearchOS · 可审计医学科研 Agent 操作系统

**MedResearchOS** 是一个面向生物医学与医工交叉研究的**可审计科研状态账本与 Agent 协作底座**。它试图解决一个在真实科研中使用通用 AI 时最痛的问题：

> 普通对话式 AI 擅长“流畅编故事”，却极易在单细胞/组学/临床数据里把技术污染当成生物学发现、把未通过 QC 的跑崩实验当成阴性结论、在反复试错中产生 p-hacking、或在干实验卡住时不会主动切入湿实验断点。

因此，MedResearchOS 并没有一上来只做一层薄薄的 Prompt 聊天壳，而是先用 **v1.0 不可变科研证据账本 + v1.5 过程态工作空间 + Claude-Science 风格三栏工作台** 把防幻觉护栏立住，为后续接入多模型智能体编排与医工工具链留出清晰契约。

---

## 核心设计理念（为什么不只是普通聊天 Agent）

1. **三轴结果解耦（Three-Axis Decoupling）**
   - 严格拆分 `run_outcome`（`completed | aborted`）、`tech_qc`（`pass | fail | inconclusive`）与 `bio_judgment`（`supports | refutes | uninterpretable`）。
   - **硬规则**：只要 `tech_qc != "pass"`，`bio_judgment` 必须锁定为 `"uninterpretable"`，并禁止生成 `negative_result` 证伪提案——从系统层面杜绝“把技术故障误判成科学阴性”。
2. **认识论阶梯与阴性档案库（Epistemic Ladder & Negative Vault）**
   - 主张状态按 `hypothesis -> observation -> validated_finding -> refuted_or_scoped_out` 演化，每条记录强制绑定 `species / disease / modality / cohort` 作用域。
   - 所有确证性结局（含阴性与零结果）全部进入 `negative_vault/`；同一 `(dataset_id, claim_id)` 探索性检验从第 3 次起触发重复检验黄牌。
3. **三层治理门禁（L1 / L2 / L3）**
   - **L1 机械硬核验**：Schema 严格校验（`additionalProperties: false`）、数值/路径/边界检查。
   - **L2 独立红队审校**：独立上下文 Critic 对 Worker 结论提出反驳、混杂警示与边界限定（`contradictions`）。
   - **L3 人类主权签批**：最终账本升格必须由操作员凭本机密钥签发四元绑定令牌（`proposal_id`, `proposal_digest`, `base_commit`, `expires_at`）。
4. **干湿实验断点（Wet-Lab Breakpoints）**
   - 当干实验计算触及因果瓶颈（例如细胞类型污染无法纯靠算法消融、或虚拟敲除受共线性限制归零），系统把计算主线显式挂起为 `wet_breakpoints`，登记预期读出与 QC 标准，待湿实验回传后再恢复推进。
5. **证据级联失效图（Epistemic Makefile）与 `ros://` 分层加载**
   - 上游数据或方法指纹变更时，沿依赖图自动传播 `STALE_EVIDENCE`，明确标注受影响图件与主张。
   - 通过 `ros://` URI 提供 L0 目录 / L1 摘要 / L2 行切片只读读取，避免上下文窗口被整仓塞爆。

---

## 整体架构图

```mermaid
flowchart TB
    UI["Workbench 前端工作台 (React + TypeScript)\n多课题切换 · 逻辑分支 · 证据图件检视 · 红队抽屉 · 干湿断点 · 异常演练"]
    V15["v1.5 过程态工作空间 (workspace.sqlite WAL + blobs/)\nLogical Branches · 乐观锁 CAS · Idempotency · 3-Axis QC · Wet Breakpoints · Contradictions"]
    V10["v1.0 不可变科研证据账本 (researchd: FastAPI + SSE + MCP + Git Detached HEAD)\nL1 Check -> L2 Red-Team -> L3 Token -> CoreWriter Append-Only accepted/ + Negative Vault"]
    MNT["可插拔只读挂载层 (Read-Only Mounts)\n./mounts/skills (领域分析技能与 SOP) | ./mounts/corpus (文献与专题知识库) | ros:// L0-L2"]

    UI <-->|"HTTP /v15 + SSE"| V15
    V15 <-->|"快照冻结 + 跨库对账 (PENDING_SUBMIT / RECONCILE_REQUIRED)"| V10
    V10 -.->|"只读引用与路径围栏"| MNT
    UI -.->|"按需检索定位 locator / SHA-256"| MNT
```

---

## 当前建设进度与协作边界（Phase 0–1 已落地，Phase 2+ 待共建）

| 阶段 | 模块内容 | 当前状态 | 说明 |
| :--- | :--- | :--- | :--- |
| **Phase 0** | v1.0 不可变账本内核与契约审计 | **已完成并冻结** | Git detached-HEAD 双引用事务、L1/L2/L3 审批、Epistemic Makefile、Windows Job Object 隔离 |
| **Phase 1** | v1.5 工作空间后端 + `workbench` 原型 | **已完成并验收** | `workspace.sqlite`、Blobs、乐观锁与崩溃恢复（73/73 pytest 通过）、双课题 Demo 工作台 |
| **Phase 2A** | v3.0 编排内核、不可变 `inputs_vault` 与活体执行闭环 | **已完成并验收** | 双层 `TaskDAG`、四层自清洁记忆、正负双盲哨兵、双轨沙盒、`/v15` 实时运行流与红队盲审（73/73 pytest 通过） |
| **Phase 2B** | 自进化方法卡盲测台与多模型外部编排扩展 | **核心共建推进中** | 离线 Distiller、独立 Steward 私测 Hold-Out 配对评测、毕设消融实验与外部 LLM 适配器 |
| **Phase 3** | 自动化 L2 红队 Critic 与评测基准 | **待开发（核心协作区）** | 自动混杂审查、阴性对照挑战、医学 Agent 防幻觉 Benchmark 与消融实验 |
| **Phase 4** | 开放式医学 Skill / MCP 插件规范 | **待开发（核心协作区）** | 用开源可扩展的医学/医工能力注册表替代本地私有依赖 |

> 详细路线图与可直接认领的毕设/合作方向见 [docs/05_ROADMAP_AND_COLLABORATION.md](docs/05_ROADMAP_AND_COLLABORATION.md)。

---

## 仓库目录导览

| 目录 / 文件 | 用途 |
| :--- | :--- |
| [docs/01_VISION_AND_DESIGN.md](docs/01_VISION_AND_DESIGN.md) | 设计初衷、科研痛点与核心机制白皮书 |
| [docs/02_ARCHITECTURE_RFC_V1.md](docs/02_ARCHITECTURE_RFC_V1.md) | v1.0 账本协议、Git 事务、Epistemic Makefile 与 `ros://` 规范 |
| [docs/03_API_CONTRACT_V15.md](docs/03_API_CONTRACT_V15.md) | v1.5 Workspace API 冻结契约（分支、事件流、断点、三轴 QC、跨库对账） |
| [docs/04_STAGE0_CONTRACT_AUDIT.md](docs/04_STAGE0_CONTRACT_AUDIT.md) | v1.0 核心不变量边界审计报告 |
| [docs/05_ROADMAP_AND_COLLABORATION.md](docs/05_ROADMAP_AND_COLLABORATION.md) | 架构演进路线图与合作开发指南（含 Agent 接入点） |
| [docs/06_MASTER_ARCHITECTURE_BLUEPRINT_V3.md](docs/06_MASTER_ARCHITECTURE_BLUEPRINT_V3.md) | **v3.0 正式启动建造总纲（TaskDAG、四层记忆、方法路由、VR-Evo 自演化与仿真验收全规范）** |
| [schemas/](schemas/) | `proposal`、`claim_card`、`approval_token`、`run_receipt` 四个 JSON Schema |
| [researchos/](researchos/) | 后端引擎源码（`researchd` 服务、Git 账本、`workspace_db`、MCP、Windows 沙盒执行器） |
| [tests/](tests/) | 全套后端单元测试、竞态与崩溃恢复测试（73 个用例） |
| [workbench/](workbench/) | 前端交互工作台（内含 2 个基于公开数据集的脱敏科研 Demo 模板） |
| [scripts/start_workbench.cmd](scripts/start_workbench.cmd) | Windows 双击一键启动工作台脚本 |

---

## 快速上手 Quick Start

### 1. 运行后端引擎与测试（Python >= 3.11）

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[test]"

# 运行全套后端契约与恢复测试
$env:PYTHONDONTWRITEBYTECODE = '1'
.\.venv\Scripts\python.exe -X utf8 -m pytest tests -v

# 初始化本地账本并启动 researchd (默认监听 127.0.0.1:8765)
.\.venv\Scripts\python.exe -X utf8 -m researchos.cli init-store
.\.venv\Scripts\python.exe -X utf8 -m researchos.cli doctor
.\.venv\Scripts\python.exe -X utf8 -m researchos.cli serve
```

> 服务启动后：OpenAPI 文档在 `/docs`，v1.5 工作空间接口在 `/v15/*`，MCP Streamable HTTP 在 `/mcp`，事件流在 `/events`。

### 2. 启动前端工作台（Node.js >= 18）

```powershell
cd workbench
npm install
npm run dev -- --host 127.0.0.1 --port 5173
```

Windows 用户也可直接双击 [scripts/start_workbench.cmd](scripts/start_workbench.cmd) 自动安装依赖并打开 `http://127.0.0.1:5173/`。

工作台内置两个基于公开生物医学数据集构建的 **Demo 模板**（无需启动大模型或挂载外部数据即可完整交互体验分支、干湿断点、红队审查与异常模拟）：
- **Demo 1 · 骨组织早期愈合**：展示单细胞环境污染扣除（decontX）、阳性对照归零止损与暂态基质接力分支、TotalSeq-B 样本去混杂停机救援。
- **Demo 2 · 成纤维细胞生态位与表观记忆**：展示甲基化队列白细胞浸润混杂剥离、药物扰动副作用权衡、虚拟敲除零边界与原代 CRISPRi 湿实验断点。

---

## License

MIT License — 详见 [LICENSE](LICENSE)。
