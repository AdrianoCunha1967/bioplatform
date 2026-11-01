#!/usr/bin/env python3
"""Read-only local integrity/boundary checks. Python standard library only."""
import copy
import hashlib
import json
from pathlib import Path
import re
import stat
import subprocess

ROOT = Path(__file__).resolve().parents[1]
SOURCE = Path("/home/aiops/workspace/ai-engineering-hostinger-goal-20261027")
EXCLUDED = {".git", "__pycache__"}
EXPECTED = {
    ".gitignore", "AGENTS.md", "README.md", "STATUS.json", "MANIFEST.json",
    "docs/architecture/SYSTEM-OWNERSHIP.md", "docs/architecture/architecture.mmd",
    "docs/architecture/REPOSITORY-BOUNDARIES.md",
    "docs/source-policy/CONTEXT7-SOURCE-POLICY.md", "docs/runbooks/RELEASE-GATES.md",
    "docs/planning/MASTER-SOURCE.json", "deploy/inventory/targets.example.json",
    "migration/INVENTORY.json", "scripts/verify-local.py",
}

def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

def check(condition, label):
    if not condition:
        raise AssertionError(label)

def git(*args):
    return subprocess.run(["git", "-C", str(ROOT), *args], capture_output=True, text=True)

def check_manifest(manifest, actual):
    entries = manifest["files"]
    check(len({e["path"] for e in entries}) == len(entries), "duplicate manifest paths")
    check({e["path"] for e in entries} == actual - {"MANIFEST.json"}, "manifest exact coverage")
    for entry in entries:
        path = ROOT / entry["path"]
        check(path.stat().st_size == entry["bytes"] and digest(path) == entry["sha256"], "manifest integrity: " + entry["path"])

def main():
    actual = {str(p.relative_to(ROOT)) for p in ROOT.rglob("*") if p.is_file() and not EXCLUDED.intersection(p.relative_to(ROOT).parts)}
    check(actual == EXPECTED, "exact deliverable inventory")
    check(stat.S_IMODE(ROOT.stat().st_mode) == 0o700, "root mode 0700")
    for rel in actual:
        p = ROOT / rel
        check(not p.is_symlink() and p.stat().st_size < 100_000, "regular small deliverable: " + rel)
        check(stat.S_IMODE(p.stat().st_mode) == 0o600, "file mode 0600: " + rel)
    docs = {}
    for rel in sorted(actual):
        if rel.endswith(".json"):
            d = json.loads((ROOT / rel).read_text())
            check(isinstance(d, dict) and isinstance(d.get("schema"), str), "versioned JSON object: " + rel)
            docs[rel] = d
    manifest = docs["MANIFEST.json"]
    check_manifest(manifest, actual)
    altered = copy.deepcopy(manifest)
    altered["files"][0]["sha256"] = "0" * 64
    rejected = False
    try:
        check_manifest(altered, actual)
    except AssertionError:
        rejected = True
    check(rejected, "tampered manifest rejected without file mutation")
    status = docs["STATUS.json"]
    check(status["state"] == "local_prepared_remote_unqualified" and status["commit"] is None and status["remote"] is None, "local candidate state")
    check(all(status[k] is False for k in ["deployment", "dependencies_installed", "operations_activated", "m03_complete"]), "no activation")
    check(set(status["canonical_roles"]) == {"Paperclip", "Linear", "ERPNext", "Drive", "n8n", "Outlook"}, "six canonical systems")
    check(len(status["remaining_gates"]) >= 6, "remaining release gates")
    check(git("branch", "--show-current").stdout.strip() == "setup/master-m1", "candidate branch")
    check(git("rev-parse", "--verify", "HEAD").returncode != 0, "no commits")
    check(git("remote").stdout.strip() == "", "no remotes")
    check(git("ls-files").stdout.strip() == "", "no staged/tracked imports")
    check(not (ROOT / ".git/objects/info/alternates").exists(), "no source Git object linkage")
    check(not (ROOT / ".git/commondir").exists(), "independent new Git repository")
    ignore = [".env", ".env.production", "secrets/local.txt", "models/test.gguf", "input.pdf", "audio.wav", "client-data/x", "backups/x", "runtime/x", "evidence/private/x", "node_modules/x"]
    allowed = [".env.example", "nested/.env.production.example", "docs/procedures/finance/procedure.md", "integrations/example.py", "evidence/templates/receipt.json"]
    for rel in ignore:
        check(git("check-ignore", "--no-index", "-q", rel).returncode == 0, "private/generated material ignored: " + rel)
    for rel in allowed:
        check(git("check-ignore", "--no-index", "-q", rel).returncode == 1, "source/example remains reviewable: " + rel)
    planning = docs["docs/planning/MASTER-SOURCE.json"]
    for key in ["master", "planning_manifest", "execution_baseline", "m00_acceptance", "m00_inventory", "approved_source_policy"]:
        entry = planning[key]
        path = Path(entry["path"])
        check(path.is_absolute() and path.is_relative_to(SOURCE), "source confinement")
        check(digest(path) == entry["sha256"] and path.stat().st_size == entry["bytes"], "source reference integrity: " + key)
    baseline = json.loads(Path(planning["execution_baseline"]["path"]).read_text())
    check(len(baseline["candidates"]) == 223, "M00 candidate count")
    for entry in baseline["candidates"]:
        path = SOURCE / entry["path"]
        check(path.is_file() and digest(path) == entry["sha256"] and path.stat().st_size == entry["bytes"], "original preserved: " + entry["path"])
        check(oct(stat.S_IMODE(path.stat().st_mode)) == entry["mode"], "original mode preserved: " + entry["path"])
    frozen = json.loads(Path(planning["planning_manifest"]["path"]).read_text())
    for entry in frozen["files"]:
        check(digest(SOURCE / entry["path"]) == entry["sha256"], "frozen planning file preserved: " + entry["path"])
    for entry in frozen["sources"]:
        check(digest(SOURCE / entry["source"]) == entry["sha256"], "frozen original source preserved: " + entry["source"])
        if entry.get("snapshot") is not None:
            check(digest(SOURCE / entry["snapshot"]) == entry["sha256"], "frozen source snapshot preserved: " + entry["snapshot"])
    policy = ROOT / "docs/source-policy/CONTEXT7-SOURCE-POLICY.md"
    check(policy.read_bytes() == Path(planning["approved_source_policy"]["path"]).read_bytes(), "byte-identical approved policy")
    migration = docs["migration/INVENTORY.json"]
    check(migration["original_candidates_automatically_eligible"] is False, "no blanket migration")
    check(len({e["path"] for e in migration["sources"]}) == len(migration["sources"]), "unique migration whitelist")
    imported = [e for e in migration["sources"] if e["imported"]]
    check(len(imported) == 1 and imported[0]["kind"] == "approved_source_policy", "sole approved policy import")
    for entry in migration["sources"]:
        check(Path(entry["path"]).is_absolute() and digest(Path(entry["path"])) == entry["sha256"], "migration source integrity")
        if not entry["imported"]:
            check(entry["classification"] == "reference_only", "unimported source classification")
    targets = docs["deploy/inventory/targets.example.json"]
    check(targets["example_only"] and targets["deployments_enabled"] is False and targets["credentials"] is None, "example-only target inventory")
    check(all(t["deployment_qualified"] is False for t in targets["targets"]), "no qualified deployment assumed")
    # Heuristic credential scan only; provenance/whitelist/manual review remain necessary.
    patterns = [r"-----" + r"BEGIN (?:RSA |OPENSSH |EC )?PRIVATE KEY-----", r"gh[pousr]_" + r"[A-Za-z0-9]{20,}", r"sk-" + r"[A-Za-z0-9_-]{25,}", r"Bearer " + r"[A-Za-z0-9_=-]{20,}"]
    for rel in actual:
        text = (ROOT / rel).read_text()
        check(not any(re.search(pattern, text) for pattern in patterns), "credential-pattern scan: " + rel)
    check(not any(p.suffix in {".pdf", ".wav", ".mp3", ".pem", ".key"} or p.name in {"package.json", "requirements.txt", ".env"} for p in map(Path, actual)), "no raw material/dependency manifest")
    result = {
        "result": "PASS", "content_files": len(actual), "json_files": len(docs),
        "manifest_entries": len(manifest["files"]), "manifest_sha256": digest(ROOT / "MANIFEST.json"),
        "original_candidates_unchanged": len(baseline["candidates"]),
        "frozen_planning_files_unchanged": len(frozen["files"]),
        "frozen_original_sources_unchanged": len(frozen["sources"]),
        "frozen_source_snapshots_unchanged": sum(e.get("snapshot") is not None for e in frozen["sources"]),
        "policy_sha256": digest(policy), "tampered_manifest_rejected": rejected,
        "gitignore_negative_and_positive_cases": len(ignore) + len(allowed),
        "branch": "setup/master-m1", "commits": 0, "remotes": 0,
        "dependency_installations": 0, "external_operations": 0,
        "limits": ["No remote/signature/production authentication or restore tested.", "Credential scan is heuristic, not proof against all possible secret formats.", "Canonical roles checked structurally and reviewed manually; no integrations activated."]
    }
    print(json.dumps(result, ensure_ascii=False, indent=2))

if __name__ == "__main__":
    main()
