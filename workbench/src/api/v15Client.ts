import { BranchSnapshot, FaultSimulationMode, LiveRun, Registry, RunAction, VaultDataset, ContradictionItem } from "../types/v15";

const BASE_HEADERS = { "Content-Type": "application/json" };

export class V15ApiClient {
  private baseUrl: string;

  constructor(baseUrl = "") {
    this.baseUrl = baseUrl;
  }

  private async json<T>(path: string, body?: unknown, key?: string): Promise<T> {
    const res = await fetch(this.baseUrl + path, {
      method: body === undefined ? "GET" : "POST",
      headers: { ...BASE_HEADERS, ...(key ? { "Idempotency-Key": key } : {}) },
      body: body === undefined ? undefined : JSON.stringify(body),
    });
    const result = await res.json();
    if (!res.ok) throw new Error(typeof result.detail === "string" ? result.detail : "请求失败 · " + res.status);
    return result;
  }

  async ensureBranch(project: { project_id: string; title: string }, branch: {branch_id: string; title: string; parent_branch_id: string | null; forked_from_seq: number}) {
    const catalog = await this.listProjects();
    const found = catalog.projects.find(p => p.project_id === project.project_id);
    if (!found) await this.json("/v15/projects", { project_id: project.project_id, title: project.title }, "ui-" + project.project_id);
    if (!found?.branches.some(b => b.branch_id === branch.branch_id)) {
      const fork = branch.branch_id.startsWith("br_chat_") && found?.branches.some(b => b.branch_id === branch.parent_branch_id)
        ? {parent_branch_id: branch.parent_branch_id, forked_from_seq: branch.forked_from_seq} : {};
      await this.json("/v15/projects/" + project.project_id + "/branches",
        { branch_id: branch.branch_id, title: branch.title, ...fork }, "ui-" + branch.branch_id);
    }
    return this.getSnapshot(branch.branch_id);
  }

  ingestVault(body: {preset_id?: string; source_path?: string; filename?: string; content_text?: string}) {
    return this.json<VaultDataset>("/v15/vault/ingest", body);
  }
  listVault() { return this.json<{ datasets: VaultDataset[] }>("/v15/vault"); }
  listRegistryCards() { return this.json<Registry>("/v15/registry/cards"); }
  startRun(branch: string, body: {request_id: string; base_seq: number; dataset_digest: string; query?: string; workflow?: string; tier_floor: string}) {
    return this.json<LiveRun>("/v15/branches/" + branch + "/runs", body);
  }
  getRun(id: string) { return this.json<LiveRun>("/v15/runs/" + id); }
  streamRunEvents(id: string, after: number, callback: (e: LiveRun["events"][number]) => void, error: () => void) {
    const stream = new EventSource(this.baseUrl + "/v15/runs/" + id + "/stream?after=" + after);
    stream.addEventListener("run_event", e => callback(JSON.parse(e.data)));
    stream.onerror = () => { stream.close(); error(); };
    return () => stream.close();
  }
  submitRunDecision(id: string, action: RunAction, bundle?: string) {
    return this.json<LiveRun>("/v15/runs/" + id + "/decision", {
      request_id: action + "-" + id, action, bundle_sha256: bundle,
    });
  }
  triggerRedTeam(branch: string) {
    return this.json<{contradictions: ContradictionItem[]; snapshot: BranchSnapshot}>("/v15/branches/" + branch + "/red-team", {});
  }
  getExposure(cohort: string, family: string) {
    return this.json<{count: number; multiple_testing_warning: boolean}>("/v15/exposure?" +
      new URLSearchParams({cohort_lineage: cohort, hypothesis_family: family}));
  }

  async checkHealth(): Promise<{ status: string; indexed_commit?: string }> {
    const res = await fetch(`${this.baseUrl}/health`, { signal: AbortSignal.timeout(3000) });
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    return res.json();
  }

  async listProjects(): Promise<{
    projects: Array<{
      project_id: string;
      title: string;
      branches: Array<{ branch_id: string; title: string }>;
    }>;
  }> {
    const res = await fetch(`${this.baseUrl}/v15/projects`);
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    return res.json();
  }

  async getSnapshot(branchId: string): Promise<BranchSnapshot> {
    const res = await fetch(`${this.baseUrl}/v15/branches/${encodeURIComponent(branchId)}/snapshot`);
    if (!res.ok) throw new Error(`Snapshot fetch failed: HTTP ${res.status}`);
    return res.json();
  }

  async forkBranch(
    projectId: string,
    payload: { title: string; parent_branch_id: string; forked_from_seq: number },
    idempotencyKey: string
  ) {
    const res = await fetch(`${this.baseUrl}/v15/projects/${encodeURIComponent(projectId)}/branches`, {
      method: "POST",
      headers: { ...BASE_HEADERS, "Idempotency-Key": idempotencyKey },
      body: JSON.stringify(payload),
    });
    if (!res.ok) {
      const err = await res.json().catch(() => ({ detail: res.statusText }));
      throw new Error(err.detail || `Fork failed (${res.status})`);
    }
    return res.json();
  }

  async sendCommand(
    branchId: string,
    body: { command_type: string; expected_seq: number; payload: Record<string, unknown> },
    idempotencyKey: string
  ) {
    const res = await fetch(`${this.baseUrl}/v15/branches/${encodeURIComponent(branchId)}/commands`, {
      method: "POST",
      headers: { ...BASE_HEADERS, "Idempotency-Key": idempotencyKey },
      body: JSON.stringify(body),
    });
    const data = await res.json().catch(() => ({ detail: res.statusText }));
    if (!res.ok) {
      throw new Error(data.detail || `Command failed (${res.status})`);
    }
    return data;
  }
}

export function applyFaultSimulation(
  snapshot: BranchSnapshot,
  mode: FaultSimulationMode
): BranchSnapshot {
  if (mode === "normal") return snapshot;

  if (mode === "empty_branch") {
    return {
      ...snapshot,
      branch: {
        ...snapshot.branch,
        title: `${snapshot.branch.title}（新对话空态）`,
        seq: 0,
      },
      seq: 0,
      messages: [],
      events: [],
      artifacts: [],
      claim_refs: [],
      wet_breakpoints: [],
      qc_assessments: [],
      contradictions: [],
      proposal_links: [],
    };
  }

  if (mode === "baseline_drifted") {
    const newerCommit = "f9e4c2a8b17d09e63a114c22d8f57b904a1e8d31";
    return {
      ...snapshot,
      current_ledger_head: newerCommit,
      ledger_drifted: true,
      claim_refs: snapshot.claim_refs.map((c, idx) =>
        idx === 0 ? { ...c, upstream_changed: true, latest_rev_id: `${c.pinned_rev_id}_vNext` } : c
      ),
      artifacts: snapshot.artifacts.map((a, idx) =>
        idx === 0 ? { ...a, record_state: "drifted" } : a
      ),
      proposal_links: snapshot.proposal_links.map((p, idx) =>
        idx === 0 && p.status === "SUBMITTED"
          ? { ...p, v1_status: "STALE", base_drifted: true }
          : p
      ),
    };
  }

  if (mode === "reconcile_needed") {
    const reconcileLink = {
      link_id: "lnk_reconcile_sim",
      kind: "claim_revision" as const,
      status: "RECONCILE_REQUIRED" as const,
      v1_proposal_id: "prop_9b4d7c12e01a",
      v1_status: "DRAFT" as const,
      snapshot_digest: "e4a9d81f7021bc55c92a442d178110aa6b4e93c28d7710a23f00112233445566",
      pinned_base_commit: snapshot.pinned_ledger_commit,
      base_drifted: false,
      target_artifact_id: snapshot.artifacts[0]?.artifact_id ?? null,
      source_qc_assessment_id: snapshot.qc_assessments[0]?.qc_id ?? null,
      error_detail: "提交过程中断：v1 已写出 DRAFT，工作区记录尚未落盘。请人工核对关联，严禁自动重投。",
      created_seq: snapshot.seq,
      updated_at: new Date().toISOString(),
    };
    return {
      ...snapshot,
      proposal_links: [reconcileLink, ...snapshot.proposal_links],
      artifacts: snapshot.artifacts.map((a, idx) =>
        idx === 0 ? { ...a, record_state: "reconcile_required" } : a
      ),
    };
  }

  return snapshot;
}
