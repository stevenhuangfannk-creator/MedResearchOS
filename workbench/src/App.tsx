import { useEffect, useMemo, useState } from "react";
import {
  AlertTriangle,
  ArrowUp,
  BookOpen,
  ChevronDown,
  ChevronRight,
  Cpu,
  FileWarning,
  FlaskConical,
  FolderOpen,
  HardDrive,
  Layers,
  Menu,
  MessageSquarePlus,
  PanelRightOpen,
  Plus,
  RefreshCw,
  Settings2,
  ShieldCheck,
  Sparkles,
  Wifi,
  WifiOff,
  X,
} from "lucide-react";
import { generateGroundedAgentReply } from "./agent/researchAgentResponder";
import { applyFaultSimulation, V15ApiClient } from "./api/v15Client";
import { useLiveWorkbench } from "./api/useLiveWorkbench";
import { BindDataset, LiveRunStrip, RegistrySection } from "./components/LiveRun";
import { ArtifactInspector } from "./components/ArtifactInspector";
import { PrepareProposalModal } from "./components/PrepareProposalModal";
import { ReviewerDrawer } from "./components/ReviewerDrawer";
import { SourcesDrawer } from "./components/SourcesDrawer";
import { QCAxisBadges } from "./components/StateBadges";
import { WetBreakpointModal } from "./components/WetBreakpointModal";
import { BONE_PROJECT, INITIAL_BONE_BRANCHES, UNIFIED_SOURCES } from "./fixtures/boneHealingFixture";
import {
  FIBROBLAST_PROJECT,
  FIBROBLAST_SOURCES,
  INITIAL_FIBROBLAST_BRANCHES,
} from "./fixtures/fibroblastFixture";
import {
  AgentActionChip,
  ArtifactItem,
  BranchSnapshot,
  ContradictionItem,
  FaultSimulationMode,
  ProjectSummary,
  ProposalLink,
  SourceEntry,
  WetBreakpoint,
} from "./types/v15";

const FAULT_MODES: Array<{ id: FaultSimulationMode; label: string }> = [
  { id: "normal", label: "正常实况" },
  { id: "empty_branch", label: "新对话空态" },
  { id: "baseline_drifted", label: "基线前移 (Drifted)" },
  { id: "reconcile_needed", label: "跨库待核对 (Reconcile)" },
  { id: "sse_offline", label: "SSE 断线重连" },
];

const ALL_INITIAL_BRANCHES: Record<string, BranchSnapshot> = {
  ...INITIAL_BONE_BRANCHES,
  ...INITIAL_FIBROBLAST_BRANCHES,
};

const PROJECTS: ProjectSummary[] = [BONE_PROJECT, FIBROBLAST_PROJECT];

function renderFormattedText(text: string) {
  const parts = text.split(/(\*\*[^*]+\*\*|`[^`]+`)/g);
  return parts.map((part, idx) => {
    if (part.startsWith("**") && part.endsWith("**") && part.length > 4) {
      return <strong key={idx}>{part.slice(2, -2)}</strong>;
    }
    if (part.startsWith("`") && part.endsWith("`") && part.length > 2) {
      return (
        <code key={idx} className="mono inline-code">
          {part.slice(1, -1)}
        </code>
      );
    }
    return part;
  });
}

export function App() {
  const [branches, setBranches] = useState<Record<string, BranchSnapshot>>(ALL_INITIAL_BRANCHES);
  const [activeProjectId, setActiveProjectId] = useState<string>(BONE_PROJECT.project_id);
  const [activeBranchId, setActiveBranchId] = useState<string>("br_track2_provisional");
  const [selectedArtifactId, setSelectedArtifactId] = useState<string | null>("art_t2_results_draft");
  const [rightOpen, setRightOpen] = useState<boolean>(true);

  const [expandedThinking, setExpandedThinking] = useState<Record<string, boolean>>({});
  const [faultMode, setFaultMode] = useState<FaultSimulationMode>("normal");
  const [reviewResults, setReviewResults] = useState<ContradictionItem[] | null>(null);

  const [sourcesOpen, setSourcesOpen] = useState<boolean>(false);
  const [systemModalOpen, setSystemModalOpen] = useState<boolean>(false);
  const [sidebarOpen, setSidebarOpen] = useState<boolean>(false);
  const [activeContradiction, setActiveContradiction] = useState<ContradictionItem | null>(null);
  const [activeBreakpoint, setActiveBreakpoint] = useState<WetBreakpoint | null>(null);
  const [proposalDraft, setProposalDraft] = useState<{
    artifact: ArtifactItem;
    kind: "claim_revision" | "negative_result";
  } | null>(null);

  const [promptInput, setPromptInput] = useState<string>("");
  const [citedLocators, setCitedLocators] = useState<string[]>([]);
  const [toast, setToast] = useState<string | null>(null);

  const api = useMemo(() => new V15ApiClient(), []);
  const allSources = useMemo(() => [...UNIFIED_SOURCES, ...FIBROBLAST_SOURCES], []);

  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        setSourcesOpen((prev) => !prev);
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, []);

  const notify = (msg: string) => {
    setToast(msg);
    window.setTimeout(() => setToast(null), 4000);
  };

  const localSnapshot = branches[activeBranchId] || Object.values(branches)[0];
  const live = useLiveWorkbench(api, localSnapshot);
  const liveMode = live.online;
  const liveStatus = liveMode ? "已连本地 researchd · v3 内核在线" : "离线 · 本地课题演示";
  const baseSnapshot = live.snapshot ?? localSnapshot;
  const snapshot = liveMode ? live.snapshot ?? {
    ...localSnapshot, seq: 0, messages: [], artifacts: [], qc_assessments: [], wet_breakpoints: [],
    contradictions: [], claim_refs: [], events: [], proposal_links: []
  } : applyFaultSimulation(baseSnapshot, faultMode);
  const pendingRun = live.run && ["RUNNING","QUEUED","SEALED","AWAITING_DECISION"].includes(live.run.state);
  const submitLiveCommand = async (name: string, payload: Record<string, unknown>, seq = snapshot.seq) => {
    const result = await api.sendCommand(activeBranchId, {command_type: name, expected_seq: seq, payload}, crypto.randomUUID());
    live.setRaw(result.snapshot);
    return result.seq as number;
  };
  const audit = () => {
    if (!liveMode) {
      setReviewResults(snapshot.contradictions.filter(c => c.status === "open"));
      return;
    }
    if (!live.ready) return;
    void live.act(async () => {
      const result = await api.triggerRedTeam(activeBranchId);
      live.setRaw(result.snapshot);
      setReviewResults(result.contradictions.filter(c => c.status === "open"));
    });
  };

  const selectedArtifact = useMemo(() => {
    if (snapshot.artifacts.length === 0) return null;
    return (
      snapshot.artifacts.find((a) => a.artifact_id === selectedArtifactId) || snapshot.artifacts[0]
    );
  }, [snapshot, selectedArtifactId]);

  useEffect(() => {
    if (liveMode && live.run?.state === "COMMITTED") {
      setSelectedArtifactId("art_" + live.run.run_id);
      setRightOpen(true);
    }
  }, [liveMode, live.run?.state, live.run?.run_id]);

  const handleSelectProject = (projectId: string) => {
    setActiveProjectId(projectId);
    const firstBranch = Object.values(branches).find((b) => b.project.project_id === projectId);
    if (firstBranch) {
      setActiveBranchId(firstBranch.branch.branch_id);
      setSelectedArtifactId(firstBranch.artifacts[0]?.artifact_id ?? null);
    }
  };

  const handleSelectBranch = (branchId: string) => {
    const nextSnap = branches[branchId];
    if (!nextSnap) return;
    setActiveProjectId(nextSnap.project.project_id);
    setActiveBranchId(branchId);
    setSelectedArtifactId(nextSnap.artifacts[0]?.artifact_id ?? null);
    setSidebarOpen(false);
  };

  const handleCreateLogicalChat = () => {
    const nowIso = new Date().toISOString();
    const newId = `br_chat_${Date.now().toString(36)}`;
    const forked: BranchSnapshot = {
      ...baseSnapshot,
      branch: {
        branch_id: newId,
        project_id: baseSnapshot.project.project_id,
        title: `新研究探索 · ${new Date().toLocaleTimeString("zh-CN", { hour: "2-digit", minute: "2-digit" })}`,
        parent_branch_id: baseSnapshot.branch.branch_id,
        forked_from_seq: baseSnapshot.seq,
        pinned_ledger_commit: baseSnapshot.pinned_ledger_commit,
        seq: 0,
        created_at: nowIso,
        updated_at: nowIso,
        summary_tag: "草稿对话",
      },
      seq: 0,
      messages: [],
      events: [],
      proposal_links: [],
      handoff_bundle: {
        ...baseSnapshot.handoff_bundle,
        branch_id: newId,
        as_of_seq: 0,
      },
    };
    setBranches((prev) => ({ ...prev, [newId]: forked }));
    setActiveBranchId(newId);
    setSelectedArtifactId(forked.artifacts[0]?.artifact_id ?? null);
    setFaultMode("normal");
    setSidebarOpen(false);
    notify(`已在「${baseSnapshot.project.short_title}」下新建独立研究对话（不触发 Git 分支变动）。`);
  };

  const handleToggleLive = live.toggle;

  const handleSendMessage = (overrideText?: string) => {
    const text = (overrideText ?? promptInput).trim();
    if (!text) return;
    if (liveMode) {
      if (live.ready && !live.busy && !pendingRun) {
        void live.start(text).then(started => { if (started) setPromptInput(""); });
      }
      return;
    }
    const nowIso = new Date().toISOString();
    const userMsg = {
      id: `msg_u_${Date.now().toString(36)}`,
      role: "user" as const,
      created_at: nowIso,
      paragraphs: [text],
      locators: citedLocators.length > 0 ? [...citedLocators] : undefined,
    };
    const reply = generateGroundedAgentReply(text, baseSnapshot, citedLocators);
    const nextSeq = baseSnapshot.seq + 1;

    setBranches((prev) => ({
      ...prev,
      [baseSnapshot.branch.branch_id]: {
        ...baseSnapshot,
        seq: nextSeq,
        branch: { ...baseSnapshot.branch, seq: nextSeq, updated_at: nowIso },
        messages: [...baseSnapshot.messages, userMsg, reply],
        events: [
          ...baseSnapshot.events,
          {
            branch_id: baseSnapshot.branch.branch_id,
            seq: nextSeq,
            command_type: "add_note",
            payload: { text, source_locators: citedLocators },
            created_at: nowIso,
            idempotency_key: `ui-msg-${Date.now()}`,
          },
        ],
      },
    }));

    setExpandedThinking((prev) => ({ ...prev, [reply.id]: true }));
    if (reply.artifact_refs?.[0]) {
      setSelectedArtifactId(reply.artifact_refs[0].artifact_id);
      setRightOpen(true);
    }
    if (!overrideText) setPromptInput("");
    setCitedLocators([]);
    if (faultMode === "empty_branch") setFaultMode("normal");
  };

  const handleActionChip = (chip: AgentActionChip) => {
    if (chip.action_type === "open_reviewer") {
      const target =
        snapshot.contradictions.find((c) => c.contradiction_id === chip.target_id) ||
        snapshot.contradictions[0];
      if (target) setActiveContradiction(target);
    } else if (chip.action_type === "open_wet") {
      setActiveBreakpoint(snapshot.wet_breakpoints.find((w) => w.status === "open") ?? null);
    } else if (chip.action_type === "open_artifact" && chip.target_id) {
      setSelectedArtifactId(chip.target_id);
      setRightOpen(true);
    } else if (chip.action_type === "prepare_proposal") {
      const art =
        snapshot.artifacts.find((a) => a.artifact_id === chip.target_id) || snapshot.artifacts[0];
      if (art) setProposalDraft({ artifact: art, kind: "claim_revision" });
    } else if (chip.action_type === "open_sources") {
      setSourcesOpen(true);
    } else if (chip.action_type === "ask_followup" && chip.prompt_text) {
      handleSendMessage(chip.prompt_text);
    }
  };

  const handleCiteLocator = (source: SourceEntry) => {
    if (!citedLocators.includes(source.locator)) {
      setCitedLocators((prev) => [...prev, source.locator]);
    }
    notify(`已附着只读引用：${source.locator}`);
  };

  const handleWetReadoutSubmit = (data: {
    breakpoint_id: string;
    summary: string;
    run_outcome: "completed" | "aborted";
    tech_qc: "pass" | "fail" | "inconclusive";
    bio_judgment: "supports" | "refutes" | "uninterpretable";
    notes: string;
  }) => {
    if (liveMode) {
      void live.act(async () => {
        const seq = await submitLiveCommand("record_readout", {breakpoint_id: data.breakpoint_id, summary: data.summary});
        await submitLiveCommand("record_qc_assessment", {target_ref: data.breakpoint_id,
          run_outcome: data.run_outcome, tech_qc: data.tech_qc, bio_judgment: data.bio_judgment, notes: data.notes}, seq);
      });
      return;
    }
    const nowIso = new Date().toISOString();
    const nextSeq = baseSnapshot.seq + 1;
    const qcId = `qc_${Date.now().toString(36)}`;
    const feedbackMsg = {
      id: `msg_wb_${Date.now().toString(36)}`,
      role: "assistant" as const,
      created_at: nowIso,
      paragraphs: [
        `已记录本次湿实验读出：「${data.summary}」。按三轴规则，当前判定为运行 ${data.run_outcome} · 技术 QC ${data.tech_qc} · 生物学判读 ${data.bio_judgment}。`,
      ],
    };
    setBranches((prev) => {
      const cur = prev[baseSnapshot.branch.branch_id];
      return {
        ...prev,
        [cur.branch.branch_id]: {
          ...cur,
          seq: nextSeq,
          branch: {
            ...cur.branch,
            seq: nextSeq,
            updated_at: nowIso,
            summary_tag: data.tech_qc === "pass" ? "湿实验 QC 通过" : "湿实验 QC 未过",
          },
          messages: [...cur.messages, feedbackMsg],
          wet_breakpoints: cur.wet_breakpoints.map((wb) =>
            wb.breakpoint_id === data.breakpoint_id
              ? {
                  ...wb,
                  status: "readout_recorded",
                  closed_seq: nextSeq,
                  readout: { summary: data.summary, recorded_at: nowIso },
                }
              : wb
          ),
          qc_assessments: [
            ...cur.qc_assessments,
            {
              qc_id: qcId,
              target_ref: data.breakpoint_id,
              run_outcome: data.run_outcome,
              tech_qc: data.tech_qc,
              bio_judgment: data.bio_judgment,
              notes: data.notes,
              seq: nextSeq,
              created_at: nowIso,
            },
          ],
        },
      };
    });
    notify(`已补录湿实验读出（tech_qc=${data.tech_qc}）。`);
  };

  const handleResolveContradiction = (
    id: string,
    resolution: "accepted_scope_limit" | "kept_open"
  ) => {
    if (liveMode && resolution === "accepted_scope_limit") {
      const c = snapshot.contradictions.find(x => x.contradiction_id === id);
      if (c) void live.act(async () => { await submitLiveCommand("record_contradiction", {
        contradiction_id: id, title: c.title, worker_claim: c.worker_claim, reviewer_objection: c.reviewer_objection,
        evidence_locators: c.evidence_locators, status: "resolved"
      }); });
      return;
    }
    if (resolution === "kept_open") {
      notify("已保留矛盾项并固定到交接包，后续对话会自动带上这条约束。");
      return;
    }
    setBranches((prev) => {
      const cur = prev[baseSnapshot.branch.branch_id];
      return {
        ...prev,
        [cur.branch.branch_id]: {
          ...cur,
          contradictions: cur.contradictions.map((c) =>
            c.contradiction_id === id ? { ...c, status: "resolved" } : c
          ),
        },
      };
    });
    notify("已采纳独立审查的范围限定建议。");
  };

  const handleCompleteProposal = (result: {
    artifactId: string;
    kind: "claim_revision" | "negative_result";
    proposalId: string;
    acceptedSeq: number;
    statement: string;
    approver: string;
  }) => {
    const nowIso = new Date().toISOString();
    const nextSeq = baseSnapshot.seq + 1;
    setBranches((prev) => {
      const cur = prev[baseSnapshot.branch.branch_id];
      return {
        ...prev,
        [cur.branch.branch_id]: {
          ...cur,
          seq: nextSeq,
          branch: {
            ...cur.branch,
            seq: nextSeq,
            updated_at: nowIso,
            summary_tag: `已入账 #${result.acceptedSeq}`,
          },
          artifacts: cur.artifacts.map((a) =>
            a.artifact_id === result.artifactId
              ? { ...a, record_state: "accepted", accepted_seq: result.acceptedSeq }
              : a
          ),
          proposal_links: [
            ...cur.proposal_links,
            {
              link_id: `lnk_${Date.now().toString(36)}`,
              kind: result.kind,
              status: "SUBMITTED",
              v1_proposal_id: result.proposalId,
              v1_status: "APPLIED",
              accepted_seq: result.acceptedSeq,
              snapshot_digest: "4e2b91a8d77100c9b14576a8c3219f0841a90d44551100c7a2199b8844c7d123",
              pinned_base_commit: cur.pinned_ledger_commit,
              base_drifted: false,
              target_artifact_id: result.artifactId,
              source_qc_assessment_id: cur.qc_assessments[0]?.qc_id ?? null,
              error_detail: null,
              created_seq: nextSeq,
              updated_at: nowIso,
            },
          ],
        },
      };
    });
    setFaultMode("normal");
    notify(`已完成审核与人工 L3 签批并入账（seq #${result.acceptedSeq}）。`);
  };

  const handleAdoptClaimUpdate = (claimId: string, newRevId: string) => {
    if (liveMode) { void live.act(async () => { await submitLiveCommand("adopt_claim_update",
      {claim_id: claimId, new_rev_id: newRevId}); }); return; }
    setBranches((prev) => {
      const cur = prev[baseSnapshot.branch.branch_id];
      return {
        ...prev,
        [cur.branch.branch_id]: {
          ...cur,
          claim_refs: cur.claim_refs.map((r) =>
            r.claim_id === claimId
              ? { ...r, pinned_rev_id: newRevId, upstream_changed: false }
              : r
          ),
        },
      };
    });
    setFaultMode("normal");
    notify(`已核对 Diff 并更新引用至 ${claimId}@${newRevId}。`);
  };

  const handleReconcile = (link: ProposalLink, action: "attach" | "cancel") => {
    if (liveMode) { void live.act(async () => { await submitLiveCommand("reconcile_proposal",
      {link_id: link.link_id, action, v1_proposal_id: link.v1_proposal_id}); }); return; }
    setFaultMode("normal");
    notify(
      action === "attach"
        ? `已人工核对并关联现有 Proposal (${link.v1_proposal_id})，未产生重复草稿。`
        : `已取消挂起链接 ${link.link_id}。`
    );
  };

  const latestQc = snapshot.qc_assessments[snapshot.qc_assessments.length - 1];

  return (
    <div className={`claude-shell ${rightOpen ? "with-right" : "no-right"}`}>
      {/* Left Sidebar (Claude Desktop #F5F4EF) */}
      <aside className={`claude-sidebar ${sidebarOpen ? "open" : ""}`} aria-label="课题与研究脉络导航">
        <div className="sidebar-brand">
          <div className="brand-mark">
            <Sparkles size={16} />
            <span>ResearchOS</span>
          </div>
          <button
            type="button"
            className="icon-btn mobile-only"
            onClick={() => setSidebarOpen(false)}
            aria-label="收起侧边栏"
          >
            <X size={16} />
          </button>
        </div>

        <button type="button" className="new-chat-btn" onClick={handleCreateLogicalChat}>
          <Plus size={15} />
          <span>新建研究对话</span>
        </button>

        <div className="sidebar-scroll">
          <div className="sidebar-group-title">博士课题与研究脉络</div>

          {PROJECTS.map((proj) => {
            const projBranches = Object.values(branches).filter(
              (b) => b.project.project_id === proj.project_id
            );
            const isActiveProj = activeProjectId === proj.project_id;
            return (
              <div key={proj.project_id} className="project-group">
                <button
                  type="button"
                  className={`project-row ${isActiveProj ? "active" : ""}`}
                  onClick={() => handleSelectProject(proj.project_id)}
                >
                  <FolderOpen size={14} />
                  <div className="project-row-text">
                    <span className="project-name">{proj.short_title}</span>
                    <span className="project-stage">{proj.stage_label}</span>
                  </div>
                </button>

                <div className="branch-sublist">
                  {projBranches.map((item) => {
                    const b = item.branch;
                    const active = b.branch_id === activeBranchId;
                    return (
                      <button
                        key={b.branch_id}
                        type="button"
                        className={`thread-row ${active ? "active" : ""}`}
                        onClick={() => handleSelectBranch(b.branch_id)}
                      >
                        <span className="thread-title">{b.title}</span>
                        {b.summary_tag && <span className="thread-tag">{b.summary_tag}</span>}
                      </button>
                    );
                  })}
                </div>
              </div>
            );
          })}
        </div>

        <div className="sidebar-footer">
          <button
            type="button"
            className="sidebar-util-btn"
            onClick={() => setSourcesOpen(true)}
          >
            <BookOpen size={14} />
            <span>引用来源检索</span>
            <kbd className="mono">Ctrl+K</kbd>
          </button>

          <button
            type="button"
            className="sidebar-util-btn"
            onClick={() => setSystemModalOpen(true)}
          >
            <Settings2 size={14} />
            <span>安全账本与系统演练</span>
          </button>
        </div>
      </aside>

      {/* Center Conversation Column (#FAF9F5) */}
      <main className="claude-main" aria-label="对话式研究工作区">
        <header className="center-slim-bar">
          <div className="center-slim-left">
            <button
              type="button"
              className="icon-btn mobile-only"
              onClick={() => setSidebarOpen(true)}
              aria-label="打开课题侧边栏"
            >
              <Menu size={17} />
            </button>
            <span className="crumb-project">{snapshot.project.short_title}</span>
            <span className="crumb-sep">/</span>
            <h1 className="crumb-branch">{snapshot.branch.title}</h1>
          </div>

          <div className="center-slim-right">
            {liveMode && live.exposureCount >= 3 && <span className="exposure-pill">Loop B 探索 #{live.exposureCount} · 多重检验提醒</span>}
            {latestQc && (
              <QCAxisBadges
                runOutcome={latestQc.run_outcome}
                techQc={latestQc.tech_qc}
                bioJudgment={latestQc.bio_judgment}
              />
            )}
            {!rightOpen && (
              <button
                type="button"
                className="btn-subtle btn-sm"
                onClick={() => setRightOpen(true)}
              >
                <PanelRightOpen size={14} />
                <span>产物面板</span>
              </button>
            )}
          </div>
        </header>

        <div className="chat-scroll">
          <div className="chat-column">
            {faultMode === "sse_offline" && (
              <div className="alert-banner alert-reconcile">
                <WifiOff size={15} />
                <div className="alert-content">
                  <strong>实时订阅暂时断开（游标停留在 #{snapshot.seq}）</strong>
                  <p>重连后按游标补齐缺失事件，草稿记录零丢失。</p>
                  <button
                    type="button"
                    className="btn-subtle btn-sm"
                    onClick={() => {
                      setFaultMode("normal");
                      notify(`已从游标 after=${snapshot.seq} 恢复。`);
                    }}
                  >
                    <RefreshCw size={13} />
                    恢复连接
                  </button>
                </div>
              </div>
            )}

            {liveMode && !live.ready ? <p className="serif-prose">正在连接课题分支…</p> : snapshot.messages.length === 0 && !(liveMode && live.run) ? (
              <div className="empty-claude-hero">
                <div className="claude-emblem">
                  <Sparkles size={22} />
                </div>
                <h2 className="serif-prose">在「{snapshot.project.short_title}」中开始新的研究推演</h2>
                <p>
                  你可以直接粘贴文献发现、湿实验观察或质疑某个统计结论。草稿探讨完全隔离，只有你正式签批后才会入账。
                </p>
                <div className="starter-grid">
                  {liveMode && <button type="button" className="starter-card" disabled={live.busy}
                    onClick={() => void live.start("运行本课题试点")}>运行本课题试点</button>}
                  {snapshot.starter_prompts.map((p) => (
                    <button
                      key={p}
                      type="button"
                      className="starter-card"
                      onClick={() => handleSendMessage(p)}
                    >
                      <MessageSquarePlus size={14} />
                      <span>{p}</span>
                    </button>
                  ))}
                </div>
              </div>
            ) : (
              snapshot.messages.map((msg) => {
                if (msg.role === "user") {
                  return (
                    <div key={msg.id} className="msg-row msg-user-row">
                      <div className="msg-user-bubble">
                        {msg.paragraphs.map((p, i) => (
                          <p key={i}>{p}</p>
                        ))}
                        {msg.locators && msg.locators.length > 0 && (
                          <div className="locator-list">
                            {msg.locators.map((loc) => (
                              <span key={loc} className="locator-pill mono">
                                {loc}
                              </span>
                            ))}
                          </div>
                        )}
                      </div>
                    </div>
                  );
                }

                const isTraceOpen = Boolean(expandedThinking[msg.id]);
                return (
                  <div key={msg.id} className="msg-row msg-ai-row">
                    <div className="ai-avatar" aria-hidden="true">
                      <Sparkles size={14} />
                    </div>
                    <div className="ai-content">
                      {msg.thinking_trace && (
                        <div className="thinking-disclosure">
                          <button
                            type="button"
                            className="thinking-toggle"
                            onClick={() =>
                              setExpandedThinking((prev) => ({
                                ...prev,
                                [msg.id]: !prev[msg.id],
                              }))
                            }
                          >
                            {isTraceOpen ? <ChevronDown size={14} /> : <ChevronRight size={14} />}
                            <span>{msg.thinking_trace.summary}</span>
                          </button>
                          {isTraceOpen && (
                            <ul className="thinking-steps">
                              {msg.thinking_trace.steps.map((st, idx) => (
                                <li key={idx}>{st}</li>
                              ))}
                            </ul>
                          )}
                        </div>
                      )}

                      <div className="ai-prose serif-prose">
                        {msg.paragraphs.map((p, i) => (
                          <p key={i}>{renderFormattedText(p)}</p>
                        ))}
                      </div>

                      {msg.artifact_refs && msg.artifact_refs.length > 0 && (
                        <div className="inline-artifacts">
                          {msg.artifact_refs.map((ref) => (
                            <button
                              key={ref.artifact_id}
                              type="button"
                              className="inline-artifact-card"
                              onClick={() => {
                                setSelectedArtifactId(ref.artifact_id);
                                setRightOpen(true);
                              }}
                            >
                              <div className="inline-artifact-icon">
                                <Layers size={15} />
                              </div>
                              <div className="inline-artifact-text">
                                <div className="inline-artifact-title">{ref.title}</div>
                                <div className="inline-artifact-sub">{ref.subtitle}</div>
                              </div>
                              <span className="inline-artifact-cta">查看右栏</span>
                            </button>
                          ))}
                        </div>
                      )}

                      {msg.actions && msg.actions.length > 0 && (
                        <div className="action-chips-row">
                          {msg.actions.map((act) => (
                            <button
                              key={act.id}
                              type="button"
                              className="action-chip-btn"
                              onClick={() => handleActionChip(act)}
                            >
                              {act.action_type === "open_reviewer" && <FileWarning size={13} />}
                              {act.action_type === "open_wet" && <FlaskConical size={13} />}
                              {act.label}
                            </button>
                          ))}
                        </div>
                      )}
                    </div>
                  </div>
                );
              })
            )}

            {liveMode && <LiveRunStrip live={live}/>}
            {/* Open Wet Breakpoint / Contradiction soft callout at end of thread */}
            {snapshot.wet_breakpoints.some((w) => w.status === "open") && (
              <div className="soft-thread-card soft-wet">
                <div className="soft-card-head">
                  <FlaskConical size={14} />
                  <strong>等待湿实验回执</strong>
                  <button
                    type="button"
                    className="btn-subtle btn-sm"
                    onClick={() =>
                      setActiveBreakpoint(
                        snapshot.wet_breakpoints.find((w) => w.status === "open") ?? null
                      )
                    }
                  >
                    补录读出
                  </button>
                </div>
                <p>
                  {snapshot.wet_breakpoints.find((w) => w.status === "open")?.question}
                </p>
              </div>
            )}
          </div>
        </div>

        {/* Claude Signature Floating White Composer */}
        <div className="composer-dock">
          <form
            className="claude-composer"
            onSubmit={(e) => {
              e.preventDefault();
              handleSendMessage();
            }}
          >
            {live.error && <p role="status" className="system-sub">{live.error}
              {liveMode && pendingRun && <button type="button" className="btn-subtle btn-sm" onClick={live.resubscribe}>重新订阅</button>}</p>}
            {citedLocators.length > 0 && (
              <div className="composer-cites">
                {citedLocators.map((loc) => (
                  <span key={loc} className="locator-pill mono">
                    {loc}
                  </span>
                ))}
              </div>
            )}

            <textarea
              rows={2}
              value={promptInput}
              onChange={(e) => setPromptInput(e.target.value)}
              placeholder={`向「${snapshot.project.short_title}」研究助手提问，或补充新的实验观察…`}
              onKeyDown={(e) => {
                if (e.key === "Enter" && !e.shiftKey) {
                  e.preventDefault();
                  handleSendMessage();
                }
              }}
            />

            <div className="composer-bottom">
              <div className="composer-tools">
                {liveMode && <BindDataset live={live}/>}
                {liveMode && !pendingRun && <button className="composer-tool-btn" type="button" disabled={!live.ready || live.busy} onClick={() => void live.start(promptInput.trim() || "运行本课题试点")}>运行试点</button>}
                <button
                  type="button"
                  className="composer-tool-btn"
                  onClick={() => setSourcesOpen(true)}
                >
                  <BookOpen size={14} />
                  <span>引用资料</span>
                </button>
                <span className="composer-engine-pill">
                  <Cpu size={13} />
                  <span>{liveStatus}</span>
                </span>
              </div>

              <button
                type="submit"
                className="send-terracotta-btn"
                disabled={!promptInput.trim() || (liveMode && (!live.ready || live.busy || !!pendingRun))}
                aria-label="发送研究消息"
              >
                <ArrowUp size={16} />
              </button>
            </div>
          </form>
        </div>
      </main>

      {/* Right Artifact Panel */}
      {rightOpen && (
        <ArtifactInspector
          snapshot={snapshot}
          selectedArtifact={selectedArtifact}
          onAudit={audit}
          liveMode={liveMode}
          onSelectArtifact={(id) => setSelectedArtifactId(id)}
          onClosePanel={() => setRightOpen(false)}
          onPrepareProposal={(artifact, kind) => setProposalDraft({ artifact, kind })}
          onAdoptClaimUpdate={handleAdoptClaimUpdate}
          onOpenWetReadout={() =>
            setActiveBreakpoint(snapshot.wet_breakpoints.find((w) => w.status === "open") ?? null)
          }
          onReconcile={handleReconcile}
        />
      )}

      {/* System & Safety Ledger Modal (housed cleanly out of main research chrome) */}
      {systemModalOpen && (
        <div
          className="drawer-backdrop"
          onClick={() => setSystemModalOpen(false)}
          role="dialog"
          aria-modal="true"
          aria-label="安全账本与系统演练"
        >
          <div className="modal-card modal-wide" onClick={(e) => e.stopPropagation()}>
            <div className="drawer-header">
              <div className="drawer-title-group">
                <ShieldCheck size={17} />
                <h2>安全账本、只读隔离与边界演练</h2>
              </div>
              <button
                type="button"
                className="icon-btn"
                onClick={() => setSystemModalOpen(false)}
                aria-label="关闭"
              >
                <X size={16} />
              </button>
            </div>

            <div className="system-section">
              <div className="system-row">
                <div>
                  <strong>本地执行内核（researchd）</strong>
                  <p className="system-sub">{liveStatus}</p>
                </div>
                <button
                  type="button"
                  className={`btn-subtle ${liveMode ? "btn-connected" : ""}`}
                  onClick={handleToggleLive}
                >
                  {liveMode ? <Wifi size={14} /> : <WifiOff size={14} />}
                  <span>{liveMode ? "断开 researchd" : "连接 127.0.0.1:8765"}</span>
                </button>
              </div>

              <div className="system-paths mono">
                <div>
                  <HardDrive size={13} /> 唯一可写账本区: ./data_store (base{" "}
                  {snapshot.pinned_ledger_commit.slice(0, 7)})
                </div>
                <div>
                  只读保护库: ./mounts/skills (Skills RO) · ./mounts/corpus (Corpus RO) · Demo Templates (Read-Only)
                </div>
              </div>
            </div>

            <RegistrySection live={live}/>
            <div className="system-section">
              <strong>异常边界演练模式（演示用，随时还原「正常实况」）</strong>
              <div className="simulator-strip">
                {FAULT_MODES.map((m) => (
                  <button
                    key={m.id}
                    type="button"
                    className={`sim-pill ${faultMode === m.id ? "active" : ""}`}
                    onClick={() => {
                      if (liveMode && m.id !== "normal") void live.toggle();
                      setFaultMode(m.id);
                      setSystemModalOpen(false);
                    }}
                  >
                    {m.label}
                  </button>
                ))}
              </div>
            </div>
          </div>
        </div>
      )}

      {toast && (
        <div className="toast-banner" role="status">
          <AlertTriangle size={14} />
          <span>{toast}</span>
        </div>
      )}

      <SourcesDrawer
        open={sourcesOpen}
        onClose={() => setSourcesOpen(false)}
        sources={allSources}
        onCiteLocator={handleCiteLocator}
      />

      <ReviewerDrawer
        results={reviewResults}
        contradiction={activeContradiction}
        onClose={() => { setActiveContradiction(null); setReviewResults(null); }}
        onResolve={handleResolveContradiction}
      />

      <WetBreakpointModal
        key={String(liveMode) + activeBreakpoint?.breakpoint_id}
        live={liveMode}
        breakpoint={activeBreakpoint}
        onClose={() => setActiveBreakpoint(null)}
        onSubmitReadout={handleWetReadoutSubmit}
      />

      <PrepareProposalModal
        open={Boolean(proposalDraft)}
        artifact={proposalDraft?.artifact ?? null}
        kind={proposalDraft?.kind ?? "claim_revision"}
        snapshot={snapshot}
        onClose={() => setProposalDraft(null)}
        onCompleteProposal={handleCompleteProposal}
      />
    </div>
  );
}

export default App;
