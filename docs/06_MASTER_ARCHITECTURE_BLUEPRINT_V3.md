# ResearchOS / MedResearchOS Master Architecture Blueprint v3.0（正式启动建造总纲）

> **文档定位**：本蓝图是正式启动 **ResearchOS / MedResearchOS** 智能体内核与医工协同系统建设的**唯一最高工程指南（Master Launch Specification）**。  
> **汇流底座**：完整融合 ① 分支蓝图 `MEDRESEARCHOS_AGENT_BLUEPRINT_V2`（信息流隔离、时序方法卡、盲测晋升）、② `A0_Agent-Theory-Vault`（`P01–P12` 顶刊理论拆解与 `ADR-001–ADR-006` 制度锁）、③ `Cortex RFC v2` 与六脑路由底座（三主权域、`Omics-Brain` 12 槽位、`Coco-PE × Metaⁿ`、`MedVis` / `SciVoice` 解耦校验）、以及 ④ `ResearchOS v1.0 + v1.5` 既有 54 项回归全绿代码库与双博士课题工作台（`workbench` v0.2）。  
> **定稿机制**：经 **Gemini 4 Carbon（总架构综合与去冗裁剪）** × **GPT-6.2 Astra（统计可识别性、防选择偏倚与自演化数学红队）** × **Codex CLI（现网 SQLite/Git/Runner 逐函数法医探针与实盘仿真验证）** 三方联合审校与代码级实测收敛。

---

## 0. 为什么必须从 v2.0 升级至 v3.0：三方严苛审校检出的 12 项深层漏洞与收口裁决

在将分支草稿 `v2.0` 与 `A0_Agent-Theory-Vault`、`Cortex RFC v2` 及 `researchos/` 真实源码交叉对账时，三方审查抓出了 **12 处若直接开工必致返工、堆积或静默科学伪证的架构断层**，并在 v3.0 中逐一焊死：

| 编号 | 检出方 | v2.0 或既有代码中的真实断层 / 漏洞 | v3.0 最终冻结工程裁决 |
| :---: | :---: | :--- | :--- |
| **G01** | Carbon + RFC v2 | **主权域缺位与 `exit != 0` 越权删细胞**：v2.0 混用“L2”指代执行层与红队，且将 L1 简化为单一通过/失败门；一旦脚本把 `percent.mt < 15%` 写成硬报错，退出码会直接杀死高代谢巨噬/破骨细胞亚群的生物学辩证（违背 `P01 / ADR-001`）。 | 对齐 **三主权域 + 跨域证据契约**；彻底禁用“L2”歧义简称（统称 `Red-Team Reviewer`、`Domain 2 Owner`、`Gates 1–5`）；L1 检查器强制输出四元类型 `permission \| artifact_validity \| scientific_review \| execution_error`，其中 `scientific_review` **严禁删细胞或判死假说**，只触发保留 vs 过滤敏感性分支。 |
| **G02** | Astra | **并发敏感性分支沦为事后挑樱桃（Post-Observation Selection）**：只写“并行跑分支再 `CONVERGENCE_JOIN`”却不区分同估量敏感性与多假说探索，容易变成“哪个分支显著挑哪个”。 | **先锁分母、后跑分子**：解盲前密封 `SealedPlanManifest`（固定 `expected_branch_ids`）；收敛时将结果 **左连接（Left-Join）回密封清单**，严禁只枚举成功产物。严格分离 `SENSITIVITY`（同目标总体估量：`ALL_PASS` 或供者配对 `PRIMARY_BOUNDED`）与 `MULTI_HYPOTHESIS`（`FAMILY` Holm 误差预算分配，缺席分支零释放 $\alpha$）。 |
| **G03** | Codex 内存探针 | **v1.5 逻辑子分支为空且复合外键阻断跨分支继承**：实测 `WorkspaceDB._create_branch` 创建的子分支 `seq=0`、无父事件投影，且 `artifacts` 外键 `(branch_id, parent_artifact_id)` 禁止跨分支指向父产物。 | 保留 v1.5 零拷贝空子分支语义，在 `PARALLEL_FANOUT` 分叉瞬间冻结不可变 **`FrozenInputManifest`**，显式以 `(source_branch_id, artifact_id, created_seq, content_digest)` 绑定跨分支上游输入。 |
| **G04** | Codex 内存探针 | **无关 QC 绕过负结果门禁漏洞**：实测 `WorkspaceDB._intent` 校验 `negative_result` 时只检查同分支存在某条 `tech_qc='pass'`，哪怕该 QC 的 `target_ref` 指向完全无关的旧步骤甚至 `aborted` 运行也能放行。 | 五路决策门（`FIVE_WAY_DECISION_GATE`）强制原子绑定同一五元组 `(step_id, epoch, output_manifest_digest, qc_id, estimand)`，任何跨步骤或跨代际 QC 引用直接 `422/REJECT`。 |
| **G05** | Codex 内存探针 | **高频步骤触发幂等表平方级体积爆炸**：实测 `_finish -> _snapshot -> _save_response` 每条命令保存全量历史快照，仅追加 128 字节笔记在 32 / 64 / 128 步时 `idempotency_records` 即膨胀至 **212 KB → 740 KB → 2.74 MB**。 | 高频微步骤全部落入瞬态 `Run Spool` + 紧凑 `step_run` 摘要回执（仅存 ID 与 SHA-256 指纹），不向 `branch_events` 刷全量快照；仅在里程碑/审批节点提交紧凑事件。 |
| **G06** | Codex 源码审计 | **GC 误删湿实验读出附件（隐式引用孤儿）**：`wet_breakpoints.readout` 中的 `blob_sha256` 仅嵌在 JSON 文本内无 SQLite 外键；若按 `artifacts` 表做 GC 会把湿实验回传凭证误删。 | 建立统一可达性引用表 **`blob_ref(owner_kind, owner_id, digest)`**，根集合覆盖 `accepted/`、家族分支清单（含失败臂）、分歧卡、`negative_vault`、`wet_breakpoints.readout`、规则证据边与待对账 `RECONCILE_REQUIRED`。 |
| **G07** | Astra | **工具抹除内源信号导致“假阴性归咎假说”漏洞**：某去污染或归一化烂卡 `exit=0`、schema 合法、阴性对照干净，但把成纤维真实内源 `Col1a1` 一并抹平或压垮供者间方差，导致区间落零并错误触发 `refutes -> negative_vault`（冤枉生物学假说、放过坏工具）。 | 在信用向量中增设非补偿性 **`v_sentinel_fidelity`（正负双盲哨兵证人）**：同一拟合变换必须同时通过**阴性特异性带 `[-0.1, 0.1]`** 与**盲态内源阳性保留率 `[0.8, 1.2]` + 供者间生物方差恢复率 `[0.8, 1.2]`**。任一哨兵失败立判 `card_fault=True`、`tech_qc=fail`，锁死 `bio_writes=0`。且只有供者级区间**完全落入预设等效带 $[-\Delta_{\text{eq}}, +\Delta_{\text{eq}}]$**（TOST）才准判 `refutes`，单纯跨零（欠功效）一律降级为 `DOWNGRADE_EXPLORATORY`。 |
| **G08** | Astra | **缓存跨等级洗白（`TIER_1` Cache Laundering）**：本地无容器快跑的 `TIER_1` 产物若仅按数据+代码+参数算缓存键，后续挂载只读或重哈希即可伪装成 `TIER_2` 正式确证证据。 | 缓存键强制纳入 `assurance_tier` 与校验器版本，且 `TIER_2` 消费端强制核验从 `inputs_vault` 到当前产物的**全传递闭包认证收据链**；存储可按字节去重，权限绝不跨级复用。 |
| **G09** | Astra + Carbon | **`SCOPED` 专精卡重叠路由歧义与切分刷分（Scope Gerrymandering）**：多张专精卡盲态谓词重叠时靠注册先后或名字排序极易漂移；把槽位切成 20 个微型 scope 可逃避主门槛。 | 将槽位盲态技术枚举冻结为有限字母表 $\mathcal{T}_v$，编译期生成直接寻址分区表 `route[epoch, slot, T_id]`；**任何两张活跃 `SCOPED` 卡在任意 `T_id` 重叠即原子拒绝构建（与注册顺序无关）**。晋升基准评估**完整候选路由策略 $\pi$ 对比现行策略 $d$** 的槽位整体下界与受保护分层无退化（`ADR-006` 等预算对齐）。 |
| **G10** | Astra + A0 (`P03/P10`) | **规则“编译压缩”丢失罕见陷阱与墓碑换皮复活**：把第 10 条文本规则编译成代码时，若只验 2 个样例，可能漏掉罕见边缘态或把 `scientific_review` 误编译成硬删细胞；被撤回规则换个标题又被重新提议。 | 编译压缩必须证明有限枚举域上的**策略等价性**（罕见陷阱仍路由至 `scientific_review` 且 `deleted_cell_ids == ∅`），否则宁可拒收第 11 条新规则；`status: reverted` 墓碑永久记录 `predicate_digest`，换标题亦自动拦截。 |
| **G11** | Astra | **卡片降级 `PROBATION` 漏标负结果库与并发发布竞态**：坏卡曾产出的假阴性躺在 `negative_vault` 未标陈旧；反向索引刷新期间在途提案仍可能闯关发布。 | `CARD_STATUS` 变更递增 `registry_epoch`；`blast_radius` 传递闭包同步将依赖该卡的 `claims`、`figures` **以及 `negative_vault` 记录**标为 `STALE_EVIDENCE`；发布提交时原子复核实时依赖代际，失配即 `fail closed`。 |
| **G12** | Carbon | **WSL2 + 离线 OCI 容器首日阻塞 vs 认证严谨性两难**：若首日开发无 Docker 即拒跑会拖死 2 人小团队进度；若放开本机直跑又破坏复现性。 | 确立 **`TIER_1_LOCAL_SANDBOX` / `TIER_2_CERTIFIED_OCI` 双轨认证信封**：`TIER_1`（`WindowsJob`/WSL2 环境 + `inputs_vault` SHA-256 校验）零容器依赖首日即跑，结论上限锁在 `exploratory / observation`；升格 `validated_finding` 或签发方法卡晋升收据则硬性要求 `TIER_2` 离线锁定镜像收据。 |

---

## 1. 总体主权架构与多仓零冗余拓扑

### 1.1 三主权域 + 跨域证据契约全景图

系统严格遵循 `RFC v2 / ADR-001` 的权力分立原则：**执行管家不管科学真伪、领域脑不越权直写账本、审计器只读不自动改规则、所有跨层产物受同一认识论溯源与缓存契约约束**。

```mermaid
flowchart TB
    subgraph D2["Domain 2 · 活体领域标准与首席科学解释权 (Read-Only Mounts + PI)"]
        CORTEX["./mounts/skills 六脑宪法 (只读挂载 ros://cortex)\nOmics(12+2槽位) · MedVis(独立视觉分) · SciVoice(符号数值不变量)\nSlideVis · DocVis · MedImg(休眠预留)"]
        KHUB["./mounts/corpus 知识与理论母库 (只读挂载 ros://knowledge)\nA0_Agent-Theory-Vault · R0_Frontier-Radar · M1-M4 · W1"]
        PI["人类首席研究者 (L3 Sovereignty)\nGate 1-5 签批 · 科学口径仲裁 · 湿实验断点拍板 · 点名触发蒸馏"]
    end

    subgraph D1["Domain 1 · 编排、类型化校验与双轨执行边界 (ResearchOS Runtime)"]
        WB["React Workbench v0.2+\n左栏逻辑分支 · 中栏轻运行条/内联单选卡 · 右栏证据检视/变数雷达/Eject-to-IDE"]
        DAG["Epistemic TaskDAG 编译器与调度器\nSealedPlanManifest · LINEAR_CHAIN · PARALLEL_FANOUT · CONVERGENCE_JOIN"]
        SPOOL["M0 · 瞬态 Run Spool (24h TTL)\nWarm Worker · Loop A 盲态自愈 · SoL-Pi <=8.8KB 诊断包"]
        TYPED_L1["0-LLM 类型化 L1 检查器 + 正负双盲哨兵\npermission | artifact_validity | scientific_review | execution_error\n+ v_sentinel_fidelity (内源保留 & 供者方差) + v_design_ident (矩阵秩)"]
        GATE5["FIVE_WAY_DECISION_GATE (五路确定性状态门)\nCOMMIT_ADVANCE | DOWNGRADE_EXPLORATORY | PATCH_RERUN(<=2)\nHYPOTHESIS_PIVOT(等效带TOST) | STOP_WET_BREAKPOINT"]
        ENV["双轨执行信封\nTIER_1: WindowsJob/WSL2 Local (上限: observation)\nTIER_2: WSL2 + Offline Rootless OCI digest + 0444 inputs_vault"]
    end

    subgraph STATE["M1 · 单真相持久化底座 (Zero Second Truth)"]
        WS["workspace.sqlite (WAL 过程态)\nLogical Branches · FrozenInputManifest · ExposureLedger\nblob_ref 可达性索引 · Wet Breakpoints · Contradictions"]
        SSOT["accepted/ (Git Detached-HEAD 正式账本)\nClaim Cards (MedRGAG 关系锚点) · Negative Vault\nEpistemic Makefile + 命名空间 blast_radius"]
    end

    subgraph D3["Domain 3 · 规则与活工具演化治理 (Coco-PE × Meta^n × Temporal Registry)"]
        M2["M2 · 程序性护栏账本\nCoco-PE 二部图规则(<=10全局) · 槽位 LESSONS(<=10/slot)\n编译压缩等价性门禁 · reverted 谓词指纹墓碑"]
        REG["M3 · Temporal Tool Registry & 盲测演化台\nO(1) 不交并分区路由表 route[epoch, slot, T_id]\nSteward 配对 Hold-Out 策略评测 · Loop 4 湿实验校准账本(Brier/ECE)"]
    end

    WB <-->|"密封计划 / SSE 紧凑流 / Gate 审批"| DAG
    CORTEX & KHUB -.->|"L0/L1/L2 渐进按需只读"| DAG & REG
    DAG --> SPOOL --> ENV --> TYPED_L1 --> GATE5
    TYPED_L1 -.->|"盲态枚举 T (target_reads=0)"| SPOOL
    GATE5 -->|"紧凑回执 / 断点 / 分歧卡"| WS
    WS -->|"里程碑隔离送检 (零 Worker CoT)"| RED["Clean-Context Red-Team Reviewer\n(跨模型家族: GPT-6.2 Astra / Claude)"]
    RED -->|"结构化异议 + evidence_ref"| WS
    WS -->|"PI L3 四元令牌 + 实时依赖代际复核"| SSOT
    PI -->|"人工签批 / 点名蒸馏"| SSOT & REG
    SSOT <-->|"blast_radius / 强制陷阱回放"| REG & M2
```

### 1.2 四库物理边界与“单引擎双仓”零冗余协同规范

为彻底杜绝“多套代码分叉维护、私有资产意外外泄、双写知识库堆积”：

| 仓库 / 路径 | 角色定位 | 读写权限铁律 | 对外协作策略 |
| :--- | :--- | :--- | :--- |
| **`./mounts/skills`** | 团队私有六脑宪法与 `cross_agent_hub` 编排器 | Agent 运行期 **100% 只读**（每次外调前后 `verify_cortex_clean` 熔断校验）；任何候选砖或反馈只准进 `staging/`，严禁直写追踪区。 | **不公开、不上传**。通过 `ros://cortex/*` 可选挂载。 |
| **`./mounts/corpus`** | 个人 Obsidian 知识总库（含 `A0` 理论库、`R0` 雷达、`M1–M4`、`W1`） | Agent 运行期 **100% 只读**（`ros://knowledge/*` L0/L1/L2 渐进切片）；`A0` 总字符硬锁 `≤ 30,600` 防膨胀。 | **不公开、不复制第二份副本**。 |
| **`./`** | 本机主开发工作区 + 私有课题运行库（`data_store/` 含本机 SQLite、Blobs、账本） | 唯一允许 `researchd` 写入过程态与正式账本的受控运行时目录（`data_store/`、`inputs_vault/` 均在 `.gitignore` 外）。 | 引擎源码（`researchos/`、`schemas/`、`workbench/`、`tests/`、`docs/`）与公开仓保持**单一 Git 树同步**。 |
| **`D:\MedResearchOS`** | 与清华医工同学共建的公开 GitHub 仓（`MedResearchOS`） | 仅含纯引擎代码、通用 Schema、开源示例方法卡（`mounts/open_cards/`）、合成基准生成器与脱敏 Demo Fixture。 | 协作者无 `./mounts/skills` 时自动回退至内置 `open_cards/` 独立运行；在你本机挂载 `./mounts/skills` 即无缝解锁六脑全能力。 |

---

## 2. 任务拆解、子任务分发与确定性工作流拓扑

真实医学研究既不是“一条直线跑到底的脚本”，也不是“5 个大模型互相传话聊天”。v3.0 采用 **“顶层显式认识论有向无环图（`Epistemic TaskDAG`）+ 底层单环暖缓存执行器（`Warm Bounded Worker`）”** 双层架构。

### 2.1 读数据前密封计划清单（`SealedPlanManifest`）

在接触任何目标分组效应（`condition × endpoint`）之前，编排器必须将科研问题编译并密封为不可变 JSON 清单（保存完整规范化文本及 `spec_hash`，解盲后任何修改均作为新版本链接并记入 `Loop B`）：

```yaml
plan_id: "plan_bone_early_myeloid_ecm_v1"
protocol_version: "3.0.0"
input_snapshot: "sha256:..."          # 绑定 inputs_vault 全量散列清单
registry_epoch: 12                    # 锁定方法卡注册表代际
cohort_lineage: "cohort_mouse_femur_d3_v1"
hypothesis_family: "fam_myeloid_direct_col1a1"
claims:
  - claim_id: "C_myeloid_col1a1"
    population: "Early injury CD45+ Ly6G+/Csf1r+ myeloid cells"
    observation_unit: "cell"
    independent_unit: "donor_mouse"   # 统计推断唯一独立重复单位（严禁把 cell 当 n）
    endpoint: "endogenous_Col1a1_log2FC"
    contrast: "Injury_D3_vs_Sham"
    estimand: "donor_paired_mean_log2FC"
    equivalence_band: [-0.20, 0.20]   # 预注册等效零带 [-Δ_eq, +Δ_eq]（供 TOST 证伪用）
    support_region: [0.50, 10.0]      # 预注册支持效应域 R
fanout:
  kind: "SENSITIVITY"                 # SENSITIVITY (同估量稳健性) | MULTI_HYPOTHESIS (多假说探索)
  expected_branch_ids: ["arm_decontx", "arm_soupx"]
  branch_to_claim: {"arm_decontx": "C_myeloid_col1a1", "arm_soupx": "C_myeloid_col1a1"}
join:
  rule: "ALL_PASS"                    # ALL_PASS | PRIMARY_BOUNDED | FAMILY
  primary_id: "arm_decontx"
  delta_by_branch: {"arm_soupx": 0.15}
  alpha_allocations: {"C_myeloid_col1a1": 0.05}
execution:
  tier_floor: "TIER_1"                # 探索期 TIER_1；确证入账要求 TIER_2
  total_retry_cap: 2                  # 决策门级共享总重试上限（严禁按分支倍增）
```

**编译期硬校验**：拒绝任何有环图、悬空依赖、空 `expected_branch_ids`、宏节点数 `> 12`、扇出宽度 `> 6` 或 $\sum \alpha_h > \alpha$ 的非法计划。

### 2.2 四种标准任务拆解与执行原语

1. **`LINEAR_CHAIN`（线性前置流水线 —— 单会话暖缓存直通）**
   - **适用场景**：强先后依赖的确定性计算链（如 `Ingest & Profile` → `HTO 拆样` → `Ambient 去污染` → `供者级 Pseudobulk DE`）。
   - **执行机制**：整条线性段对应**一次受租约保护的暖会话（Warm Session）**，在固定前缀下顺序推进各 `step_id`，每步落盘紧凑 `step_run` 摘要收据，**不在微步骤间重复 `git clone` 或切碎上下文**（实测保持 `>92%` 前缀 KV 缓存命中率）；若中途崩溃，重启后直接从最后一个通过校验的 `step_run` 产物恢复。
2. **`PARALLEL_FANOUT`（逻辑分支并发扇出 —— 零拷贝冻结输入清单）**
   - **触发条件**：① L1 抛出 `scientific_review`（如高线粒体细胞保留 vs 过滤、两种去污染模型敏感性对照）；② 预登记的多假说并行检验。
   - **原子分叉协议**：在 `writer.lock → workspace BEGIN IMMEDIATE` 锁序下核对父分支 `expected_seq`，一次性创建所有 `expected_branch_ids` 对应的 v1.5 逻辑子分支（`seq=0`，零 Git 克隆），并写入 **`FrozenInputManifest`**（逐项锚定 `(source_branch_id, artifact_id, created_seq, content_digest)`），彻底解决空子分支跨分支引用问题。
   - **估量同一性铁律**：只有当各分支估计**同一目标总体参数**时才准标为 `SENSITIVITY`；若某过滤条件删掉了整只供者小鼠或改变了目标细胞群定义，必须登记为不同估量或报告不可比，绝不允许把“不同人群凑巧同向”吹成稳健性。
3. **`CONVERGENCE_JOIN`（先锁分母的收敛裁决器）**
   - **铁律**：将分支执行结果 **Left-Join 到密封的 `expected_branch_ids` 全集**，严禁只遍历成功跑完的产物！父节点失败则其后代标为 `BLOCKED_BY(parent_id)`。
   - **三种精确收敛法则**（区间均以 `independent_unit` 如供者小鼠为单位计算，严禁拿单细胞数伪造窄区间）：
     - **`ALL_PASS`（全臂一致过线）**：全部必需分支均产出合格可解释证据，且对同一目标域 $R$ 满足 $\forall b,\ C_b \subseteq R$（如全部校正臂均落入等效零带 $[-\Delta_{\text{eq}}, +\Delta_{\text{eq}}]$ 或全部落入支持域）。
     - **`PRIMARY_BOUNDED`（主分析过线 + 敏感性有界偏移）**：主分支 $C_0 \subseteq R$，且所有敏感性分支与主分支的**配对差值区间** $D_{b0} \subseteq [-\delta_b, +\delta_b]$。同时单独计算并暴露 `decision_invariant = ∀b, C_b ⊆ R`（注意：若主分支落入等效带 $[-0.2, 0.2]$ 而次要分支配对偏移有界却跨出至 $+0.28$，则 `decision_invariant = False`，严禁触发不可逆 `HYPOTHESIS_PIVOT / refutes`，自动降级为 `DOWNGRADE_EXPLORATORY`）。
     - **`FAMILY`（多假说加权 Holm 步进控制）**：在 `Loop B` 中尊重预登记的权重分配 $w_c = \alpha_c > 0$（同一假说多重复臂先取交并检验 $p_c = \max_b p_b$），按 $p_c / w_c$ 升序排列，逐步核验 $p_c \le (\sum_h \alpha_h) \cdot \frac{w_c}{\sum_{j \in \text{remaining}} w_j}$；**中途失败或不可估的兄弟假说不释放任何误差预算**，且禁止跨不同假说合并池化效应量（`pooled_effect = None`）。
   - **分歧处置**：若各合格敏感性臂结论相左，严禁取 `min(p)` 或少数服从多数，自动生成 **`BlindDisagreementCard(status="UNRESOLVED")`**（`P11`）并在工作区登记 `open contradiction` 交人类或湿实验裁决。
4. **`FIVE_WAY_DECISION_GATE`（严格优先级五路状态门）**
   每个里程碑节点绑定精确五元组 `(step_id, epoch, output_manifest_digest, qc_id, estimand)`，按以下**不可跳级先后顺序**求值：
   1. **权限越界或执行结局未知（`permission` / `OUTCOME_UNKNOWN`）** → **`HALT_RECOVER`**（先走 `recover_inflight` 对账，无收据转人工，零二次盲跑）。
   2. **白名单可恢复技术报错（`execution_error` 且门级剩余重试 `> 0`）** → **`PATCH_RERUN`**（扣减决策门共享预算 `total_retry_cap <= 2`，保持原数据、原种子、原科学参数暖会话修复）。
   3. **实验设计共线或机制不可识别（`v_design_ident != PASS`）** → **`STOP_WET_BREAKPOINT`**（锁死 `bio_judgment = "uninterpretable"`、`bio_writes = 0`、零工具扣分，立即开启 `wet_breakpoint` 并停止干实验空转）。
   4. **产物损坏或正负哨兵失真（`artifact_validity != PASS` 或 `v_sentinel_fidelity != PASS`）** → **`BLOCK_TOOL_FAULT`**（锁死 `tech_qc = "fail"`、`card_fault = True`、`bio_writes = 0`，将责任精确归因至方法卡/配置，严禁污染假说账本）。
   5. **技术与哨兵全绿 + 供者级置信区间完全落入预设等效零带 $[-\Delta_{\text{eq}}, +\Delta_{\text{eq}}]$** → **`HYPOTHESIS_PIVOT`**（`bio_judgment = "refutes"`，向 `negative_vault` 写入 1 条精确证伪记录，并在保留原反证定位的前提下派生新假说分支）。
   6. **技术与哨兵全绿 + 区间跨越零点且超出等效带（样本欠功效 / 证据不足）** → **`DOWNGRADE_EXPLORATORY`**（定级为描述性 `observation`，`bio_writes = 0`，绝不把 `p > 0.05` 当作证伪）。
   7. **技术与哨兵全绿 + 收敛法则通过 + 红队 `blocker == 0`** → **`COMMIT_ADVANCE`**（允许生成提案草稿呈交人类 L3；其中升格 `validated_finding` 必须在发布口核验 `TIER_2` 全链路收据与实时依赖代际）。

### 2.3 多模型异构角色分工表（Claude × Gemini × Codex × GPT-6.2 Astra）

| 智能体席位 | 核心职责（做最擅长的事） | 严禁越权边界 |
| :--- | :--- | :--- |
| **总编排与交互主脑（Gemini Carbon/Neon 或 Claude）** | 与研究者对齐科学问题、编译 `SealedPlanManifest`、调度 `TaskDAG`、下游 `MedVis` / `SlideVis` / `SciVoice` / `DocVis` 交付组装 | 不手写无沙盒校验的统计数字；不在主对话堆叠中间废图 |
| **重装执行与法医工程（Codex CLI `lean`）** | 大规模 Python/R 管道编码、`CodeAct` 破界脚本、源码级反例构造、并发恢复与批量回归测试（支持 `resume --session-id` 暖缓存修补） | 对 `./mounts/skills` 100% 只读；无 L1+L2 门禁严禁放行科学结论 |
| **洁净上下文毒舌红队（GPT-6.2 Astra / 异构模型）** | 里程碑独立盲审（只读 `handoff_bundle` + 冻结定量表/图 + diff，**零 Worker CoT**）、设计可识别性与方法卡晋升把关 | 无工作区写权限；不在日常微步骤刷屏打断探索 |
| **离线蒸馏器 & 盲测管家（Distiller & Steward）** | 仅在人类点名后剥离硬编码生成 `CANDIDATE` 卡；Steward 在断网私测集配对跑分签发 `benchmark_receipt` | 严禁后台常驻自动乱生卡；Worker 与 Distiller 永不见私测真值 |
| **冻结廉价清洗工（DeepSeek 等 · `Later` 预留）** | 仅在满足 `ADR-005` 四前提时承担固定 JSON Schema 文献初筛/表单规整 | **绝对禁止**开放式生物医学推断或实验结论裁决 |

---

## 3. 四层自清洁记忆架构（绝不冗余、绝不堆积、绝不陈旧）

大多数开源 Agent 记忆系统之所以越用越蠢，是因为把未经验证的“LLM 自我反思”无限追加进向量库（`P09/ADR-005`、`P11`），既撑爆上下文、破坏前缀缓存，又把偶然巧合洗白成永久迷信。v3.0 为每一层记忆设定了**硬容量上限、确定性准入锚点、陈旧自动传播与可达性垃圾回收（GC）**：

| 记忆层级 | 物理载体 | 硬容量 / 预算上限 | 防堆积、防陈旧、防污染核心机制 |
| :--- | :--- | :--- | :--- |
| **M0 · 热工作记忆与运行缓冲** | 隔离 `Run Spool` + 会话固定前缀 | 在线诊断包 **`≤ 8,800 B`**；冷交接包 **`≤ 4,096 B`**；Spool **`TTL = 24h`** | 1. **热前缀不变性（`P05/P10`）**：会话内只追加不改写历史前缀，保住 `>92%` KV 缓存命中；仅在里程碑冷边界压缩为 `handoff_bundle`。<br>2. **静态诊断证据契约（`ADR-006`）**：原始日志流式限额落盘算 SHA-256；喂给模型的 `≤8.8KB` 摘要必含退出码、带频次有序错误签名、首现/罕见错误跨度及 `truncated` 标记（截断视图永不可将失败判 `PASS`）。<br>3. **审计钉死防失忆**：凡关联已升格、争议中或基准评测的运行，在 24h 到期前强制将关键原始证据钉入持久存储；若缺失则标 `AUDIT_INCOMPLETE` 并阻断升格。 |
| **M1 · 情景课题记忆（双库单真相）** | `workspace.sqlite`（过程态）→ `accepted/`（Git 正式账本） | 高频步采用紧凑摘要回执；放弃分支 **`abandoned_at > 30d`** 回收孤儿 Blob | 1. **Zero Second Truth**：探索草稿与正式账本物理隔离，无平行 `edits.jsonl`。<br>2. **分句关系溯源（`MedRGAG / P04`）**：进入 `Methods / Results / accepted` 的关键断言必带 `{source_revision, observation_unit, relational_locator_or_row}`，且共表达/共定位断言必须核验**同一供者/同一切片观测键**，封死跨切片拼凑伪证。<br>3. **命名空间 `blast_radius` 秒级防陈旧**：按 `(namespace, node_id, revision)` 建依赖图；上游数据、参数、引用 pin 或方法卡状态退化（`PROBATION`）时，自动将下游 `claims`、`figures` **及受影响的 `negative_vault` 条目**标为 `STALE_EVIDENCE`，发布口原子复核实时依赖代际。<br>4. **`blob_ref` 可达性 GC**：从显式 `abandoned_at` 满 30 天且不在任何根集合（含 `wet_breakpoints.readout`、失败家族臂、`RECONCILE_REQUIRED`、在途租约）可达闭包内的孤儿文件方可幂等清扫。 |
| **M2 · 程序性护栏记忆（错题与教训）** | `qc_rules_bipartite.yaml` + 槽位 `LESSONS` + 编译检查器 | 全局统计铁律 **`≤ 10` 条**；单槽位 `LESSONS` **`≤ 10` 条**；编译检查器数与字节同步受控 | 1. **禁塞自由文本感悟（`Coco-PE`）**：每条规则必须绑定真实故障定位边 `evidence_edges(task_id, source_locator, metric)`。<br>2. **一页两例反事实准入（`RFC v2 A6`）**：新共享规则必须同条件修好 1 个真实历史翻车例 + 保住 1 个未见近失有效负例。<br>3. **编译压缩等价门禁（Compaction-by-Compilation）**：满 10 条后若要纳新，必须先将旧规则无损编译为 `0-token` 确定性代码检查器（在有限枚举域上验证策略等价——罕见陷阱仍走 `scientific_review` 且 `deleted_cell_ids == ∅`），否则直接拒收第 11 条。<br>4. **`Metaⁿ` 谓词墓碑（`P03`）**：误报或过时规则标 `status: reverted` 并锁死 `predicate_digest`，既移出活跃提示词，又防止日后换标题死灰复燃。 |
| **M3 · 语义领域与活工具记忆** | `ros://` 只读挂载 + `Temporal Tool Registry` + 内容寻址缓存 | `L0` 导航索引 **`≤ 1 KB`**（v3 专用精简视图）；每个槽位最多 **1 张 `DEFAULT`** | 1. **渐进式按需披露**：先查轻量槽位总表，绝不把整个 `bricks/` 或文献树塞进上下文。<br>2. **防洗白缓存键**：`K = SHA256(namespace, assurance_tier, input_manifest, upstream_digests, card_sha256, image_digest, canonical_params, seed, checker_versions)`，命中时仍校验当前卡未入 `PROBATION` 且 `TIER_1` 绝不可冒充 `TIER_2`。<br>3. **单写者移交**：晋升进共享层的条目在本地标 `promoted_to_cortex` 指向外部 revision，杜绝双头维护。 |

---

## 4. 方法调度与带时间轴的活工具库（Unified 3-Stage Router & Registry）

将 `Cortex Omics-Brain` 的 **12 个标准组学槽位**与医学临床/影像扩展槽位（共 `12 + 2` 槽位）同 `MedResearchOS` 时序工具注册表合二为一：

### 4.1 标准方法槽位体系（Canonical Slots）
- `01_preprocessing_annotation`（含子槽 `01a_hto_demux`、`01b_ambient_rna`） · `02_trajectory_plasticity` · `03_regulon_epigenetics` · `04_module_metabolism` · `05_cell_crosstalk` · `06_spatial_architecture` · `07_perturbation_druggability` · `08_clinical_ml_biomarker` · `09_macro_multiomics_innovation` · `10_replicate_aware_inference`（含 `10a_identifiable_de`） · `11_reference_mapping_representation` · `12_clinical_biostats_survival`（临床生存/混杂校正扩展） · `13_medimg_geometry`（医学影像预留） · `99_frontier_sandbox`。

### 4.2 三阶段确定性优先路由器（3-Stage Deterministic-First Router）

1. **Stage R1 · 零 LLM 实验设计与前置门控（`blocked > design_only > routable`）**
   - 输入盲态数据画像（样本独立供者数 `n_donors`、设计矩阵 `X` 秩与 `batch × condition` 共线性、整数计数域 vs 浮点 FPKM、模态完备性）。
   - **硬拦截铁律**：若判为 `blocked`（如 `batch == condition` 完全混杂试图跑确证性批次整合/差异分析，或 FPKM 喂给负二项计数模型），**直接终止并转 `STOP_WET_BREAKPOINT` 或报错，绝对禁止绕道 Stage R3 用 `CodeAct` 强行硬算**！若 `n_donors < 3`，锁定为 `design_only`（上限 `exploratory / observation`）。
2. **Stage R2 · $O(1)$ 不交并分区表寻址（`route[epoch, slot, T_id]`）与缓存复用**
   - 每个槽位版本定义有界盲态技术枚举字母表 $\mathcal{T}_v$。注册表编译期构造直接寻址表 `route[epoch, slot, T_id]`：
     - **零重叠铁律**：若两张活跃 `SCOPED` 专精卡声明的作用域在任意 `T_id`（如 `d7`）发生重叠，编译期**无视注册先后顺序直接原子报错 `OVERLAPPING_SCOPE`**，拒绝发布新路由表；若科学上确需细分，必须显式提交互不相交的分区定义并整体评测。
     - **寻址顺序**：对合法 `T_id`，优先命中唯一活跃 `SCOPED` 车主卡，否则回退至槽位唯一 `DEFAULT` 卡；未知枚举值严禁静默别名到已知格，必须走显式未知策略或弃答。
   - 路由选定后计算缓存键 `K`，若命中同等级有效缓存且当前卡代际有效，**0 秒复用上游预处理产物**。
3. **Stage R3 · 受限沙盒 `CodeAct` 破界（`ephemeral` Escape Hatch）**
   - 仅当 `R1 == routable` 且当前槽位无适配认证卡（或认证卡报未覆盖盲态技术异常）时，允许 Worker 在受限沙盒内编写 Python/R 脚本探索求解，产物显式标记为 `ephemeral / exploratory`。

### 4.3 方法卡生命周期（后台 5 态 × 前端 3 栏）
- **后台精确治理 5 态**：`CANDIDATE`（候选待盲测） → `SCOPED`（特定盲态域专精） / `DEFAULT`（槽位默认主力） → `PROBATION`（发现新陷阱失败、镜像失联或超 90 天未过兼容性自检，立即移出自动路由并触发下游 `STALE_EVIDENCE`） → `RETIRED`（30 天未修复或确认真值泄漏永久退役，仅供历史论文按原 `paper_tag` 隔离复现）。
- **Workbench UI 极简 3 栏**：`开发中 (ephemeral/CANDIDATE)` · `可路由 (DEFAULT/SCOPED)` · `不可新用 (PROBATION/RETIRED)`。

---

## 5. 自我审查与可验证“自我强化学习”（`VR-Evo` 四环归因演化体系）

### 5.1 为什么坚决拒绝朴素权重 RL / 模型自评奖励 / 在线双臂老虎机？
结合 `A0_Agent-Theory-Vault` 实证研究（`P08 PRISM / ADR-004`、`P09 MAGE / ADR-005`、`P11 Harness²`、`P12 Rethinking`）：
1. **奖励黑客与隐性 p-hacking**：若以“跑出显著 p 值 / 漂亮聚类 / 通过 LLM 自评”作为标量奖励，智能体会迅速学会剔除离群供者、偷调分辨率或迎合裁判模型偏好（`Goodhart` 定律 + `P11` 偏好洗白）。
2. **多步流水线信用分配不可识别（`ADR-005`）**：6 步分析失败时，单一末端奖励无法区分是**数据本身混杂不可估**、**工具抹掉了真实信号**、**代码包装器写错**还是**生物学假说本身不成立**。
3. **等预算幻觉（`P12`）**：不拉平 Token 与重试预算的自进化搜索，往往打不过最简单的确定性重试，还会把单题巧合塞满提示词。

### 5.2 ResearchOS 的科学“自强化学习”正途：`VR-Evo`（可验证结构化归因与反事实策略演化）

我们将智能体的自我进化严格定义为**在可验证外部真值与物理/统计不变量约束下，对“路由策略、可执行方法卡、确定性护栏规则与校准先验”的闭环优化**，由四个不同时间尺度的严谨反馈环组成：

```mermaid
flowchart LR
    L1["Loop 1 · 秒级盲态技术自愈 (Loop A)\n策略: (spec_hash, T, step) -> action\ntarget_reads = 0 · 零生物学偷看"] --> L2["Loop 2 · 分钟级非补偿向量归因\nv = (v_exec, v_schema, v_sentinel, v_design, v_redteam, c_explore)\n精准区分: 代码错 | 工具失真 | 设计共线 | 假说证伪"]
    L2 -->|"跨项目共性缺陷 (>=2独立谱系)\n或人工点名高价值 CodeAct"| L3["Loop 3 · 周/里程碑级反事实策略演化\n候选策略 π vs 现行策略 d 等预算配对盲测\n固定分母 + 100% 变形不变性 + Study Block Bootstrap"]
    L2 -->|"触及干实验因果上限 -> 湿实验断点"| L4["Loop 4 · 跨阶段湿实验校准账本\n读出前锁定名册与概率 p_i -> Brier Skill & ECE\n驱动未来受限信息价值 (Constrained VOI) 调度"]
    L3 -->|"晋升 SCOPED/DEFAULT 或编译 L1 规则"| L1
```

#### Loop 1 · 秒级盲态技术自愈（`Loop A` Noninterference Firewall）
- **数学不变量**：固定 `(spec_hash, T, step)` 必产生完全相同的下一动作与路由哈希；**仅调换隐藏的目标分组标签（twin payloads），Loop A 的可读字节、选中方法卡与门控向量必须 100% 逐位一致（`target_reads == 0`）**。
- **单向不可逆记账**：任何解盲查看结果或修改 `spec_hash` 的请求，必须在释放未盲数据**之前**向 SQLite 持久化写入 `exposure_events(event_id, cohort_lineage, hypothesis_family, old_spec, new_spec, reason)`；切换分支、改主张名、回滚或重启均不可抹除，累计 `≥ 3` 自动点亮非阻塞多重检验黄牌。

#### Loop 2 · 分钟级非补偿结构化信用分配（Vectorized Credit Assignment + 正负双盲哨兵）
每次运行输出六维结构化信用张量，**各维度严禁互相抵扣（Noncompensatory）**：
$$\mathbf{v} = \bigl(v_{\text{exec}},\ v_{\text{schema\_inv}},\ v_{\text{sentinel\_fidelity}},\ v_{\text{design\_ident}},\ v_{\text{redteam}},\ c_{\text{explore}}\bigr)$$
- **核心防漏设计 —— `v_sentinel_fidelity`（正负双盲正交哨兵证人）**：
  在与主分析**完全相同的拟合变换与估计器路径**上（禁止另写特权“QC 模式”），同时检验预先冻结、与目标 `condition` 独立的双盲对照：
  1. **阴性特异性证人（Negative Witness）**：已知外源污染受体中的残余信号落入可忽略带（如 `[-0.1, 0.1]`）且零效应伪对比无假阳性；
  2. **阳性保留与供者方差证人（Positive Retention & Variance Witness）**：真实内源产生细胞（如成纤维细胞内源 `Col1a1`）的信号恢复比值 `est / ref ∈ [0.8, 1.2]`，且供者间生物方差恢复比值 `est_var / ref_var ∈ [0.8, 1.2]`。
  - **精确归因效果**：若某去污染卡把所有基因一刀切清零（`wipe_col1a1`）或把供者方差压扁（`shrink_donors`），虽然 `v_exec`、`v_schema_inv` 和阴性对照全过，但 `v_sentinel_fidelity` 立即捕获异常 → 判定 **`card_fault = True`、`tech_qc = fail`、`loop2_target_opened = False`、`bio_writes = 0`**，绝不冤枉生物学假说！
- **精确故障路由表**：
  - `v_exec / v_schema_inv` 失败 → 归咎**代码/包装器**（走 `PATCH_RERUN` 暖修补）；
  - `v_sentinel_fidelity` 失败 → 归咎**方法卡失真**（拦停目标推断，触发方法卡复核/降级）；
  - `v_design_ident` 失败（$\|(I - X^+X)a\| > \epsilon\|a\|$ 或共线调控因子不可辨识） → 归咎**实验设计**（走 `STOP_WET_BREAKPOINT`，工具与假说均零扣分）；
  - 前四项全 `PASS` + 供者级区间完全落入等效零带 $[-\Delta_{\text{eq}}, +\Delta_{\text{eq}}]$ → 归咎**生物学假说**（走 `HYPOTHESIS_PIVOT` + 写入 `negative_vault`，方法卡零扣分）；
  - `$0 trace-audit` 检出 `≥ 2` 个独立数据谱系重复出现同类包装/规则故障 → 提名进入 Loop 3 规则或工具升级。

#### Loop 3 · 周/里程碑级反事实工具与规则策略演化（Paired Policy Hold-Out & `ADR-006` 三问门禁）
- **评测对象是完整路由策略 $\pi$ 而非挑出来的单题**：封存槽位级私有 Hold-Out（按独立 study / donor 谱系与模拟器家族切分，公开数据仅作回归测试），在**完全相等的计算与重试预算（`ADR-006` 第三问：$N \cdot s > C$）**下配对运行候选策略 $\pi$ 与现行默认策略 $d$。
- **四道硬门槛缺一不可**：
  1. **固定分母全账本**：预定评测单元全集逐行输出，显式分离 `coverage`、`not_estimable` 与 `failure_rate`（可估样本上崩溃/超时/错拒按最差值计入配对比较，彻底堵死“遇难则弃答”刷分）；
  2. **`100%` Metamorphic 变形不变性**：行列置换、无语义基因/细胞/样本 ID 重命名后，逆置换输出必须严格等价，错一例直接 `REJECT`；
  3. **防切分刷分（Anti-Gerrymandering）**：以独立 study 为块做固定种子配对 Block Bootstrap，要求槽位整体效用差单侧 95% 下界 $\mathrm{LCB}[U(\pi)-U(d)]_{\text{slot}} > g_{\min}$，且每个受保护分层满足最低独立研究数 $n_s \ge n_{\min,s}$ 与退化上界 $\mathrm{LCB}[U(\pi)-U(d)\mid s] \ge -\epsilon_s$；
  4. **单次盲测消费**：改一行代码重投必须消耗新的私有批次或预登记序贯预算，严禁对着同一份私测反复试探。

#### Loop 4 · 跨阶段湿实验校准账本（Roster-Locked Calibration Ledger）
- **防挑肥拣瘦与防 0.5 骑墙**：调度器产生的每一个合格 `wet_breakpoint` 自动锁入不可删改的预测名册（固定分母 `roster_n`）。在湿实验执行前，必须提交事件概率 $p_i$、明确定义、时限与基线率 $q_i$；湿实验回传 `record_readout` 独立追加盲态结局 $y_i \in \{0, 1\}$。
- **校准与判别力打分**：计算 Brier 损失 $L(p) = \frac{1}{N}\sum_{i=1}^N (p_i - y_i)^2$、分箱校准误差 `ECE`，以及**正判别技能分**：
  $$\text{Skill}(p) = \min\bigl(L(q),\ 0.25\bigr) - L(p)$$
  若智能体全程骑墙报 `0.5`，则 $L(p) = 0.25 \implies \text{Skill} = 0$（零奖励）；若漏报、迟报或选择性缺失随访，整批标为 `credit_eligible = False` 并如实报告覆盖率。未来唯有当保留集满足 `ADR-004` 五项重开门禁（每臂 `≥ 50` 独立单元、`ECE ≤ 0.05`、净效用下界 `> +0.02`）时，才解锁夜间多分支 **Constrained VOI** 自动组合排序。

---

## 6. 双轨执行信封与 Workbench 活体交互闭环

### 6.1 双轨认证执行信封（`TIER_1` 首日敏捷 × `TIER_2` 确证铁壁）

| 维度 | `TIER_1_LOCAL_SANDBOX`（敏捷探索轨） | `TIER_2_CERTIFIED_OCI`（正式确证与基准轨） |
| :--- | :--- | :--- |
| **运行门槛** | **首日零容器可用**：Windows `WindowsJob` 或 WSL2 受控环境 + 干净环境变量白名单 + 独占工作目录 + `inputs_vault` SHA-256 只读核验 | Windows `researchd` → 专用 WSL2 Linux Runner → 离线 Rootless Podman/Docker 锁定 `image@sha256`（Python/R 分离镜像，禁 `rpy2`，`network=none`，cgroup v2 硬限额，`0444` ext4 `inputs_vault`） |
| **确定性控制** | 固定 `seed`、`PYTHONHASHSEED`、单线程线性代数环境变量、Broker 清单生成 | 同左 + 锁定操作系统库与容器 rootfs 只读 + 热启核对 `(dev, inode, size, mtime_ns)` |
| **最高结论准入** | 允许日常探索、代码调试、仿真预跑，最高定级为 **`exploratory` / `observation`** | 升格 **`validated_finding`** 入 `accepted/` 账本及签发方法卡 **`Benchmark Receipt`** 的强制前提 |

### 6.2 Workbench 最小活体改造与交互减负铁律（单次探索点击 `≤ 2` 次）
1. **流式轻运行条与内联单选卡**：替换前端静态演示响应器，直连异步运行流；常规步骤静默自推进（`Coco-PE` 安静原则：连续 2 次自修失败或遇科学分叉才开口），需要人类拍板时仅嵌出 2–3 按钮单选卡。
2. **大文件直绑入库胶囊**：在输入框旁直接粘贴本地 `.h5ad / .rds / .csv` 路径，后台流式入 `inputs_vault` 算一次全量 SHA-256 并秒出样本/批次/混杂画像（绕开 HTTP `10 MB` 附件限制）。
3. **论文数值悬停溯源与重跑变数标黄雷达（Live Metric Provenance）**：报告与图注中的每个核心数值锚定 `metrics.json`（含 `source_artifact_sha256` + `MedRGAG` 行定位），结合 `SciVoice` 带符号数值/方向词校验；上游重跑后变化数字自动标黄、方向反转标红。
4. **Eject-to-IDE 零锁定双向回灌桥**：任何步骤一键导出无框架依赖纯 Python/R 副本到本地 VS Code / RStudio 手改；点击「吸回改动」时，**人工改一行即自动作废旧收据**，作为新候选版本重新通过同一沙盒与类型化 L1 校验后入账。
5. **算法与视觉彻底分账**：`MedVis-Brain` 的 `figure_scorecard` 独立把关排版、色盲安全与字号，绝不混入算法卡晋升门控；图表数字与源表不符直接判为 L1 `artifact_validity` 硬错误。

---

## 7. 核心模块与新增契约表结构映射（零破坏挂载于 v1.0 / v1.5 之上）

所有 v3.0 能力以**非侵入增量模块**与 **SQLite sidecar 表**形式挂载，**不改动既有冻结的 `schemas/*.schema.json` 顶层字段及 54 项 v1.0/v1.5 契约测试**：

| 模块文件 | 核心职责与关键类 / 表 |
| :--- | :--- |
| `researchos/v3_contracts.py` | 规范化 JSON SHA-256、`SealedPlanManifest` 编译器（DAG 无环/预算/分母校验）、`TypedCheckReceipt`（四类检查器动作隔离）、`MedRGAG` 跨句同观测单元关系溯源校验器。 |
| `researchos/v3_dag.py` | `FrozenInputManifest`（解决空逻辑子分支输入继承）、`ExposureLedger`（`Loop A` 零目标读取防火墙 + `Loop B` 不可擦除暴露记账）、先锁分母的 `CONVERGENCE_JOIN`（`ALL_PASS / PRIMARY_BOUNDED / FAMILY` + `BlindDisagreementCard`）、绑定精确五元组的 `FIVE_WAY_DECISION_GATE` 与门级重试扣减。 |
| `researchos/v3_router.py` | 对齐 `Omics-Brain` 12+2 槽位的三阶段路由器：`R1`（`blocked > design_only > routable`，`blocked` 禁 `CodeAct` 绕行）、`R2`（有限字母表 $\mathcal{T}_v$ 的 $O(1)$ 不交并分区编译器，重叠原子报错 `OVERLAPPING_SCOPE`）、防 `TIER_1 → TIER_2` 洗白的传递闭包缓存器。 |
| `researchos/v3_memory.py` | `M0` 流式限长与 `SoL-Pi` `≤8.8KB` 诊断包 + 审计证据钉死、`M1` `blob_ref` 统一可达性 GC（保护 `wet_breakpoints.readout` 等全部根引用）+ 命名空间 `blast_radius`（覆盖 `negative_vault` 陈旧传播与发布口实时复核）、`M2` `Coco-PE × Metaⁿ` 规则上限与有限域等价编译压缩器 + `reverted` 谓词指纹墓碑。 |
| `researchos/v3_evolution.py` | `VR-Evo` 四环自演化核心：`evaluate_sentinel_witness`（阴性特异性 + 阳性内源保留 + 供者方差恢复非补偿检验）、`evaluate_candidate_policy`（等预算配对 Study Block Bootstrap + 固定分母 + `100%` Metamorphic 变形不变性评测）、`CalibrationCohort`（锁定名册湿实验 Brier Skill & ECE 账本）。 |
| `researchos/v3_vault.py` | **Stage 2A 已落地**：不可变输入金库 `InputsVault`（单遍流式 SHA-256、`0o444` 只读原子发布、FD 级句柄校验与热启动零重扫、条件盲态画像器 `_profile` 与缺失元数据防伪混杂保护）。 |
| `researchos/v3_runtime.py` & `v3_routes.py` | **Stage 2A 已落地**：`TIER_1`（`WindowsJob` + 512MB 限额 + AST/路径沙盒 + 干净环境白名单）与 `TIER_2`（WSL2 Rootless Podman 只读断网信封）、5 张内置启动方法卡、`/v15` 异步运行流与 `decision` 强停/审批桥、`LiveWorkspaceDB` 升格门禁、确定性三检 `verify_report_claims` 与洁净上下文 `audit_branch_red_team`。 |

---

## 8. 实盘预程序、陷阱仿真与 Stage 2A 端到端验收报告

为确保上述蓝图绝非“纸面空谈”，我们已由 **Codex CLI** 完整落地 v3.0 内核与 Stage 2A 活体执行闭环（[v3_contracts.py](../researchos/v3_contracts.py)、[v3_dag.py](../researchos/v3_dag.py)、[v3_router.py](../researchos/v3_router.py)、[v3_memory.py](../researchos/v3_memory.py)、[v3_evolution.py](../researchos/v3_evolution.py)、[v3_vault.py](../researchos/v3_vault.py)、[v3_runtime.py](../researchos/v3_runtime.py)、[v3_routes.py](../researchos/v3_routes.py) 及 React Workbench 活体组件），并经 **GPT-6.2 Astra 两轮洁净上下文 L2 代码盲审**完成统计与安全边界加固。

### 8.1 全量回归与前后端编译硬检结果
- **v3.0 内核仿真 + Stage 2A 真实守护进程/子进程/SSE 验收套件**：`19 passed, 3 subtests passed`（含 [test_v3_pilots_and_invariants.py](../tests/v3/test_v3_pilots_and_invariants.py) 11 项 + [test_stage2a_live_api.py](../tests/v3/test_stage2a_live_api.py) 8 项）
- **全仓累计回归测试（v1.0 + v1.5 既有 54 项 + v3.0 & Stage 2A 新增 19 项）**：**`73 passed, 3 subtests passed`**（既有底座 **0 破坏**）
- **Workbench 前端生产构建（`tsc -b && vite build`）**：**`0 errors`（`2.04s` 通过）**
- **`CrossAgent-Hub` L1 契约门禁（`qc-contract`）**：`overall = PASS`（`out_of_bounds = []`, `oversized_files = []`, `secret_hits = []`）

### 8.2 11 项实盘仿真用例与已证伪/拦截的深层陷阱清单

| 测试编号与课题/系统原型 | 实盘构造的真实数据 / 故障注入 | 实测验证通过的核心架构不变量 |
| :--- | :--- | :--- |
| **`test_01` · 骨组织早期愈合（Ambient RNA 假阳性 → 证伪转向 + 崩溃恢复入账）** | 合成 6 对供者小鼠配对单细胞计数：早期中性粒/巨噬细胞本身无内源 `Col1a1`（真值为 `0`），但沾染破裂成纤维游离背景（原始未校正区间下界 `> 0.2` 呈强假阳性）。双预登记去污染臂（`DecontX` / `SoupX`）+ 注入草稿落盘后守护进程崩溃 + 调换双臂完成顺序 + 单供者高噪扰动。 | 1. 原始污染结果被拦截未外泄；双校正臂同时通过成纤维阳性保留与空液滴阴性哨兵，供者级区间完全落入 `[-0.2, 0.2]` 等效零带；<br>2. 精确触发 `HYPOTHESIS_PIVOT`（`bio_judgment="refutes"`, `bio_writes=1`），交换子臂完成顺序结果逐字节一致；<br>3. 崩溃重启后自动进入 `RECONCILE_REQUIRED` 挂接唯一草稿（零重复建稿），走完真实 `L1 → Red → L3` 写入 `accepted/episodes/negative_vault/` 并派生 `pivot` 新分支；<br>4. 供者扰动使区间变宽跨界时，自动转 `DOWNGRADE_EXPLORATORY`（`bio_writes=0`）。 |
| **`test_02` · 成纤维细胞功能探究（批次混杂 & 共线 GRN → 干湿实验断点）** | 构造 `batch == condition` 完全混杂供者矩阵（`rank(X) = 2`）及两个观测完全共线的转录因子调控列，请求推断二者独立因果差 $\beta_1 - \beta_2$；随后重启进程并模拟重复提交湿实验 `record_readout`。 | 1. Pivoted Gram-Schmidt 投影精确判定 `contrast_estimable = False`；<br>2. 立即进入 `STOP_WET_BREAKPOINT`（`retries = 0` 绝不空转重试、`selected_regulator = None`、`bio_writes = 0`、`card_fault = False`）；<br>3. 真实写入 `WorkspaceDB` 断点且跨重启持久保留，重复关闭返回 `409`，未补充交叉可识别新数据前拒绝将旧共线 GRN 结论升格。 |
| **`test_03` · 敏感性收敛 vs 多假说家族控制（含不等权 Holm 与边界滑出拦截）** | ① 同估量双臂冲突 `[0.7, 0.9]` vs `[-0.15, 0.12]`；② `PRIMARY_BOUNDED` 主臂 `[-0.05, 0.18]` 在等效带内、次臂 `[0.05, 0.28]` 滑出 `+0.2`；③ 双假说 `p=(0.03, 0.04)` 等权及不等权 `(0.045, 0.005)` 配 `p=(0.049, 0.020)`；④ 缺席分支测试。 | 1. 敏感性冲突产出 `BlindDisagreementCard("UNRESOLVED")` 并向工作区写 `open contradiction`（`bio_writes=0`）；<br>2. 次臂滑出等效带时 `decision_invariant = False`，严禁误判 `HYPOTHESIS_PIVOT`，安全降级为探索态；<br>3. 等权与不等权加权 Holm 均精确守住家族误差（`rejected_ids = ∅`），缺席分支释放误差预算为 `0.0`。 |
| **`test_04` · 跨等级缓存洗白拦截 & 策略级配对盲测（Anti-Gerrymandering）** | 将 `TIER_1` 本机快跑收据单层/多层包装进 `TIER_2` 请求；在 6 个独立 study × 3 分层（18 单元）上对比真优卡、记行序/记列序/记名字作弊卡、遇难弃答卡、牺牲受保护分层刷总分的切分卡及超预算卡。 | 1. 传递闭包校验 100% 识破单层与嵌套 `TIER_1` 包装洗白（`tier2_certified = False`, `inferential_release = False`）；<br>2. 四类变形不变性测试（行逆序、列逆序、匿名 ID 重命名）与固定分母计分将全部 5 种作弊/刷分策略 `100% REJECT`；仅真优策略获 `PROMOTE_DEFAULT / PROMOTE_SCOPED`。 |
| **`test_05` · 方法卡 `PROBATION` 降级爆炸半径与 `negative_vault` 陈旧联动** | 构建含环依赖图 `card → data ↔ de → {figure, claim → negative_vault}` 及跨队列独立节点；回放 `VaultTrap` 使活跃卡复现已证伪错误结论。 | 1. 自动将该卡降级为 `PROBATION` 并移出自动路由，且**不篡改原 `vault_evidence_hash`**；<br>2. `blast_radius` 精确将同队列 `figure`、`claim` **及 `negative_vault` 记录**标为 `STALE_EVIDENCE`（跨队列无误伤），新旧代际发布请求均原子 `fail closed`。 |
| **`test_06` · $O(1)$ 不交并专精路由分区与 `blocked` 禁 `CodeAct` 铁律** | 以 `[A, B]` 与 `[B, A]` 相反顺序注册在盲态枚举 `d7` 上重叠的两张 `SCOPED` 卡；测试 `batch_confounded` / `rank_deficient` 下请求 `CodeAct`。 | 1. 与注册顺序无关，均原子返回 `OVERLAPPING_SCOPE`（`overlap_ids = {"d7"}`），原注册表哈希与代际零污染；<br>2. 不交并分区编译后实现 $O(1)$ 精确路由；`R1 == "blocked"` 时 `codeact_allowed = False` 彻底封死强行写代码绕行。 |
| **`test_07` · 正负双盲哨兵在解盲前捕获“抹平内源信号 / 压扁供者方差”烂卡** | 注入两张变异坏卡：`wipe_col1a1`（把成纤维与髓系信号全清零）与 `shrink_donors`（把供者间方差压缩 90%），二者均满足 `exit=0`、schema 合法且空液滴阴性对照完美清零。 | 1. `evaluate_sentinel_witness` 分别精准抓出 `"endogenous_recovery"` 与 `"donor_variance"` 失真；<br>2. 目标对比闭包保持密封未开启（调用即抛异常），决策门定性为 `BLOCK_TOOL_FAULT`（`card_fault=True`, `bio_writes=0`），彻底杜绝假阴性污染假说库。 |
| **`test_08` · `Loop A` 零目标读取非干涉性与 `Loop B` 防篡改暴露账本** | 构造仅隐藏 `condition`（`injury` vs `sham`）不同的孪生载荷并挂载读取计数器；20 线程并发重放暴露事件、改名修订计划、并尝试用 SQL `DELETE / UPDATE / INSERT OR REPLACE` 抹除记录。 | 1. 孪生载荷在 `Loop A` 下输出字节完全相同且 `target_reads == 0`；<br>2. 暴露记录在释放数据**前**落盘，并发幂等计数精确，第 3 次触发黄牌；SQLite 三重触发器 `100%` 拦截任何删除、回滚或覆盖篡改。 |
| **`test_09` · 湿实验预测名册防 0.5 骑墙与防选择性漏报校准账本** | 锁定 2 个湿实验断点名册，测试全报 `[0.5, 0.5]`、精准预测 `[0.1, 0.9]`、漏报其一、缺失随访读出、以及读出后补交“马后炮”预测。 | 1. 全报 `0.5` 得 `skill == 0.0`（零判别奖励）；`[0.1, 0.9]` 对 `[0, 1]` 得 `skill == 0.24`；`[0.8, 0.2]` 对 `[1, 0]` 精确算出 `Brier = 0.04, ECE = 0.20`；<br>2. 任何漏报、迟交或马后炮提交均使整批 `credit_eligible = False` 且 `roster_n` 固定不变。 |
| **`test_10` · 满额规则“有限域等价编译压缩”与 `reverted` 谓词墓碑** | 在全局与槽位各塞满 10/10 条规则后尝试塞入第 11 条；测试缺损编译表 vs 无损等价编译表；撤回规则后换新标题重新提交。 | 1. 10/10 满额时拒收第 11 条，且拒绝丢失 `evidence_cell_ids` 的不等价编译；<br>2. 无损编译后活跃提示词字节显著下降（`active_bytes` 减小），罕见陷阱仍精准返回 `TypedCheckReceipt("scientific_review", deleted_cell_ids=∅)`，随后成功腾出槽位接纳新规则；<br>3. `reverted` 规则换标题重提被 `predicate_digest` 墓碑 `100%` 拦截。 |
| **`test_11` · 四层记忆可达性 GC、无平方膨胀回执与 40 线程并发重试门禁** | ① 含多国字符与罕见错误的超长日志流压缩 + 128 步连续运行体积测量；② 跨 24h Spool TTL 与 30d `abandoned_at` 真实 `BlobStore` 清扫（含 `wet_breakpoints.readout` 与 `RECONCILE_REQUIRED` 隐式引用）；③ 40 个并发线程争抢 `cap=2` 的门级重试预算。 | 1. 诊断包严格 `≤ 8,800 B` 且保住首错、罕见错与 `FAIL` 状态；128 步回执呈严格线性 $4\times$（彻底消灭 `2.74 MB` 平方膨胀）；<br>2. 30 天清扫仅删真孤儿，完整保留湿实验读出附件、失败家族臂与待对账附件且二次清扫幂等；<br>3. 40 并发争抢下严格仅 `2` 个获 `PATCH_RERUN`、其余 `38` 个安全进入 `HALT_RECOVER`，跨分支无关 QC 引用 `100%` 被拒。 |

---

## 9. 正式启动建造路线图与双人分工指南（Launch Playbook）

### 9.1 分阶段落地顺序（严格由真课题与硬验收门拉动）

| 阶段 | 周期 | 主攻目标与分工（你 · 医学博士 vs 协作者 · 清华医工） | 硬验收门禁（0 妥协） |
| :--- | :---: | :--- | :--- |
| **Stage 2A · 活体工作台与双轨执行闭环** | 第 1–2 周 | • **协作者**：将 `v3_contracts / v3_dag / v3_router / v3_memory` 接入 FastAPI `/v15/branches/{id}/runs` + SSE 紧凑事件流 + `TIER_1` 本地沙盒与 WSL2 `TIER_2` 容器执行器；<br>• **你**：定义 `骨组织早期愈合` 与 `成纤维细胞功能探究` 真实数据入库画像、预注册等效带 $[-\Delta_{\text{eq}}, +\Delta_{\text{eq}}]$ 与正负生物学哨兵基因集；联调 Workbench 5 项最小活体改造。 | 1. 既有 54 项底座测试 + v3 内核仿真测试 **100% 全绿**；<br>2. 真 `.h5ad/.rds` 粘贴路径入 `inputs_vault` 一次全量哈希，热启零重扫；<br>3. 博士生在界面 **≤ 2 次点击** 跑通线性链与敏感性扇出，L2 红队按钮成功揪出预埋伪重复/混杂漏洞；<br>4. `TIER_1` 产物尝试升格 `validated_finding` 被 100% 拦截。 |
| **Stage 2B · 自进化方法卡与医工毕设核心实验** | 第 3–6 周 | • **协作者**：建设 **Slot 01a（HTO 拆样）/ Slot 01b（Ambient 去污染）/ Slot 10a（可识别供者级 DE）** 的离线 Distiller + 独立 Steward 私测盲测台 + `v3_evolution` 配对打分流水线；完成毕设 4 组量化消融实验；<br>• **你**：构建真实临床/动物队列边缘陷阱集、审定正交阳性保留标准（如成纤维内源基质基因保留底线）、执行 L3 晋升签批。 | 1. 完整跑通 ≥ 2 次「旧卡遇新陷阱被哨兵或 L1 拦截 → `CodeAct` 破界 → 人工点名蒸馏 → 等预算私测盲测胜出晋升 `SCOPED/DEFAULT`」真实闭环；<br>2. 作弊卡（记行序、遇难弃答、抹平内源信号、重叠刷 scope）在盲测中 **100% 被拒**；<br>3. 论文数值悬停溯源与重跑变数标黄雷达上线。 |
| **Stage 3 · 干湿闭环校准与实验室主力化** | 第 7 周+ | • 接入 **Eject-to-IDE 双向回灌桥**、湿实验前效能与混杂体检（`Pre-Wet-Breakpoint Feasibility`）、`Loop 4` 湿实验读出校准账本（Brier/ECE），以及下游 `MedVis` / `SlideVis` / `SciVoice` 交付包一键生成；<br>• 按 `ADR-003` 视真实负载决定是否开启 `DeepSeek` 收件箱初筛或单文件手机离线战报导出。 | 1. Eject 手改一行代码自动失效旧收据并重走沙盒校验；<br>2. 湿实验读出回传后精确更新校准账本，未达 `ADR-004` 5 项门禁前绝不开启黑盒自动打扰调度。 |

### 9.2 永久砍掉清单（Kill List — 防冗余、防堆积、防过时铁律）
1. ❌ **严禁常驻 5 角色聊天传话链**（拆开 Planner/Executor 互传自然语言、用 LLM 取代 0-LLM 类型化 L1、后台无人监管自动生卡入库）。
2. ❌ **严禁无锚点自由文本“反思记忆库”**（任何无 `evidence_edges` 的经验总结、在线共更双臂老虎机 `EvoKG`、热会话中途改写前缀历史）。
3. ❌ **严禁平行真相日志与全量快照刷屏**（不建 `edits.jsonl`，高频步不刷全量快照进 `idempotency_records`）。
4. ❌ **严禁单进程 `rpy2` 混跑、退出码自动删细胞、无正交阳性哨兵直接判 `refutes`、或将 `MedVis` 美学分混入算法晋升门控**。
5. ❌ **严禁提前自研重型网页版富文本批注器、手机原生 App 或 7×24 全屏录屏监控**。
