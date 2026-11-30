import { useEffect, useState } from "react";
import {
  AlertCircle,
  BookOpen,
  CheckCircle2,
  FileDiff,
  FileText,
  FlaskConical,
  Image as ImageIcon,
  Layers,
  Lock,
  PanelRightClose,
  ShieldAlert,
  Table as TableIcon,
} from "lucide-react";
import { ArtifactItem, BranchSnapshot, ProposalLink, QCAssessment } from "../types/v15";
import { RecordStateBadge } from "./StateBadges";

import { MetricStrip } from "./LiveRun";

interface Props {
  onAudit: () => void;
  liveMode: boolean;
  snapshot: BranchSnapshot;
  selectedArtifact: ArtifactItem | null;
  onSelectArtifact: (id: string) => void;
  onClosePanel: () => void;
  onPrepareProposal: (artifact: ArtifactItem, kind: "claim_revision" | "negative_result") => void;
  onAdoptClaimUpdate: (claimId: string, newRevId: string) => void;
  onOpenWetReadout: () => void;
  onReconcile: (link: ProposalLink, action: "attach" | "cancel") => void;
}

type InspectorTab = "content" | "diff" | "provenance";

export function ArtifactInspector({
  snapshot,
  selectedArtifact,
  onSelectArtifact,
  onClosePanel, onAudit, liveMode,
  onPrepareProposal,
  onAdoptClaimUpdate,
  onOpenWetReadout,
  onReconcile,
}: Props) {
  const [tab, setTab] = useState<InspectorTab>("content");
  const [blockedMsg, setBlockedMsg] = useState<string | null>(null);

  useEffect(() => {
    setBlockedMsg(null);
  }, [snapshot.branch.branch_id, selectedArtifact?.artifact_id]);

  const latestQc: QCAssessment | undefined =
    snapshot.qc_assessments[snapshot.qc_assessments.length - 1];
  const openBreakpoint = snapshot.wet_breakpoints.find((w) => w.status === "open");
  const reconcileLink = snapshot.proposal_links.find((l) => l.status === "RECONCILE_REQUIRED");

  const handleNegativeClick = (artifact: ArtifactItem) => {
    if (latestQc && latestQc.tech_qc !== "pass") {
      setBlockedMsg(
        `已按三轴规则拦截：当前步骤技术质控为 "${latestQc.tech_qc}"（生物学判读锁定为 "${latestQc.bio_judgment}"）。技术参数/样本批次失败绝不能作为生物学反证写入 negative_vault。`
      );
      return;
    }
    setBlockedMsg(null);
    onPrepareProposal(artifact, "negative_result");
  };

  if (!selectedArtifact) {
    return (
      <aside className="pane-right empty-pane" aria-label="右侧产物与证据面板">
        <button type="button" className="icon-btn panel-close-float" onClick={onClosePanel} aria-label="收起右侧面板">
          <PanelRightClose size={16} />
        </button>
        <button type="button" className="btn-subtle btn-sm" onClick={onAudit}>送检红队盲审</button>
        <div className="empty-card">
          <Layers size={20} />
          <h3>右侧工作区暂无选中产物</h3>
          <p>
            在中间对话中提问，或从「引用来源」附着文献与分析表后，图表、修订 Diff 与数据溯源会在这里同步展开。
          </p>
        </div>
      </aside>
    );
  }

  const prior = [...snapshot.artifacts].reverse().find(a => a.created_seq < selectedArtifact.created_seq &&
    (a.artifact_id === selectedArtifact.parent_artifact_id || (a.provenance.workflow &&
     a.provenance.workflow === selectedArtifact.provenance.workflow && a.provenance.dataset_digest === selectedArtifact.provenance.dataset_digest)));
  const effectiveState = selectedArtifact.record_state;
  const driftedRef = snapshot.claim_refs.find((r) => r.upstream_changed);

  return (
    <aside className="pane-right" aria-label="右侧产物与证据面板">
      <div className="pane-right-header">
        <div className="pane-right-top-row">
          <button type="button" className="btn-subtle btn-sm" onClick={onAudit}>送检红队盲审</button>
          <div className="artifact-switcher">
            {snapshot.artifacts.map((art) => (
              <button
                key={art.artifact_id}
                type="button"
                className={`artifact-tab-pill ${art.artifact_id === selectedArtifact.artifact_id ? "active" : ""}`}
                onClick={() => {
                  setBlockedMsg(null);
                  onSelectArtifact(art.artifact_id);
                }}
              >
                {art.kind === "figure" ? <ImageIcon size={12} /> : <FileText size={12} />}
                <span>{art.title.split(" · ")[0]}</span>
              </button>
            ))}
          </div>
          <button
            type="button"
            className="icon-btn"
            onClick={onClosePanel}
            title="收起右侧面板"
            aria-label="收起右侧面板"
          >
            <PanelRightClose size={16} />
          </button>
        </div>

        <div className="artifact-title-row">
          <h2>{selectedArtifact.title}</h2>
          <RecordStateBadge state={effectiveState} acceptedSeq={selectedArtifact.accepted_seq} />
        </div>

        <div className="subtabs" role="tablist">
          <button
            type="button"
            role="tab"
            aria-selected={tab === "content"}
            className={`subtab ${tab === "content" ? "active" : ""}`}
            onClick={() => setTab("content")}
          >
            <TableIcon size={13} />
            内容预览
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={tab === "diff"}
            className={`subtab ${tab === "diff" ? "active" : ""}`}
            onClick={() => setTab("diff")}
          >
            <FileDiff size={13} />
            版本对比
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={tab === "provenance"}
            className={`subtab ${tab === "provenance" ? "active" : ""}`}
            onClick={() => setTab("provenance")}
          >
            <Lock size={13} />
            数据溯源
          </button>
        </div>
      </div>

      <div className="pane-right-body">
        {selectedArtifact.provenance.metrics && <section>
          <h3>数值溯源雷达</h3><MetricStrip metrics={selectedArtifact.provenance.metrics}
            previous={prior?.provenance.metrics} tier={selectedArtifact.provenance.tier}/>
        </section>}
        {reconcileLink && (
          <div className="alert-banner alert-reconcile">
            <AlertCircle size={15} />
            <div className="alert-content">
              <strong>跨库状态待核对（Reconcile Required）</strong>
              <p>
                v1 已生成草稿 <code className="mono">{reconcileLink.v1_proposal_id}</code>，但工作区记录写入前发生中断。为防重复造单，已禁止自动重投。
              </p>
              <div className="inline-actions">
                <button
                  type="button"
                  className="btn-primary btn-sm"
                  onClick={() => onReconcile(reconcileLink, "attach")}
                >
                  核对并关联现有 Proposal
                </button>
                <button
                  type="button"
                  className="btn-subtle btn-sm"
                  onClick={() => onReconcile(reconcileLink, "cancel")}
                >
                  标记作废
                </button>
              </div>
            </div>
          </div>
        )}

        {driftedRef && (
          <div className="alert-banner alert-drifted">
            <AlertCircle size={15} />
            <div className="alert-content">
              <strong>上游引用已前移 · 仍钉死旧版本读数</strong>
              <p>
                当前固定引用 <code className="mono">{driftedRef.claim_id}@{driftedRef.pinned_rev_id}</code>，上游已出现{" "}
                <code className="mono">{driftedRef.latest_rev_id}</code>。未手动核对 Diff 前不会自动切换。
              </p>
              <button
                type="button"
                className="btn-subtle btn-sm"
                onClick={() => onAdoptClaimUpdate(driftedRef.claim_id, driftedRef.latest_rev_id)}
              >
                核对 Diff 并手动采纳 {driftedRef.latest_rev_id}
              </button>
            </div>
          </div>
        )}

        {tab === "content" && (
          <div className="artifact-content-stack">
            {selectedArtifact.image_url && (
              <figure className="figure-frame">
                <img src={selectedArtifact.image_url} alt={selectedArtifact.title} />
              </figure>
            )}

            {selectedArtifact.content_text && (
              <div className="prose-box">
                <p className="serif-prose">{selectedArtifact.content_text}</p>
              </div>
            )}

            {selectedArtifact.table_data && (
              <div className="table-wrap">
                <table className="compact-table">
                  <thead>
                    <tr>
                      {selectedArtifact.table_data.columns.map((col) => (
                        <th key={col}>{col}</th>
                      ))}
                    </tr>
                  </thead>
                  <tbody>
                    {selectedArtifact.table_data.rows.map((row, idx) => (
                      <tr key={idx}>
                        {selectedArtifact.table_data!.columns.map((col) => (
                          <td
                            key={col}
                            className={
                              typeof row[col] === "number" || col === selectedArtifact.table_data?.highlight_col
                                ? "mono"
                                : ""
                            }
                          >
                            {row[col]}
                          </td>
                        ))}
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>
        )}

        {tab === "diff" && (
          <div className="diff-stack">
            {selectedArtifact.text_diff ? (
              <div className="diff-box">
                <div className="diff-labels mono">
                  <span className="diff-old">{selectedArtifact.text_diff.before_label}</span>
                  <span>→</span>
                  <span className="diff-new">{selectedArtifact.text_diff.after_label}</span>
                </div>
                <p className="diff-prose serif-prose">
                  {selectedArtifact.text_diff.segments.map((seg, i) => (
                    <span key={i} className={`diff-seg diff-seg-${seg.type}`}>
                      {seg.text}
                    </span>
                  ))}
                </p>
              </div>
            ) : (
              <div className="empty-inline">该产物无文本修订对比，下方显示定量列对照。</div>
            )}

            {(selectedArtifact.comparison_table || selectedArtifact.table_data) && (
              <div className="table-wrap">
                <table className="compact-table">
                  <thead>
                    <tr>
                      {(selectedArtifact.comparison_table || selectedArtifact.table_data)!.columns.map((col) => (
                        <th key={col}>{col}</th>
                      ))}
                    </tr>
                  </thead>
                  <tbody>
                    {(selectedArtifact.comparison_table || selectedArtifact.table_data)!.rows.map((row, idx) => (
                      <tr key={idx}>
                        {(selectedArtifact.comparison_table || selectedArtifact.table_data)!.columns.map((col) => (
                          <td key={col} className="mono">
                            {row[col]}
                          </td>
                        ))}
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>
        )}

        {tab === "provenance" && (
          <div className="provenance-stack">
            <dl className="kv-list">
              <dt>当前脉络固定基线</dt>
              <dd className="mono">{snapshot.pinned_ledger_commit}</dd>
              <dt>正式账本实时 HEAD</dt>
              <dd className="mono">
                {snapshot.current_ledger_head}
                {snapshot.ledger_drifted ? "（已前移）" : "（一致）"}
              </dd>
              {selectedArtifact.provenance.script && (
                <>
                  <dt>生成脚本 / 算子</dt>
                  <dd className="mono">{selectedArtifact.provenance.script}</dd>
                </>
              )}
              {selectedArtifact.provenance.environment && (
                <>
                  <dt>计算环境快照</dt>
                  <dd className="mono">{selectedArtifact.provenance.environment}</dd>
                </>
              )}
              {selectedArtifact.provenance.dataset_sha256 && (
                <>
                  <dt>主数据 SHA-256</dt>
                  <dd className="mono">{selectedArtifact.provenance.dataset_sha256}</dd>
                </>
              )}
              {selectedArtifact.blob_sha256 && (
                <>
                  <dt>附件摘要</dt>
                  <dd className="mono">{selectedArtifact.blob_sha256}</dd>
                </>
              )}
              <dt>精确引用定位</dt>
              <dd>
                <div className="locator-list">
                  {selectedArtifact.provenance.locators.map((loc) => (
                    <span key={loc} className="locator-pill mono">
                      {loc}
                    </span>
                  ))}
                </div>
              </dd>
            </dl>
          </div>
        )}

        {blockedMsg && (
          <div className="alert-banner alert-blocked" role="alert">
            <ShieldAlert size={16} />
            <div className="alert-content">
              <strong>三轴门控已拦截</strong>
              <p>{blockedMsg}</p>
            </div>
          </div>
        )}
      </div>

      <footer className="pane-right-footer">
        {liveMode && !openBreakpoint ? <span className="footer-hint">工作区产物 · {selectedArtifact.provenance.level ?? "observation"}</span> : effectiveState === "accepted" ? (
          <div className="footer-accepted">
            <CheckCircle2 size={15} />
            <span>
              已正式入账 <code className="mono">accepted/</code>（seq #{selectedArtifact.accepted_seq}）。如需改写结论，请新建修订脉络。
            </span>
          </div>
        ) : openBreakpoint ? (
          <div className="footer-action-row">
            <button type="button" className="btn-primary" onClick={onOpenWetReadout}>
              <FlaskConical size={14} />
              补录湿实验读出
            </button>
            <button
              type="button"
              className="btn-subtle"
              hidden={liveMode}
              onClick={() => onPrepareProposal(selectedArtifact, "claim_revision")}
            >
              冻结快照送审
            </button>
          </div>
        ) : latestQc && latestQc.tech_qc !== "pass" ? (
          <div className="footer-action-row">
            <button
              type="button"
              className="btn-primary"
              onClick={() => handleNegativeClick(selectedArtifact)}
            >
              <ShieldAlert size={14} />
              尝试记入生物学反证（演练 QC 拦截）
            </button>
            <span className="footer-hint">需先修正参数/置乱对照后才可入账</span>
          </div>
        ) : (
          <div className="footer-action-row">
            <button
              type="button"
              className="btn-primary"
              onClick={() => onPrepareProposal(selectedArtifact, "claim_revision")}
            >
              <BookOpen size={14} />
              {effectiveState === "drifted" ? "核对 Diff 后重新冻结送审" : "冻结不可变快照并送审入账"}
            </button>
          </div>
        )}
      </footer>
    </aside>
  );
}
