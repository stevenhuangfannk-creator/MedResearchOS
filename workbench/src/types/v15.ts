export type EntryHint =
  | "sc_scrna_dual_track"
  | "fibroblast_epigenetic_niche"
  | "wet_follow_up"
  | "qc_rescue"
  | "general";

export type LedgerRecordState =
  | "draft"
  | "submitted"
  | "reconcile_required"
  | "accepted"
  | "drifted";

export type RunOutcome = "completed" | "aborted";
export type TechQC = "pass" | "fail" | "inconclusive";
export type BioJudgment = "supports" | "refutes" | "uninterpretable";

export type FaultSimulationMode =
  | "normal"
  | "empty_branch"
  | "baseline_drifted"
  | "reconcile_needed"
  | "sse_offline";

export interface ProjectSummary {
  project_id: string;
  title: string;
  short_title: string;
  entry_hint: EntryHint;
  description: string;
  stage_label: string;
  created_at: string;
}

export interface BranchInfo {
  branch_id: string;
  project_id: string;
  title: string;
  parent_branch_id: string | null;
  forked_from_seq: number;
  pinned_ledger_commit: string;
  seq: number;
  created_at: string;
  updated_at: string;
  summary_tag?: string;
}

export interface AgentActionChip {
  id: string;
  label: string;
  action_type:
    | "open_reviewer"
    | "open_wet"
    | "open_artifact"
    | "prepare_proposal"
    | "open_sources"
    | "ask_followup";
  target_id?: string;
  prompt_text?: string;
}

export interface AgentMessage {
  id: string;
  role: "user" | "assistant";
  created_at: string;
  thinking_trace?: {
    summary: string;
    steps: string[];
  };
  paragraphs: string[];
  artifact_refs?: Array<{
    artifact_id: string;
    title: string;
    subtitle: string;
  }>;
  locators?: string[];
  actions?: AgentActionChip[];
}

export interface BranchEvent {
  branch_id: string;
  seq: number;
  command_type:
    | "approve_run"
    | "add_note"
    | "attach_artifact"
    | "open_wet_breakpoint"
    | "record_readout"
    | "record_qc_assessment"
    | "record_contradiction"
    | "pin_claim_ref"
    | "adopt_claim_update"
    | "prepare_proposal"
    | "reconcile_proposal";
  payload: Record<string, unknown>;
  created_at: string;
  idempotency_key: string;
}

export interface TableDiffData {
  columns: string[];
  rows: Array<Record<string, string | number>>;
  highlight_col?: string;
}

export interface TextDiffBlock {
  before_label: string;
  after_label: string;
  segments: Array<{
    type: "unchanged" | "removed" | "added";
    text: string;
  }>;
}

export interface ArtifactItem {
  artifact_id: string;
  parent_artifact_id: string | null;
  title: string;
  kind: "table" | "figure" | "draft" | "code" | "notebook";
  blob_sha256: string | null;
  image_url?: string;
  content_text: string | null;
  table_data: TableDiffData | null;
  text_diff?: TextDiffBlock | null;
  comparison_table?: TableDiffData | null;
  provenance: {
    metrics?: Record<string, Metric>;
    tier?: string;
    level?: string;
    workflow?: string;
    dataset_digest?: string;
    source_locators?: string[];
    script?: string;
    dataset_sha256?: string;
    environment?: string;
    locators: string[];
    pinned_claim_rev?: string;
  };
  record_state: LedgerRecordState;
  accepted_seq?: number;
  created_seq: number;
  created_at: string;
}

export interface ClaimRef {
  ref_id: string;
  claim_id: string;
  pinned_rev_id: string;
  latest_rev_id: string;
  upstream_changed: boolean;
  pinned_statement: string;
  pinned_status: "hypothesis" | "observation" | "validated_finding" | "refuted_or_scoped_out";
  pinned_scope: {
    species: string;
    disease: string;
    modality: string;
    cohort: string;
  };
  pinned_seq: number;
  adopted_seq: number;
}

export interface WetBreakpoint {
  breakpoint_id: string;
  question: string;
  expected_readout: string;
  qc_criteria: string[];
  sample_aliases: string[];
  status: "open" | "readout_recorded";
  readout?: {
    summary: string;
    recorded_at: string;
    raw_values?: Record<string, string | number>;
  } | null;
  opened_seq: number;
  closed_seq: number | null;
}

export interface QCAssessment {
  qc_id: string;
  target_ref: string;
  run_outcome: RunOutcome;
  tech_qc: TechQC;
  bio_judgment: BioJudgment;
  notes: string;
  seq: number;
  created_at: string;
}

export interface ContradictionItem {
  contradiction_id: string;
  title: string;
  worker_claim: string;
  reviewer_objection: string;
  reviewer_isolated_note: string;
  evidence_locators: string[];
  shared_evidence_rows?: Array<{ metric: string; value: string; source: string }>;
  status: "open" | "resolved";
  seq: number;
  created_at: string;
}

export interface ProposalLink {
  link_id: string;
  kind:
    | "claim_revision"
    | "source_pointer"
    | "episode"
    | "negative_result"
    | "skill_patch"
    | "lineage_link";
  status: "PENDING_SUBMIT" | "SUBMITTED" | "RECONCILE_REQUIRED" | "CANCELLED";
  v1_proposal_id: string | null;
  v1_status:
    | "DRAFT"
    | "L1_CHECKED"
    | "REVIEWED"
    | "REJECTED"
    | "APPROVED"
    | "APPLIED"
    | "REVERTED"
    | "STALE"
    | null;
  accepted_seq?: number | null;
  snapshot_digest: string;
  pinned_base_commit: string;
  base_drifted: boolean;
  target_artifact_id: string | null;
  source_qc_assessment_id: string | null;
  error_detail: string | null;
  created_seq: number;
  updated_at: string;
}

export interface HandoffBundle {
  branch_id: string;
  as_of_seq: number;
  pinned_ledger_commit: string;
  pinned_claims: Array<{ claim_id: string; rev_id: string; statement: string }>;
  source_locators: string[];
  scopes: string[];
  open_contradictions: string[];
  failed_or_inconclusive_attempts: string[];
  open_wet_breakpoints: string[];
}

export interface BranchSnapshot {
  project: ProjectSummary;
  branch: BranchInfo;
  seq: number;
  pinned_ledger_commit: string;
  current_ledger_head: string;
  ledger_drifted: boolean;
  messages: AgentMessage[];
  starter_prompts: string[];
  events: BranchEvent[];
  artifacts: ArtifactItem[];
  claim_refs: ClaimRef[];
  wet_breakpoints: WetBreakpoint[];
  qc_assessments: QCAssessment[];
  contradictions: ContradictionItem[];
  proposal_links: ProposalLink[];
  handoff_bundle: HandoffBundle;
}

export interface SourceEntry {
  id: string;
  zone: "cortex" | "knowledge" | "os" | "project";
  uri: string;
  title: string;
  locator: string;
  summary: string;
  sha256?: string;
}

export interface Metric {
  value: number;
  unit: string;
  ci_lo: number | null;
  ci_hi: number | null;
  source_artifact_sha256: string;
  locator: string;
}

export interface VaultDataset {
  dataset_digest: string;
  filename: string;
  size_bytes: number;
  created_at: string;
  blind_profile: {
    n_donors: number; count_domain: string; format: string; batch_confounded: boolean;
    rank_deficient: boolean; blind_token: string; target_reads: number;
  };
}

export type RegistryGroup = "in_development" | "routable" | "retired_or_probation";
export type Registry = Record<RegistryGroup, { card_id: string; slot: string; status: string; scope: string[] }[]>
  & { registry_epoch: number };
export type RunAction = "approve" | "reject" | "cancel";
export interface LiveRun {
  run_id: string;
  branch_id: string;
  state: "QUEUED" | "RUNNING" | "SEALED" | "AWAITING_DECISION" | "CANCELLED" | "REJECTED" | "COMMITTED" | "FAILED" | "STALE";
  events: { seq: number; state: string; step_name: string }[];
  diagnostic_pack: { excerpt: string; exit_code: number } | null;
  decision_bundle: {
    bundle_sha256: string; five_way_state: string; tier: string; level: string;
    exposure_count: number; metrics: Record<string, Metric>;
    sentinel_witness: Record<string, { failures: string[]; negative_control_ok: boolean }>;
    cohort_lineage: string; hypothesis_family: string;
  } | null;
  snapshot?: BranchSnapshot;
}
