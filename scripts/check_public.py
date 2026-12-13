#!/usr/bin/env python3
"""Scan tracked Git blobs or the index. Report rule names and paths only."""

import argparse
import json
import re
import subprocess
from pathlib import PurePosixPath

MAX_BYTES = 1024 * 1024
PRIVATE_PATH = re.compile(
    r"(?:^|/)(?:data|runs|artifacts|\.ipynb_checkpoints)/|"
    r"\.(?:pem|key|p12|pfx|crt|dump|backup|log|parquet|duckdb|sqlite\w*)$|"
    r"(?:^|/)\.env(?!\.example$)(?:\.|$)|\.local\.",
    re.IGNORECASE,
)
PATTERNS = {
    "secret": re.compile(
        rb"AKIA[A-Z0-9]{16}|ASIA[A-Z0-9]{16}|"
        rb"gh[pousr]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{30,}|"
        rb"sk-(?:proj-)?[A-Za-z0-9_-]{24,}|"
        rb"-----BEGIN [A-Z ]*PRIVATE KEY-----|"
        rb"(?i:postgres(?:ql)?://[^/\s:@]+:[^/\s@]+@)|"
        rb"""(?i:["']?(?:api[_-]?key|api[_-]?secret|app[_-]?key|app[_-]?secret|access[_-]?token)["']?\s*[:=]\s*["'][^"'\s]{12,}["'])"""
    ),
    "account-number": re.compile(
        rb"""(?i:["']?(?:account[_-]?(?:number|no|id)|cano|acnt_no)["']?\s*[:=]\s*["']?\d{8,}(?:-\d+)*\b)|"""
        rb"(?<![\w-])\d{8}-\d{2}(?![\w-])"
    ),
    "html-embedded-data": re.compile(
        rb"data:[\w.+/-]+(?:;[\w=.-]+)*,|"
        rb"<script\b[^>]*\btype\s*=\s*['\"]application/(?:json|ld\+json)['\"]|"
        rb"<script\b[^>]*>\s*[^<\s]",
        re.IGNORECASE,
    ),
}


def violations(path: str, size: int, data: bytes | None) -> list[str]:
    result = []
    if PRIVATE_PATH.search(path):
        result.append("private-path")
    if size > MAX_BYTES:
        return [*result, "large-file"]
    if data is None:
        return [*result, "unreadable-blob"]
    for rule, pattern in PATTERNS.items():
        if rule == "html-embedded-data" and PurePosixPath(path).suffix.lower() not in {
            ".html",
            ".htm",
        }:
            continue
        if pattern.search(data):
            result.append(rule)
    if PurePosixPath(path).name == ".env.example" and any(
        line.strip()
        and not line.lstrip().startswith(b"#")
        and not line.rstrip().endswith(b"=")
        for line in data.splitlines()
    ):
        result.append("example-env-has-values")
    if PurePosixPath(path).suffix.lower() == ".ipynb":
        try:
            notebook = json.loads(data)
            if any(
                cell.get("outputs")
                or cell.get("execution_count") is not None
                or cell.get("attachments")
                for cell in notebook["cells"]
            ) or notebook.get("metadata", {}).get("widgets"):
                result.append("notebook-output")
        except (ValueError, KeyError, TypeError, AttributeError):
            result.append("invalid-notebook")
    return result


def git(*args: str) -> bytes:
    return subprocess.check_output(("git", *args))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--staged", action="store_true")
    args = parser.parse_args()
    entries = (
        git("ls-files", "--stage", "-z")
        if args.staged
        else git("ls-tree", "-r", "-z", "HEAD")
    )
    failed = False
    for entry in entries.split(b"\0"):
        if not entry:
            continue
        metadata, name = entry.split(b"\t", 1)
        mode, kind_or_oid, oid_or_stage = metadata.decode().split()
        path = name.decode(errors="surrogateescape")
        if mode not in {"100644", "100755"}:
            rules = ["unsupported-git-entry"]
        else:
            oid = kind_or_oid if args.staged else oid_or_stage
            size = int(git("cat-file", "-s", oid))
            data = git("cat-file", "blob", oid) if size <= MAX_BYTES else None
            rules = violations(path, size, data)
        if rules:
            failed = True
            # File names are untrusted as well. Omit them if they match a rule.
            safe_path = (
                "[redacted]"
                if any(pattern.search(name) for pattern in PATTERNS.values())
                else ascii(path)
            )
            print(f"{safe_path} {' '.join(rules)} [matches redacted]")
    if not failed:
        print("public hygiene checks passed")
    return int(failed)


if __name__ == "__main__":
    raise SystemExit(main())
