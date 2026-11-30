"""Run with unittest discover -s tests/v3, or pytest tests/v3 in the host environment."""
import hashlib
import hmac
import json
import math
import random
import sqlite3
import statistics as stats
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, contextmanager
from dataclasses import replace
from importlib.util import find_spec
from pathlib import Path
from unittest.mock import patch

from researchos.v3_contracts import (
    Claim, Execution, Fanout, Join, SealedPlanManifest, TypedCheckReceipt, canonical_json, digest,
    validate_relational_provenance,
)
from researchos.v3_dag import (
    BranchResult, ExposureLedger, GateBinding, GateQC, TaskDAG, assess_design, convergence_join,
    bind_blind_routes, evaluate_decision_gate, run_loop_a,
)
from researchos.v3_evolution import (
    CalibrationCohort, HoldoutUnit, Matrix, VaultTrap, evaluate_candidate_policy, evaluate_sentinel_witness,
    replay_vault_trap,
)
from researchos.v3_memory import (
    DAY, DependencyGraph, GuardrailMemory, Node, ReachabilityStore, Rule, RunSpool, diagnostic_pack,
)
from researchos.v3_router import CacheKey, MethodCard, MethodRegistry, TierCache


ARMS = ("decontx", "soupx")
SLOT = "01b_ambient_rna"
HOST = all(find_spec(name) is not None for name in ("jsonschema", "fastapi", "pydantic"))
INPUT = b'{"fixture":"paired-marrow","revision":1}'
INPUT_SHA = hashlib.sha256(INPUT).hexdigest()


def plan(*, rule="ALL_PASS", nodes=None, snapshot=INPUT_SHA):
    claim = Claim("H1", "early myeloid cells", "cell", "donor", "paired_mean_difference",
                  (-0.2, 0.2), (0.5, 10.0))
    family = rule == "FAMILY"
    claims = (claim, replace(claim, claim_id="H2", estimand="second_contrast")) if family else (claim,)
    arm_claims = dict(zip(ARMS, ("H1", "H2" if family else "H1")))
    return SealedPlanManifest(
        "bone", snapshot, 3, "marrow", "ecm", claims,
        Fanout("MULTI_HYPOTHESIS" if family else "SENSITIVITY", ARMS, arm_claims,
               {"H1": 0.025, "H2": 0.025} if family else {"H1": 0.05}),
        Join(rule, ARMS[0], {ARMS[1]: 0.15} if rule == "PRIMARY_BOUNDED" else {}),
        Execution("TIER_1", 2), {"input": (), "gate": ("input",)} if nodes is None else nodes)


def branch_rows(p, cis, *, differences=None, p_values=None):
    return {arm: BranchResult(p.spec_hash, p.fanout.branch_to_claim[arm], True, ci,
                              differences[i] if differences else None, p_values[i] if p_values else None)
            for i, (arm, ci) in enumerate(zip(ARMS, cis))}


def gate_inputs(p, joined, *, design=None, sentinel=True, claim=None):
    claim = claim or p.claims[0]
    binding = GateBinding("gate", p.registry_epoch, joined.output_manifest_digest, "qc_join", claim.estimand)
    design = design or assess_design([[1, 0], [1, 1]], [0, 1])
    return binding, GateQC(binding, "PASS", "PASS", "PASS" if sentinel else "FAIL", design)


def paired_ci(values):
    # Paired Student 95% interval, df=5; the six mice are the independent units.
    if len(values) != 6:
        raise ValueError("pilot has six donor pairs")
    margin = 2.5705818366 * stats.stdev(values) / math.sqrt(6)
    return stats.mean(values)-margin, stats.mean(values)+margin


def marrow_counts(wide=False):
    """Synthetic UMI counts. The myeloid compartment has no endogenous Col1a1 in the null pilot."""
    rng = random.Random(37)
    samples = []
    for donor in range(6):
        for injury in (0, 1):
            ambient = 3 + donor % 2 + injury * (9 + donor % 3)
            fibro = 35 + 7*donor
            cells = []
            for cell_type in ("neutrophil", "macrophage", "fibroblast", "empty"):
                for i in range(12):
                    # The ambient-only tracer has the same concentration as ambient Col1a1.
                    spill = ambient + rng.choice((-1, 0, 1))
                    endogenous = fibro if cell_type == "fibroblast" else 0
                    perturb = 18 if wide and cell_type in ("neutrophil", "macrophage") and injury == donor % 2 else 0
                    cells.append((cell_type, endogenous + spill + perturb, spill, i))
            samples.append((donor, injury, fibro, cells))
    return samples


def analyze_arm(samples, method, mutant=None):
    backgrounds = [stats.mean(row[1] for row in sample[3] if row[0] == "empty") for sample in samples]

    def aggregate(types, *, corrected=True):
        values = []
        for sample, soup in zip(samples, backgrounds):
            selected = [row for row in sample[3] if row[0] in types]
            if not corrected:
                values.append(stats.mean(row[1] for row in selected))
            elif mutant == "wipe_col1a1":
                values.append(0.0)
            else:
                values.append(stats.mean(count - (tracer if method == "decontx" else soup)
                                         for _, count, tracer, _ in selected))
        if corrected and mutant == "shrink_donors":
            center = stats.mean(values)
            values = [center + 0.1*(x-center) for x in values]
        return values

    def donor_means(values):
        return [stats.mean(v for sample, v in zip(samples, values) if sample[0] == donor) for donor in range(6)]

    empty = aggregate({"empty"})
    fibro = aggregate({"fibroblast"})
    ref = [sample[2] for sample in samples]
    witness = evaluate_sentinel_witness(exec_ok=True, schema_ok=True, negative=max(map(abs, empty)),
                                        estimated=stats.mean(fibro), reference=stats.mean(ref),
                                        estimated_var=stats.variance(donor_means(fibro)),
                                        reference_var=stats.variance(donor_means(ref)))

    def donor_contrast(corrected):
        if not witness.tech_qc_pass:
            raise ValueError("target is sealed after sentinel failure")
        values = aggregate({"neutrophil", "macrophage"}, corrected=corrected)
        pairs = {(sample[0], sample[1]): v for sample, v in zip(samples, values)}
        return paired_ci([(pairs[i, 1]-pairs[i, 0])/8 for i in range(6)])

    # Return a thunk so a failed witness never has to release the target contrast.
    return witness, lambda: donor_contrast(True), lambda: donor_contrast(False)


@contextmanager
def daemon_at(root):
    from researchos.config import ResearchOSConfig
    from researchos.daemon import ResearchDaemon
    config = ResearchOSConfig(data_dir=root / "data", cortex_dir=root / "ref_cortex",
                              knowledge_hub_dir=root / "ref_library", l3_secret="pilot-operator")
    with closing(ResearchDaemon(config)) as daemon:
        yield daemon


def command(d, branch, seq, name, payload):
    return d.workspace.command(branch, dict(command_type=name, expected_seq=seq, payload=payload),
                               f"{name}-{seq}", d.writer)


def new_project(d):
    project, _ = d.workspace.create_project(dict(project_id="pilot", title="Paired pilot"), "create", d.writer.commit)
    return project["default_branch"]["branch_id"]


class AttestedRunner:
    """A deterministic stand-in for a trusted OCI runner, with keys external to the cache."""
    def __init__(self):
        self.secret = b"test-only runner attestation"
        self.cache = TierCache({INPUT_SHA: INPUT}, self.verify)

    def signature(self, key, output):
        return hmac.digest(self.secret, canonical_json([key.key_digest, output]), "sha256")

    def verify(self, key, output, proof):
        return isinstance(proof, bytes) and hmac.compare_digest(proof, self.signature(key, output))

    def key(self, tier, parents, tag):
        return CacheKey.build(namespace="marrow", assurance_tier=tier, input_manifest_digest=INPUT_SHA,
                              upstream_digests=parents, card_sha256=digest(tag), image_digest=digest("image"),
                              canonical_params={"scale": 1}, seed=17, checker_versions={"witness": "1"})

    def issue(self, tier, output, *, parents=(), tag="ambient"):
        key = self.key(tier, parents, tag)
        return self.cache.record(key, output, self.signature(key, output)).receipt_id


class PilotTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def test_01_bone_healing_ambient_rna_to_hypothesis_pivot_and_v1_publish(self):
        samples = marrow_counts()
        # The input snapshot itself covers the counts and the sealed comparison precedes evaluation.
        p = plan(snapshot=digest(samples))
        ledger = ExposureLedger(self.root / "exposure.sqlite")
        rows = {}
        for arm in ARMS:
            witness, release, raw = analyze_arm(samples, arm)
            self.assertTrue(witness.tech_qc_pass)
            ci = ledger.unblind(f"open-{arm}", p, release)
            self.assertGreater(raw()[0], 0.2)
            self.assertGreaterEqual(ci[0], -0.2)
            self.assertLessEqual(ci[1], 0.2)
            rows[arm] = BranchResult(p.spec_hash, "H1", witness.tech_qc_pass, ci)
        joined = convergence_join(p, rows)
        self.assertEqual(joined, convergence_join(p, dict(reversed(rows.items()))))
        binding, qc = gate_inputs(p, joined)
        dag = TaskDAG(p)
        decision = evaluate_decision_gate(dag, binding, qc, joined, claim_id="H1")
        self.assertEqual((decision.state, decision.bio_judgment, decision.bio_writes), ("HYPOTHESIS_PIVOT", "refutes", 1))
        wide_samples = marrow_counts(wide=True)
        wide = replace(p, input_snapshot=digest(wide_samples))
        cis = [analyze_arm(wide_samples, arm)[1]() for arm in ARMS]
        self.assertTrue(all(lo < -0.2 < 0.2 < hi for lo, hi in cis))
        joined_wide = convergence_join(wide, branch_rows(wide, cis))
        outcome = evaluate_decision_gate(TaskDAG(wide), *gate_inputs(wide, joined_wide), joined_wide, claim_id="H1")
        self.assertEqual((outcome.state, outcome.bio_writes), ("DOWNGRADE_EXPLORATORY", 0))
        with self.subTest("v1/v1.5 crash recovery and publication"):
            if not HOST:
                self.skipTest("host dependencies unavailable")
            self._publish_after_crash(dag, decision, samples)

    def _publish_after_crash(self, dag, decision, samples):
        with daemon_at(self.root) as d:
            d.writer.pre_register_run("bone_paired", "marrow", "H1", "ecm", 0.2, ["donor"])
            branch = new_project(d)
            command(d, branch, 0, "attach_artifact", dict(artifact_id="counts", kind="table", title="UMI",
                                                         table_data=samples))
            frozen = dag.fan_out(d.workspace, d.writer, branch, 1)
            self.assertEqual(frozen, dag.fan_out(d.workspace, d.writer, branch, 1))
            self.assertEqual((frozen.refs[0].source_branch_id, frozen.refs[0].artifact_id, frozen.refs[0].created_seq),
                             (branch, "counts", 1))
            for arm in ARMS:
                child = d.workspace.snapshot(arm, d.writer)
                self.assertEqual((child["seq"], child["artifacts"]), (0, []))
            collision = replace(dag.manifest.fanout, expected_branch_ids=("new_arm", "soupx"),
                                branch_to_claim={"new_arm": "H1", "soupx": "H1"})
            with self.assertRaisesRegex(ValueError, "conflicting fork"):
                TaskDAG(replace(dag.manifest, fanout=collision, join=Join("ALL_PASS"))).fan_out(d.workspace, d.writer, branch, 1)
            with d.workspace.connection("read") as db:
                self.assertIsNone(db.execute("SELECT 1 FROM branches WHERE branch_id='new_arm'").fetchone())
            command(d, branch, 1, "record_qc_assessment", dict(qc_id=decision.binding.qc_id,
                    target_ref=digest(decision.binding), run_outcome="completed", tech_qc="pass", bio_judgment="refutes"))
            def resolve_donor(revision, row):
                self.assertEqual(revision, digest(samples))
                return "donor", f"donor-{samples[row][0]}"
            # Each pair witnesses its own contrast; do not assert cross-donor co-expression.
            donor_witnesses = [dict(source_revision=dag.manifest.input_snapshot, observation_unit="donor",
                                    observation_unit_key=f"donor-{sample[0]}", relational_locator_or_row=i)
                               for i, sample in enumerate(samples)]
            witnesses = [donor_witnesses[i:i+2] for i in range(0, len(samples), 2)]
            payload = dict(run_id="bone_paired", dataset_id="marrow", claim_id="H1", mode="confirmatory", outcome="negative")
            command(d, ARMS[0], 0, "record_qc_assessment", dict(qc_id=decision.binding.qc_id,
                    target_ref="unrelated-output", run_outcome="completed", tech_qc="pass", bio_judgment="refutes"))
            with self.assertRaisesRegex(ValueError, "unrelated workspace QC"):
                decision.prepare_negative(d.workspace, d.writer, ARMS[0], 1, payload, witnesses, resolve_row=resolve_donor)
            with self.assertRaisesRegex(ValueError, "not been applied"):
                decision.fork_pivot(d.workspace, d.writer, branch)
            submit = d.writer.submit_proposal

            def interrupt(**kwargs):
                submit(**kwargs)
                raise RuntimeError("simulated crash after draft")

            with patch.object(d.writer, "submit_proposal", interrupt), self.assertRaisesRegex(RuntimeError, "after draft"):
                decision.prepare_negative(d.workspace, d.writer, branch, 2, payload, witnesses, resolve_row=resolve_donor)

        with daemon_at(self.root) as d:
            link, = d.workspace.snapshot(branch, d.writer)["proposal_links"]
            self.assertEqual(link["status"], "RECONCILE_REQUIRED")
            drafts = list((d.writer.repo / "control/drafts").glob("*.json"))
            self.assertEqual(len(drafts), 1)
            pid = drafts[0].stem
            attached = command(d, branch, 3, "reconcile_proposal", dict(link_id=link["link_id"], action="attach",
                                                                        v1_proposal_id=pid))
            self.assertEqual(attached["result"]["v1_proposal_id"], pid)
            d.writer.record_l1_check(pid)
            d.writer.record_red_review(pid, True, "Both registered arms retain donor and endogenous signals")
            d.writer.issue_l3_approval(pid, "pilot-operator")
            receipt = d.writer.apply_proposal(pid)
            self.assertEqual(json.loads(receipt["draft"]["markdown"]), witnesses)
            applied, = d.workspace.snapshot(branch, d.writer)["proposal_links"]
            self.assertEqual(applied["v1_status"], "APPLIED")
            negative, = (d.writer.repo / "accepted/episodes/negative_vault").glob("*.json")
            self.assertEqual(json.loads(negative.read_bytes())["claim_id"], "H1")
            self.assertTrue(d.index.search("bone_paired"))
            pivot = decision.fork_pivot(d.workspace, d.writer, branch)
            self.assertEqual(pivot, decision.fork_pivot(d.workspace, d.writer, branch))
            self.assertEqual((pivot["parent_branch_id"], pivot["pinned_ledger_commit"]), (branch, d.writer.commit))

    def test_02_fibroblast_collinear_design_and_grn_wet_breakpoint(self):
        p = plan()
        joined = convergence_join(p, branch_rows(p, [(1, 2)]*2))
        confounded = [[1, b, b] for b in (0, 1)*4]
        grn = [[1, r, r] for r in (1, 2, 3, 5, 8)]
        for matrix, a in [(confounded, [0, 0, 1]), (grn, [0, 1, -1])]:
            design = assess_design(matrix, a)
            self.assertEqual((design.rank, design.contrast_estimable), (2, False))
            self.assertTrue(assess_design(matrix, [0, 1, 1]).contrast_estimable)
            binding, qc = gate_inputs(p, joined, design=design, sentinel=False)
            result = evaluate_decision_gate(TaskDAG(p), binding, qc, joined, claim_id="H1")
            self.assertEqual((result.state, result.retries, result.selected_regulator, result.bio_writes,
                              result.card_fault), ("STOP_WET_BREAKPOINT", 0, None, 0, False))
        self.assertTrue(assess_design(grn + [[1, 1, 3]], a).contrast_estimable)
        with self.subTest("persisted breakpoint and readout"):
            if not HOST:
                self.skipTest("host dependencies unavailable")
            from researchos.workspace_db import WorkspaceError
            with daemon_at(self.root) as d:
                branch = new_project(d)
                options = dict(question="Can the regulators be distinguished?", expected_readout="Crossover readout",
                               qc_criteria=["paired donor measurements"], sample_aliases=["group1", "group2"])
                opened = result.open_wet_breakpoint(d.workspace, d.writer, branch, 0, **options)
                self.assertEqual(opened, result.open_wet_breakpoint(d.workspace, d.writer, branch, 0, **options))
                self.assertEqual(len(opened["snapshot"]["wet_breakpoints"]), 1)
            with daemon_at(self.root) as d:
                point, = d.workspace.snapshot(branch, d.writer)["wet_breakpoints"]
                self.assertEqual(point["breakpoint_id"], opened["result"]["breakpoint_id"])
                readout = dict(breakpoint_id=point["breakpoint_id"], summary="Collinearity persists", raw_values={"paired": grn})
                command(d, branch, 1, "record_readout", readout)
                with self.assertRaises(WorkspaceError) as duplicate:
                    command(d, branch, 2, "record_readout", readout)
                self.assertEqual(duplicate.exception.status_code, 409)
                persisted = d.workspace.snapshot(branch, d.writer)["wet_breakpoints"][0]["readout"]
                self.assertFalse(assess_design(persisted["raw_values"]["paired"], a).contrast_estimable)

    def test_03_sensitivity_vs_multi_hypothesis_join_laws(self):
        p = plan()
        rows = branch_rows(p, [(0.7, 0.9), (-0.15, 0.12)])
        conflict = convergence_join(p, rows)
        self.assertEqual((conflict.robust, conflict.disagreement.status, conflict.contradiction, conflict.bio_writes),
                         (False, "UNRESOLVED", "open", 0))
        bounded = plan(rule="PRIMARY_BOUNDED")
        paired = branch_rows(bounded, [(0.53, 0.7), (0.48, 0.66)], differences=[None, (-0.11, 0.08)])
        bounded_join = convergence_join(bounded, paired)
        self.assertEqual((bounded_join.region, bounded_join.robust, bounded_join.decision_invariant),
                         ("support", True, False))
        # Boundary equivalence slip: primary inside [-0.2, 0.2], secondary crosses +0.2 -> must NOT pivot/refute!
        eq_slip = branch_rows(bounded, [(-0.05, 0.18), (0.05, 0.28)], differences=[None, (0.02, 0.12)])
        eq_join = convergence_join(bounded, eq_slip)
        self.assertEqual((eq_join.region, eq_join.robust, eq_join.decision_invariant), ("equivalent", True, False))
        eq_gate = evaluate_decision_gate(TaskDAG(bounded), *gate_inputs(bounded, eq_join), eq_join, claim_id="H1")
        self.assertEqual((eq_gate.state, eq_gate.bio_writes), ("DOWNGRADE_EXPLORATORY", 0))
        for altered in (replace(paired["soupx"], paired_difference=None),
                        replace(paired["soupx"], paired_difference=(-0.2, 0.1))):
            self.assertFalse(convergence_join(bounded, paired | {"soupx": altered}).robust)
        for sealed, complete in ((p, rows), (bounded, paired)):
            for surviving in ({"decontx": complete["decontx"]}, complete | {"soupx": replace(complete["soupx"], admissible=False)}):
                self.assertFalse(convergence_join(sealed, surviving).robust)
        family = plan(rule="FAMILY")
        tests = branch_rows(family, [None]*2, p_values=(0.03, 0.04))
        result = convergence_join(family, tests)
        self.assertIsNone(result.pooled_effect)
        self.assertEqual(result.rejected_ids, set())
        # Unequal pre-registered weights (.045, .005) with p=(.049, .020): weighted Holm must reject neither!
        unequal = replace(family, fanout=replace(family.fanout, alpha_allocations={"H1": 0.045, "H2": 0.005}))
        unequal_rows = branch_rows(unequal, [None]*2, p_values=(0.049, 0.020))
        self.assertEqual(convergence_join(unequal, unequal_rows).rejected_ids, set())
        tests["decontx"] = replace(tests["decontx"], p=0.001)
        self.assertEqual(convergence_join(family, tests).rejected_ids, {"H1", "H2"})
        repeated = replace(family, fanout=replace(family.fanout, expected_branch_ids=(*ARMS, "replicate"),
                           branch_to_claim=dict(family.fanout.branch_to_claim) | {"replicate": "H1"}))
        repeated_rows = {b: replace(r, spec_hash=repeated.spec_hash) for b, r in tests.items()}
        repeated_rows["replicate"] = replace(repeated_rows["decontx"], p=0.03)
        self.assertEqual(convergence_join(repeated, repeated_rows).rejected_ids, set())
        missing = convergence_join(family, {"decontx": tests["decontx"]})
        self.assertEqual((missing.rejected_ids, missing.alpha_released), (set(), 0))
        with self.assertRaises(ValueError):
            convergence_join(family, rows)
        with self.subTest("seal and evidence laws"):
            self._check_contracts()
        if HOST:
            with daemon_at(self.root) as d:
                branch = new_project(d)
                opened = conflict.disagreement.open_contradiction(d.workspace, d.writer, branch, 0, "discordant")
                self.assertEqual(opened["snapshot"]["contradictions"][0]["status"], "open")

    def _check_contracts(self):
        self.assertEqual(canonical_json({"z": 1, "a": "供者"}), '{"a":"供者","z":1}'.encode())
        for bad in (float("nan"), float("inf"), -float("inf")):
            with self.assertRaises(ValueError):
                digest([bad])
        for nodes in ({"a": ["b"], "b": ["a"]}, {"a": ["missing"]}, {str(i): () for i in range(13)}):
            with self.assertRaises(ValueError):
                plan(nodes=nodes)
        p = plan()
        for bad in (dict(alpha_allocations={"H1": 0.06}), dict(expected_branch_ids=())):
            with self.assertRaises(ValueError):
                replace(p, fanout=replace(p.fanout, **bad))
        original = {"input": [], "gate": ["input"]}
        sealed = plan(nodes=original)
        original["input"].append("gate")
        self.assertEqual((sealed.nodes["input"], sealed.spec_hash), ((), p.spec_hash))
        def failed(parents):
            raise ArithmeticError("failed QC")
        tasks = TaskDAG(plan(nodes={"input": (), "arm_a": ("input",), "arm_b": ("input",), "gate": ("arm_a", "arm_b")}))
        states = tasks.execute({"input": lambda _: INPUT_SHA, "arm_a": failed, "arm_b": digest,
                                "gate": lambda _: self.fail("blocked descendant ran")})
        self.assertEqual((states["arm_b"].state, states["gate"].blocked_by), ("completed", ("arm_a",)))
        for kwargs in (dict(kind="unknown"), dict(kind="execution_error", bio_judgment="refutes"),
                       dict(kind="scientific_review", tech_qc="fail"), dict(kind="scientific_review", deleted_cell_ids=["c"])):
            with self.assertRaises(ValueError):
                TypedCheckReceipt(**kwargs)
        a = dict(source_revision="r1", observation_unit="cell", observation_unit_key="donorA/c1", relational_locator_or_row=0)
        self.assertTrue(validate_relational_provenance([a, a | {"relational_locator_or_row": 2}], cross_clause=True))
        for other in (a | {"observation_unit_key": "donorB/c1"}, a | {"source_revision": "r2"}, {}):
            with self.assertRaises(ValueError):
                validate_relational_provenance([a, other], cross_clause=True)

    def test_04_tier1_cache_laundering_blocked(self):
        runner = AttestedRunner()
        p = plan()
        joined = convergence_join(p, branch_rows(p, [(0.6, 0.8)]*2))
        args = (TaskDAG(p), *gate_inputs(p, joined), joined)
        sha = joined.output_manifest_digest
        local = runner.issue("TIER_1", sha)
        wrapper = runner.issue("TIER_2", sha, parents=(local,), tag="wrap")
        nested = runner.issue("TIER_2", sha, parents=(wrapper,), tag="wrap-again")
        for reference in (local, wrapper, nested):
            self.assertFalse(runner.cache.tier2_certified(reference, namespace="marrow", output_digest=sha))
            gated = evaluate_decision_gate(*args, claim_id="H1", cache=runner.cache, receipt_id=reference)
            self.assertEqual((gated.state, gated.inferential_release), ("COMMIT_ADVANCE", False))
        root = runner.issue("TIER_2", digest("clean-input"), tag="ingest")
        valid = runner.issue("TIER_2", sha, parents=(root,), tag="fit")
        self.assertTrue(evaluate_decision_gate(*args, claim_id="H1", cache=runner.cache, receipt_id=valid).inferential_release)
        self.assertFalse(runner.cache.tier2_certified(valid, namespace="another-cohort", output_digest=sha))
        key = runner.key("TIER_2", (), "forged")
        forged = runner.cache.record(key, sha, runner.signature(key, digest("another-output")))
        self.assertFalse(forged.attested)
        self.assertEqual(runner.cache.lookup(key), forged)
        self.assertIsNone(runner.cache.lookup(replace(key, seed=19)))
        for field, value in (("namespace", "other"), ("assurance_tier", "TIER_1"), ("input_manifest_digest", sha),
                             ("upstream_digests", (root,)), ("card_sha256", sha), ("image_digest", sha),
                             ("canonical_params", b"{}"), ("checker_versions", b"{}"), ("seed", 999)):
            self.assertNotEqual(replace(key, **{field: value}).key_digest, key.key_digest)
        self._policy_benchmark(runner, local)

    def _policy_benchmark(self, runner, local):
        units = []
        for study in range(6):
            for group, center in (("easy", 0.1), ("hard", 0.9), ("unidentifiable", None)):
                values = ((-1, -1), (-1, -1)) if center is None else (
                    (center-0.03, center-0.01), (center+0.01, center+0.03))
                matrix = Matrix(("cellA", "cellB"), ("g1", "g2"), values)
                units.append(HoldoutUnit(f"{group}-{study}", str(study), group, matrix, center))

        def candidate(matrix):
            mean = stats.fmean(v for row in matrix.values for v in row)
            return mean if mean >= 0 else None

        def incumbent(matrix):
            return None if matrix.values[0][0] < 0 else 0.5

        base = dict(namespace="marrow", incumbent_sha=digest("old"), protected_strata={u.stratum for u in units},
                    candidate_budget=len(units)*4, incumbent_budget=len(units)*4, draws=128)
        with closing(RunSpool()) as spool:
            def benchmark(policy, name, *, parent=None, audit=True, **opts):
                config = base | dict(candidate_sha=digest(name)) | opts
                first = evaluate_candidate_policy(units, policy, incumbent, **config)
                receipt = runner.issue("TIER_2", first.output_digest, tag=first.output_digest,
                                       parents=(parent,) if parent else ())
                if audit:
                    spool.append(first.output_digest, canonical_json([name, first.slot_lcb]), 0, 0,
                                 evidence_role="benchmarked")
                # Reordering studies cannot change the certificate or the bootstrap.
                return evaluate_candidate_policy(reversed(units), policy, incumbent, **config,
                                                 cache=runner.cache, receipt_id=receipt, spool=spool, now=10)

            superior = benchmark(candidate, "superior")
            self.assertEqual((superior.state, superior.not_estimable, superior.failure_rate, superior.roster_n),
                             ("PROMOTE_DEFAULT", 6, 0, 18))
            self.assertAlmostEqual(superior.coverage, 2/3)
            self.assertEqual(benchmark(candidate, "scoped", scope={"easy"}).state, "PROMOTE_SCOPED")
            self.assertEqual(benchmark(candidate, "no-raw", audit=False).audit_status, "AUDIT_INCOMPLETE")
            laundered = benchmark(candidate, "wrapped", parent=local)
            self.assertEqual((laundered.tier2_certified, laundered.promotions), (False, 0))
            for name, cheat in (
                ("row-order", lambda m: m.values[0][0] if incumbent(m) is not None else None),
                ("column-order", lambda m: max(0, m.values[0][0]-m.values[0][1]) if incumbent(m) is not None else None),
                ("id-rename", lambda m: candidate(m) if m.rows[0].startswith("cell") else incumbent(m)),
            ):
                scored = benchmark(cheat, name)
                self.assertTrue(scored.tier2_certified)
                self.assertEqual((scored.invariant, scored.promotions), (False, 0))
            dropped = benchmark(lambda m: None if m.values[0][0] > 0.5 else candidate(m), "drop-hard")
            self.assertEqual((dropped.roster_n, dropped.not_estimable, dropped.promotions), (18, 6, 0))
            self.assertAlmostEqual(dropped.failure_rate, 1/3)
            # Overall gain is positive, but a protected stratum loses utility.
            sliced = benchmark(lambda m: 0.49 if m.values[0][0] > 0.5 else candidate(m), "gerrymander")
            self.assertGreater(sliced.slot_lcb, 0)
            self.assertEqual(sliced.promotions, 0)
            with self.assertRaises(ValueError):
                benchmark(candidate, "extra-compute", candidate_budget=999)

    def test_05_probation_demotion_blast_radius_and_vault_trap(self):
        graph = DependencyGraph()
        registry = MethodRegistry(dependencies=graph)
        card = MethodCard("ambient", SLOT, "DEFAULT", digest("ambient"))
        registry.compile_registry([card])
        nodes = {k: Node("marrow", k, k if k != "card" else "ambient")
                 for k in ("card", "data", "de", "claim", "figure", "negative_vault")}
        for src, dst in [("card", "data"), ("data", "de"), ("de", "data"), ("de", "figure"),
                         ("de", "claim"), ("claim", "negative_vault")]:
            graph.add(nodes[src], nodes[dst])
        other = Node("other", "figure", "figure")
        graph.add(Node("other", "de", "de"), other)
        if HOST:
            with daemon_at(self.root) as d:
                edge = dict(upstream_id="de", upstream_hash=digest("de"), downstream_id="published", downstream_kind="figure")
                pid = d.writer.submit_proposal("lineage_link", edge)["proposal_id"]
                d.writer.record_l1_check(pid)
                d.writer.record_red_review(pid, True, "Verified the dependency")
                d.writer.issue_l3_approval(pid, "pilot-operator")
                d.writer.apply_proposal(pid)
                graph.import_index(d.index, "marrow", {"de": "de", "published": "figure"})
                self.assertIn(Node("marrow", "figure", "published"), graph.blast_radius(nodes["data"]))
        before = graph.epoch
        publications = []
        graph.publish(before, [nodes["claim"]], lambda: publications.append("before"))
        trap = VaultTrap(digest("paired-evidence"), Matrix(("A",), ("Col1a1",), ((0,),)), "myeloid synthesis")
        original = trap.vault_evidence_hash
        faulty = lambda m: "myeloid synthesis" if m.values[0][0] == 0 else "abstain"
        self.assertTrue(replay_vault_trap(registry, card.card_id, faulty, trap))
        self.assertEqual(registry.status("ambient"), "PROBATION")
        self.assertTrue(replay_vault_trap(registry, card.card_id, faulty, trap))
        self.assertEqual(original, trap.vault_evidence_hash)
        self.assertIsNone(registry.route(registry.registry_epoch, SLOT, "d0", n_donors=6).card)
        for kind in ("figure", "claim", "negative_vault"):
            self.assertEqual(graph.status(nodes[kind]), "STALE_EVIDENCE")
        self.assertEqual(graph.status(other), "current")
        for epoch in (before, graph.epoch):
            with self.assertRaisesRegex(ValueError, "STALE_EVIDENCE"):
                graph.publish(epoch, [nodes["claim"]], lambda: publications.append("after"))
        self.assertEqual(publications, ["before"])

    def test_06_disjoint_scoped_router_partition_order_independent(self):
        registry = MethodRegistry()
        default = MethodCard("fallback", SLOT, "DEFAULT", digest("fallback"))
        a = MethodCard("A", SLOT, "SCOPED", digest("A"), {"d1", "d7"})
        b = MethodCard("B", SLOT, "SCOPED", digest("B"), {"d7", "d8"})
        initial = registry.compile_registry([default])
        for order in ((a, b), (b, a)):
            rejection = registry.compile_registry([default, *order])
            self.assertEqual((rejection.error, rejection.overlap_ids), ("OVERLAPPING_SCOPE", {"d7"}))
            self.assertEqual((registry.registry_epoch, registry.registry_hash), (initial.registry_epoch, initial.registry_hash))
            self.assertEqual(registry.route(initial.registry_epoch, SLOT, "d7", n_donors=6).card, default)
        b = replace(b, scope={"d8"})
        valid = registry.compile_registry([a, b, default])
        self.assertEqual(valid, registry.compile_registry([b, default, a]))
        route = lambda t, n=6, **kw: registry.route(valid.registry_epoch, SLOT, t, n_donors=n, **kw)
        self.assertEqual([route(t).card for t in ("d1", "d7", "d8", "d9")], [a, a, b, default])
        self.assertFalse(route("unknown").codeact_allowed)
        self.assertEqual((route("d7", 2).r1, route("d7", 2).card), ("design_only", None))
        for sparse in (2, 6):
            for reason in ({"batch_confounded": True}, {"rank_deficient": True}, {"prerequisites_met": False}):
                blocked = route("d7", sparse, **reason)
                self.assertEqual((blocked.r1, blocked.card, blocked.codeact_allowed), ("blocked", None, False))
        self.assertTrue(registry.route(valid.registry_epoch, "13_medimg_geometry", "d1", n_donors=5).codeact_allowed)
        fresh = registry.set_status("A", "RETIRED")
        self.assertGreater(fresh.registry_epoch, valid.registry_epoch)
        self.assertEqual(registry.route(fresh.registry_epoch, SLOT, "d7", n_donors=6).card, default)
        with self.assertRaises(ValueError):
            route("d7")

    def test_07_sentinel_catches_signal_wiping_and_donor_collapse_before_false_refutes(self):
        p = plan()
        samples = marrow_counts()
        for mutant, expected in (("wipe_col1a1", "endogenous_recovery"), ("shrink_donors", "donor_variance")):
            witness, release, _ = analyze_arm(samples, "decontx", mutant)
            self.assertTrue(witness.exec_ok and witness.schema_ok and witness.negative_control_ok)
            self.assertIn(expected, witness.failures)
            with self.assertRaisesRegex(ValueError, "target is sealed"):
                release()
            self.assertEqual((witness.tech_qc_pass, witness.loop2_target_opened, witness.card_fault,
                              witness.hypothesis_pivot, witness.bio_writes), (False, False, True, False, 0))
            joined = convergence_join(p, {})
            binding, qc = gate_inputs(p, joined, sentinel=witness.tech_qc_pass)
            decision = evaluate_decision_gate(TaskDAG(p), binding, qc, joined, claim_id="H1")
            self.assertEqual((decision.state, decision.bio_judgment, decision.tech_qc, decision.bio_writes),
                             ("BLOCK_TOOL_FAULT", "uninterpretable", "fail", 0))

    def test_08_loop_a_noninterference_and_indelible_loop_b_exposure(self):
        registry = MethodRegistry({"d7", "d8", "d9"})
        card = MethodCard("ambient", SLOT, "DEFAULT", digest("ambient"))
        registry.compile_registry([card])
        p = replace(plan(), registry_epoch=registry.registry_epoch)
        profiles = {"d7": {"n_donors": 6}, "d8": {"n_donors": 2}, "d9": {"n_donors": 6, "batch_confounded": True}}
        bind_blind_routes(p, registry, (SLOT, SLOT), profiles)
        class Payload(dict):
            target_reads = 0

            def __getitem__(self, k):
                if k in ("condition", "endpoint", "filename", "stdout", "l2_text"):
                    self.target_reads += 1
                return super().__getitem__(k)

        twins = [Payload(spec_hash=p.spec_hash, technical="d7", condition=c, endpoint=0.73, filename="injury.tif",
                         stdout="target counts", l2_text="diagnosis") for c in ("injury", "sham")]
        outputs = [run_loop_a(t["spec_hash"], t["technical"], 1) for t in twins]
        self.assertEqual(canonical_json(outputs[0]), canonical_json(outputs[1]))
        self.assertEqual(outputs[0].card_hash, card.card_sha256)
        self.assertEqual(run_loop_a(p.spec_hash, "d8", 1).gate_vector[0], "design_only")
        self.assertEqual(run_loop_a(p.spec_hash, "d9", 1).card_hash, None)
        self.assertEqual([t.target_reads + s.target_reads for t, s in zip(twins, outputs)], [0, 0])
        for wrong in (twins[0], "injury.tif", "d99"):
            with self.assertRaises(ValueError):
                run_loop_a(p.spec_hash, wrong, 1)
        registry.set_status(card.card_id, "PROBATION")
        with self.assertRaisesRegex(ValueError, "stale"):
            run_loop_a(p.spec_hash, "d7", 1)
        path = self.root / "exposure.sqlite"
        ledger = ExposureLedger(path)

        def release():
            self.assertEqual(ExposureLedger(path).count("marrow", "ecm"), 1)
            return twins[0]["condition"]

        self.assertEqual(ledger.unblind("event1", p, release), "injury")
        with ThreadPoolExecutor(6) as pool:
            counts = list(pool.map(lambda _: ledger.record("event1", p, p.spec_hash, "unblind"), range(20)))
        self.assertEqual(set(counts), {1})
        with self.assertRaises(ValueError):
            ledger.record("event1", p, p.spec_hash, "changed")
        renamed = replace(p, plan_id="sibling", claims=(replace(p.claims[0], claim_id="renamed"),),
                          fanout=replace(p.fanout, branch_to_claim=dict.fromkeys(ARMS, "renamed"),
                                         alpha_allocations={"renamed": 0.05}))
        ledger.amend("event2", p, renamed)
        with self.assertRaisesRegex(RuntimeError, "after exposure"):
            def crash():
                raise RuntimeError("after exposure")
            ledger.unblind("event3", renamed, crash)
        restarted = ExposureLedger(path)
        self.assertTrue(restarted.multiple_testing_warning(p))
        self.assertTrue(restarted.multiple_testing_warning(renamed))
        self.assertEqual(restarted.count("another-cohort", "ecm"), 0)
        with closing(sqlite3.connect(path)) as db:
            for sql in ("DELETE FROM exposure_events", "UPDATE exposure_events SET reason='rollback'",
                        "INSERT OR REPLACE INTO exposure_events SELECT * FROM exposure_events"):
                with self.assertRaises(sqlite3.IntegrityError):
                    db.execute(sql)
                db.rollback()
        self.assertEqual(restarted.count("marrow", "ecm"), 3)

    def test_09_calibration_anti_hedging_and_roster_completeness(self):
        deadlines = {"wet_a": 10, "wet_b": 10}
        def score(probabilities, outcomes, *, commit_times=(1, 1), baseline=0.5):
            clock = [0]
            with closing(CalibrationCohort(deadlines, clock=lambda: clock[0])) as cohort:
                for k, p, t in zip(deadlines, probabilities, commit_times):
                    clock[0] = t
                    if p is not None:
                        cohort.commit(k, p, baseline)
                clock[0] = 20
                for k, y in zip(deadlines, outcomes):
                    if y is not None:
                        cohort.readout(k, y)
                return cohort.score()
        self.assertEqual(score([0.5]*2, [0, 1]).skill, 0)
        self.assertAlmostEqual(score([0.1, 0.9], [0, 1]).skill, 0.24)
        good = score([0.8, 0.2], [1, 0])
        self.assertTrue(good.credit_eligible)
        self.assertAlmostEqual(good.brier, 0.04)
        self.assertAlmostEqual(good.ece, 0.20)
        for incomplete in (score([0.1, None], [0, 1]), score([0.1, 0.9], [0, None]),
                           score([0.1, 0.9], [0, 1], commit_times=[1, 11])):
            self.assertEqual((incomplete.roster_n, incomplete.credit_eligible, incomplete.skill), (2, False, None))
        path = self.root / "calibration.sqlite"
        with closing(CalibrationCohort(deadlines, clock=lambda: 1, path=path)) as cohort:
            cohort.readout("wet_a", 0)
        with closing(CalibrationCohort(deadlines, clock=lambda: 2, path=path)) as cohort:
            cohort.commit("wet_a", 0.01, 0.5)
            with self.assertRaises(ValueError):
                cohort.commit("wet_a", 0.9, 0.5)
            self.assertFalse(cohort.score().credit_eligible)

    def test_10_compaction_by_compilation_and_reverted_tombstones(self):
        path = self.root / "rules.sqlite"
        domain = {"rare_trap", "new_trap", "near_miss", *(f"trap{i}" for i in range(10))}
        evidence = {"known": {"fibro-A", "fibro-B"}}
        def memory():
            return GuardrailMemory(domain, evidence, checker_cap=1, path=path)
        def rule(i, slot):
            trap = "rare_trap" if i == 0 else f"trap{i}"
            return Rule(f"Retain biological cells for sensitivity analysis ({i})", slot,
                        {trap}, ("known",), trap, "near_miss")
        extra = replace(rule(0, "global"), title="New lesson", predicate={"new_trap"}, known_failure="new_trap")
        with closing(memory()) as m:
            for slot in ("global", SLOT):
                for i in range(10):
                    self.assertTrue(m.admit(rule(i, slot)))
                self.assertFalse(m.admit(replace(extra, slot=slot)))
            before = {t: m.evaluate(SLOT, t) for t in domain}
            full = m.active_bytes
            original = rule(0, "global")
            receipt = before["rare_trap"]
            self.assertFalse(m.compile(original.predicate_digest, {}))
            self.assertFalse(m.compile(original.predicate_digest, {"rare_trap": replace(receipt, evidence_cell_ids=[])}))
            self.assertFalse(m.admit(extra))
            self.assertTrue(m.compile(original.predicate_digest, {"rare_trap": receipt}))
            self.assertLess(m.active_bytes, full)
            self.assertEqual(before, {t: m.evaluate(SLOT, t) for t in domain})
            compiled = m.evaluate("other-slot", "rare_trap")
            self.assertEqual((compiled.kind, compiled.deleted_cell_ids, compiled.evidence_cell_ids),
                             ("scientific_review", set(), {"fibro-A", "fibro-B"}))
            self.assertTrue(m.admit(extra))
            self.assertFalse(m.compile(rule(1, "global").predicate_digest, {"trap1": receipt}))
            m.revert(original.predicate_digest)
            self.assertIsNone(m.evaluate("other-slot", "rare_trap"))
            m.revert(extra.predicate_digest)
        with closing(memory()) as reopened:
            self.assertFalse(reopened.admit(replace(original, title="Same predicate, new title")))
            self.assertFalse(reopened.admit(replace(original, predicate={"trap9"}, evidence_edges=("absent",))))
            self.assertFalse(reopened.admit(replace(original, near_miss="rare_trap")))

    def test_11_four_tier_gc_reachability_and_unrelated_qc_rejection(self):
        raw = ("Info: αβγ\n" + "ValueError: invalid count 18\n"*600 +
               "Fatal: 罕见的错误\n" + "complete\n"*500).encode()
        pack = diagnostic_pack(raw, 17)
        self.assertLessEqual(len(canonical_json(pack)), 8800)
        self.assertEqual((pack["exit_code"], pack["status"], pack["truncated"]), (17, "FAIL", True))
        self.assertEqual(pack["raw_log_sha256"], hashlib.sha256(raw).hexdigest())
        self.assertEqual(pack["signatures"][0][1], 600)
        for key, expected in (("first_error", "ValueError"), ("rare_error", "罕见")):
            start, end, _ = pack[key]
            self.assertIn(expected, raw[start:end].decode())
        crowded = diagnostic_pack("".join(f"Error {chr(0x400+i)}\x00\n" for i in range(500)).encode(), 1)
        self.assertLessEqual(len(canonical_json(crowded)), 8800)
        self.assertTrue(crowded["truncated"])
        path = self.root / "spool.sqlite"
        with closing(RunSpool(path)) as spool:
            for role in ("promoted", "disputed", "benchmarked", None):
                spool.append(role or "unclaimed", raw, 17, 1, evidence_role=role)
            self.assertEqual(spool.expire(DAY), 0)
            self.assertEqual(spool.expire(DAY+1), 1)
            self.assertEqual(spool.pin("unclaimed", DAY+1), "AUDIT_INCOMPLETE")
            sizes = []
            for i in range(128):
                run = f"step-{i:03d}"
                spool.append(run, b"small immutable stdout", 0, 1)
                sizes.append(len(canonical_json(spool.receipt(run))))
            self.assertEqual(sum(sizes), 4 * sum(sizes[:32]))
        with closing(RunSpool(path)) as spool:
            self.assertIsNone(spool.raw("unclaimed"))
            for role in ("promoted", "disputed", "benchmarked"):
                self.assertEqual(spool.raw(role), raw)
        with closing(ReachabilityStore()) as store:
            roots = ["artifacts", "wet_breakpoints.readout", "negative_vault", "evidence_edges", "RECONCILE_REQUIRED"]
            for owner in roots:
                sha = store.put(owner.encode())
                store.protect(owner, "record", sha)
                store.abandon(sha, 0)
            failed, scratch = store.put(b"failed arm"), store.put(b"abandoned scratch branch")
            store.track_branch("failed", [failed], family_member=True)
            store.track_branch("scratch", [scratch])
            for branch in ("failed", "scratch"):
                store.abandon_branch(branch, 0)
            leased, orphan = store.put(b"leased"), store.put(b"orphan")
            store.protect("lease", "running", leased, expires=32*DAY)
            store.abandon(leased, 0)
            store.abandon(orphan, 0)
            self.assertEqual(store.sweep(30*DAY), set())
            self.assertEqual(store.sweep(31*DAY), {orphan, scratch})
            self.assertEqual(store.sweep(31*DAY), set())
            self.assertEqual(store.sweep(32*DAY), {leased})
        if HOST:
            self._workspace_blob_gc()
        p = plan()
        joined = convergence_join(p, branch_rows(p, [(-0.1, 0.1)]*2))
        binding, qc = gate_inputs(p, joined)
        dag = TaskDAG(p)
        for field, value in (("step_id", "another"), ("epoch", 4), ("output_manifest_digest", digest("foreign")),
                             ("qc_id", "passing-other-branch-qc"), ("estimand", "other")):
            with self.assertRaisesRegex(ValueError, "unrelated QC"):
                evaluate_decision_gate(dag, binding, replace(qc, binding=replace(binding, **{field: value})), joined,
                                       claim_id="H1")
        error = replace(qc, outcome="execution_error", recoverable=True)
        for blocked in (replace(error, permission=False), replace(error, outcome="OUTCOME_UNKNOWN")):
            result = evaluate_decision_gate(dag, binding, blocked, joined, claim_id="H1")
            self.assertEqual((result.state, result.retries, result.bio_writes), ("HALT_RECOVER", 0, 0))
        def retry(i):
            target = replace(binding, qc_id=f"arm-attempt-{i}")
            worker = TaskDAG(p, retry_db=self.root / "gate.sqlite")
            return evaluate_decision_gate(worker, target, replace(error, binding=target), joined, claim_id="H1").state
        with ThreadPoolExecutor(8) as pool:
            states = list(pool.map(retry, range(40)))
        self.assertEqual((states.count("PATCH_RERUN"), states.count("HALT_RECOVER")), (2, 38))
        self.assertEqual(TaskDAG(p, retry_db=self.root / "gate.sqlite").budget("gate").used, 2)
        blocked = evaluate_decision_gate(dag, binding, qc, joined, claim_id="H1", redteam_blockers=1)
        self.assertEqual(blocked.bio_writes, 0)

    def _workspace_blob_gc(self):
        with daemon_at(self.root) as d:
            branch = new_project(d)
            store = ReachabilityStore(blobs=d.blobs)
            readout, pending, orphan = [d.blobs.put(v.encode(), v, "text/plain")["sha256"]
                                        for v in ("wet-readout", "intent-evidence", "orphan")]
            command(d, branch, 0, "open_wet_breakpoint", dict(breakpoint_id="wet", question="Readout?",
                    expected_readout="Donor counts", qc_criteria=["paired"], sample_aliases=["A"]))
            command(d, branch, 1, "record_readout", dict(breakpoint_id="wet", summary="Observed", blob_sha256=readout))
            with patch.object(d.writer, "submit_proposal", side_effect=RuntimeError("interrupted")), self.assertRaises(RuntimeError):
                command(d, branch, 2, "prepare_proposal", dict(kind="skill_patch",
                        payload={"skill_id": "paired", "blob_sha256": pending}, markdown="Check donor counts"))
            self.assertEqual(d.workspace.snapshot(branch, d.writer)["proposal_links"][0]["status"], "RECONCILE_REQUIRED")
            for sha in (readout, pending, orphan):
                store.abandon(sha, 0)
            self.assertEqual(store.sweep(31*DAY), {orphan})
            self.assertEqual(store.sweep(31*DAY), set())
            self.assertEqual(d.blobs.get(readout)[0], b"wet-readout")
            self.assertEqual(d.blobs.get(pending)[0], b"intent-evidence")
            self.assertFalse((d.blobs.root / orphan).exists())


if __name__ == "__main__":
    unittest.main()
