import { AgentActionChip, AgentMessage, BranchSnapshot } from "../types/v15";

export function generateGroundedAgentReply(
  query: string,
  snapshot: BranchSnapshot,
  citedLocators: string[]
): AgentMessage {
  const q = query.toLowerCase();
  const isFibroblast = snapshot.project.project_id === "proj_fibroblast_niche";
  const openCtr = snapshot.contradictions.find((c) => c.status === "open");
  const openWb = snapshot.wet_breakpoints.find((w) => w.status === "open");
  const firstArt = snapshot.artifacts[0];
  const locators = [...citedLocators, ...snapshot.handoff_bundle.source_locators].slice(0, 3);

  const actions: AgentActionChip[] = [];
  if (openCtr) {
    actions.push({
      id: `act_ctr_${Date.now()}`,
      label: "打开双栏独立审查",
      action_type: "open_reviewer",
      target_id: openCtr.contradiction_id,
    });
  }
  if (openWb) {
    actions.push({
      id: `act_wb_${Date.now()}`,
      label: "补录湿实验读出",
      action_type: "open_wet",
    });
  }
  if (firstArt) {
    actions.push({
      id: `act_art_${Date.now()}`,
      label: `查看右栏：${firstArt.title.split(" · ")[0]}`,
      action_type: "open_artifact",
      target_id: firstArt.artifact_id,
    });
  }

  let summary = `已检索「${snapshot.project.short_title}」当前脉络实测台账与图表（本地课题推理模式）`;
  const steps: string[] = [
    `读取当前分支固定基线 ${snapshot.pinned_ledger_commit.slice(0, 7)}（不修改只读课题库）`,
    `校验上下文范围：${snapshot.handoff_bundle.scopes[0] || "当前课题"}`,
  ];
  let paragraphs: string[] = [];

  if (isFibroblast) {
    if (q.includes("dac") || q.includes("甲基化") || q.includes("钛") || q.includes("ldha")) {
      steps.push("检索 Step04C 5 株原代 DAC 结果（133/400 上调，MMP13 激活，TNFRSF11B 下降）");
      steps.push("检索 Step04D 38 例无菌骨科钛膜对照（0/1,158 单基因显著）与 GSE164241 组内验证");
      paragraphs = [
        "在成纤维课题的 Step 04C 里，5 株原代人牙龈成纤维用 DAC 去甲基化后，虽然唤醒了 33.25%（133/400）的干净稳态基因，但也同步推高了骨破坏蛋白酶 MMP13、并压低了骨保护素 TNFRSF11B（OPG），所以广谱去甲基化不能直接解决骨破坏。",
        "另外 455 个 DAC 唤不醒的顽固基因里，有 242 个命中力学刚度或软胶洗脱滞后，114 个命中 H3K9la 乳酸化；纯同队列 GSE164241 内确认的是 PFKFB3–KDM6B–ITGA5 上升，同时无菌骨科钛松动界膜与口腔核心锁交集为 0/1,158，排除了“纯无菌钛刚度即可复刻口腔病变”的简化假设。",
      ];
    } else if (q.includes("敲除") || q.includes("celloracle") || q.includes("sctenifold") || q.includes("bnc2") || q.includes("置乱") || q.includes("靶点") || q.includes("16")) {
      steps.push("检索 Step04E scTenifoldKnk（82.7% 出度=0）与 Step04F CellOracle（5 重置乱 q=0.95）");
      paragraphs = [
        "两套虚拟敲除之所以诚实归零，核心是对照检验没过关：scTenifoldKnk 剪枝后 537/649（82.7%）靶点出度归 0；CellOracle 里名义领跑的 BNC2 (-0.0762) 跟 5 重随机置乱网络均值 (-0.0736, q = 0.95) 几乎没差别，且真正让破坏态细胞跨回 Fib0/Fib4 稳态群的比例只有 0.67%。",
        "因此我们严守红队纪律：**“未通过算法检验”不等于“证明基因无效”**，但绝不把这步吹成已验证因果。最稳健的 16 个探索性主角基因（含 SOX5、BNC2、CEBPB、EBF1、EZH2、PFKFB3、KLF2 等）已移交 Step 05（多算法细胞通讯与 MERTK 胞葬）和原代成纤维 CRISPRi 湿实验去直接裁决。",
      ];
    } else {
      steps.push("汇总 Step 04 五项硬推进、六项红队边界与 Step 05 通讯/胞葬放行门槛");
      paragraphs = [
        `针对你问的「${query}」，目前成纤维课题已完成 Step 00–04（16/35 微步骤），在剥除 99.68%–99.99% 免疫浸润混杂后，表观分裂（EZH2/PRC2 × 力学糖酵解滞后）已坐实，而单纤维细胞内部虚拟敲除受共表达共线性限制已诚实归零。`,
        "下一步最有价值的推进就是放行 Step 05：用 LIANA+ × Tensor-cell2cell × MultiNicheNet 找出把成纤维锁死在破坏态的髓系外源配体，以及压制 MERTK+ 巨噬胞葬清理的基质屏蔽信号。你可以直接打开右栏图件核对定量表。",
      ];
    }
  } else {
    if (q.includes("col11a2") || q.includes("胶原") || q.includes("导师") || q.includes("if") || q.includes("染色")) {
      steps.push("读取全谱 44 种胶原表 L3–L4 与 Step03A 报告 L41–L42、L63");
      paragraphs = [
        "Col11a2 在 D1–D2 洁净髓系里确实还有 7.173%（decontX>=0.5，UMI 留存 76%），比 Col1a1（0.477%）高；但它配对的 Col11a1（全库 0.005%）与胶原三螺旋折叠专职伴侣 Serpinh1/HSP47（0.305%）都近乎缺失，所以它不能支撑“完整胶原纤维装配”，必须在正文显式限定为未配对亚基。",
        "至于导师此前在动物里看到的“早期胶原免疫染色”，极可能混合了血凝块纤维蛋白交叉反应、膜覆盖下邻近基质残留或更晚时间窗信号；建议点击下方「补录湿实验读出」，把导师确认的抗体批次与对照设定登记下来。",
      ];
    } else if (q.includes("0302") || q.includes("hto") || q.includes("13,337") || q.includes("救援") || q.includes("negative")) {
      steps.push("检索 Step04A 10 文库 CLR SNR 与 TotalSeq-B-0302 UMI 占比明细");
      paragraphs = [
        "被 HTODemux(0.99) 划进 Negative 的 39,445 个液滴里，其实藏着 13,337 个通过 RNA 质控、且最高/次高 HTO 信噪比分离清楚（CLR SNR >= 0.5）的真细胞；主要元凶是 OM_POD2、F_POD1 和 F_POD7 里 TotalSeq-B-0302 游离背景占了 39.61%–52.63%。",
        "接下来的 Step04A_v02 救援很明确：先对每个文库的 4 个活跃标签做空滴背景均值扣除，再联用 GMM-Demux / demuxmix 与 clr_snr >= 0.7 门控，预计能把每只小鼠的可用细胞从 ~11,873 翻倍到 ~22,000–25,000 个，然后再进 Step04B 算 miloR 和 pseudobulk。",
      ];
    } else {
      steps.push("检索 BONE Track I（0/20,103 证伪）与 Track II（1,395 暂态基质）双轨证据");
      paragraphs = [
        `针对你问的「${query}」，骨组织早期愈合当前最关键的转折是：Track I 直接纤维胶原（Col1a1+HSP47+TANGO1）经 C25 阳性对照核验后确认归零（0/20,103），避免继续在假阳性上空转；而 Track II 在 D1–D2 窗锁定了 M02（143）× G06（44）× G04（27）的暂态基质接力。`,
        "当前页面演示的是内置课题推理引擎；接入真实多模型后（下一阶段把 Codex / Astra / Gemini 调度器挂进来），这里每一次追问都能直接触发真实脚本重跑、在线文献比对和独立红队盲审。",
      ];
    }
  }

  return {
    id: `msg_ai_${Date.now().toString(36)}`,
    role: "assistant",
    created_at: new Date().toISOString(),
    thinking_trace: { summary, steps },
    paragraphs,
    artifact_refs: firstArt
      ? [
          {
            artifact_id: firstArt.artifact_id,
            title: firstArt.title,
            subtitle: "点击在右栏对照图表、Diff 与数据溯源",
          },
        ]
      : [],
    locators,
    actions,
  };
}
