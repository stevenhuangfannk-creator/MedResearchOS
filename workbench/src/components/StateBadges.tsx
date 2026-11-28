import {
  AlertTriangle,
  CheckCircle2,
  Clock,
  FileEdit,
  GitBranch,
  ShieldAlert,
  ShieldCheck,
  XCircle,
} from "lucide-react";
import { BioJudgment, LedgerRecordState, RunOutcome, TechQC } from "../types/v15";

export function RecordStateBadge({
  state,
  acceptedSeq,
}: {
  state: LedgerRecordState;
  acceptedSeq?: number | null;
}) {
  if (state === "accepted") {
    return (
      <span className="badge badge-accepted" title="已通过独立审核与人工 L3 签批入账">
        <CheckCircle2 size={12} strokeWidth={2} />
        <span>已入账{acceptedSeq ? ` #${acceptedSeq}` : ""}</span>
      </span>
    );
  }
  if (state === "submitted") {
    return (
      <span className="badge badge-submitted" title="已提交 Proposal 等待审核">
        <Clock size={12} strokeWidth={2} />
        <span>已提交待批</span>
      </span>
    );
  }
  if (state === "reconcile_required") {
    return (
      <span className="badge badge-reconcile" title="跨库写入中断，请人工核对关联">
        <AlertTriangle size={12} strokeWidth={2} />
        <span>待核对关联</span>
      </span>
    );
  }
  if (state === "drifted") {
    return (
      <span className="badge badge-drifted" title="基线已变化，请查看 Diff 后重审">
        <GitBranch size={12} strokeWidth={2} />
        <span>上游已变 · 需重审</span>
      </span>
    );
  }
  return (
    <span className="badge badge-draft" title="研究草稿（尚未正式写入账本）">
      <FileEdit size={12} strokeWidth={1.8} />
      <span>草稿 · 未入账</span>
    </span>
  );
}

export function QCAxisBadges({
  runOutcome,
  techQc,
  bioJudgment,
}: {
  runOutcome: RunOutcome;
  techQc: TechQC;
  bioJudgment: BioJudgment;
}) {
  const runLabel = runOutcome === "completed" ? "运行完成" : "运行中止";
  const qcLabel =
    techQc === "pass" ? "技术 QC 通过" : techQc === "fail" ? "技术 QC 失败" : "方法学待定";
  const bioLabel =
    bioJudgment === "supports"
      ? "支持假说"
      : bioJudgment === "refutes"
        ? "生物学反驳"
        : "生物学不可解释";

  return (
    <div className="qc-axis-group">
      <span className="axis-chip axis-neutral">{runLabel}</span>
      <span className={`axis-chip ${techQc === "pass" ? "axis-pass" : "axis-fail"}`}>
        {techQc === "pass" ? <ShieldCheck size={12} /> : <ShieldAlert size={12} />}
        {qcLabel}
      </span>
      <span
        className={`axis-chip ${
          bioJudgment === "supports"
            ? "axis-pass"
            : bioJudgment === "refutes"
              ? "axis-refutes"
              : "axis-muted"
        }`}
      >
        {bioJudgment === "uninterpretable" && <XCircle size={12} />}
        {bioLabel}
      </span>
    </div>
  );
}
