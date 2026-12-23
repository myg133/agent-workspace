#!/usr/bin/env python3
"""统一入口：按 .aw/config.json 或布局路由到 workspace / single 后端。"""
from __future__ import annotations

import json
import runpy
import sys
from pathlib import Path


def _find_config(start: Path) -> Path | None:
    cur = start.resolve()
    for parent in (cur, *cur.parents):
        path = parent / ".aw" / "config.json"
        if path.is_file():
            return path
    return None


def _read_config(path: Path | None) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8")) if path else {}
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _arg(args: list[str], name: str) -> str:
    for i, item in enumerate(args):
        if item == name and i + 1 < len(args):
            return args[i + 1]
        if item.startswith(name + "="):
            return item.split("=", 1)[1]
    return ""


def _is_single(args: list[str], start: Path) -> bool:
    if "init" in args:
        return bool(_arg(args, "--code-root") or _arg(args, "--docs-root"))
    raw = _arg(args, "--config")
    cfg = Path(raw).expanduser() if raw else _find_config(start)
    if cfg and cfg.is_dir():
        cfg = cfg / ".aw" / "config.json" if (cfg / ".aw" / "config.json").is_file() else cfg / "config.json"
    data = _read_config(cfg)
    return str(data.get("profile") or "").lower() == "single" or ("code_root" in data and "docs_root" in data)


def _single_args(args: list[str]) -> list[str]:
    out: list[str] = []
    i = 0
    while i < len(args):
        item = args[i]
        if item == "--repo" and i + 1 < len(args):
            out += ["--config", str(Path(args[i + 1]).resolve() / ".aw" / "config.json")]
            i += 2
        elif item.startswith("--repo="):
            out += ["--config", str(Path(item.split("=", 1)[1]).resolve() / ".aw" / "config.json")]
            i += 1
        else:
            out.append(item)
            i += 1
    return out


def main() -> int:
    args = sys.argv[1:]
    start = Path(_arg(args, "--repo") or ".").resolve()
    single = _is_single(args, start)
    backend = Path(__file__).resolve().parent / ("aw_single.py" if single else "aw_workspace.py")
    sys.argv = [str(backend), *(_single_args(args) if single else args)]
    try:
        runpy.run_path(str(backend), run_name="__main__")
    except SystemExit as exc:
        code = exc.code
        if code is None:
            return 0
        if isinstance(code, int):
            return code
        print(code, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
