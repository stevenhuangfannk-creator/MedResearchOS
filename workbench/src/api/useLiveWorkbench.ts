import { useEffect, useRef, useState } from "react";
import { V15ApiClient } from "./v15Client";
import { BranchSnapshot, LiveRun, Registry, RunAction, VaultDataset } from "../types/v15";

const working = (run?: LiveRun) => !!run && ["QUEUED", "RUNNING", "SEALED"].includes(run.state);
const message = (e: unknown) => e instanceof Error ? e.message : String(e);

function adapt(raw: BranchSnapshot, local: BranchSnapshot): BranchSnapshot {
  return { ...raw, project: { ...local.project, ...raw.project }, starter_prompts: local.starter_prompts,
    messages: [], artifacts: raw.artifacts.map(a => ({
      ...a, record_state: a.record_state || "draft",
      table_data: Array.isArray(a.table_data?.columns) && Array.isArray(a.table_data?.rows) ? a.table_data : null,
      provenance: { ...a.provenance, locators: a.provenance.locators ?? a.provenance.source_locators ?? [] },
    })) };
}

export function useLiveWorkbench(api: V15ApiClient, local: BranchSnapshot) {
  const branch = local.branch.branch_id;
  const [online, setOnline] = useState(false);
  const [error, setError] = useState("");
  const [snapshots, setSnapshots] = useState<Record<string, BranchSnapshot>>({});
  const raw = snapshots[branch];
  const setRaw = (s: BranchSnapshot) => setSnapshots(old => (old[s.branch.branch_id]?.seq ?? -1) > s.seq
    ? old : {...old, [s.branch.branch_id]: s});
  const [registry, setRegistry] = useState<Registry>();
  const [catalog, setCatalog] = useState<VaultDataset[]>([]);
  const [datasets, setDatasets] = useState<Record<string, VaultDataset>>({});
  const [runs, setRuns] = useState<Record<string, LiveRun>>({});
  const [counts, setCounts] = useState<Record<string, number>>({});
  const [questions, setQuestions] = useState<Record<string, string>>({});
  const [busy, setBusy] = useState(false);
  const [reconnect, setReconnect] = useState(0);
  const busyRef = useRef(false);
  const run = runs[branch], dataset = datasets[branch];
  const snapshot = online && raw?.branch.branch_id === branch ? adapt(raw, local) : undefined;

  useEffect(() => {
    let active = true;
    api.checkHealth().then(h => { if (active) setOnline(h.status === "ok"); })
      .catch(() => { if (active) setOnline(false); });
    return () => { active = false; };
  }, [api]);

  useEffect(() => {
    if (!online) return;
    let active = true;
    setError("");
    api.ensureBranch(local.project, local.branch).then(s => { if (active) setRaw(s); })
      .catch(e => { if (active) setError(message(e)); });
    Promise.all([api.listRegistryCards(), api.listVault()]).then(([cards, vault]) => {
      if (active) { setRegistry(cards); setCatalog(vault.datasets);
        const sha = sessionStorage.getItem("dataset-" + branch);
        const saved = vault.datasets.find(v => v.dataset_digest === sha);
        if (saved) setDatasets(old => ({...old, [branch]: saved}));
      }
    }).catch(e => { if (active) setError(message(e)); });
    const id = sessionStorage.getItem("run-" + branch);
    if (id) api.getRun(id).then(r => { if (active) setRuns(old => ({...old, [branch]: r})); })
      .catch(() => { if (active) sessionStorage.removeItem("run-" + branch); });
    return () => { active = false; };
  }, [online, api, branch, local.project.project_id]);

  const update = (r: LiveRun) => setRuns(old => {
    const prev = old[r.branch_id];
    if (prev?.run_id === r.run_id && prev.events.length > r.events.length) return old;
    return {...old, [r.branch_id]: r};
  });
  const running = working(run);
  useEffect(() => {
    if (!online || !running) return;
    let active = true;
    let close = () => {};
    let cursor = run.events.at(-1)?.seq ?? 0;
    let timer: ReturnType<typeof setTimeout>;
    let retries = 0;
    const read = () => api.getRun(run.run_id).then(r => {
      if (active) { update(r); cursor = Math.max(cursor, r.events.at(-1)?.seq ?? 0); }
      return r;
    });
    const connect = () => {
      close = api.streamRunEvents(run.run_id, cursor, e => {
        cursor = Math.max(cursor, e.seq);
        void read().catch(err => { if (active) setError(message(err)); });
      }, () => {
        if (!active) return;
        void read().then(r => {
          if (active && working(r)) {
            if (retries++ < 3) timer = setTimeout(connect, 500);
            else setError("运行事件连接已暂停，请重新订阅。");
          }
        }).catch(err => { if (active) setError(message(err)); });
      });
    };
    connect();
    return () => { active = false; clearTimeout(timer); close(); };
  }, [api, online, running, run?.run_id, reconnect]);

  const family = run?.decision_bundle?.hypothesis_family ??
    (dataset?.filename.includes("fibroblast") ? "collinear_grn_audit" : "ambient_decont_sensitivity");
  const lineage = run?.decision_bundle?.cohort_lineage ?? dataset?.dataset_digest;
  useEffect(() => {
    if (!online || !lineage) return;
    let active = true;
    api.getExposure(lineage, family).then(v => { if (active) setCounts(old => ({...old, [branch]: v.count})); })
      .catch(e => { if (active) setError(message(e)); });
    return () => { active = false; };
  }, [api, online, branch, lineage, family, run?.state]);

  const bind = (v: VaultDataset) => {
    setDatasets(old => ({...old, [branch]: v}));
    setCatalog(old => [...old.filter(x => x.dataset_digest !== v.dataset_digest), v]);
    sessionStorage.setItem("dataset-" + branch, v.dataset_digest);
    return v;
  };
  const act = async (fn: () => Promise<void>) => {
    if (busyRef.current) return;
    busyRef.current = true; setBusy(true); setError("");
    try { await fn(); return true; } catch (e) {
      if (e instanceof TypeError && /fetch|network/i.test(e.message)) {
        setOnline(false);
        setError("researchd 连接已断开，可在系统面板重连并恢复运行。");
      } else { setError(message(e)); }
      return false;
    }
    finally { busyRef.current = false; setBusy(false); }
  };
  const toggle = () => act(async () => {
    if (online) setOnline(false);
    else { const h = await api.checkHealth(); setOnline(h.status === "ok"); }
  });
  const ingest = (body: {preset_id?: string; source_path?: string}) =>
    act(async () => { bind(await api.ingestVault(body)); });
  const start = (query: string) => act(async () => {
    if (!snapshot || running || run?.state === "AWAITING_DECISION") return;
    const preset = local.project.entry_hint === "fibroblast_epigenetic_niche" ? "fibroblast_collinear_grn" : "bone_early_healing_d3";
    const v = dataset || bind(await api.ingestVault({preset_id: preset}));
    let r: LiveRun;
    try {
      r = await api.startRun(branch, {request_id: crypto.randomUUID(), base_seq: snapshot.seq,
        dataset_digest: v.dataset_digest, query, tier_floor: "TIER_1"});
    } catch (e) {
      if (e instanceof Error && e.message.includes("base_seq")) setRaw(await api.getSnapshot(branch));
      throw e;
    }
    setQuestions(old => ({...old, [branch]: query}));
    sessionStorage.setItem("run-" + branch, r.run_id);
    update(r);
  });
  const decide = (action: RunAction) => act(async () => {
    try {
      const r = await api.submitRunDecision(run.run_id, action, run.decision_bundle?.bundle_sha256);
      update(r);
      if (r.snapshot) setRaw(r.snapshot);
    } catch (e) {
      update(await api.getRun(run.run_id));
      setRaw(await api.getSnapshot(branch));
      throw e;
    }
  });
  return {online, toggle, ready: !!snapshot, snapshot, setRaw, registry, catalog, dataset, bind, ingest,
    run, start, decide, busy, error, setError, act, resubscribe: () => { setError(""); setReconnect(n => n+1); }, question: questions[branch], exposureCount: counts[branch] || 0};
}
