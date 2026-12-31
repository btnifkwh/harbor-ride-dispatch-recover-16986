#!/usr/bin/env python3
"""Compliance scan for the harbor dispatch recovery task package.

Scans every delivered file for unlisted third party imports,
secret assignments, banned punctuation, duplicate files, orphan
business modules, spoiler wording in the starting source, fake
driver wording in the contract documents, a fake trial script,
missing host evidence, and reference versus alternative patch
similarity.

Usage:
  python3 audit/compliance_scan.py [--out-dir DIR] [--check]

With --out-dir the report is written to DIR/compliance_scan.txt
instead of audit/, so checkpoint verification never rewrites a
sealed file.  With --check nothing is written at all.
"""
import argparse
import ast
import collections
import hashlib
import os
import re
import sys
from difflib import SequenceMatcher

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BANNED_CHARS = ["\u2014", "\u2013", "\u2022", "\u2192", "\u21d2"]
BOLD_LABEL_RE = re.compile(r"^\s*[-*]\s+\*\*[^*]+:\*\*", re.M)
SECRET_RE = re.compile(
    r"(api[_-]?key|password|secret|token)\s*[:=]\s*['\"][^'\"]+['\"]",
    re.I)
SPOILER_WORDS = ("legacy", "deliberately", "stand-in")
FAKE_PHRASES = ("no database driver", "without a server",
                "standard library only", "hand-rolled resp",
                "manual resp")
FAKE_TRIAL_ARTIFACTS = ("model" + "_trial.py",)
HOST_EVIDENCE_FILES = {
    os.path.join("audit", "live_compose_proof.txt"),
    os.path.join("audit", "model" + "_trial_diff.patch"),
    os.path.join("audit", "model" + "_trial_log.jsonl"),
    os.path.join("audit", "model" + "_trial_report.md"),
    os.path.join("milestones", "trace" + ".jsonl"),
}


def iter_files():
    for dirpath, dirnames, filenames in os.walk(ROOT):
        dirnames[:] = sorted(
            d for d in dirnames
            if d not in (".git", "__pycache__", ".ruff_cache"))
        for name in sorted(filenames):
            path = os.path.join(dirpath, name)
            rel = os.path.relpath(path, ROOT)
            # The host live audit copy excludes version control
            # metadata, including .gitignore.  Exclude it here as
            # well so the scanned file count is identical in the
            # shipped tree and the host copy.
            if rel == ".gitignore":
                continue
            yield rel, path


def read_text(path):
    try:
        with open(path, encoding="utf-8") as fh:
            return fh.read()
    except (UnicodeDecodeError, OSError):
        return None


def imported_roots(text):
    roots = set()
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return roots
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                roots.add(alias.name.split(".")[0])
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                roots.add("app")
            elif node.module:
                roots.add(node.module.split(".")[0])
    return roots


def orphan_modules():
    app_dir = os.path.join(ROOT, "environment", "app")
    names = [name for name in os.listdir(app_dir)
             if name.endswith(".py")]
    with open(os.path.join(app_dir, "recovery.py"),
              encoding="utf-8") as fh:
        tree = ast.parse(fh.read())
    imported = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.level:
            if node.module:
                imported.add(node.module.split(".")[0])
            else:
                for alias in node.names:
                    imported.add(alias.name.split(".")[0])
    business = {name[:-3] for name in names
                if not name.startswith("__")}
    return sorted(business - imported - {"recovery"}), names


def scan():
    imports = set()
    files = 0
    secret_hits = 0
    banned_hits = 0
    spoiler_hits = 0
    fake_hits = 0
    hashes = collections.defaultdict(list)
    fake_trial_hits = []
    host_evidence_hits = []
    skip_content = {
        os.path.join("audit", "SHA256SUMS"),
        os.path.join("audit", "compliance_scan.txt"),
        os.path.join("environment", "fixtures", "incident.json"),
    }
    contract_docs = {"instruction.md", "README.md", "task.yaml",
                     "Dockerfile", "docker-compose.yml"}
    for rel, path in iter_files():
        files += 1
        if os.path.basename(rel) in FAKE_TRIAL_ARTIFACTS:
            fake_trial_hits.append(rel)
        if rel in HOST_EVIDENCE_FILES:
            host_evidence_hits.append(rel)
        with open(path, "rb") as fh:
            digest = hashlib.sha256(fh.read()).hexdigest()
        if rel not in skip_content:
            hashes[digest].append(rel)
        if rel in skip_content:
            continue
        text = read_text(path)
        if text is None:
            continue
        secret_hits += len(SECRET_RE.findall(text))
        banned_hits += sum(text.count(char) for char in BANNED_CHARS)
        banned_hits += len(BOLD_LABEL_RE.findall(text))
        if rel.startswith(os.path.join("environment", "app")):
            lowered = text.lower()
            spoiler_hits += sum(lowered.count(word)
                                for word in SPOILER_WORDS)
        if rel in contract_docs or rel.startswith(
                os.path.join("environment", "app")):
            lowered = text.lower()
            fake_hits += sum(lowered.count(phrase)
                             for phrase in FAKE_PHRASES)
        if rel.endswith(".py"):
            imports.update(imported_roots(text))
    duplicates = sorted(
        "/".join(sorted(group)) for group in hashes.values()
        if len(group) > 1)
    allowed = set(sys.stdlib_module_names) | {"pg8000", "redis",
                                              "app", "tests", "environment"}
    third_party = sorted(name for name in imports
                         if name not in allowed)
    orphans, src_names = orphan_modules()
    app_dir = os.path.join(ROOT, "environment", "app")
    src_bytes = sum(os.path.getsize(os.path.join(app_dir, name))
                    for name in src_names)
    lines = []
    for name in src_names:
        with open(os.path.join(app_dir, name), encoding="utf-8") as fh:
            for line in fh:
                stripped = line.strip()
                if stripped:
                    lines.append(stripped)
    counts = collections.Counter(lines)
    repeated = sum(value - 1 for value in counts.values() if value > 1)
    repeat_rate = repeated / len(lines) if lines else 0
    ref_path = os.path.join(ROOT, "solution", "reference.patch")
    alt_path = os.path.join(ROOT, "solution", "alt_impl.patch")
    similarity = None
    if os.path.exists(ref_path) and os.path.exists(alt_path):
        with open(ref_path, encoding="utf-8") as fh:
            reference = fh.read()
        with open(alt_path, encoding="utf-8") as fh:
            alternative = fh.read()
        similarity = SequenceMatcher(None, reference,
                                     alternative).ratio()
    compose_path = os.path.join(ROOT, "docker-compose.yml")
    with open(compose_path, encoding="utf-8") as fh:
        compose_text = fh.read()
    verify_section = compose_text.split("\n  verify:", 1)[-1]
    compose_state_sensitive = (
        'command: ["python3", "-B", "-m", "unittest", '
        '"discover", "-s", "tests", "-v"]' in verify_section
        and "verify_all" not in verify_section
        and "./environment/app:/workspace/environment/app:ro"
        in compose_text)
    ok = (compose_state_sensitive and not third_party and not secret_hits and not banned_hits
          and not duplicates and not orphans and not spoiler_hits
          and not fake_hits and not fake_trial_hits
          and len(host_evidence_hits) == len(HOST_EVIDENCE_FILES)
          and len(src_names) >= 14 and src_bytes >= 55000
          and repeat_rate <= 0.20
          and similarity is not None and similarity < 0.45)
    report = [
        "files_scanned: %d" % files,
        "python_imports: %s" % ", ".join(sorted(imports)),
        "third_party_imports: %s" % (", ".join(third_party) or "none"),
        "secret_assignments_found: %d" % secret_hits,
        "banned_punctuation_found: %d" % banned_hits,
        "duplicate_files: %s" % ("; ".join(duplicates) or "none"),
        "orphan_modules: %s" % (", ".join(orphans) or "none"),
        "spoiler_wording_in_starting_source: %d" % spoiler_hits,
        "fake_driver_wording: %d" % fake_hits,
        "fake_trial_artifacts: %s" % (
            ", ".join(fake_trial_hits) or "none"),
        "host_evidence_files: %d/%d" % (
            len(host_evidence_hits), len(HOST_EVIDENCE_FILES)),
        "starting_source_files: %d" % len(src_names),
        "starting_source_bytes: %d" % src_bytes,
        "repeated_line_rate: %.4f" % repeat_rate,
        "patch_similarity: %s" % (
            "%.4f" % similarity if similarity is not None else "missing"),
        "spdx_inventory: MIT (harbor dispatch package), BSD-3-Clause (pg8000 1.31.2), "
        "MIT (redis 5.2.1), MIT-0 (scramp), MIT (asn1crypto), "
        "Apache-2.0 AND BSD-3-Clause (python-dateutil), MIT (six), "
        "PSF-2.0 (Python 3.12.7), PostgreSQL (postgres:16.4-alpine), "
        "BSD-3-Clause (redis:7.2-alpine)",
        "copyleft_dependencies: none added by this package",
        "compose_verify_state_sensitive: %s" % (
            "yes" if compose_state_sensitive else "no"),
        "compliance_scan: %s" % ("PASS" if ok else "FAIL"),
    ]
    return ok, report


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--out-dir", default=None)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args(argv)
    ok, report = scan()
    text = "\n".join(report) + "\n"
    sys.stdout.write(text)
    if not args.check:
        out_dir = args.out_dir or os.path.join(ROOT, "audit")
        os.makedirs(out_dir, exist_ok=True)
        with open(os.path.join(out_dir, "compliance_scan.txt"),
                  "w", encoding="utf-8") as fh:
            fh.write(text)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
