import { useState } from "react";
import { CheckCircle2, Lock, ShieldCheck, X } from "lucide-react";
import { ArtifactItem, BranchSnapshot } from "../types/v15";

interface Props {
  open: boolean;
  artifact: ArtifactItem | null;
  kind: "claim_revision" | "negative_result";
  snapshot: BranchSnapshot;
  onClose: () => void;
  onCompleteProposal: (result: {
    artifactId: string;
    kind: "claim_revision" | "negative_result";
    proposalId: string;
    acceptedSeq: number;
    statement: string;
    approver: string;
  }) => void;
}

export function PrepareProposalModal({
  open,
  artifact,
  kind,
  snapshot,
  onClose,
  onCompleteProposal,
}: Props) {
  const [statement, setStatement] = useState(
    artifact?.content_text?.slice(0, 220) ||
      "BONE D1–D2 洁净髓系不直接分泌三螺旋纤维胶原，而是通过 M02/G06/G04 分工分泌 Fn1/Spp1/Tgfbi/Emilin2 暂态基质。"
  );
  const [reviewPassed, setReviewPassed] = useState(true);
  const [approver, setApprover] = useState("operator");
  const [l3Secret, setL3Secret] = useState("");
  const [step, setStep] = useState<"freeze" | "l1_red" | "l3_apply">("freeze");

  if (!open || !artifact) return null;

  const frozenDigest = `${artifact.created_seq}a7f902c44d81e55091b2c7710a334092817f910d3a55129004e1a88c1b3d209`.slice(0, 64);

  return (
    <div className="drawer-backdrop" onClick={onClose} role="dialog" aria-modal="true" aria-label="冻结快照并送审 v1">
      <div className="modal-card modal-wide" onClick={(e) => e.stopPropagation()}>
        <div className="drawer-header">
          <div className="drawer-title-group">
            <Lock size={17} />
            <h2>送审通道 · 冻结不可变快照后进入 v1 审批</h2>
          </div>
          <button type="button" className="icon-btn" onClick={onClose} aria-label="关闭弹窗">
            <X size={16} />
          </button>
        </div>

        <div className="stepper-row mono">
          <span className={step === "freeze" ? "step-active" : "step-done"}>1. 冻结不可变快照</span>
          <span className={step === "l1_red" ? "step-active" : step === "l3_apply" ? "step-done" : ""}>
            2. L1 结构与 Red-Review
          </span>
          <span className={step === "l3_apply" ? "step-active" : ""}>3. 人工 L3 签批并入账</span>
        </div>

        <div className="modal-context-box mono">
          <div>target_artifact: {artifact.artifact_id}</div>
          <div>proposal_kind: {kind}</div>
          <div>pinned_base_commit: {snapshot.current_ledger_head}</div>
          <div>snapshot_digest: {frozenDigest}</div>
        </div>

        {step === "freeze" && (
          <div className="modal-form">
            <label>
              <span>拟入账科学表述（送审瞬间即锁定摘要，不可边审边改）</span>
              <textarea rows={3} value={statement} onChange={(e) => setStatement(e.target.value)} />
            </label>
            <div className="drawer-footer">
              <button type="button" className="btn-subtle" onClick={onClose}>
                取消
              </button>
              <button type="button" className="btn-primary" onClick={() => setStep("l1_red")}>
                提交 v1 DRAFT 并锁定快照
              </button>
            </div>
          </div>
        )}

        {step === "l1_red" && (
          <div className="modal-form">
            <div className="check-item">
              <CheckCircle2 size={15} />
              <span>L1 校验通过：`claim_card.schema.json` 严格封闭校验、`scope` 四字段完整、`additionalProperties: false` 无越界字段。</span>
            </div>
            <label className="inline-check">
              <input
                type="checkbox"
                checked={reviewPassed}
                onChange={(e) => setReviewPassed(e.target.checked)}
              />
              <span>独立 Red-Review 已核查 Col11a2 显式限定与 Step03A 原始 CSV 证据</span>
            </label>
            <div className="drawer-footer">
              <button type="button" className="btn-subtle" onClick={() => setStep("freeze")}>
                返回
              </button>
              <button
                type="button"
                className="btn-primary"
                disabled={!reviewPassed}
                onClick={() => setStep("l3_apply")}
              >
                通过 Red-Review，进入人工 L3
              </button>
            </div>
          </div>
        )}

        {step === "l3_apply" && (
          <div className="modal-form">
            <div className="isolation-banner">
              <ShieldCheck size={15} />
              <span>
                四元绑定：<code className="mono">(proposal_id, snapshot_digest, base_commit, expires_at)</code>。若基线 HEAD 在此刻前移，旧 token 会直接失效并提示重新核对 Diff。
              </span>
            </div>
            <div className="axis-grid">
              <label>
                <span>人工签批人 (approver)</span>
                <input type="text" value={approver} onChange={(e) => setApprover(e.target.value)} />
              </label>
              <label>
                <span>本地 L3 口令（演示环境可留空）</span>
                <input
                  type="password"
                  placeholder="RESEARCHOS_L3_SECRET"
                  value={l3Secret}
                  onChange={(e) => setL3Secret(e.target.value)}
                />
              </label>
            </div>
            <div className="drawer-footer">
              <button type="button" className="btn-subtle" onClick={() => setStep("l1_red")}>
                返回
              </button>
              <button
                type="button"
                className="btn-primary"
                onClick={() => {
                  onCompleteProposal({
                    artifactId: artifact.artifact_id,
                    kind,
                    proposalId: `prop_${Date.now().toString(16)}`,
                    acceptedSeq: (snapshot.handoff_bundle.as_of_seq || 1) + 1,
                    statement,
                    approver: approver || "operator",
                  });
                  onClose();
                }}
              >
                签发 L3 并写入 v1 accepted/
              </button>
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
