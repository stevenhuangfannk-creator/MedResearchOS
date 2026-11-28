import { BranchSnapshot, ProjectSummary, SourceEntry } from "../types/v15";

export const FIBROBLAST_PROJECT: ProjectSummary = {
  project_id: "proj_fibroblast_niche",
  title: "Demo 2 · 成纤维细胞生态位与表观记忆",
  short_title: "Demo 2 · 成纤维表观生态位",
  entry_hint: "fibroblast_epigenetic_niche",
  description:
    "口腔三极对照（黏膜无瘢痕愈合 vs 牙周炎 PD vs 种植体周炎 PI）：148,559 洁净单细胞（19,360 纯成纤维，28 供者）+ 117 例去重牙龈甲基化阵列。",
  stage_label: "Step 04 收官待放行 Step 05",
  created_at: "2026-11-21T09:00:00Z",
};

const LEDGER_BASE = "c061b8c7d41e9a304f15c0e899a4a7b8c1039e51";

export const FIBROBLAST_SOURCES: SourceEntry[] = [
  {
    id: "src_fib_step04",
    zone: "project",
    uri: "ros://os/work/Step04_阶段收官综合审查报告.md",
    title: "成纤维细胞 Step 04 图文收官决策报告（Step 04A–04F）",
    locator: "demo/fibroblast-niche/Step04_表观调控与甲基化记忆/99_阶段汇总报告/Step04_阶段收官综合审查报告.md:L1-L75",
    summary: "剥离 99.68%–99.99% 免疫成分混杂，锁定 EZH2/PRC2 × 糖酵解力学滞后，双虚拟敲除诚实归零。",
  },
  {
    id: "src_fib_readme",
    zone: "project",
    uri: "ros://os/work/成纤维细胞_README.md",
    title: "成纤维细胞生态位总看板（Step 00 → Step 07）",
    locator: "demo/fibroblast-niche/README.md:L19-L58",
    summary: "28 位去重供者（148,559 全细胞 / 19,360 纯成纤维）、117 例临床牙龈甲基化组及 Step 00–07 规划。",
  },
  {
    id: "src_fib_fig04",
    zone: "project",
    uri: "ros://os/work/Fig04_Epigenetic_Deconvolution.png",
    title: "Fig 04 · 牙龈甲基化去卷积、DAC 扰动与力学糖酵解锁定",
    locator: "demo/fibroblast-niche/98_中期成果聚合_Step00-04/02_图件/Fig04_Epigenetic_Deconvolution_DAC_and_MechanoGlycolytic_Lock.png",
    summary: "HEpiDISH 剥离免疫混杂 + PRC2/H3K27me3 (FDR=1.06e-09) + 5 株供者 DAC (133/400 上调) + 242/455 力学洗脱。",
  },
  {
    id: "src_fib_fig05",
    zone: "project",
    uri: "ros://os/work/Fig05_VirtualKO_NullBoundary.png",
    title: "Fig 05 · 双虚拟敲除零边界、Mellon 密度与 16 候选评分卡",
    locator: "demo/fibroblast-niche/98_中期成果聚合_Step00-04/02_图件/Fig05_VirtualKO_NullBoundary_Mellon_and_Candidate_Scorecard.png",
    summary: "scTenifoldKnk 82.7% 出度归 0；CellOracle Null_TF_20 q=0.27 / 5 重置乱 q=0.95；仅 0.67% 迁回 Fib0/Fib4。",
  },
];

export const INITIAL_FIBROBLAST_BRANCHES: Record<string, BranchSnapshot> = {
  br_fib_step04_epigenetic: {
    project: FIBROBLAST_PROJECT,
    branch: {
      branch_id: "br_fib_step04_epigenetic",
      project_id: FIBROBLAST_PROJECT.project_id,
      title: "Step 04 · 多梳染色质沉默与力学糖酵解锁定",
      parent_branch_id: null,
      forked_from_seq: 0,
      pinned_ledger_commit: LEDGER_BASE,
      seq: 3,
      created_at: "2026-11-22T09:00:00Z",
      updated_at: "2026-11-26T18:20:00Z",
      summary_tag: "5 项硬推进 · 待复核",
    },
    seq: 3,
    pinned_ledger_commit: LEDGER_BASE,
    current_ledger_head: LEDGER_BASE,
    ledger_drifted: false,
    starter_prompts: [
      "为什么说单纯用 DAC 去甲基化药物救不回牙周稳态？",
      "帮我对比 PD 和无菌骨科钛松动膜，排除纯钛刚度假说",
      "整理 Step 04 可以写进论文 Results 的硬结论",
    ],
    messages: [
      {
        id: "msg_fib1_u1",
        role: "user",
        created_at: "2026-11-26T17:50:00Z",
        paragraphs: [
          "成纤维细胞这个课题目前走到 Step 04 收官了，先用大白话告诉我：表观遗传和甲基化这块，到底哪些是真站得住的，哪些是之前混杂出来的假象？",
        ],
      },
      {
        id: "msg_fib1_a1",
        role: "assistant",
        created_at: "2026-11-26T17:51:00Z",
        thinking_trace: {
          summary: "已检索 117 例去重牙龈甲基化组、DAC 原代扰动与 10x 单细胞调子级联",
          steps: [
            "核查 Step 04B HEpiDISH 三室去卷积前后差异（免疫混杂剥除 99.68%–99.99%）",
            "核对 Step 04C 5 株原代人牙龈成纤维 DAC 唤醒比例（133/400 = 33.25%）与副作用",
            "核查 Step 04D 455 个难解基因中力学洗脱（242）与 H3K9la 乳酸化（114）归属",
          ],
        },
        paragraphs: [
          "用三句话把 Step 04 的真实底牌讲透：第一，我们在 117 例非冗余临床牙龈甲基化芯片上，先用 HEpiDISH 把高达 99.68%–99.99% 的白细胞浸润混杂信号剥除干净——之前很多论文看到的差异位点其实是免疫细胞增多稀释了成纤维占比。剥干净后，成纤维细胞内生的双向表观分裂依然存在：EZH2/PRC2（FDR = 1.06×10⁻⁹）把稳态护骨因子 CEBPB、CEBPD、TFAP2B 推向染色质沉默，同时终末破坏效应基因同步去甲基化解锁，上游 PFKFB3（糖酵解激酶）与 KDM6B 升高。",
          "第二，单靠广谱去甲基化药物 DAC（地西他滨）救不回稳态。我们在 5 株原代人牙龈成纤维里看到，DAC 虽然唤醒了 33.25%（133/400）的干净稳态基因，却同时把毁骨因子 MMP13 大幅拉高、并全线压低骨保护素 TNFRSF11B；而在 455 个去甲基化唤不醒的顽固基因里，过半数（242 个）受基质刚度和 2D→3D 力学洗脱滞后记忆牵引（另有 114 个命中 H3K9la 组蛋白乳酸化）。",
          "第三，我们也用阴性对照排除了两个“想当然”的陷阱：38 例无菌骨科钛松动界面膜与口腔核心锁交集中 0/1,158 达单基因显著（单纯无菌钛刚度不足以复刻口腔病变）；纯同队列 GSE164241 内也直接淘汰了传统的 LDHA 假设，聚焦到 PFKFB3–KDM6B–ITGA5。",
        ],
        artifact_refs: [
          {
            artifact_id: "art_fib_fig04",
            title: "Fig 04 · 甲基化去卷积、DAC 双刃剑效应与力学糖酵解锁定",
            subtitle: "含 117 例临床阵列、5 株 DAC 与 242 力学洗脱汇总",
          },
          {
            artifact_id: "art_fib_figs04",
            title: "Fig S04 · 阴性对照矩阵与无菌钛界膜零交集验证",
            subtitle: "0/1,158 单基因显著 + 糖尿病共病漂移警告 (r=0.614)",
          },
        ],
        locators: [
          "Step04_阶段收官综合审查报告.md:L10-L23",
          "Fig04_Epigenetic_Deconvolution_DAC_and_MechanoGlycolytic_Lock.png",
        ],
        actions: [
          {
            id: "act_fib_to_ko",
            label: "看虚拟敲除为什么翻车（0 靶点）",
            action_type: "ask_followup",
            prompt_text: "为什么 Step 04E 和 04F 的两套虚拟敲除最后都归零了？是不是白做了？",
          },
          {
            id: "act_fib_sources",
            label: "检索甲基化与软胶洗脱原始出处",
            action_type: "open_sources",
          },
        ],
      },
    ],
    events: [
      {
        branch_id: "br_fib_step04_epigenetic",
        seq: 1,
        command_type: "add_note",
        payload: {
          text: "HEpiDISH 剥除 99.68%–99.99% 免疫浸润混杂，确认 PRC2/H3K27me3 (FDR=1.06e-09) 与 epiTOC2 (P_adj=0.00876) 独立加速。",
          source_locators: ["Step04_阶段收官综合审查报告.md:L19"],
        },
        created_at: "2026-11-22T09:10:00Z",
        idempotency_key: "fib-1",
      },
      {
        branch_id: "br_fib_step04_epigenetic",
        seq: 2,
        command_type: "attach_artifact",
        payload: { artifact_id: "art_fib_fig04", title: "Fig 04 · 甲基化去卷积与力学滞后" },
        created_at: "2026-11-24T14:00:00Z",
        idempotency_key: "fib-2",
      },
      {
        branch_id: "br_fib_step04_epigenetic",
        seq: 3,
        command_type: "record_qc_assessment",
        payload: {
          qc_id: "qc_fib_04abcd",
          target_ref: "art_fib_fig04",
          run_outcome: "completed",
          tech_qc: "pass",
          bio_judgment: "supports",
          notes: "117 例甲基化芯片、5 株 DAC 及 GSE164241 组内 PFKFB3-KDM6B-ITGA5 通过校验（同时冻结 GSE164241 vs Zenodo 建库混杂限制 ADR-011）。",
        },
        created_at: "2026-11-26T18:20:00Z",
        idempotency_key: "fib-3",
      },
    ],
    artifacts: [
      {
        artifact_id: "art_fib_fig04",
        parent_artifact_id: null,
        title: "Fig 04 · 多梳沉默 × DAC 扰动 × 力学-糖酵解锁定",
        kind: "figure",
        blob_sha256: null,
        image_url: "/figures/fib_fig04_epigenetic.png",
        content_text:
          "整合 117 例非冗余牙龈甲基化组（stripping 99.68%–99.99% IC confounding）、5 株原代人牙龈成纤维 DAC（唤醒 133/400 干净 Tier 1C，同时推高 MMP13 压低 TNFRSF11B）以及 455 难解基因中 242 项力学洗脱滞后（28 项洗脱不消退）与 114 项 H3K9la 乳酸化归属。",
        table_data: {
          columns: ["证据模块", "核心样本 / 队列", "关键定量结果", "边界与限定"],
          rows: [
            { "证据模块": "Step 04B 去卷积", "核心样本 / 队列": "117 例去重牙龈芯片", "关键定量结果": "剥除 99.68%–99.99% 混杂；PRC2 FDR=1.06e-09", "边界与限定": "PD+T2DM 漂移 r=0.614，禁止混入糖尿病" },
            { "证据模块": "Step 04C DAC 扰动", "核心样本 / 队列": "5 株原代牙龈成纤维", "关键定量结果": "133/400 (33.25%) 上调唤醒", "边界与限定": "同步激活 MMP13 并压低 TNFRSF11B" },
            { "证据模块": "Step 04D 力学洗脱", "核心样本 / 队列": "455 DAC 难解基因", "关键定量结果": "242 命中力学滞后（28 不可逆）；114 H3K9la", "边界与限定": "纯 GSE164241 确认 PFKFB3–KDM6B–ITGA5，淘汰 LDHA" },
            { "证据模块": "无菌钛对照", "核心样本 / 队列": "38 例骨科钛松动膜", "关键定量结果": "0 / 1,158 单基因显著交集", "边界与限定": "排除纯无菌钛即可复刻口腔病变假说" },
          ],
          highlight_col: "关键定量结果",
        },
        provenance: {
          script: "Step04B–04D 云端 R 4.6.1 + MedVis 98_中期成果聚合",
          locators: ["Step04_阶段收官综合审查报告.md:L18-L23"],
        },
        record_state: "draft",
        created_seq: 2,
        created_at: "2026-11-24T14:00:00Z",
      },
      {
        artifact_id: "art_fib_figs04",
        parent_artifact_id: "art_fib_fig04",
        title: "Fig S04 · 阴性对照、DunedinPACE 失效与无菌钛边界",
        kind: "figure",
        blob_sha256: null,
        image_url: "/figures/fib_figs04_neg_ctrl.png",
        content_text:
          "血源衰老钟 DunedinPACE 校正细胞占比后全面失效；TFvelo 45/115 反向且 13 个落入镜像对称陷阱；无菌钛松动界膜单基因交集归 0。",
        table_data: null,
        provenance: {
          locators: ["Step04_阶段收官综合审查报告.md:L28"],
        },
        record_state: "draft",
        created_seq: 2,
        created_at: "2026-11-24T14:05:00Z",
      },
    ],
    claim_refs: [],
    wet_breakpoints: [],
    qc_assessments: [
      {
        qc_id: "qc_fib_04abcd",
        target_ref: "art_fib_fig04",
        run_outcome: "completed",
        tech_qc: "pass",
        bio_judgment: "supports",
        notes: "多模态去混杂与阴性对照逻辑自洽，存在建库共线边界（ADR-011），可进入组内叙事或等待 Step 05 联合入账。",
        seq: 3,
        created_at: "2026-11-26T18:20:00Z",
      },
    ],
    contradictions: [],
    proposal_links: [],
    handoff_bundle: {
      branch_id: "br_fib_step04_epigenetic",
      as_of_seq: 3,
      pinned_ledger_commit: LEDGER_BASE,
      pinned_claims: [],
      source_locators: ["Step04_阶段收官综合审查报告.md:L18-L23"],
      scopes: ["Homo sapiens / HG_vs_PD_vs_PI / scRNA + 117_Methylation + DAC"],
      open_contradictions: [],
      failed_or_inconclusive_attempts: [],
      open_wet_breakpoints: [],
    },
  },

  br_fib_virtual_ko_null: {
    project: FIBROBLAST_PROJECT,
    branch: {
      branch_id: "br_fib_virtual_ko_null",
      project_id: FIBROBLAST_PROJECT.project_id,
      title: "Step 04E/F · 双虚拟敲除零边界与阴性对照审计",
      parent_branch_id: "br_fib_step04_epigenetic",
      forked_from_seq: 2,
      pinned_ledger_commit: LEDGER_BASE,
      seq: 3,
      created_at: "2026-11-25T10:00:00Z",
      updated_at: "2026-11-26T19:00:00Z",
      summary_tag: "0 确证因果 · 待审查",
    },
    seq: 3,
    pinned_ledger_commit: LEDGER_BASE,
    current_ledger_head: LEDGER_BASE,
    ledger_drifted: false,
    starter_prompts: [
      "为什么 CellOracle 置乱网络也跑到 -0.0736？这说明单细胞虚拟敲除哪里受限？",
      "把 16 个保留进 Step 05 的探索主角基因列出来",
    ],
    messages: [
      {
        id: "msg_fib2_u1",
        role: "user",
        created_at: "2026-11-26T18:30:00Z",
        paragraphs: [
          "scTenifoldKnk 和 CellOracle 跑完之后都被红队打成 0 个确证因果靶点，这到底是不是算翻车了？为什么不让我写“BNC2 敲除有效”？",
        ],
      },
      {
        id: "msg_fib2_a1",
        role: "assistant",
        created_at: "2026-11-26T18:31:00Z",
        thinking_trace: {
          summary: "正在核对 Step 04E scTenifoldKnk 与 Step 04F CellOracle 置乱阴性对照",
          steps: [
            "scTenifoldKnk: 537/649 (82.7%) 靶点在 5% 留边剪枝后出度为 0，连通子集与随机对照 P = 0.53–0.92",
            "CellOracle: 合并 95,251 PDLF ATAC 峰（155,644 条边），但 Null_TF_20 q = 0.27、5 重置乱网络 q = 0.95",
            "比对核心数值：名义领跑 BNC2 (-0.0762) 与打乱重连均值 (-0.0736) 几乎完全重叠，直接回退 Fib0/Fib4 比例仅 0.67%",
          ],
        },
        paragraphs: [
          "这不是代码跑挂，而是红队阴性对照帮你挡住了一次“假阳性硬吹”的学术风险。在 scTenifoldKnk 里，82.7%（537/649）的靶点剪枝后出度为 0，在有出边的节点里，候选基因与随机背景对照没有统计学优势（P = 0.53–0.92）。",
          "在整合了 95,251 个口腔 PDLF ATAC 开放峰的 CellOracle 里，表面看 BNC2 (-0.0762) 和 EBF1 (-0.0736) 似乎把破坏态往前推了一截，甚至有所谓 37.2% 的爬坡率（Climb）；但一对比 5 重随机置乱网络，置乱网络平均得分也有 -0.0736（q = 0.95），真正跨回 Fib0/Fib4 稳态盆地的细胞比例只有 0.67%！这说明在 2,000 个高共表达基因主轴下，单靠静态线性 GRN 解不开高度共线的转录调控网。",
          "所以我们在系统里把这条分支明确标成：**技术方法未通过置换检验（0 个确证因果靶点），而非“证明这些基因无效”**——你依然可以点开下方的独立审查抽屉核对 `S04F_T08` 字符串失配和置乱对比，再带着稳健筛选出的 16 个探索性主角基因进入 Step 05（细胞通讯）和湿实验 CRISPRi 裁决。",
        ],
        artifact_refs: [
          {
            artifact_id: "art_fib_fig05",
            title: "Fig 05 · 双虚拟敲除零边界、Mellon 密度地形与 16 候选评分卡",
            subtitle: "Null_TF_20 q=0.27 · 5 重置乱 q=0.95 · 回稳仅 0.67%",
          },
        ],
        locators: [
          "Step04_阶段收官综合审查报告.md:L25-L30",
          "Fig05_VirtualKO_NullBoundary_Mellon_and_Candidate_Scorecard.png",
        ],
        actions: [
          {
            id: "act_fib_rev",
            label: "打开双栏独立审查（核对 S04F_T08 与置乱边界）",
            action_type: "open_reviewer",
            target_id: "ctr_celloracle_null",
          },
        ],
      },
    ],
    events: [
      {
        branch_id: "br_fib_virtual_ko_null",
        seq: 1,
        command_type: "attach_artifact",
        payload: { artifact_id: "art_fib_fig05", title: "Fig 05 · 双虚拟敲除零边界与 Mellon 地形" },
        created_at: "2026-11-25T10:30:00Z",
        idempotency_key: "fib2-1",
      },
      {
        branch_id: "br_fib_virtual_ko_null",
        seq: 2,
        command_type: "record_contradiction",
        payload: {
          contradiction_id: "ctr_celloracle_null",
          title: "CellOracle 名义位移 vs 置乱网络零差异 & S04F_T08 字符串失配",
        },
        created_at: "2026-11-26T15:00:00Z",
        idempotency_key: "fib2-2",
      },
      {
        branch_id: "br_fib_virtual_ko_null",
        seq: 3,
        command_type: "record_qc_assessment",
        payload: {
          qc_id: "qc_fib_ko_inconclusive",
          target_ref: "art_fib_fig05",
          run_outcome: "completed",
          tech_qc: "inconclusive",
          bio_judgment: "uninterpretable",
          notes: "方法学置换与零模型未过线（q=0.27 / q=0.95），且 S04F_T08 corridor_escape_pct 存在字符串失配（UNEVALUATED_STRING_MISMATCH），记为方法学受限而非生物学证伪。",
        },
        created_at: "2026-11-26T19:00:00Z",
        idempotency_key: "fib2-3",
      },
    ],
    artifacts: [
      {
        artifact_id: "art_fib_fig05",
        parent_artifact_id: null,
        title: "Fig 05 · 双虚拟敲除零边界、Mellon 密度与 16 候选评分卡",
        kind: "figure",
        blob_sha256: null,
        image_url: "/figures/fib_fig05_virtual_ko.png",
        content_text:
          "Mellon 多地标密度（r > 0.99998）稳健刻画 Fib4/Fib2/Fib0 稳态盆地与 Fib1_GEP3lo_Destr/Excl4 稀疏分布；但 scTenifoldKnk 与 CellOracle 均未通过置乱与阴性对照检验，诚实收束为 0 个确证因果靶点。",
        table_data: {
          columns: ["工具 / 模型", "输入骨架", "实测信号", "阴性 / 置乱对照", "裁决"],
          rows: [
            { "工具 / 模型": "scTenifoldKnk", "输入骨架": "无 ATAC 共表达网", "实测信号": "537/649 出度=0", "阴性 / 置乱对照": "连通子集 P = 0.53–0.92", "裁决": "未过线（零因果）" },
            { "工具 / 模型": "CellOracle (PDLF)", "输入骨架": "95,251 ATAC 峰 / 155,644 边", "实测信号": "BNC2 -0.0762, 爬坡 37.2%", "阴性 / 置乱对照": "置乱均值 -0.0736 (q=0.95); 回稳 0.67%", "裁决": "方法受限（不可宣称因果）" },
            { "工具 / 模型": "Mellon 密度", "输入骨架": "19,360 纯成纤维流形", "实测信号": "多地标 r > 0.99998", "阴性 / 置乱对照": "Excl4 (97) 极低密度一致", "裁决": "拓扑测绘通过" },
          ],
          highlight_col: "阴性 / 置乱对照",
        },
        provenance: {
          script: "Step04E_scTenifoldKnk + Step04F_CellOracle_Mellon (Colab)",
          locators: ["Step04_阶段收官综合审查报告.md:L23-L30"],
        },
        record_state: "draft",
        created_seq: 1,
        created_at: "2026-11-25T10:30:00Z",
      },
    ],
    claim_refs: [],
    wet_breakpoints: [],
    qc_assessments: [
      {
        qc_id: "qc_fib_ko_inconclusive",
        target_ref: "art_fib_fig05",
        run_outcome: "completed",
        tech_qc: "inconclusive",
        bio_judgment: "uninterpretable",
        notes: "单细胞线性 GRN 虚拟敲除在共表达主轴下无法优于置乱网络，转交原代成纤维 CRISPRi/KO 湿实验裁决。",
        seq: 3,
        created_at: "2026-11-26T19:00:00Z",
      },
    ],
    contradictions: [
      {
        contradiction_id: "ctr_celloracle_null",
        title: "CellOracle 37.2% 爬坡率 vs 0.67% 真正回稳 & S04F_T08 失配",
        worker_claim: "BNC2 (-0.0762) 与 EBF1 (-0.0736) 位列虚拟敲除排名第一二，且局部密度爬坡率达 37.2%，可作为核心敲除候选直接报道。",
        reviewer_objection: "独立红队审查拦截：5 重置乱网络均值为 -0.0736 (q=0.95)，Null_TF_20 最小 q=0.27；破坏态真正迁回 Fib0/Fib4 稳态盆地的仅 0.67%。另 S04F_T08 中 corridor_escape_pct=0.0 实为字符串标签失配所致，已冻结为 UNEVALUATED_STRING_MISMATCH。",
        reviewer_isolated_note: "只读核验报告 L26、L30：未验证（unvalidated）不等于证明无效，但严禁写为已验证因果靶点，也严禁引用 0% 走廊逃逸。",
        evidence_locators: [
          "Step04_阶段收官综合审查报告.md:L26,L30",
          "Fig05_VirtualKO_NullBoundary_Mellon_and_Candidate_Scorecard.png",
        ],
        shared_evidence_rows: [
          { metric: "BNC2 vs 5重随机置乱网络", value: "-0.0762 vs -0.0736 (q=0.95)", source: "报告 L26" },
          { metric: "破坏态细胞直接回稳比例", value: "0.67% (爬坡率 37.2% 仅局部微升)", source: "报告 L26" },
          { metric: "S04F_T08 corridor_escape_pct", value: "0.0 -> 冻结 UNEVALUATED_STRING_MISMATCH", source: "报告 L30" },
        ],
        status: "open",
        seq: 2,
        created_at: "2026-11-26T15:00:00Z",
      },
    ],
    proposal_links: [],
    handoff_bundle: {
      branch_id: "br_fib_virtual_ko_null",
      as_of_seq: 3,
      pinned_ledger_commit: LEDGER_BASE,
      pinned_claims: [],
      source_locators: ["Step04_阶段收官综合审查报告.md:L25-L30"],
      scopes: ["Homo sapiens / PDLF_hg38_ATAC / CellOracle_vs_scTenifoldKnk"],
      open_contradictions: ["ctr_celloracle_null: 虚拟敲除未过置换检验，禁止宣称已验证因果"],
      failed_or_inconclusive_attempts: ["qc_fib_ko_inconclusive (tech_qc=inconclusive)"],
      open_wet_breakpoints: [],
    },
  },

  br_fib_step05_gate: {
    project: FIBROBLAST_PROJECT,
    branch: {
      branch_id: "br_fib_step05_gate",
      project_id: FIBROBLAST_PROJECT.project_id,
      title: "Step 05 放行前 · 通讯胞葬断链与湿实验待决",
      parent_branch_id: "br_fib_step04_epigenetic",
      forked_from_seq: 3,
      pinned_ledger_commit: LEDGER_BASE,
      seq: 2,
      created_at: "2026-11-26T19:15:00Z",
      updated_at: "2026-11-26T19:30:00Z",
      summary_tag: "待拍板放行 Step 05",
    },
    seq: 2,
    pinned_ledger_commit: LEDGER_BASE,
    current_ledger_head: LEDGER_BASE,
    ledger_drifted: false,
    starter_prompts: [
      "Step 05 启动后，我们要在 LIANA+/MultiNicheNet 里重点追哪条胞葬断链？",
      "列出必须等原代成纤维 CRISPRi 湿实验才能敲定的 7 个头号分子",
    ],
    messages: [
      {
        id: "msg_fib3_u1",
        role: "user",
        created_at: "2026-11-26T19:20:00Z",
        paragraphs: [
          "既然单纤维内部虚拟敲除解不开，那现在 Step 04 留下的 4 大悬念里，下一步转交 Step 05（细胞通讯）和湿实验最该先盯哪几个问题？",
        ],
      },
      {
        id: "msg_fib3_a1",
        role: "assistant",
        created_at: "2026-11-26T19:21:00Z",
        thinking_trace: {
          summary: "提取 Step 04 收官报告四大悬念与 Step 05 通讯/胞葬门控设计",
          steps: [
            "悬念 1（转 Step 05）：髓系配体如何推锁 Fib1_Destr；表观硬化基质如何压制 MERTK+ 巨噬细胞胞葬清理",
            "悬念 2（转 Step 06）：PRC2 沉默与 COL5A2/TGM2/ITGA5 力学滞后是否在空间切片构成三元排斥带",
            "悬念 3 & 4（湿实验检查点）：Class 4A 86 基因机理与 SOX5/BNC2/CEBPB/EBF1/EZH2/PFKFB3/KLF2 原代 CRISPRi 因果验证",
          ],
        },
        paragraphs: [
          "刚好接上：既然单靠纤维细胞内部调控子无法把破坏态强推回稳态，重心就自然转向微环境外力。当前等待你拍板放行 Step 05 的核心问题只有两条主线加一个湿实验断点：",
          "1）转交 Step 05 多算法通讯（LIANA+ × Tensor-cell2cell + MultiNicheNet + MEBOCOST）：重点追查究竟是哪些髓系配体把成纤维推锁进 Fib1_Destr，以及硬化/表观锁定的基质如何屏蔽 MERTK+ 巨噬细胞的胞葬清理（同时绕开已知占领通道）。",
          "2）保留湿实验长期断点：原代人牙龈成纤维针对 SOX5 / BNC2 / CEBPB / EBF1 / EZH2 / PFKFB3 / KLF2 的 CRISPRi/KO + 软硬水凝胶洗脱，用来最终裁决那 16 个探索主角基因的因果方向。准备好了可以直接在这里输入“放行 Step 05”或先补录实验计划。",
        ],
        artifact_refs: [
          {
            artifact_id: "art_fib_step05_checklist",
            title: "Step 04 → Step 05 交接清单与 4 大悬念",
            subtitle: "通讯配体 × MERTK 胞葬断链 × 7 核心湿实验靶点",
          },
        ],
        locators: ["Step04_阶段收官综合审查报告.md:L31-L35"],
        actions: [
          {
            id: "act_fib_wet",
            label: "补录原代 CRISPRi 湿实验设计/读出",
            action_type: "open_wet",
          },
        ],
      },
    ],
    events: [
      {
        branch_id: "br_fib_step05_gate",
        seq: 1,
        command_type: "attach_artifact",
        payload: { artifact_id: "art_fib_step05_checklist", title: "Step 04 → Step 05 交接与悬念清单" },
        created_at: "2026-11-26T19:16:00Z",
        idempotency_key: "fib3-1",
      },
      {
        branch_id: "br_fib_step05_gate",
        seq: 2,
        command_type: "open_wet_breakpoint",
        payload: {
          breakpoint_id: "wb_fib_crispri",
          question: "原代人牙龈成纤维 CRISPRi/KO（SOX5 / BNC2 / CEBPB / EBF1 / EZH2 / PFKFB3 / KLF2）与 2D→3D 软胶洗脱验证",
        },
        created_at: "2026-11-26T19:30:00Z",
        idempotency_key: "fib3-2",
      },
    ],
    artifacts: [
      {
        artifact_id: "art_fib_step05_checklist",
        parent_artifact_id: null,
        title: "Step 04 → Step 05 放行交接清单（4 大悬念）",
        kind: "draft",
        blob_sha256: null,
        content_text:
          "Step 04 已产出 5 项跨模态推进与 6 项红队边界。Step 05 将聚焦髓系配体与 MERTK+ 巨噬胞葬屏蔽通路，并保留 16 探索性主角基因进入原代成纤维物理验证。",
        table_data: {
          columns: ["悬念编号", "归属阶段", "核心科学问题", "所需数据 / 验证手段"],
          rows: [
            { "悬念编号": "悬念 1", "归属阶段": "Step 05", "核心科学问题": "髓系配体推锁 Fib1_Destr 与压制 MERTK+ 胞葬", "所需数据 / 验证手段": "LIANA+ × Tensor-cell2cell × MultiNicheNet" },
            { "悬念编号": "悬念 2", "归属阶段": "Step 06", "核心科学问题": "PRC2 沉默/力学滞后与三元排斥空间生态位", "所需数据 / 验证手段": "Visium + PhenoCycler COMMOT/MISTy" },
            { "悬念编号": "悬念 3", "归属阶段": "湿实验 / 机制", "核心科学问题": "Class 4A (86 基因，含 OPG/HMGA2) 被 DAC 压低机理", "所需数据 / 验证手段": "原代成纤维 DAC vs α-KG 对照" },
            { "悬念编号": "悬念 4", "归属阶段": "湿实验因果", "核心科学问题": "SOX5/BNC2/CEBPB/EBF1/EZH2/PFKFB3/KLF2 直接因果", "所需数据 / 验证手段": "CRISPRi/KO + 水凝胶洗脱 + 多重荧光" },
          ],
          highlight_col: "归属阶段",
        },
        provenance: {
          locators: ["Step04_阶段收官综合审查报告.md:L31-L35"],
        },
        record_state: "draft",
        created_seq: 1,
        created_at: "2026-11-26T19:16:00Z",
      },
    ],
    claim_refs: [],
    wet_breakpoints: [
      {
        breakpoint_id: "wb_fib_crispri",
        question: "原代人牙龈成纤维 CRISPRi/KO（SOX5 / BNC2 / CEBPB / EBF1 / EZH2 / PFKFB3 / KLF2）及软胶洗脱实验，裁决 16 个探索基因的真实因果方向。",
        expected_readout: "各靶点敲低后 MMP13 / TNFRSF11B (OPG) / ITGA5 / 胶原交联变化及对共培养 MERTK+ 巨噬胞葬吞噬率影响。",
        qc_criteria: [
          "独立人类供者重复 n >= 3，排除单一供者 D6 偏差",
          "同步监测细胞活力与基础增殖，区分特异性调控与毒性",
        ],
        sample_aliases: ["HGF_Primary_Donor1", "HGF_Primary_Donor2", "HGF_Primary_Donor3"],
        status: "open",
        readout: null,
        opened_seq: 2,
        closed_seq: null,
      },
    ],
    qc_assessments: [],
    contradictions: [],
    proposal_links: [],
    handoff_bundle: {
      branch_id: "br_fib_step05_gate",
      as_of_seq: 2,
      pinned_ledger_commit: LEDGER_BASE,
      pinned_claims: [],
      source_locators: ["Step04_阶段收官综合审查报告.md:L31-L35"],
      scopes: ["Homo sapiens / Step04_to_Step05 / Oral_Fibroblast"],
      open_contradictions: [],
      failed_or_inconclusive_attempts: [],
      open_wet_breakpoints: ["wb_fib_crispri: 原代成纤维 CRISPRi/KO 与软胶洗脱"],
    },
  },
};
