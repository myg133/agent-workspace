#!/usr/bin/env python3
"""Comment gate for agent-workspace."""

from __future__ import annotations

import argparse
import io
import json
import re
import subprocess
import sys
import tokenize
from pathlib import Path

PY = {".py", ".pyw"}
C_LIKE = {".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs", ".go", ".java", ".kt",
          ".kts", ".c", ".h", ".cc", ".cpp", ".hpp", ".cs", ".rs", ".swift", ".php"}
HASH_LIKE = {".sh", ".bash", ".zsh", ".rb"}

PY_DIRECTIVE = re.compile(r"^#\s*(noqa|type:|pylint:|fmt:|isort:|ruff:|nosec|pragma:|shellcheck)", re.I)
C_DIRECTIVE = re.compile(r"^//\s*(eslint|prettier|@ts-|biome|coverage|istanbul|#\s*sourceMappingURL|@flow)", re.I)
LICENSE = re.compile(r"(copyright|license|spdx-license-identifier)", re.I)


def _git(root: Path, args: list[str]) -> str:
    proc = subprocess.run(["git", "-C", str(root), *args], capture_output=True,
                          text=True, encoding="utf-8", errors="replace")
    if proc.returncode != 0:
        raise RuntimeError((proc.stderr or proc.stdout or "git failed").strip())
    return proc.stdout


def _allowed_python(text: str, line: int) -> bool:
    if line == 1 and text.startswith("#!"):
        return True
    if line <= 2 and re.search(r"coding[:=]\s*[-\w.]+", text):
        return True
    return bool(PY_DIRECTIVE.match(text))


def _scan_python(text: str) -> list[tuple[int, str]]:
    out: list[tuple[int, str]] = []
    try:
        for tok in tokenize.generate_tokens(io.StringIO(text).readline):
            if tok.type != tokenize.COMMENT:
                continue
            if not _allowed_python(tok.string, tok.start[0]):
                out.append((tok.start[0], tok.string.strip()))
    except (tokenize.TokenError, IndentationError):
        return out
    return out


def _skip_string(text: str, i: int) -> tuple[int, int]:
    quote = text[i]
    line = text.count("\n", 0, i) + 1
    i += 1
    while i < len(text):
        c = text[i]
        if c == "\\":
            i += 2
            continue
        if c == "\n":
            line += 1
        if c == quote:
            return i + 1, line
        i += 1
    return i, line


def _scan_c_like(text: str, hash_comments: bool = False, nested_blocks: bool = False,
                 rust: bool = False) -> list[tuple[int, str]]:
    out: list[tuple[int, str]] = []
    i, line = 0, 1
    while i < len(text):
        c = text[i]
        if c == "\n":
            line += 1
            i += 1
            continue
        if c in ("'", '"', "`"):
            i, line = _skip_string(text, i)
            continue
        if c == "/" and text[i:i + 2] == "//":
            end = text.find("\n", i)
            end = len(text) if end < 0 else end
            body = text[i:end]
            ok = (C_DIRECTIVE.match(body) or LICENSE.search(body)
                  or body.startswith("//go:") or body.startswith("//+build")
                  or body.startswith("//export") or body.startswith("//line")
                  or body.startswith("/// <reference")
                  or (rust and (body.startswith("///") or body.startswith("//!")
                                or body.startswith("// SAFETY:"))))
            if not ok:
                out.append((line, body.strip()))
            i = end
            continue
        if c == "/" and text[i:i + 2] == "/*":
            if nested_blocks:
                depth = 1
                j = i + 2
                while j < len(text) and depth:
                    if text[j:j + 2] == "/*":
                        depth += 1
                        j += 2
                    elif text[j:j + 2] == "*/":
                        depth -= 1
                        j += 2
                    else:
                        j += 1
                end = j
            else:
                end = text.find("*/", i + 2)
                end = len(text) if end < 0 else end + 2
            body = text[i:end]
            ok = (LICENSE.search(body) or C_DIRECTIVE.match(body)
                  or body.startswith("/*!") or body.startswith("/* eslint")
                  or body.startswith("/* @ts-"))
            if not ok:
                out.append((line, body.strip()))
            line += body.count("\n")
            i = end
            continue
        if hash_comments and c == "#":
            end = text.find("\n", i)
            end = len(text) if end < 0 else end
            body = text[i:end]
            if not (body.startswith("#!") or PY_DIRECTIVE.match(body)):
                out.append((line, body.strip()))
            i = end
            continue
        i += 1
    return out


def scan_text(text: str, suffix: str) -> list[tuple[int, str]]:
    suffix = suffix.lower()
    if suffix in PY:
        return _scan_python(text)
    if suffix in C_LIKE:
        return _scan_c_like(text, nested_blocks=(suffix == ".rs"), rust=(suffix == ".rs"))
    if suffix in HASH_LIKE:
        return _scan_c_like(text, hash_comments=True)
    return []


def _staged_files(root: Path) -> list[str]:
    raw = _git(root, ["diff", "--cached", "--name-only", "--diff-filter=ACMR", "-z"])
    return [p for p in raw.split("\0") if p]


def _added_lines(root: Path, path: str) -> set[int]:
    diff = _git(root, ["diff", "--cached", "--unified=0", "--no-color", "--", path])
    lines: set[int] = set()
    pattern = r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,(\d+))? @@"
    for m in re.finditer(pattern, diff, re.M):
        start = int(m.group(1))
        count = int(m.group(2) or "1")
        lines.update(range(start, start + count))
    return lines


def check(root: Path, staged: bool = False, paths: list[str] | None = None,
          git_root: Path | None = None):
    root = root.resolve()
    base = (git_root or root).resolve()
    findings: list[tuple[str, int, str]] = []
    skipped: list[str] = []
    errors: list[str] = []
    if staged:
        paths = _staged_files(base)
    for rel in paths or []:
        path = (base / rel).resolve()
        try:
            path.relative_to(root)
        except ValueError:
            errors.append(rel + ": outside repo")
            continue
        suffix = path.suffix.lower()
        if suffix not in PY | C_LIKE | HASH_LIKE:
            skipped.append(rel)
            continue
        try:
            text = _git(base, ["show", ":" + rel]) if staged else path.read_text(encoding="utf-8", errors="replace")
        except (RuntimeError, OSError) as exc:
            errors.append(rel + ": " + str(exc))
            continue
        lines = _added_lines(base, rel) if staged else set(range(1, text.count("\n") + 2))
        for line, body in scan_text(text, suffix):
            if line in lines:
                findings.append((rel, line, body))
    findings.sort(key=lambda x: (x[0], x[1]))
    return findings, skipped, errors



def report(findings, skipped, errors, as_json: bool = False) -> int:
    if as_json:
        print(json.dumps({"ok": not findings and not errors,
                          "findings": [{"path": p, "line": n, "text": t} for p, n, t in findings],
                          "skipped": skipped, "errors": errors},
                         ensure_ascii=False, indent=2))
    else:
        for p, n, t in findings:
            print("%s:%d: %s" % (p, n, t))
        for e in errors:
            print("ERROR " + e, file=sys.stderr)
        if skipped:
            print("SKIP %d unsupported file(s)" % len(skipped), file=sys.stderr)
        print("COMMENT_VIOLATIONS %d" % len(findings))
    return 1 if findings or errors else 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="aw-comments")
    parser.add_argument("--root", default=".")
    parser.add_argument("--staged", action="store_true")
    parser.add_argument("--json", action="store_true")
    parser.add_argument("paths", nargs="*")
    args = parser.parse_args(argv)
    findings, skipped, errors = check(Path(args.root), args.staged, args.paths)
    return report(findings, skipped, errors, args.json)


if __name__ == "__main__":
    raise SystemExit(main())