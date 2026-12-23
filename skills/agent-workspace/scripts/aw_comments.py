#!/usr/bin/env python3
import argparse
import io
import json
import re
import subprocess
import sys
import tokenize
from pathlib import Path

PY = {".py", ".pyw"}
C_LIKE = set(".js .jsx .ts .tsx .mjs .cjs .go .java .kt .kts .c .h .cc .cpp .hpp .cs .rs .swift .php".split())
HASH_LIKE = {".sh", ".bash", ".zsh", ".rb"}
SUPPORTED = PY | C_LIKE | HASH_LIKE
PY_DIRECTIVE = re.compile(r"^#\s*(noqa|type:|pylint:|fmt:|isort:|ruff:|nosec|pragma:|shellcheck)", re.I)
C_DIRECTIVE = re.compile(r"^//\s*(eslint|prettier|@ts-|biome|coverage|istanbul|#\s*sourceMappingURL|@flow)|copyright|license", re.I)
TOKEN = re.compile(r"""['"`]|//[^\n]*|/\*|#""")
QUOTE = re.compile(r"""\\[\s\S]|['"`]""")
BLOCK = re.compile(r"/\*|\*/")

def _git(root, *args):
    p = subprocess.run(["git", "-C", str(root), *args], capture_output=True, encoding="utf-8", errors="replace")
    if p.returncode:
        raise RuntimeError((p.stderr or p.stdout or "git failed").strip())
    return p.stdout

def _python(text):
    try:
        for t in tokenize.generate_tokens(io.StringIO(text).readline):
            n, s = t.start[0], t.string
            if t.type == tokenize.COMMENT and not (n == 1 and s.startswith("#!") or PY_DIRECTIVE.match(s)
                    or n <= 2 and re.search(r"coding[:=]\s*[-\w.]+", s)):
                yield n, s.strip()
    except (tokenize.TokenError, IndentationError):
        pass

def _block_end(text, pos, nested):
    if not nested:
        end = text.find("*/", pos)
        return len(text) if end < 0 else end + 2
    depth = 1
    for m in BLOCK.finditer(text, pos):
        depth += 1 if m[0] == "/*" else -1
        if not depth:
            return m.end()
    return len(text)

def _scan(text, hashes, rust):
    """Count physical lines minus escaped newlines in the most recent string."""
    i, line, escaped = 0, 1, 0
    prefixes = ("//go:", "//+build", "//export", "//line", "/// <reference", "/*!", "/* eslint", "/* @ts-")
    if rust:
        prefixes += ("///", "//!", "// SAFETY:")
    while m := TOKEN.search(text, i):
        start = m.start()
        line += text.count("\n", i, start)
        i, s = m.end(), m[0]
        if s in "'\"`":
            escaped = 0
            for q in QUOTE.finditer(text, i):
                if q[0] == s:
                    line += text.count("\n", i, q.start())
                    i = q.end()
                    break
                escaped += q[0] == "\\\n"
            else:
                return
            continue
        if s == "#":
            if not hashes:
                continue
            end = text.find("\n", i)
            i = end if end >= 0 else len(text)
            s = text[start:i]
            allowed = s.startswith("#!") or PY_DIRECTIVE.match(s)
        else:
            if s == "/*":
                i = _block_end(text, i, rust)
                s = text[start:i]
            allowed = C_DIRECTIVE.search(s) or s.startswith(prefixes)
        if not allowed:
            yield line - escaped, s.strip()
        line += s.count("\n")

def scan_text(text, suffix):
    s = suffix.lower()
    if s in PY:
        return list(_python(text))
    return list(_scan(text, s in HASH_LIKE, s == ".rs")) if s in SUPPORTED else []

def check(root, staged=False, paths=None, git_root=None):
    root, base = root.resolve(), (git_root or root).resolve()
    findings, skipped, errors = [], [], []
    if staged:
        paths = filter(None, _git(base, "diff", "--cached", "--name-only", "--diff-filter=ACMR", "-z").split("\0"))
    for rel in paths or []:
        path = (base / rel).resolve()
        if path != root and root not in path.parents:
            errors.append(rel + ": outside repo")
            continue
        s = path.suffix.lower()
        if s not in SUPPORTED:
            skipped.append(rel)
            continue
        try:
            text = _git(base, "show", ":" + rel) if staged else path.read_text(encoding="utf-8", errors="replace")
        except (RuntimeError, OSError) as e:
            errors.append(f"{rel}: {e}")
            continue
        if staged:
            diff = _git(base, "diff", "--cached", "--unified=0", "--no-color", "--", rel)
            lines = {n for a, b in re.findall(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,(\d+))? @@", diff, re.M)
                     for n in range(int(a), int(a) + int(b or 1))}
        findings.extend((rel, n, s) for n, s in scan_text(text, s) if not staged or n in lines)
    findings.sort(key=lambda f: f[:2])
    return findings, skipped, errors

def report(findings, skipped, errors, as_json=False):
    ok = not findings and not errors
    if as_json:
        print(json.dumps(dict(ok=ok, findings=[dict(path=p, line=n, text=t) for p, n, t in findings],
                              skipped=skipped, errors=errors), ensure_ascii=False, indent=2))
    else:
        for p, n, t in findings: print(f"{p}:{n}: {t}")
        for e in errors: print("ERROR " + e, file=sys.stderr)
        if skipped: print(f"SKIP {len(skipped)} unsupported file(s)", file=sys.stderr)
        print(f"COMMENT_VIOLATIONS {len(findings)}")
    return int(not ok)

def main(argv=None):
    p = argparse.ArgumentParser(prog="aw-comments")
    p.add_argument("--root", default=".")
    for flag in ("--staged", "--json"): p.add_argument(flag, action="store_true")
    p.add_argument("paths", nargs="*")
    a = p.parse_args(argv)
    return report(*check(Path(a.root), a.staged, a.paths), a.json)

if __name__ == "__main__":
    raise SystemExit(main())