import { useState } from "react";
import { FileWarning, Lock, ShieldCheck, X } from "lucide-react";
import { ContradictionItem } from "../types/v15";

interface Props {
  results?: ContradictionItem[] | null;
  contradiction: ContradictionItem | null;
  onClose: () => void;
  onResolve: (id: string, resolution: "accepted_scope_limit" | "kept_open") => void;
}

export function ReviewerDrawer({ contradiction: selected, results, onClose, onResolve }: Props) {
  const [index, setIndex] = useState(0);
  const contradiction = results ? results[Math.min(index, results.length-1)] : selected;
  if (results?.length === 0) return <div className="drawer-backdrop" role="dialog" aria-modal="true"><div className="drawer-panel">
    <h2>独立红队盲审</h2><p>当前分支未检出新的统计或数值矛盾。</p>
    <button className="btn-subtle" onClick={onClose}>关闭</button></div></div>;
  if (!contradiction) return null;

  return (
    <div
      className="drawer-backdrop"
      onClick={onClose}
      role="dialog"
      aria-modal="true"
      aria-label="双栏独立审查抽屉"
    >
      <div className="drawer-panel drawer-wide" onClick={(e) => e.stopPropagation()}>
        <div className="drawer-header">
          <div className="drawer-title-group">
            <FileWarning size={17} />
            <h2>双栏独立审查 · {contradiction.title}</h2>
          </div>
          <button type="button" className="icon-btn" onClick={onClose} aria-label="关闭审查抽屉">
            <X size={16} />
          </button>
        </div>

        {results && results.length > 1 && <div className="subtabs">{results.map((r,i) => <button className="subtab" key={r.contradiction_id} onClick={() => setIndex(i)}>{r.title}</button>)}</div>}
        <div className="isolation-banner">
          <Lock size={14} />
          <span>
            <strong>独立上下文约束：</strong>Reviewer 仅拥有只读取证权限，先核查底层原始证据表再对照 Worker 结论；本抽屉结论不能直接越权代签 v1 的 Red-Review 或 L3。
          </span>
        </div>

        <div className="reviewer-split">
          <section className="review-pane">
            <h3>Worker 主张（工作区草稿）</h3>
            <p>{contradiction.worker_claim}</p>
          </section>

          <section className="review-pane review-pane-objection">
            <h3>Independent Reviewer 异议（隔离审查）</h3>
            <p>{contradiction.reviewer_objection}</p>
            <div className="isolated-note mono">{contradiction.reviewer_isolated_note}</div>
          </section>
        </div>

        <section className="shared-evidence-box">
          <h3>底层同源证据与精确 Locator</h3>
          {contradiction.shared_evidence_rows && (
            <table className="compact-table">
              <thead>
                <tr>
                  <th>指标</th>
                  <th>实测数值</th>
                  <th>证据定位</th>
                </tr>
              </thead>
              <tbody>
                {contradiction.shared_evidence_rows.map((row) => (
                  <tr key={row.metric}>
                    <td>{row.metric}</td>
                    <td className="mono">{row.value}</td>
                    <td className="mono">{row.source}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
          <div className="locator-list">
            {contradiction.evidence_locators.map((loc) => (
              <span key={loc} className="locator-pill mono">
                {loc}
              </span>
            ))}
          </div>
        </section>

        <div className="drawer-footer">
          <button
            type="button"
            className="btn-subtle"
            onClick={() => {
              onResolve(contradiction.contradiction_id, "kept_open");
              onClose();
            }}
          >
            保留未决并带入交接包
          </button>
          <button
            type="button"
            className="btn-primary"
            onClick={() => {
              onResolve(contradiction.contradiction_id, "accepted_scope_limit");
              onClose();
            }}
          >
            <ShieldCheck size={15} />
            采纳限定条件
          </button>
        </div>
      </div>
    </div>
  );
}
