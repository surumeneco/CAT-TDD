#!/usr/bin/env python3
"""Confirmed CAT test-suite sync, separate from TDD Red and Queue."""

from __future__ import annotations
import argparse
import fnmatch
import json
import subprocess
import sys
from pathlib import Path
import cat_compile_v2 as compiler
from catlib import decimal_integer
import cat_flow
from cat_suite_manifest import (
    execution_result,
    checked_path, create_plan, digest, encoded, atomic_write,
    synchronize, verify_plan,
)

class Blocked(ValueError):
    pass

def source_paths(work_path, work):
    cat_flow.require_test_preparation_finished(work_path,work)
    route = cat_flow.route(work, "suite-plan")
    if cat_flow.infer_flow(work) != "spec-test-sync" or route["status"] != "ready":
        raise Blocked("confirmed spec-test-sync Work is not ready")
    config = work.get("compilation")
    if not config or config.get("allow_draft"):
        raise Blocked("unsupported or unconfirmed compilation inputs")
    for kind in ("process-closure", "model-conformance"):
        gate = cat_flow.conformance_evidence_status(work_path, work, kind)
        if gate["status"] != "passed":
            raise Blocked("prerequisite Gate " + kind + ": " + gate["status"])
    paths = {name: cat_flow.compilation_path(work_path, work, config, name, True)
             for name in ("process", "model", "vectors", "binding")}
    paths["domain_specs"] = cat_flow.compilation_paths(work_path, work, config, "domain_specs", "domain_spec", True)
    paths["common_rules"] = cat_flow.compilation_paths(work_path, work, config, "common_rules", "common_rule", True)
    paths["pis"] = cat_flow.compilation_pi_paths(work_path, work, config, True)
    paths["pi"] = paths["pis"][0]
    tces = cat_flow.compilation_tce_paths(work_path, work, config, True)
    domain = (cat_flow.compilation_path(work_path, work, config, "domain_rule", True)
              if config.get("domain_rule") else None)
    return paths, tces, domain


def render_suite(work_path, work, prefix):
    paths, tces, domain = source_paths(work_path, work)
    model = compiler.load(paths["process"], paths.get("pis") or [paths["pi"]],
                          tces, domain, False,
                          common_rules=paths.get("common_rules", []),
                          domain_specs=paths.get("domain_specs", []))
    # Test synchronization consumes the behavior model, not the results of
    # later domain implementation inspections or source-bound nonapplicability.
    obligations=[o for o in model.get("rule_obligations", [])
                 if o.get('verification_status')!='not-applicable'
                 and o.get('responsibility')!='domain-conformance']
    proofs=model.get("intrinsic_rule_proofs", [])
    if (model.get("unverified_rule_ids")
            or len(proofs)!=len(obligations)
            or {p["rule_id"] for p in proofs}!={o["id"] for o in obligations}):
        raise Blocked("normative Rule requires complete source-bound intrinsic proof before suite sync")
    if model.get("status") != "confirmed":
        raise Blocked("confirmed TestModel required")
    model_bytes = Path(paths["model"]).read_bytes()
    if compiler.is_markdown_model(paths["model"]):
        if model_bytes.decode("utf-8") != compiler.render_model_markdown(model):
            raise Blocked("stale TestModel Markdown")
    elif decimal_integer.loads(model_bytes) != model:
        raise Blocked("stale TestModel")
    vector_bytes = Path(paths["vectors"]).read_bytes()
    vectors = decimal_integer.loads(vector_bytes)
    if vectors != compiler.selection_vectors(model, "rule-witness/v1"):
        raise Blocked("vectors differ from canonical deterministic selection")
    if not vectors["cases"]:
        raise Blocked("no selected test vectors")
    binding, renderer, renderer_path = compiler.resolve_test_renderer(paths['binding'], technologies=work.get('technologies', []))
    rendered, desired, report_ids = {}, [], {}

    for vector in vectors["cases"]:
        identity = vector["id"]
        # Preserve the full vector carrier/selection metadata when narrowing to one case.
        subset = {**vectors, "cases": [vector]}
        case = compiler.expand_cases(model, subset)[0]
        data = compiler.render_selected_tests(model, subset, binding, renderer).encode("utf-8")
        name = prefix + renderer.suite_filename(binding, identity)
        if name in rendered:
            raise Blocked("generated test filename collision")
        rendered[name] = data
        report_id = renderer.suite_report_id(model, binding, identity)
        if not isinstance(report_id, str) or not report_id or report_id in report_ids.values():
            raise Blocked('generated report target identity collision or missing identity')
        report_ids[identity] = report_id
        desired.append({"test_id": identity, "model_ref": case["source_tce"],
                        "vector_ref": identity, "path": name,
                        "content_sha256": digest(data)})
    sources = [paths["process"], *(paths.get("pis") or [paths["pi"]]), *tces,
               *paths.get("common_rules", []), *paths.get("domain_specs", []),
               *([domain] if domain else [])]
    hashes = [digest(Path(name).read_bytes()) for name in sources]
    scripts = [Path(compiler.__file__),
               compiler.ROOT / "scripts/catlib/semantic_types.py",
               compiler.ROOT / "scripts/catlib/semantic_named_types.py",
               compiler.ROOT / "scripts/catlib/semantic_rules.py",
               compiler.ROOT / "scripts/catlib/semantic_observation_relation.py",
               compiler.ROOT / "scripts/catlib/semantic_intrinsic_rules.py",
               compiler.ROOT / "scripts/catlib/test_renderers.py",
               compiler.ROOT / "config/routing.json",
               renderer_path]
    inputs = {"source_sha256": digest(encoded(hashes)),
              "model_sha256": digest(model_bytes),
              "vectors_sha256": digest(vector_bytes),
              "selection_rule": vectors["selection_rule"],
              "renderer_version": "cat-v2:" + digest(b"".join(p.read_bytes() for p in scripts)),
              "binding_version": digest(Path(paths["binding"]).read_bytes())}
    return desired, rendered, inputs, report_ids


def repo_sha(root, expected):
    p = subprocess.run(['git', '-C', str(root), 'rev-parse', 'HEAD'], capture_output=True, text=True, timeout=15)
    if p.returncode or p.stdout.strip() != expected:
        raise Blocked('repository HEAD differs from pinned revision')


def run_tests(root, argv, timeout):
    if not isinstance(argv, list) or not argv or any(
            not isinstance(x, str) or not x for x in argv):
        raise Blocked("runner must be a nonempty argv list")
    try:
        result = subprocess.run(argv, cwd=root, text=True, capture_output=True,
                                timeout=timeout, check=False)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return {"status": "test-execution-not-run", "reason": str(exc)}
    return {"status": "test-execution-passed" if result.returncode == 0
            else "test-execution-failed", "exit_code": result.returncode,
            "stdout_tail": result.stdout[-2000:],
            "stderr_tail": result.stderr[-2000:]}



def run_declared_check(work_path, work, root, selected_ids, check_id, direct_outputs=(), *, summary=None):
    """Run a Work-declared JUnit check, not an arbitrary caller-supplied command."""
    check = next((item for item in work["checks"] if item["id"] == check_id), None)
    if not check or check["stage"] != "suite-run" or check["runner"] != "junit":
        raise Blocked("suite-run requires a declared JUnit check in Work")
    ids = check.get("test_ids", [])
    if len(ids) != len(set(ids)) or set(ids) != set(selected_ids):
        raise Blocked("declared JUnit test IDs differ from the generated suite")
    if not check["cwd"].startswith("@repo:"):
        raise Blocked("suite runner must execute in a declared target repository")
    declared_root = cat_flow.resolve_dir(work_path, work, check["cwd"])
    if declared_root.resolve(strict=True) != root.resolve(strict=True):
        raise Blocked("declared suite-run repository does not match pinned target")
    if direct_outputs:
        binding=cat_flow.read_json(cat_flow.compilation_path(work_path,work,work['compilation'],'binding',True))
        for output in direct_outputs:
            cat_flow.direct_callable_source(work_path,work,binding,output,check)
    if cat_flow.route(work, "suite-run")["status"] != "ready":
        raise Blocked("suite-run stage is not ready")
    executed = cat_flow.command_work(work_path, work, check_id, True, suite_summary=summary)
    return execution_result(executed, Path(executed['evidence']))


def execute(args):
    root = Path(args.repo).resolve(strict=True)
    if not root.is_dir() or not 1 <= args.timeout <= 3600:
        raise Blocked("invalid repo or timeout")
    repo_sha(root, args.repo_revision)
    work_path, work = cat_flow.work_file(args.work)
    declared = [
        record for record in work["repositories"]
        if cat_flow.resolve_dir(work_path, work, "@repo:" + record["name"]) == root
    ]
    if len(declared) != 1:
        raise Blocked("target repository must be uniquely declared by Work")
    desired, rendered, inputs, report_ids = render_suite(work_path, work, args.prefix)
    binding=cat_flow.read_json(cat_flow.compilation_path(work_path,work,work['compilation'],'binding',True))
    direct_outputs=[root/item["path"] for item in desired] if 'direct_callable' in binding else []
    for output in direct_outputs:
        cat_flow.direct_callable_source(work_path,work,binding,output)
    owned_paths = [item["path"] for item in desired]
    owned_paths += [args.manifest]
    if args.phase in ("run", "report"):
        owned_paths += [args.report_path]
    allowed = cat_flow.scope_patterns(root, declared[0].get("allowed_paths", []), owned_paths)
    if not allowed or any(not any(fnmatch.fnmatchcase(name, pattern)
                                   for pattern in allowed)
                          for name in owned_paths):
        raise Blocked("generated outputs outside declared Work allowed_paths")
    plan, prior = create_plan(root, args.manifest, args.prefix,
                              desired, rendered, inputs, args.repo_revision)
    if any(not any(fnmatch.fnmatchcase(row["path"], pattern) for pattern in allowed)
           for row in plan["entries"]):
        raise Blocked("Manifest includes files outside Work allowed_paths")
    if args.phase == "plan":
        return {"status": "blocked" if any(
            x["action"] == "blocked" for x in plan["entries"]) else "planned",
            "plan": plan}
    if args.phase == "sync":
        return synchronize(root, args.manifest, plan, prior, rendered)
    verified = verify_plan(plan, prior)
    if args.phase == "verify":
        return verified

    if not args.report_path.startswith(".cat-flow/evidence/"):
        raise Blocked("execution report must live under .cat-flow/evidence/")
    evidence_path = checked_path(root, args.report_path)
    if args.phase == "run":
        if not args.check_id:
            raise Blocked("run requires --check-id for a declared Work JUnit check")
        summary = {"path": args.report_path, "manifest": args.manifest,
                   "manifest_sha256": verified["manifest_sha256"],
                   "repo_revision": args.repo_revision, "vector_report_ids": report_ids}
        previous = cat_flow.prepare_suite_summary(work_path, work, root, args.check_id, summary)
        execution = run_declared_check(work_path, work, root, list(report_ids.values()),
                                       args.check_id, direct_outputs, summary=summary)
        # Revalidate the already rendered suite against current disk/manifest;
        # do not rerender all vectors merely to check freshness.
        repo_sha(root, args.repo_revision)
        live_paths, _, _ = source_paths(work_path, work)
        for key, field in (("model", "model_sha256"), ("vectors", "vectors_sha256"),
                           ("binding", "binding_version")):
            if digest(Path(live_paths[key]).read_bytes()) != inputs[field]:
                raise Blocked("suite input changed during execution: " + key)
        live_plan, live_manifest = create_plan(root, args.manifest, args.prefix,
                                               desired, rendered, inputs, args.repo_revision)
        if verify_plan(live_plan, live_manifest) != verified:
            raise Blocked("suite Manifest changed during execution")
        outcome = {**verified, "repo_revision": args.repo_revision,
                   "vector_report_ids": report_ids, "test_execution": execution}
        if cat_flow.suite_summary_snapshot(work_path, work, root, summary) != previous:
            raise Blocked("execution summary changed during run")
        atomic_write(evidence_path, encoded(outcome))
        return outcome
    record = json.loads(evidence_path.read_text(encoding="utf-8"))
    if (not isinstance(record, dict) or not isinstance(record.get("test_execution"), dict)
            or record.get("manifest_sha256") != verified["manifest_sha256"] or
            record.get("repo_revision") != args.repo_revision):
        raise Blocked("stale test execution evidence")
    check_id = record.get("test_execution", {}).get("check_id")
    if not check_id or (args.check_id and args.check_id != check_id):
        raise Blocked("run report requires matching declared suite-run evidence")
    check = next((item for item in work["checks"] if item["id"] == check_id
                  and item["stage"] == "suite-run" and item["runner"] == "junit"), None)
    if (not check or len(check.get('test_ids', [])) != len(report_ids)
            or set(check.get('test_ids', [])) != set(report_ids.values())):
        raise Blocked("unknown or wrong-target suite-run check in stored report")
    for output in direct_outputs:
        cat_flow.direct_callable_source(work_path,work,binding,output,check)
    expected = work_path.parent / ".cat-flow" / "evidence" / (check_id + ".json")
    if not expected.is_file() or digest(expected.read_bytes()) != record["test_execution"].get("work_evidence_sha256"):
        raise Blocked("declared JUnit evidence was replaced or removed")
    check_state = cat_flow.status_work(work_path, work)["checks"][check_id]["status"]
    if check_state not in ("passed", "blocked", "inconclusive"):
        raise Blocked("JUnit evidence freshness check failed: " + check_state)
    receipt = json.loads(expected.read_text(encoding='utf-8'))
    if (receipt.get('schema') != 'cat-flow-evidence/v1' or receipt.get('work_id') != work['id']
            or receipt.get('check_id') != check_id or receipt.get('stage') != 'suite-run'
            or receipt.get('runner') != 'junit' or receipt.get('verdict') != check_state):
        raise Blocked('suite execution receipt context mismatch')
    stored = receipt.get("suite_summary")
    if stored is not None and (stored["path"] != args.report_path or stored["manifest"] != args.manifest):
        raise Blocked("summary path or Manifest differs from named receipt")
    actual = {**verified, "repo_revision": args.repo_revision, "vector_report_ids": report_ids,
              "test_execution": execution_result(receipt, expected)}
    if record != actual:
        raise Blocked('suite execution summary differs from current named receipt')
    return actual


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("phase", choices=("plan", "sync", "verify", "run", "report"))
    parser.add_argument("--work", required=True)
    parser.add_argument("--repo", required=True)
    parser.add_argument("--repo-revision", required=True)
    parser.add_argument("--prefix", default="tests/generated/")
    parser.add_argument("--manifest", default=".cat-flow/test-suite-manifest.json")
    parser.add_argument("--check-id", help="Work-declared suite-run JUnit check ID")
    parser.add_argument("--report-path",
                        default=".cat-flow/evidence/test-suite-execution.json")
    parser.add_argument("--timeout", type=int, default=300)
    args = parser.parse_args(argv)
    try:
        result = execute(args)
        print(json.dumps(result, ensure_ascii=False, sort_keys=True))
        return 2 if result.get("status") == "blocked" or result.get("test_execution", {}).get("status") in ("test-execution-failed", "test-execution-not-run") else 0
    except (Blocked, cat_flow.Blocked, compiler.Blocked, ValueError, KeyError, TypeError, OSError) as exc:
        print(json.dumps({"status": "blocked", "reason": str(exc)},
                         ensure_ascii=False), file=sys.stderr)
        return 2

if __name__ == "__main__":
    raise SystemExit(main())
