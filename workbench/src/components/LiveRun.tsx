import { useState } from "react";
import { Database, Square } from "lucide-react";
import type { useLiveWorkbench } from "../api/useLiveWorkbench";
import type { Metric, RegistryGroup } from "../types/v15";

type Live = ReturnType<typeof useLiveWorkbench>;
const presets = [
  ["bone_early_healing_d3", "骨愈合 D3 髓系环境污染矩阵（6 供者配对）"],
  ["fibroblast_collinear_grn", "成纤维共线调控矩阵"],
];

export function BindDataset({live}: {live: Live}) {
  const [open, setOpen] = useState(false);
  const [path, setPath] = useState("");
  const data = live.dataset;
  return <div className="vault-control">
    <button className="composer-tool-btn" type="button" aria-expanded={open} onClick={() => setOpen(!open)}>
      <Database size={14}/>绑定数据</button>
    {data && <span className="vault-pill mono" title={data.filename}>{data.dataset_digest.slice(0,8)} · {data.blind_profile.n_donors} donors · {data.blind_profile.count_domain} · 盲态画像就绪</span>}
    {open && <div className="vault-popover">
      <strong>绑定研究数据</strong>
      {presets.map(([id, label]) => <button className="starter-card" type="button" key={id} disabled={live.busy}
        onClick={() => { void live.ingest({preset_id: id}); setOpen(false); }}>{label}</button>)}
      <label>本地文件路径<input value={path} placeholder="./datasets/matrix.csv" onChange={e => setPath(e.target.value)}/></label>
      <button type="button" className="btn-subtle" disabled={!path.trim() || live.busy} onClick={() => {
        void live.ingest({source_path: path.trim()}); setOpen(false);
      }}>载入文件</button>
      {!!live.catalog.length && <select aria-label="已入库数据" value={data?.dataset_digest || ""} onChange={e => {
        const selected = live.catalog.find(v => v.dataset_digest === e.target.value);
        if (selected) { live.bind(selected); setOpen(false); }
      }}><option value="">选择已入库数据</option>{live.catalog.map(v =>
        <option key={v.dataset_digest} value={v.dataset_digest}>{v.filename}</option>)}</select>}
    </div>}
  </div>;
}

export function MetricStrip({metrics, previous, tier}: {
  metrics: Record<string, Metric>; previous?: Record<string, Metric>; tier?: string;
}) {
  return <div className="metric-strip">{Object.entries(metrics).map(([key, m]) => {
    const before = previous?.[key]?.value;
    const changed = before !== undefined && before !== m.value;
    const sign = changed && before * m.value < 0;
    return <span key={key} tabIndex={0} className={"metric-item " + (sign ? "metric-flip" : changed ? "metric-change" : "")}
      title={m.source_artifact_sha256 + " · " + m.locator}>
      <small>{key} {tier}</small><span className="mono">{changed && <del>{before} → </del>}
      {m.value} {m.unit}{m.ci_lo != null && " [" + m.ci_lo + ", " + m.ci_hi + "]"}</span>
    </span>;
  })}</div>;
}

const labels = {QUEUED:"已排队", RUNNING:"运行中", SEALED:"结果已封存", AWAITING_DECISION:"等待决定",
  COMMITTED:"已写入工作区", REJECTED:"已驳回", CANCELLED:"已强停", FAILED:"执行失败", STALE:"分支已更新，请重新运行"};

export function LiveRunStrip({live}: {live: Live}) {
  const r = live.run;
  if (!r) return null;
  const b = r.decision_bundle;
  const witnesses = Object.values(b?.sentinel_witness ?? {});
  return <article className="soft-thread-card live-run" aria-live="polite">
    {live.question && <p className="serif-prose">{live.question}</p>}
    <div className="soft-card-head"><strong>{labels[r.state]}</strong>
      <span className="mono">{r.events.at(-1)?.step_name}</span>
      {["QUEUED","RUNNING","SEALED"].includes(r.state) && <button className="btn-subtle btn-sm" type="button"
        disabled={live.busy} onClick={() => void live.decide("cancel")}><Square size={12}/>强停</button>}
    </div>
    {r.diagnostic_pack && <details><summary>展开诊断包 · ≤ 8.8 KB</summary>
      <pre>{r.diagnostic_pack.excerpt || "进程正常退出，未输出诊断消息。"}</pre></details>}
    {b && <><p className="mono">{b.five_way_state} · {b.tier}</p>
      {!!witnesses.length && <div className="sentinel-row">{[
        ["endogenous_recovery", "内源阳性保留"], ["donor_variance","供者方差"], ["negative_specificity","阴性对照"]
      ].map(([k,label]) => <span key={k}>{label} · {witnesses.every(w => !w.failures.includes(k)) ? "通过" : "待核查"}</span>)}</div>}
      <MetricStrip metrics={b.metrics}/>
    </>}
    {r.state === "AWAITING_DECISION" && <div className="inline-actions">
      <button type="button" className="btn-primary" disabled={live.busy} onClick={() => void live.decide("approve")}>批准写入工作区</button>
      <button type="button" className="btn-subtle" disabled={live.busy} onClick={() => void live.decide("reject")}>驳回草稿</button>
    </div>}
  </article>;
}

export function RegistrySection({live}: {live: Live}) {
  const groups: [RegistryGroup,string][] = [["in_development","开发中"],["routable","可路由"],["retired_or_probation","不可新用"]];
  return <section className="system-section"><strong>活工具卡注册表</strong>
    {live.online && live.registry ? <div className="registry-grid">{groups.map(([key,title]) =>
      <div key={key}><h4>{title}</h4>{live.registry![key].map(c => <p key={c.card_id} title={c.slot}>
        {c.card_id}<small>{c.status} {c.scope.join(", ")}</small></p>)}{!live.registry![key].length && "—"}</div>)}</div> :
      <p className="system-sub">连接本地 researchd 后可查看注册表。</p>}
  </section>;
}
