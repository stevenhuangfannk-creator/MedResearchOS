# 01 · MedResearchOS 设计愿景与核心科研机制

本文档面向医工交叉协作者，说明 **MedResearchOS** 为什么要建成一个“带账本与门禁的研究操作系统”，而不是又一个普通的多轮对话聊天框。

---

## 一、医学与生信科研中 AI 最容易踩的 6 个真坑

1. **把“环境 RNA / 细胞混杂”当成惊天新发现**  
   例如在组织损伤单细胞数据中，中性粒或巨噬细胞表面粘连了破裂基质细胞的游离 mRNA，如果直接看差异基因会得出“免疫细胞高表达纤维胶原”的假阳性；同样，组织芯片里免疫浸润比例变化会把上皮或成纤维细胞的甲基化信号彻底淹没。
2. **把“实验跑崩 / QC 未过”当成“生物学阴性结论”**  
   当测序文库拆鼠失败、抗体通道游离背景过高或样本量过小时，真实结果其实是 **“不可解释（uninterpretable）”**，而普通 Agent 往往会直接总结成“某基因/某通路没有差异（refutes）”。
3. **反复换参数试探导致隐性 p-hacking**  
   同一个队列反复跑不同阈值或子集分割，最后只汇报唯一显著的那一次，却不留下前几次阴性/无效尝试记录。
4. **干实验做到尽头时不会主动刹车切入湿实验**  
   当单细胞共表达矩阵存在严重共线性时，纯算法虚拟敲除（如线性 GRN 模拟）本身就不具备因果分辨力；此时应该诚实停下并设计湿实验断点（如原代细胞 CRISPRi/KO），而不是继续硬编机制故事。
5. **上游改了一个参数，下游图件和结论却悄悄“脱敏漂移”**  
   第 1 步的细胞筛选阈值变了，第 4 步的机制图和论文表述还在沿用旧数字。
6. **Agent 对话越长越遗忘，或者自己悄悄篡改结论**  
   把未经检验的临时草稿直接写进正式知识库，导致“第二套真相”。

---

## 二、MedResearchOS 的六大核心设计支柱

### 1. 双存储职责分离（Zero Second Truth）

- **过程态工作区（`workspace.sqlite` + `blobs/`）**：承载科研日常探索——逻辑分支、草稿、图表附件、湿实验断点、三轴 QC 记录、红队争议记录。可分叉、可回滚、支持幂等重试与崩溃对账。
- **正式科学账本（`data_store/repo/accepted/`，Git Detached-HEAD）**：**唯一正式真相源**。所有被采纳的 `claim_card`、`source_pointer`、`run_receipt`、`negative_vault` 均绑定父提交哈希与摘要不可变追加，支持按任意历史序号 `accepted_seq` 精确时间回放。

### 2. 三轴结果解耦（Three-Axis Result Decoupling）

每次分析或实验评估强制拆开三个正交维度：
- `run_outcome`: `completed | aborted`（流程是否跑完）
- `tech_qc`: `pass | fail | inconclusive`（技术质控是否过关）
- `bio_judgment`: `supports | refutes | uninterpretable`（生物学判断是否成立）

系统在接口层（`422 Unprocessable Entity`）强制执行：**只要 `tech_qc != "pass"`，则 `bio_judgment` 必须为 `"uninterpretable"`，且禁止提交 `negative_result` 提案。**

### 3. 认识论阶梯与作用域绑定（Epistemic Ladder）

科研结论不是非黑即白的布尔值，而是四级状态机：
`hypothesis`（假设） → `observation`（初步观察） → `validated_finding`（多证据确证） → `refuted_or_scoped_out`（被证伪或限定适用范围）。

每条 `claim_card` 必须显式标注 `scope`：
- `species`（物种）
- `disease`（疾病/损伤模型）
- `modality`（技术模态）
- `cohort`（队列标识）

从而防止把“小鼠模型急性期结论”直接无条件外推到“人慢性病临床队列”。

### 4. 阴性档案库与重复检验黄牌（Negative Vault & Multi-Testing Guard）

- 所有确证性运行必须先预登记（`pre_register_run`：固定 `hypothesis_id`、阈值与协变量），再关联实际结局；无论阳性、阴性还是零效应，全量入库 `accepted/episodes/negative_vault/`。
- 探索性检验按 `(dataset_id, claim_id)` 自动计数，**第 3 次起触发 `multiple_testing_warning`**。

### 5. L1 / L2 / L3 三层治理门禁

1. **L1 规则校验**：JSON Schema（`additionalProperties: false`）、字段格式、文件与路径围栏、三轴规则一致性校验。
2. **L2 红队审查**：由独立于执行者的审查视角（人类审查者或独立上下文 Critic Agent）记录异议（`contradictions`）与驳回理由。
3. **L3 人类主权签批**：只有人类操作员在界面确认后，凭本机秘密头 `X-ResearchOS-L3` 签发四元绑定审批令牌 `(proposal_id, proposal_digest, base_commit, expires_at)`，方可将提案正式写入不可变账本。

### 6. 干湿实验断点（Wet-Lab Breakpoints）与跨项目引用锁定

- 当纯计算推理到达因果上限时，分支可以开启 `wet_breakpoints`，写明待裁决问题、预期读出指标、QC 标准和样本别名；湿实验数据回传后调用 `record_readout` 闭环。
- 引用另一条分支或上游公理时，使用 `claim_refs` 钉死 `(claim_id, pinned_rev_id)`；上游变化时只提示 `upstream_changed`，绝不静默覆盖当前论证，需人工显式点击 `adopt_claim_update`。
