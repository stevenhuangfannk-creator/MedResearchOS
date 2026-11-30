import { useState } from "react";
import { FlaskConical, ShieldAlert, X } from "lucide-react";
import { BioJudgment, RunOutcome, TechQC, WetBreakpoint } from "../types/v15";

interface Props {
  live?: boolean;
  breakpoint: WetBreakpoint | null;
  onClose: () => void;
  onSubmitReadout: (payload: {
    breakpoint_id: string;
    summary: string;
    run_outcome: RunOutcome;
    tech_qc: TechQC;
    bio_judgment: BioJudgment;
    notes: string;
  }) => void;
}

export function WetBreakpointModal({ breakpoint, live = false, onClose, onSubmitReadout }: Props) {
  const [summary, setSummary] = useState(
    live ? "" : "导师补充：IF 观察到 D1 拔牙窝早期纤维网，但未排除血凝块纤维蛋白与局部膜覆盖下成纤维污染；anti-Ly6G 中性粒清除实验待补同型对照计数。"
  );
  const [runOutcome, setRunOutcome] = useState<RunOutcome>("completed");
  const [techQc, setTechQc] = useState<TechQC>(live ? "inconclusive" : "fail");
  const [bioJudgment, setBioJudgment] = useState<BioJudgment>("uninterpretable");
  const [notes, setNotes] = useState(
    live ? "" : "对照缺失导致当前 IF 染色不可解释生物学胶原来源，仅记录技术 QC 失败而不证伪髓系暂态基质机制。"
  );

  if (!breakpoint) return null;

  const invalidCombination = techQc !== "pass" && bioJudgment !== "uninterpretable";

  const handleTechQcChange = (next: TechQC) => {
    setTechQc(next);
    if (next !== "pass") {
      setBioJudgment("uninterpretable");
    }
  };

  return (
    <div className="drawer-backdrop" onClick={onClose} role="dialog" aria-modal="true" aria-label="补录湿实验读出">
      <div className="modal-card" onClick={(e) => e.stopPropagation()}>
        <div className="drawer-header">
          <div className="drawer-title-group">
            <FlaskConical size={17} />
            <h2>补录湿实验读出 · 三轴独立评估</h2>
          </div>
          <button type="button" className="icon-btn" onClick={onClose} aria-label="关闭弹窗">
            <X size={16} />
          </button>
        </div>

        <div className="modal-context-box">
          <strong>等待检查点：</strong>
          <p>{breakpoint.question}</p>
          <div className="locator-list">
            {breakpoint.sample_aliases.map((alias) => (
              <span key={alias} className="locator-pill mono">
                {alias}
              </span>
            ))}
          </div>
        </div>

        <form
          className="modal-form"
          onSubmit={(e) => {
            e.preventDefault();
            if (invalidCombination || !summary.trim()) return;
            onSubmitReadout({
              breakpoint_id: breakpoint.breakpoint_id,
              summary: summary.trim(),
              run_outcome: runOutcome,
              tech_qc: techQc,
              bio_judgment: bioJudgment,
              notes: notes.trim(),
            });
            onClose();
          }}
        >
          <label>
            <span>读出摘要</span>
            <textarea rows={3} value={summary} onChange={(e) => setSummary(e.target.value)} required />
          </label>

          <div className="axis-grid">
            <label>
              <span>1. 运行结案 (run_outcome)</span>
              <select value={runOutcome} onChange={(e) => setRunOutcome(e.target.value as RunOutcome)}>
                <option value="completed">completed（实验运行完成）</option>
                <option value="aborted">aborted（实验中途终止）</option>
              </select>
            </label>

            <label>
              <span>2. 技术质控 (tech_qc)</span>
              <select value={techQc} onChange={(e) => handleTechQcChange(e.target.value as TechQC)}>
                <option value="pass">pass（对照与批次有效）</option>
                <option value="fail">fail（对照失败/污染）</option>
                <option value="inconclusive">inconclusive（待定）</option>
              </select>
            </label>

            <label>
              <span>3. 生物学判读 (bio_judgment)</span>
              <select
                value={bioJudgment}
                disabled={techQc !== "pass"}
                onChange={(e) => setBioJudgment(e.target.value as BioJudgment)}
              >
                <option value="uninterpretable">uninterpretable（不可解释）</option>
                <option value="supports">supports（支持假说）</option>
                <option value="refutes">refutes（反驳假说）</option>
              </select>
            </label>
          </div>

          {techQc !== "pass" && (
            <div className="alert-banner alert-blocked">
              <ShieldAlert size={15} />
              <div className="alert-content">
                <strong>三轴硬约束生效：</strong>当技术 QC 非 <code className="mono">pass</code> 时，生物学判读自动锁定为{" "}
                <code className="mono">uninterpretable</code>，绝不把对照/批次翻车计入科学反证库。
              </div>
            </div>
          )}

          <label>
            <span>质控说明与下一步边界</span>
            <textarea rows={2} value={notes} onChange={(e) => setNotes(e.target.value)} />
          </label>

          <div className="drawer-footer">
            <button type="button" className="btn-subtle" onClick={onClose}>
              取消
            </button>
            <button type="submit" className="btn-primary" disabled={invalidCombination}>
              保存读出并更新分支状态
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}
