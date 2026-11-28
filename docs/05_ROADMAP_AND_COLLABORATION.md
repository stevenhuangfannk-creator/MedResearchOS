# 05 · 演进路线图与合作开发指南（Roadmap & Collaboration）

本文档写给一起共建 **MedResearchOS** 的协作者（尤其是负责 **AI Agent 编排层、工具调用、多模型红队与系统评测** 的医工/计算机背景同学）。

---

## 一、目前做到哪了？（边界诚实声明）

目前已经完成并充分测试的是 **“可信科研操作系统底座 + 交互工作台外壳”（Phase 0–1）**：
- **后端已经真正可运行**：`researchos/` 提供完整的 FastAPI + SSE + MCP 服务、Git 不可变账本（`store.py`）、`workspace.sqlite` 过程态分支引擎（`workspace_db.py`、`v15_routes.py`）、Blob 存储与崩溃恢复机制，54 个测试全部通过。
- **前端工作台已经成型**：`workbench/` 实现了“左栏分支导航 + 中栏指令/对话与提案卡片 + 右栏双模式检视器（Evidence Inspector / Artifact Builder）+ 红队审查抽屉 + 干湿实验断点弹窗 + 系统与异常演练弹窗”。
- **还没有接上去的部分（最核心的 Agent 智能层）**：
  - 当前前端对话区 `workbench/src/agent/researchAgentResponder.ts` 还是**确定性 Demo 响应器**，用来演示标准交互流程；
  - 后端的 Planner / Executor（LLM 任务拆解、自动生信/统计脚本执行、PubMed/OpenAlex/ClinicalTrials 实时检索、自动产出图文并注册 Blob）尚未接入真实模型调度。

换句话说：**“防幻觉账本、三轴 QC 铁律、干湿断点协议和交互界面”已经焊死在底层；现在最需要放进去的，是真正聪明的 AI Agent 大脑与医学工程评测体系。**

---

## 二、最适合接手推进的 4 个核心合作方向

### 方向 A：真 Agent 编排引擎与工具/MCP 调用闭环（Core Agent Layer）

- **现状扩展点**：
  - 前端替换入口：[workbench/src/agent/researchAgentResponder.ts](../workbench/src/agent/researchAgentResponder.ts) 接入后端 Agent 流式接口；
  - 后端状态机写入入口：`/v15/branches/{branch_id}/commands`（支持 `add_note`、`attach_artifact`、`open_wet_breakpoint`、`record_qc_assessment`、`prepare_proposal`）以及 `/mcp`。
- **可做的具体工作**：
  - 实现 **Planner → Tool Executor → Artifact Writer** 循环（支持 ReAct / Plan-and-Execute 或 LangGraph/OpenAI Agents/Claude SDK 编排）；
  - 接入真实生物医学与医工工具链：单细胞 QC/Scanpy/Seurat 脚本沙盒执行、医学统计检验（生存分析/差异分析/去混杂）、PubMed / EuropePMC / ClinicalTrials / Ensembl 检索、或医学影像分割/配准工具；
  - 让 Agent 每次跑完工具后，不再只吐一段文字，而是自动调用 `/v15/blobs` 上传图件与表格，并生成带 `provenance` 溯源的 `attach_artifact` 与 `record_qc_assessment`。

### 方向 B：独立上下文 L2 红队 Critic Agent（Adversarial Red-Team Loop）

- **设计目标**：解决“同一个大模型自己写分析又自己夸自己”的问题。
- **可做的具体工作**：
  - 在 Worker Agent 产出初步分析草稿后，自动拉起一个**隔离上下文的 Critic Agent**（只读输入：`handoff_bundle` + 图表 + 统计检验参数，不继承 Worker 的诱导性思考过程）；
  - Critic 专门检查：样本量与技术重复混淆（pseudoreplication）、缺失阴性对照、多重检验未校正、强行因果推断（correlation ≠ causation）；
  - 输出结构化质疑，直接通过 `record_contradiction` 与 `POST /proposals/{pid}/red-review` 写入系统，未解决前锁定 L3 升格按钮。

### 方向 C：开放式医学 Skill & Corpus 插件标准（替代私有挂载）

- **现状扩展点**：[researchos/context_uri.py](../researchos/context_uri.py) 实现了 `ros://` L0/L1/L2 分层按需加载协议。
- **可做的具体工作**：
  - 定义一套开源标准的 `mounts/skills/<skill_name>/SKILL.md + manifest.json` 规范，让临床/生信/医学影像技能像乐高积木一样被按需挂载与触发；
  - 优化 `ros://` 检索（结合本地向量索引或 BM25 / FTS5）以降低长文献与多组学方案注入时的 Token 消耗。

### 方向 D：医学科研 Agent 防幻觉评测基准（Benchmark & Ablation — 毕设高价值亮点）

- **学术价值**：非常适合作为医学工程本科/研究生毕设的核心实验章节！
- **可做的具体工作**：
  - 构建一套包含 20–50 个“真实医学陷阱”的评测任务集（例如：故意混入高环境 RNA 污染的单细胞数据、抗体标签游离偏倚文库、多时间点免疫浸润混杂芯片、低效价无法解释的技术失败实验）；
  - 对比三组配置在**假阳性抑制率、技术失败误判率（是否错误得出 refutes）、证据可溯源率、重复检验识别率**上的量化差异：
    1. **Baseline 1**：单 LLM 直接对话；
    2. **Baseline 2**：普通 ReAct + Code Interpreter Agent；
    3. **Ours（MedResearchOS）**：三轴 QC 约束 + 阴性档案库 + L2 独立红队 Critic + 干湿实验断点约束。

---

## 三、协作开发约定

1. **守住不可变契约**：尽量不要破坏 `schemas/*.schema.json`、`docs/03_API_CONTRACT_V15.md` 与 `tests/` 里已冻结的 54 项底座约束；新能力优先在 `researchos/agent/`（新模块）与 `workbench/src/agent/` 中扩展，并通过 `/v15/*` 与 `CoreWriter` 与底座交互。
2. **任何改动后跑两项回归检查**：
   - 后端：`python -X utf8 -m pytest tests -v`
   - 前端：`cd workbench && npm run build`
3. **不提交大体积数据与私有凭证**：原始 `.h5ad`/`.rds`/`.dcm`/患者隐私数据与 API Key 均不入库（保持在 `.gitignore` 外）。
