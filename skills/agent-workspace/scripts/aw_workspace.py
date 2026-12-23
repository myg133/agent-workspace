#!/usr/bin/env python3
"""Agent Workspace 工具：init / migrate / verify / audit / next-req.

只依赖 Python 3.8+ 标准库与 git 命令；不直接改写 .git 内部结构。
"""

from __future__ import annotations

import argparse
import datetime as _dt
import hashlib
import json
import os
import re
import secrets
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from urllib.parse import urlparse

sys.path.insert(0, str(Path(__file__).resolve().parent))
import aw_core
from aw_core import (
    FileLock,
    init_console as _init_console,
    load_paho as _load_paho,
    mqtt_client as _mqtt_client,
    mqtt_config as _mqtt_config,
    mqtt_topic as _mqtt_topic,
    normalize_remote as _normalize_remote,
    now as _now,
    read_json,
    write_json,
)

SKILL_DIR = Path(__file__).resolve().parent.parent
TEMPLATE_DIR = SKILL_DIR / "assets" / "templates"
ROOT_FILES = {".gitignore", "README.md"}
FEATURE_META = "feature-meta"
LEGACY_FEATURE_META = ".feature"

# main() 解析 --repo 后设置；只影响 repo_root(None)，显式 start 不受影响
_REPO_OVERRIDE: Path | None = None

OK, WARN, FAIL = "OK  ", "WARN", "FAIL"


GitError = aw_core.AwError


class IdentityError(GitError):
    """没有 agent 名称——必须由人指定后才能继续。"""


def _is_subagent() -> bool:
    return aw_core.is_subagent()


def _reject_subagent(action: str) -> None:
    aw_core.reject_subagent(action, GitError)


def _win_no_window() -> dict:
    return aw_core.win_no_window()


def git(*args: str, cwd: Path | str | None = None, check: bool = True,
        timeout: float | None = None) -> subprocess.CompletedProcess:
    return aw_core.git(*args, cwd=cwd, check=check, timeout=timeout, error_cls=GitError)


def git_out(*args: str, cwd: Path | str | None = None) -> str:
    return git(*args, cwd=cwd).stdout.strip()


def _to_path(raw: str, base: Path | None = None) -> Path:
    """把 git 输出转换成真实路径。

    Git for Windows（MSYS 版）在部分场景返回 /c/Users/... 形式；直接用 pathlib 拼会得到
    C:/c/Users/... 这种坏路径，因此必须先做一次映射。
    """
    raw = raw.strip().strip('"')
    if os.name == "nt":
        m = re.match(r"^/([A-Za-z])/(.*)$", raw)
        if m:
            return Path("%s:/%s" % (m.group(1).upper(), m.group(2))).resolve()
    path = Path(raw)
    if not path.is_absolute():
        path = (base or Path.cwd()) / path
    return path.resolve()


def repo_root(start: Path | str | None = None) -> Path:
    """返回 workspace 主 worktree 的根目录（任意 worktree 中都成立）。"""
    if start is None and _REPO_OVERRIDE is not None:
        return _REPO_OVERRIDE
    try:
        common = git_out("rev-parse", "--path-format=absolute", "--git-common-dir", cwd=start)
    except GitError:
        common = git_out("rev-parse", "--git-common-dir", cwd=start)
    base = Path(start) if start else Path.cwd()
    return _to_path(common, base=base).parent


def worktrees(root: Path) -> list[dict]:
    out = git_out("worktree", "list", "--porcelain", cwd=root)
    result, cur = [], None
    for line in out.splitlines():
        if line.startswith("worktree "):
            cur = {"path": _to_path(line[len("worktree "):]), "branch": None, "prunable": False}
            result.append(cur)
        elif line.startswith("branch ") and cur is not None:
            cur["branch"] = line[len("branch "):].replace("refs/heads/", "")
        elif line.startswith("detached") and cur is not None:
            cur["branch"] = "(detached)"
        elif line.strip() == "prunable" and cur is not None:
            cur["prunable"] = True
    return result


def branch_of(path: Path) -> str:
    return git_out("rev-parse", "--abbrev-ref", "HEAD", cwd=path)


def read_template(name: str) -> str:
    path = TEMPLATE_DIR / name
    if not path.exists():
        raise GitError("模板缺失: %s" % path)
    return path.read_text(encoding="utf-8")


def write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")


def _clean_worktree(root: Path) -> None:
    """删除工作区内的所有内容（保留 .git）。调用前确保内容已在别的分支提交。"""
    for item in root.iterdir():
        if item.name == ".git":
            continue
        if item.is_dir() and not item.is_symlink():
            shutil.rmtree(item, ignore_errors=True)
        else:
            item.unlink(missing_ok=True)


def ensure_identity(repo: Path) -> list[str]:
    """仓库没配 user.email 时，用 -c 临时身份，返回要附加的 git 参数。"""
    email = git("config", "user.email", cwd=repo, check=False).stdout.strip()
    if email:
        return []
    return ["-c", "user.name=Agent Workspace", "-c", "user.email=noreply@agent-workspace.local"]


def commit(repo: Path, message: str, identity: list[str]) -> None:
    git(*identity, "commit", "-q", "-m", message, cwd=repo)


# ---------------------------------------------------------------- verify

def _check_root_files(root: Path, report) -> None:
    files = sorted(p for p in git_out("ls-files", cwd=root).splitlines() if p)
    if files == sorted(ROOT_FILES):
        report(OK, "根容器跟踪文件", ".gitignore + README.md")
    elif not files:
        report(FAIL, "根容器跟踪文件", "为空：workspace 分支丢失了两个根文件")
    else:
        extra = [f for f in files if f not in ROOT_FILES]
        report(FAIL, "根容器跟踪文件", "多余条目 %d 个: %s" % (len(extra), ", ".join(extra[:8])))

    status = git_out("status", "--porcelain", cwd=root)
    if status:
        lines = status.splitlines()
        report(WARN, "根目录工作区", "有 %d 项待处理: %s" % (len(lines), lines[0]))
    else:
        report(OK, "根目录工作区", "干净")

    dry = git_out("add", "-A", "--dry-run", cwd=root)
    if dry:
        report(FAIL, "忽略规则", "git add -A 会新增: %s" % dry.splitlines()[0])
    else:
        report(OK, "忽略规则", "git add -A 无新增")


def _check_topology(root: Path, report) -> None:
    entries = worktrees(root)
    paths = {e["path"] for e in entries}
    if root not in paths:
        report(FAIL, "主 worktree", "未在 git worktree list 中找到 %s" % root)
        return
    nested, stale, outside = [], [], []
    for e in entries:
        if e["path"] == root:
            continue
        if e.get("prunable") or not e["path"].exists():
            stale.append(str(e["path"]))
            continue
        try:
            e["path"].relative_to(root)
        except ValueError:
            outside.append(str(e["path"]))
            continue
        if e["path"].parent != root:
            nested.append(str(e["path"]))
    if nested:
        report(FAIL, "worktree 层级", "存在中间层或嵌套: %s" % ", ".join(nested))
    else:
        report(OK, "worktree 层级", "全部平铺在仓库根下一层")
    if outside:
        report(FAIL, "worktree 位置", "记录指向仓库外（仓库被复制/移动过？）: %s" % ", ".join(outside[:3]))
    if stale:
        report(WARN, "失效登记", "路径已不存在，执行 git worktree prune: %s" % ", ".join(stale[:3]))

    if (root / "workspaces").exists():
        report(FAIL, "中间目录", "存在 workspaces/，违反平铺约束")
    else:
        report(OK, "中间目录", "无 workspaces/ 等中间层")

    expected = {"code": "develop", "BA": "demand", "Deploy": "deploy"}
    current = {e["path"].name: e["branch"] for e in entries if e["path"] != root}
    missing = [d for d in expected if d not in current]
    if missing:
        report(WARN, "基础 worktree", "缺少 %s" % ", ".join(missing))
    else:
        report(OK, "基础 worktree", "code / BA / Deploy 就位")
    for d, br in expected.items():
        if d in current and current[d] != br:
            report(FAIL, "分支归属", "%s 在 %s 上，应为 %s" % (d, current[d], br))

    prunable = [str(e["path"]) for e in entries if e.get("prunable")]
    if prunable:
        report(WARN, "失效登记", "需要 git worktree prune: %s" % ", ".join(prunable))


def _check_naming(root: Path, report) -> None:
    bad = []
    for e in worktrees(root):
        name = e["path"].name
        br = e["branch"] or ""
        if name.startswith("feature-"):
            m = re.fullmatch(r"feature-REQ-(\d{3})", name)
            if not m or br != "feature/REQ-%s" % m.group(1):
                bad.append("%s → %s" % (name, br))
        elif name.startswith("hotfix-"):
            if not br.startswith("hotfix/"):
                bad.append("%s → %s" % (name, br))
        elif name in ("code", "BA", "Deploy"):
            continue
        elif e["path"] != root:
            bad.append("无法识别的 worktree %s" % name)
    if bad:
        report(FAIL, "命名规范", "; ".join(bad))
    else:
        report(OK, "命名规范", "feature-REQ-xxx / hotfix-xxx 一致")


def _check_feature_artifacts(root: Path, report) -> None:
    missing = []
    legacy = []
    for e in worktrees(root):
        if not e["path"].name.startswith("feature-"):
            continue
        meta = e["path"] / FEATURE_META / "manifest.json"
        old = e["path"] / LEGACY_FEATURE_META / "manifest.json"
        if meta.exists():
            continue
        if old.exists():
            legacy.append(str(e["path"].relative_to(root)))
        else:
            missing.append(str(e["path"].relative_to(root)))
    if legacy:
        report(WARN, "feature 产物", "旧 .feature（%s）；运行 aw.py upgrade 迁移" % ", ".join(legacy))
    if missing:
        report(WARN, "feature 产物", "缺 %s/manifest.json: %s" % (FEATURE_META, ", ".join(missing)))
    if not legacy and not missing:
        report(OK, "feature 产物", "无 feature worktree 或产物齐全")


def cmd_verify(args) -> int:
    root = repo_root()
    rows: list[tuple[str, str, str]] = []

    def report(level: str, check: str, detail: str) -> None:
        rows.append((level, check, detail))

    report(OK, "仓库根", str(root))
    branch = branch_of(root)
    if branch == "workspace":
        report(OK, "根分支", "workspace")
    elif not (root / "code").is_dir():
        report(FAIL, "根分支", "%s 不是 workspace 仓库：先 aw.py init，或在 <repo-root> 执行" % root)
        for level, check, detail in rows:
            print("[%s] %-14s %s" % (level, check, detail))
        return 1
    else:
        report(FAIL, "根分支", "当前是 %s，应为 workspace（git checkout workspace）" % branch)

    _check_root_files(root, report)
    _check_topology(root, report)
    _check_naming(root, report)
    _check_feature_artifacts(root, report)

    fails = sum(1 for r in rows if r[0] == FAIL)
    warns = sum(1 for r in rows if r[0] == WARN)
    for level, check, detail in rows:
        print("[%s] %-14s %s" % (level, check, detail))
    print("\n结论: %d FAIL / %d WARN" % (fails, warns))
    if args.json:
        print(json.dumps(
            {"root": str(root), "branch": branch,
             "rows": [{"level": l, "check": c, "detail": d} for l, c, d in rows],
             "fails": fails, "warns": warns},
            ensure_ascii=False, indent=2))
    if fails:
        return 1
    if args.strict and warns:
        return 1
    return 0


# ---------------------------------------------------------------- audit

def _table(header: list[str], rows: list[list[str]]) -> None:
    widths = [len(h) for h in header]
    for r in rows:
        for i, cell in enumerate(r):
            widths[i] = max(widths[i], len(str(cell)))
    line = "  ".join(h.ljust(widths[i]) for i, h in enumerate(header))
    print(line)
    print("  ".join("-" * w for w in widths))
    for r in rows:
        print("  ".join(str(c).ljust(widths[i]) for i, c in enumerate(r)))


def _last_activity(root: Path, session: str) -> int | None:
    out = git("log", "--all", "--format=%ct", "--grep", "[session: %s]" % session,
              "-1", cwd=root, check=False).stdout.strip()
    return int(out) if out.isdigit() else None


def _read_registry(root: Path) -> list[dict]:
    path = root / "BA" / "dispatch" / "agent-registry.md"
    if not path.exists():
        return []
    rows = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip().startswith("|"):
            continue
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) < 4 or cells[0] in ("session_id",) or set(cells[0]) <= set("-: "):
            continue
        if cells[0].startswith("_（示例）") or cells[0].startswith("_("):
            continue
        rows.append({"session": cells[0], "host": cells[1], "role": cells[2],
                     "status": cells[3], "last_seen": cells[-1]})
    return rows


def cmd_audit(args) -> int:
    root = repo_root()
    problems = 0
    branch = branch_of(root)
    if branch != "workspace" and not (root / "code").is_dir():
        print("当前目录不是 workspace 仓库: %s" % root, file=sys.stderr)
        print("先 aw.py init 初始化，或 cd 到 <repo-root> 再执行。", file=sys.stderr)
        return 1
    print("== workspace 卫生")
    files = sorted(p for p in git_out("ls-files", cwd=root).splitlines() if p)
    status = git_out("status", "--porcelain", cwd=root)
    print("  根分支      : %s%s" % (branch, "" if branch == "workspace" else "  <-- 应为 workspace"))
    print("  跟踪文件    : %s" % (", ".join(files) or "(空)"))
    print("  工作区      : %s" % ("干净" if not status else "%d 项待处理" % len(status.splitlines())))
    if branch != "workspace" or files != sorted(ROOT_FILES):
        problems += 1

    print("\n== worktree 拓扑")
    rows = []
    for e in worktrees(root):
        rel = "." if e["path"] == root else str(e["path"].relative_to(root))
        try:
            dirty = git("status", "--porcelain", cwd=e["path"], check=False).stdout.strip()
        except OSError:
            dirty = "?"
        rows.append([rel, e["branch"] or "-", "%d" % (len(dirty.splitlines()) if dirty else 0),
                     "prunable" if e.get("prunable") else ""])
    _table(["路径", "分支", "未提交", "备注"], rows)

    print("\n== 可回收的 feature worktree")
    cleanup_rows = []
    for e in worktrees(root):
        if not e["path"].name.startswith(("feature-", "hotfix-")):
            continue
        br = e["branch"] or ""
        try:
            dirty = git("status", "--porcelain", cwd=e["path"], check=False).stdout.strip()
            ahead = git("log", "--oneline", "origin/develop..HEAD", cwd=e["path"], check=False).stdout.strip()
        except OSError:
            dirty, ahead = "?", "?"
        merged = git("branch", "--merged", "develop", "--format=%(refname:short)",
                     cwd=root, check=False).stdout.split()
        cleanup_rows.append([
            e["path"].name, br, "yes" if dirty else "no",
            "yes" if ahead else "no", "yes" if br in merged else "no",
            "可回收" if (not dirty and not ahead and br in merged) else "保留",
        ])
    if cleanup_rows:
        _table(["worktree", "分支", "脏", "未推送", "已合并", "建议"], cleanup_rows)
    else:
        print("  （无 feature/hotfix worktree）")

    print("\n== session（阈值 %d 分钟）" % args.stale_minutes)
    sessions = _read_registry(root)
    if not sessions:
        print("  （无注册记录）")
    else:
        now = _dt.datetime.now().timestamp()
        srows = []
        for s in sessions:
            ts = _last_activity(root, s["session"])
            if ts is None:
                srows.append([s["session"], s["status"], "无 commit", "?"])
                continue
            mins = int((now - ts) / 60)
            level = "stale" if mins > args.stale_minutes else "fresh"
            srows.append([s["session"], s["status"], "%d 分钟前" % mins, level])
            if level == "stale" and s["status"] == "online":
                problems += 1
        _table(["session", "登记状态", "最后活动", "判定"], srows)

    print("\n结论: %s" % ("需要处理 %d 项" % problems if problems else "干净"))
    return 0 if problems == 0 else 1


# ---------------------------------------------------------------- next-req

def _used_req_numbers(root: Path) -> set[int]:
    used: set[int] = set()

    def add_from_text(text: str) -> None:
        # 模板里的示例行以 "| _（示例）" 开头，不参与编号计算
        clean = "\n".join(line for line in (text or "").splitlines()
                           if not line.lstrip().startswith("| _"))
        used.update(int(x) for x in re.findall(r"REQ-(\d{3})", clean))

    registry = root / "BA" / "dispatch" / "req-registry.md"
    if registry.exists():
        add_from_text(registry.read_text(encoding="utf-8"))

    demands = root / "BA" / "demands"
    if demands.is_dir():
        for d in demands.glob("REQ-*"):
            m = re.match(r"REQ-(\d{3})", d.name)
            if m:
                used.add(int(m.group(1)))

    for d in root.glob("feature-REQ-*"):
        m = re.match(r"feature-REQ-(\d{3})", d.name)
        if m:
            used.add(int(m.group(1)))

    branches = git("for-each-ref", "--format=%(refname:short)",
                   "refs/heads/feature/REQ-*", cwd=root, check=False).stdout
    for line in branches.splitlines():
        m = re.search(r"REQ-(\d{3})", line)
        if m:
            used.add(int(m.group(1)))

    if git("rev-parse", "-q", "--verify", "origin/demand", cwd=root, check=False).returncode == 0:
        tree = git("ls-tree", "-r", "--name-only", "origin/demand",
                   cwd=root, check=False).stdout
        for line in tree.splitlines():
            m = re.search(r"(?:^|/)demands/REQ-(\d{3})", line)
            if m:
                used.add(int(m.group(1)))
        remote_reg = git("show", "origin/demand:dispatch/req-registry.md",
                         cwd=root, check=False).stdout
        add_from_text(remote_reg)
    return used


def _append_registry_row(text: str, row: str) -> str:
    lines = (text or "").rstrip("\n").splitlines()
    last = -1
    for i, line in enumerate(lines):
        if line.startswith("|"):
            last = i
    if last >= 0:
        lines.insert(last + 1, row)
    else:
        lines.append(row)
    return "\n".join(lines) + "\n"


def _reserve_req(root: Path, number: int, agent: str) -> bool:
    """在 demand 上追加一行占位并 push；非快进则返回 False 由调用方重试。"""
    if not _has_remote(root):
        return True
    tmp = Path(tempfile.mkdtemp(prefix="aw-req-"))
    try:
        added = git("worktree", "add", "--detach", "--quiet", str(tmp),
                    "origin/demand", cwd=root, check=False)
        if added.returncode != 0:
            return False
        reg = tmp / "dispatch" / "req-registry.md"
        text = reg.read_text(encoding="utf-8") if reg.exists() else (
            "# REQ 编号认领表（只读快照）\n\n"
            "| REQ | 名称 | owner (session) | 认领时间 | 状态 |\n"
            "|-----|------|-----------------|----------|------|\n"
        )
        row = "| REQ-%03d | _reserved_ | %s | %s | 草稿 |" % (
            number, agent, _dt.datetime.now().strftime("%Y-%m-%d %H:%M"))
        write_text(reg, _append_registry_row(text, row))
        ident = ensure_identity(tmp)
        git(*ident, "add", "dispatch/req-registry.md", cwd=tmp)
        git(*ident, "commit", "-q", "-m", "[BA] reserve REQ-%03d %s" % (number, agent), cwd=tmp)
        pushed = git("push", "-q", "origin", "HEAD:refs/heads/demand",
                     cwd=tmp, check=False, timeout=30)
        return pushed.returncode == 0
    except (GitError, OSError):
        return False
    finally:
        git("worktree", "remove", "--force", str(tmp), cwd=root, check=False)
        shutil.rmtree(tmp, ignore_errors=True)


def cmd_next_req(args) -> int:
    root = repo_root()
    ident = None
    if getattr(args, "reserve", False):
        ident = resolve_identity(root)
    if not getattr(args, "no_fetch", False):
        git("fetch", "-q", "origin", "demand", cwd=root, check=False, timeout=20)

    if not getattr(args, "reserve", False):
        used = _used_req_numbers(root)
        nxt = (max(used) + 1) if used else 1
        print("REQ-%03d" % nxt)
        return 0

    for _ in range(3):
        used = _used_req_numbers(root)
        nxt = (max(used) + 1) if used else 1
        if _reserve_req(root, nxt, ident["agent_id"]):
            print("REQ-%03d" % nxt)
            return 0
        git("fetch", "-q", "origin", "demand", cwd=root, check=False, timeout=20)
        time.sleep(0.5)
    print("RESERVE_FAILED 连试 3 次都被人抢先；先 git pull --rebase origin demand 再试。",
          file=sys.stderr)
    return 3



# ---------------------------------------------------------------- init

def _copy_template(dst: Path, name: str, replace: dict | None = None) -> None:
    text = read_template(name)
    for k, v in (replace or {}).items():
        text = text.replace(k, v)
    write_text(dst, text)


def cmd_init(args) -> int:
    target = Path(args.dir).resolve()
    if target.exists() and any(target.iterdir()):
        print("目录非空，拒绝初始化: %s" % target, file=sys.stderr)
        return 2
    target.mkdir(parents=True, exist_ok=True)
    name = args.name or target.name

    print("→ git init  %s" % target)
    git("init", "-q", cwd=target)
    if (target / ".git" / "HEAD").exists():
        git("checkout", "-q", "-b", "workspace", cwd=target, check=False)

    ident = ensure_identity(target)

    # 1) workspace 根容器
    _copy_template(target / "README.md", "root-readme.md.tpl",
                   {"{项目名称}": name, "{一句话说明项目做什么、给谁用}": args.description or "（待补充）"})
    _copy_template(target / ".gitignore", "root-gitignore.tpl")
    git("add", "README.md", ".gitignore", cwd=target)
    commit(target, "[Workspace] 初始化导航 + 双层防御 .gitignore", ident)
    print("  ✓ workspace: 2 个文件")

    # 2) main（orphan）
    git("checkout", "-q", "--orphan", "main", cwd=target)
    git("reset", "-q", cwd=target)
    _clean_worktree(target)
    (target / ".gitignore").unlink(missing_ok=True)
    write_text(target / "README.md", "# %s\n" % name)
    git("add", "README.md", cwd=target)
    commit(target, "[Init] main branch placeholder", ident)
    print("  ✓ main")

    # 3) develop
    git("checkout", "-q", "-b", "develop", "main", cwd=target)
    print("  ✓ develop")

    # 4) demand（orphan）
    git("checkout", "-q", "--orphan", "demand", cwd=target)
    git("reset", "-q", cwd=target)
    _clean_worktree(target)
    _copy_template(target / "README.md", "ba-readme.md.tpl")
    _copy_template(target / ".gitignore", "ba-gitignore.tpl")
    for tpl, dst in [
        ("agent-registry.md.tpl", "dispatch/agent-registry.md"),
        ("req-registry.md.tpl", "dispatch/req-registry.md"),
        ("lease-registry.json.tpl", "dispatch/lease-registry.json"),
        ("dispatch-rules.md.tpl", "dispatch/rules.md"),
        ("cleanup-log.md.tpl", "dispatch/cleanup-log.md"),
    ]:
        _copy_template(target / dst, tpl)
    for d in ("demands", "bugs", "backlog/inbox", "backlog/refined", "sprint", "decisions"):
        write_text(target / d / ".gitkeep", "")
    _copy_template(target / "bugs" / "buglist.md", "buglist.md.tpl")
    git("add", "-A", cwd=target)
    commit(target, "[Init] 需求管理分支（含 bootstrap）", ident)
    print("  ✓ demand")

    # 5) deploy（orphan）
    git("checkout", "-q", "--orphan", "deploy", cwd=target)
    git("reset", "-q", cwd=target)
    _clean_worktree(target)
    _copy_template(target / "README.md", "deploy-readme.md.tpl")
    _copy_template(target / ".gitignore", "deploy-gitignore.tpl")
    for d in ("apps", "environments", "releases", "scripts", "argocd/applications", "argocd/bootstrap"):
        write_text(target / d / ".gitkeep", "")
    git("add", "-A", cwd=target)
    commit(target, "[Init] 部署分支", ident)
    print("  ✓ deploy")

    # 6) 回 workspace 并建平铺 worktree
    _clean_worktree(target)
    git("checkout", "-q", "workspace", cwd=target)
    for path, branch in (("code", "develop"), ("BA", "demand"), ("Deploy", "deploy")):
        git("worktree", "add", path, branch, cwd=target)
        print("  ✓ worktree %-6s → %s" % (path, branch))

    # 7) develop 的 .gitignore（追踪 .local/）
    code = target / "code"
    _copy_template(code / ".gitignore", "code-gitignore.tpl")
    git("add", ".gitignore", cwd=code)
    commit(code, "[Init] 忽略 .local/", ident)
    print("  ✓ code/.gitignore")

    for d in ("code", "BA", "Deploy"):
        for sub in ("discussions", "analysis", "drafts", "references"):
            (target / d / ".local" / sub).mkdir(parents=True, exist_ok=True)

    # 8) 远程（不自动 push）
    if args.remote:
        git("remote", "add", "origin", args.remote, cwd=target, check=False)
        print("  ✓ origin = %s" % args.remote)
        if args.push:
            git("push", "-u", "origin", "workspace", "main", "develop", "demand", "deploy", cwd=target)
            print("  ✓ pushed")

    print("\n完成。下一步：")
    print("  cd %s" % target)
    print("  python %s verify" % Path(__file__).as_posix())
    if args.remote and not args.push:
        print("  git push -u origin workspace main develop demand deploy   # 需要时手动执行")
    print("  # 然后把远程默认分支改为 workspace")
    return 0


# ---------------------------------------------------------------- migrate

def _move_untracked(root: Path, files: list[str], dest: Path) -> None:
    for rel in files:
        src = root / rel
        if not src.exists():
            continue
        dst = dest / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(src), str(dst))


def _remove_empty_dirs(root: Path) -> None:
    for path in sorted(root.rglob("*"), key=lambda p: len(p.parts), reverse=True):
        if path.is_dir() and ".git" not in path.parts and not any(path.iterdir()):
            try:
                path.rmdir()
            except OSError:
                pass


def cmd_migrate(args) -> int:
    root = repo_root()
    if branch_of(root) == "workspace":
        print("已经是 workspace 布局，无需迁移。", file=sys.stderr)
        return 2
    main_branch = args.main or branch_of(root)
    if not main_branch or main_branch in ("HEAD", "workspace"):
        print("无法确定主分支，请用 --main 指定。", file=sys.stderr)
        return 2

    dirty = git_out("status", "--porcelain", "--untracked-files=no", cwd=root)
    if dirty:
        print("有未提交的已跟踪改动，先 commit 或 stash：\n%s" % dirty, file=sys.stderr)
        return 2
    if len(worktrees(root)) > 1:
        print("已存在多个 worktree，请先手工整理。", file=sys.stderr)
        return 2

    backup = Path(args.backup) if args.backup else root.parent / ("backup-%s.git" % _dt.datetime.now().strftime("%Y%m%d%H%M%S"))
    if not args.no_backup:
        print("→ 备份 %s" % backup)
        git("clone", "--mirror", str(root), str(backup))
    if not args.yes:
        print("\n即将迁移 %s（主分支 %s）。确认继续请输入 yes：" % (root, main_branch))
        if input().strip().lower() not in ("yes", "y"):
            print("已取消。")
            return 2

    tracked = [p for p in git_out("ls-tree", "-r", "--name-only", main_branch, cwd=root).splitlines() if p]
    untracked = [p for p in git_out("ls-files", "--others", "--exclude-standard", cwd=root).splitlines() if p]
    print("  跟踪文件 %d 个，本地未跟踪 %d 个" % (len(tracked), len(untracked)))

    print("→ 建立 workspace 根容器")
    git("checkout", "-q", "--orphan", "workspace", cwd=root)
    git("reset", "-q", cwd=root)
    ident = ensure_identity(root)
    _copy_template(root / ".gitignore", "root-gitignore.tpl")
    _copy_template(root / "README.md", "root-readme.md.tpl",
                   {"{项目名称}": root.name, "{一句话说明项目做什么、给谁用}": "（迁移自 %s）" % main_branch})
    git("add", "README.md", ".gitignore", cwd=root)
    commit(root, "[Workspace] 迁移：初始化根容器", ident)

    aside = Path(tempfile.mkdtemp(prefix="aw-aside-"))
    try:
        _move_untracked(root, untracked, aside)
        for rel in tracked:
            if rel in ROOT_FILES:
                continue
            p = root / rel
            if not p.exists():
                continue
            if p.is_dir() and not p.is_symlink():
                shutil.rmtree(p, ignore_errors=True)   # 子模块（gitlink）
            else:
                p.unlink()
        _remove_empty_dirs(root)

    finally:
        pass

    print("→ 建立 demand / deploy")
    git("checkout", "-q", "--orphan", "demand", cwd=root)
    git("reset", "-q", cwd=root)
    _clean_worktree(root)
    _copy_template(root / "README.md", "ba-readme.md.tpl")
    _copy_template(root / ".gitignore", "ba-gitignore.tpl")
    for tpl, dst in [
        ("agent-registry.md.tpl", "dispatch/agent-registry.md"),
        ("req-registry.md.tpl", "dispatch/req-registry.md"),
        ("lease-registry.json.tpl", "dispatch/lease-registry.json"),
        ("dispatch-rules.md.tpl", "dispatch/rules.md"),
        ("cleanup-log.md.tpl", "dispatch/cleanup-log.md"),
    ]:
        _copy_template(root / dst, tpl)
    for d in ("demands", "backlog/inbox", "backlog/refined", "sprint", "decisions"):
        write_text(root / d / ".gitkeep", "")
    git("add", "-A", cwd=root)
    commit(root, "[Init] 需求管理分支（含 bootstrap）", ident)

    git("checkout", "-q", "--orphan", "deploy", cwd=root)
    git("reset", "-q", cwd=root)
    _clean_worktree(root)
    _copy_template(root / "README.md", "deploy-readme.md.tpl")
    _copy_template(root / ".gitignore", "deploy-gitignore.tpl")
    for d in ("apps", "environments", "releases", "scripts", "argocd/applications", "argocd/bootstrap"):
        write_text(root / d / ".gitkeep", "")
    git("add", "-A", cwd=root)
    commit(root, "[Init] 部署分支", ident)

    _clean_worktree(root)
    git("checkout", "-q", "workspace", cwd=root)
    git("worktree", "add", "code", main_branch, cwd=root)
    for item in sorted(aside.rglob("*")):
        if item.is_file():
            rel = item.relative_to(aside)
            dst = root / "code" / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(item), str(dst))
    shutil.rmtree(aside, ignore_errors=True)
    git("worktree", "add", "BA", "demand", cwd=root)
    git("worktree", "add", "Deploy", "deploy", cwd=root)

    print("\n迁移完成。还需要你手工做：")
    print("  1. 远程默认分支改为 workspace（GitHub/GitLab settings）")
    print("  2. 各 worktree 的 .gitignore 加 .local/（develop/demand/deploy 各自提交）")
    print("  3. CI 显式 checkout %s" % main_branch)
    print("  4. 通知协作者重新 clone")
    print("  5. 跑 python %s verify 自检" % Path(__file__).as_posix())
    return 0


# ---------------------------------------------------------------- claim / queue
#
# 同机多 BA 共享一个仓库时的认领层：
#   - 身份：AW_AGENT_ID（稳定槽位）+ AW_SESSION_ID / DSH_SESSION_ID（本次启动）
#   - 互斥：OS 文件锁（进程退出自动释放）
#   - 状态：一个任务一个文件，避免整表覆盖
#   - WIP：每个 agent_id 同时只能持有 1 个任务，由工具强制，不靠提醒

AW_DIR = ".aw"
CLAIM_STATES = ("active", "blocked", "review")


def aw_path(root: Path, *parts: str) -> Path:
    path = root / AW_DIR
    for part in parts:
        path = path / part
    return path


def aw_init(root: Path) -> None:
    for sub in ("locks", "claims", "sessions", "archive", "outbox"):
        aw_path(root, sub).mkdir(parents=True, exist_ok=True)
    queue = aw_path(root, "queue.json")
    if not queue.exists():
        write_text(queue, "[]\n")


def pid_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    if os.name == "nt":
        try:
            import ctypes

            kernel32 = ctypes.windll.kernel32
            handle = kernel32.OpenProcess(0x1000, False, pid)  # QUERY_LIMITED_INFORMATION
            if not handle:
                return False
            code = ctypes.c_ulong()
            ok = kernel32.GetExitCodeProcess(handle, ctypes.byref(code))
            kernel32.CloseHandle(handle)
            return bool(ok) and code.value == 259  # STILL_ACTIVE
        except Exception:
            return False
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


SESSION_TTL_SECONDS = 1800


def _session_alive(rec: dict, ttl: int = SESSION_TTL_SECONDS) -> bool:
    """存活判定：显式退出 > 同机 pid > 心跳新鲜度。"""
    if not rec:
        return False
    if rec.get("status") == "offline":
        return False
    if rec.get("host") == socket.gethostname():
        pid = int(rec.get("pid") or 0)
        if pid and pid_alive(pid):
            return True
    seen = rec.get("last_seen") or ""
    try:
        ts = _dt.datetime.fromisoformat(seen).timestamp()
    except ValueError:
        return False
    return (time.time() - ts) < ttl


SESSION_ENV = (
    ("AW_SESSION_ID", "AW_SESSION_ID"),
    ("PI_SESSION_ID", "PI_SESSION_ID"),
    ("DSH_SESSION_ID", "DSH_SESSION_ID"),
    ("CLAUDE_SESSION_ID", "CLAUDE_SESSION_ID"),
)

SESSION_MAP_VERSION = 2
SESSION_MAP_THROTTLE_SECONDS = 60
SESSION_MAP_TTL_SECONDS = 120 * 60
SESSION_MAP_MAX_SESSIONS = 8
SESSION_GENERATED_SOURCES = ("generated", "mcp")


def _resolve_session() -> tuple[str, str]:
    """会话 id 与来源：--session > AW_SESSION_ID > PI > DSH > CLAUDE > proc-pid。"""
    forced = (os.environ.get("AW_SESSION_SOURCE") or "").strip()
    for key, label in SESSION_ENV:
        value = (os.environ.get(key) or "").strip()
        if value:
            if key == "AW_SESSION_ID" and forced:
                return value, forced
            return value, label
    return "proc-%d" % os.getpid(), "generated"


def _map_source(source: str) -> str:
    value = (source or "").strip()
    return value[4:] if value.startswith("env:") else value


BY_SESSION_MAX = 500
BY_SESSION_TTL_DAYS = 7


def _by_session_path(root: Path, session_id: str) -> Path:
    return aw_core.session_index_path(root, session_id)


def _gc_by_session(root: Path) -> None:
    """best-effort GC：最多 500 条，超过 7 天删除；不加锁。"""
    folder = aw_path(root, "sessions", "by-session")
    if not folder.is_dir():
        return
    now = time.time()
    files = []
    for item in folder.glob("*.json"):
        try:
            st = item.stat()
        except OSError:
            continue
        if now - st.st_mtime > BY_SESSION_TTL_DAYS * 86400:
            try:
                item.unlink()
            except OSError:
                pass
            continue
        files.append((st.st_mtime, item))
    if len(files) <= BY_SESSION_MAX:
        return
    for _, item in sorted(files)[:len(files) - BY_SESSION_MAX]:
        try:
            item.unlink()
        except OSError:
            pass


def _lookup_session_agent(root: Path, session_id: str) -> str:
    data = read_json(_by_session_path(root, session_id), {})
    return (data.get("agent_id") or "").strip()


def _write_session_map(root: Path, agent_id: str, record: dict, source: str,
                       quiet: bool = False, authoritative: bool = True) -> None:
    """写权威映射 + 反向映射；失败只 warn。

    - 只在真实会话来源下写；generated / mcp / AW_FROM_MCP=1 跳过；
    - 同 session_id 60 秒内不重复写；
    - sessions 保留最近 8 条；120 分钟内出现不同 id 时追加并 warn；
    - 每 agent 一个文件，write_json 原子替换，无需共享锁。
    """
    if os.environ.get("AW_MAP_WRITE") != "1":
        return
    if os.environ.get("AW_FROM_MCP") == "1":
        return
    if (source or "").strip() in SESSION_GENERATED_SOURCES:
        return
    session_id = (record.get("session_id") or "").strip()
    if not session_id:
        return
    path = aw_path(root, "sessions", "%s.map.json" % agent_id)
    by_path = _by_session_path(root, session_id)
    owner = _lookup_session_agent(root, session_id)
    if owner and owner != agent_id:
        authoritative = False
    old = read_json(path, {})
    same = old.get("session_id") == session_id and old.get("map_version") == SESSION_MAP_VERSION
    if same and by_path.exists():
        age = _age_seconds(old.get("updated_at"))
        if age is not None and age < SESSION_MAP_THROTTLE_SECONDS:
            return

    now = _now()
    entries = []
    raw = old.get("sessions")
    if isinstance(raw, list):
        for item in raw:
            if isinstance(item, dict) and item.get("session_id"):
                entries.append({
                    "session_id": str(item["session_id"]),
                    "source": str(item.get("source") or ""),
                    "at": str(item.get("at") or ""),
                })
    if not entries and old.get("session_id"):
        entries.append({
            "session_id": str(old["session_id"]),
            "source": str(old.get("session_source") or ""),
            "at": str(old.get("updated_at") or now),
        })

    recent = [e for e in entries
              if e["session_id"] != session_id
              and (_age_seconds(e.get("at")) or 0) < SESSION_MAP_TTL_SECONDS]
    if recent and not quiet:
        print("warn: agent %s 在 120 分钟内有多个会话（%s）；消费方需按 session 区分"
              % (agent_id, ", ".join(e["session_id"] for e in recent)), file=sys.stderr)

    entries = [e for e in entries if e["session_id"] != session_id]
    entries.append({"session_id": session_id,
                    "source": _map_source(source), "at": now})
    entries = entries[-SESSION_MAP_MAX_SESSIONS:]

    data = {
        "agent_id": agent_id,
        "session_id": session_id,
        "session_source": _map_source(source),
        "session_authoritative": authoritative,
        "sessions": entries,
        "host": socket.gethostname(),
        "cwd": str(Path.cwd()),
        "pid": 0,
        "updated_at": now,
        "map_version": SESSION_MAP_VERSION,
    }
    failed = False
    try:
        write_json(path, data)
    except OSError as exc:
        failed = True
        if not quiet:
            print("warn: 写会话映射失败（不影响命令）: %s" % exc, file=sys.stderr)
    if authoritative and not session_id.startswith("proc-"):
        try:
            write_json(by_path, {
                "session_id": session_id,
                "agent_id": agent_id,
                "source": _map_source(source),
                "updated_at": now,
            })
            _gc_by_session(root)
        except OSError as exc:
            if not failed and not quiet:
                print("warn: 写反向会话映射失败（不影响命令）: %s" % exc, file=sys.stderr)


def _claim_session_state(rec: dict, claim: dict, ttl: int = SESSION_TTL_SECONDS) -> str:
    """alive / dead / superseded。

    superseded = 会话还活着，但不是当初认领的那个 session（同 agent 槽位换了会话）。
    这种情况保留认领、只打标记，避免旧会话仍在跑时把活 requeue 给别人。
    """
    if not _session_alive(rec, ttl):
        return "dead"
    claimed = (claim.get("session_id") or "").strip()
    current = (rec.get("session_id") or "").strip()
    if claimed and current and claimed != current:
        return "superseded"
    return "alive"


def terminal_anchor() -> str:
    """终端级锚点：同一个终端里的命令共享，不同终端互不相同。

    不依赖 agent 工具注入环境变量——WT_SESSION 等由终端自己设置。
    """
    for key in ("WT_SESSION", "TERM_SESSION_ID", "TMUX_PANE", "SSH_TTY", "TTY"):
        value = (os.environ.get(key) or "").strip()
        if value:
            return "%s=%s" % (key, value)
    return ""


def _binding_key(anchor: str) -> str:
    return "%s|%s" % (socket.gethostname(), anchor)


def load_bindings(root: Path) -> dict:
    return read_json(aw_path(root, "identities.json"), {})


def save_bindings(root: Path, data: dict) -> None:
    write_json(aw_path(root, "identities.json"), data)


ROSTER_REL = ("BA", "plan", "agents.json")


def roster_path(root: Path) -> Path:
    return root.joinpath(*ROSTER_REL)


def load_roster(root: Path) -> list[dict]:
    data = read_json(roster_path(root), {})
    agents = data.get("agents") if isinstance(data, dict) else None
    return [a for a in (agents or []) if isinstance(a, dict) and a.get("id")]


def save_roster(root: Path, agents: list[dict]) -> None:
    write_json(roster_path(root), {"agents": agents})


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def planner_token_ok(root: Path, token: str) -> bool:
    """调用者是否持有任一 active Planner 的有效令牌。"""
    if not token:
        return False
    digest = hash_token(token)
    return any(
        a.get("role") == "planner"
        and a.get("status", "active") == "active"
        and a.get("token_hash") == digest
        for a in load_roster(root)
    )


def active_agents(root: Path) -> set[str]:
    return {a["id"] for a in load_roster(root) if a.get("status", "active") == "active"}


def validate_recipients(root: Path, to: list[str], cc: list[str], force: bool = False) -> None:
    """收件人必须是已注册且 active 的 agent（或 all / role:x 组）。"""
    if force:
        return
    roster = load_roster(root)
    if not roster:
        return  # 未配置 roster：保持向后兼容，不拦
    known = {a["id"]: a for a in roster}
    active = active_agents(root)
    for token in [t for t in to + cc if t]:
        if token == "all":
            if not active:
                raise GitError("没有 active 的 agent，无法广播")
            continue
        if token.startswith("role:"):
            role = token[5:]
            if not any(a.get("role") == role and a["id"] in active for a in roster):
                raise GitError("没有 active 的 role:%s" % role)
            continue
        if token not in known:
            sample = ", ".join(sorted(known)[:8])
            raise GitError("未注册的 agent: %s\n已注册: %s" % (token, sample or "（空）"))
        if token not in active:
            raise GitError("%s 不是 active 状态（Planner 可用 agent activate 恢复）" % token)


def bind_identity(root: Path, key: str, name: str, force: bool = False) -> tuple[bool, str | None]:
    """原子绑定：加锁读-改-写，避免并发丢绑定。"""
    with FileLock(aw_path(root, "locks", "identities.lock"), timeout=10):
        bindings = load_bindings(root)
        old = (bindings.get(key) or {}).get("agent_id")
        if old and old != name and not force:
            return False, old
        bindings[key] = {"agent_id": name, "bound_at": _now()}
        save_bindings(root, bindings)
        return True, old


def _assert_bus_writer(root: Path, ident: dict) -> None:
    """bus 只允许 BA / Planner 写入；子 agent 必须回到自己的 BA。"""
    role = (os.environ.get("AW_ROLE") or ident.get("role") or "ba").strip().lower()
    if role not in ("ba", "planner"):
        raise GitError(
            "bus 只允许 BA / Planner 使用；子 agent 请与你的 BA 交互，不要直接发消息。"
        )
    roster = load_roster(root)
    if roster:
        entry = next((a for a in roster if a["id"] == ident["agent_id"]), None)
        if entry and entry.get("status", "active") != "active":
            raise GitError(
                "agent %s 尚未激活（%s）；请让 Planner 执行 agent_activate。"
                % (ident["agent_id"], entry.get("status"))
            )
        if entry and (entry.get("role") or "ba").strip().lower() not in ("ba", "planner"):
            raise GitError(
                "已注册角色 %s 不能使用 bus；子 agent 请与你的 BA 交互。"
                % entry.get("role")
            )


def resolve_identity(root: Path, role: str = "ba", rebind: bool = False) -> dict:
    aw_init(root)
    env_role = (os.environ.get("AW_ROLE") or "").strip().lower()
    if env_role:
        role = env_role
    explicit = (os.environ.get("AW_AGENT_ID") or "").strip()
    no_bind = os.environ.get("AW_NO_BIND") == "1"
    anchor = "" if no_bind else terminal_anchor()
    bindings = load_bindings(root)
    key = _binding_key(anchor) if anchor else ""
    bound = bindings.get(key, {})
    source = os.environ.get("AW_AGENT_SOURCE") or ("env AW_AGENT_ID" if explicit else "")

    if explicit:
        agent_id = explicit
        if anchor:
            ok, old = bind_identity(root, key, agent_id, force=rebind)
            if not ok:
                raise GitError(
                    "这个终端已经绑定 %s，不能改名成 %s。\n"
                    "要改绑定：aw.py agent bind %s --force" % (old, agent_id, agent_id)
                )
            source = source or "--agent"
    elif bound and bound.get("agent_id"):
        agent_id = bound["agent_id"]
        source = "terminal"
    else:
        raise IdentityError(
            "MISSING_AGENT_ID\n"
            "还没有 agent 名称，不能继续。\n"
            "提供 agent 名称（三选一）：\n"
            "  1) 显式参数：aw.py --agent pcA-ba-1 agent whoami\n"
            "  2) 终端绑定：aw.py agent bind pcA-ba-1（一次，本终端记住）\n"
            "  3) 环境变量：AW_AGENT_ID=pcA-ba-1"
        )
    session_id, session_source = _resolve_session()
    # 会话文件按 agent 槽位归并：一个槽位同时只有一个活会话
    aw_init(root)
    path = aw_path(root, "sessions", "%s.json" % agent_id)
    old = read_json(path, {})
    generated = session_source in SESSION_GENERATED_SOURCES
    mcp_session_id = session_id if generated else ""
    if generated:
        old_session = (old.get("session_id") or "").strip()
        if old_session:
            session_id = old_session
            session_source = old.get("session_source") or session_source
            authoritative = bool(old.get(
                "session_authoritative",
                session_source not in SESSION_GENERATED_SOURCES))
        else:
            authoritative = False
    else:
        authoritative = True
    agent_pid = int(os.environ.get("AW_AGENT_PID") or 0)
    if not agent_pid and old.get("pid") and pid_alive(int(old["pid"])):
        agent_pid = int(old["pid"])
    roster = load_roster(root)
    entry = next((a for a in roster if a.get("id") == agent_id), None)
    if entry and entry.get("token_hash"):
        supplied = (os.environ.get("AW_AGENT_TOKEN") or "").strip()
        if not supplied or hashlib.sha256(supplied.encode("utf-8")).hexdigest() != entry["token_hash"]:
            raise GitError(
                "BAD_TOKEN\n"
                "该 agent 已启用令牌校验。请用 --token 或 AW_AGENT_TOKEN 提供注册时打印的令牌。"
            )

    record = {
        "agent_id": agent_id,
        "session_id": session_id,
        "session_source": session_source,
        "session_authoritative": authoritative,
        "pid": agent_pid,
        "host": socket.gethostname(),
        "role": role,
        "cwd": str(Path.cwd()),
        "started_at": old.get("started_at") or _now(),
        "last_seen": _now(),
        "source": source,
    }
    if mcp_session_id:
        record["mcp_session_id"] = mcp_session_id
    if not generated and os.environ.get("AW_MAP_WRITE") == "1":
        owner = _lookup_session_agent(root, session_id)
        if owner and owner != agent_id:
            authoritative = False
            record["session_authoritative"] = False
            print("warn: session %s 已属于 %s，%s 的映射标记为非权威"
                  % (session_id, owner, agent_id), file=sys.stderr)
    resolved_by = (os.environ.get("AW_AGENT_RESOLVED_BY") or "").strip()
    if resolved_by:
        record["resolved_by"] = resolved_by
    if _is_subagent():
        # 子 agent 的工具调用也走这个进程环境：不覆盖槽位的会话记录与权威映射，
        # 否则会把 session_id 改成子会话（随后唤醒插件判定 session 不一致而自禁）。
        record["subagent"] = True
        old_session = (old.get("session_id") or "").strip()
        if old_session:
            record["session_id"] = old_session
            record["session_source"] = old.get("session_source") or record["session_source"]
        return record
    session_written = True
    try:
        write_json(path, record)
    except OSError as exc:
        session_written = False
        print("warn: 写会话记录失败（不影响命令）: %s" % exc, file=sys.stderr)
    _write_session_map(root, agent_id, record, session_source,
                       quiet=not session_written, authoritative=authoritative)
    return record


def load_claims(root: Path) -> list[dict]:
    claims = []
    for path in sorted(aw_path(root, "claims").glob("*.json")):
        data = read_json(path, None)
        if isinstance(data, dict) and data.get("req"):
            data["_path"] = str(path)
            claims.append(data)
    return claims


def load_queue(root: Path) -> list[dict]:
    data = read_json(aw_path(root, "queue.json"), [])
    return data if isinstance(data, list) else []


def save_queue(root: Path, queue: list[dict]) -> None:
    write_json(aw_path(root, "queue.json"), queue)


def claim_path(root: Path, req: str) -> Path:
    return aw_path(root, "claims", "%s.json" % req)


def holding_claim(claims: list[dict], agent_id: str) -> dict | None:
    for c in claims:
        if c.get("agent_id") == agent_id and c.get("state", "active") in CLAIM_STATES:
            return c
    return None


def archive_claim(root: Path, claim: dict, reason: str) -> None:
    """把认领移出 claims/：归档 + 从活动集合中删除。"""
    data = {k: v for k, v in claim.items() if k != "_path"}
    data["released_at"] = _now()
    data["release_reason"] = reason
    stamp = _dt.datetime.now().strftime("%Y%m%d%H%M%S")
    write_json(aw_path(root, "archive", "%s-%s.json" % (claim["req"], stamp)), data)
    Path(claim["_path"]).unlink(missing_ok=True)


def requeue(root: Path, claim: dict, queue: list[dict], source: str) -> None:
    if not any(q["req"] == claim["req"] for q in queue):
        queue.insert(0, {"req": claim["req"], "title": claim.get("title", ""),
                         "added_at": _now(), "source": source})


def _mark_superseded(claim: dict, session: dict) -> bool:
    if claim.get("superseded"):
        return False
    data = {k: v for k, v in claim.items() if k != "_path"}
    data.update({
        "superseded": True,
        "superseded_at": _now(),
        "superseded_live_session": session.get("session_id"),
    })
    write_json(Path(claim["_path"]), data)
    claim.update({k: v for k, v in data.items()})
    return True


def _reap_dead(root: Path, claims: list[dict], queue: list[dict]) -> int:
    """死会话：归档并退回队列；同槽位换会话：保留认领、标 superseded。"""
    reaped = 0
    for c in claims:
        session = read_json(aw_path(root, "sessions", "%s.json" % c.get("agent_id", "")), {})
        state = _claim_session_state(session, c)
        if state == "dead":
            requeue(root, c, queue, "recovered")
            archive_claim(root, c, "dead-session")
            reaped += 1
        elif state == "superseded":
            _mark_superseded(c, session)
    return reaped


def _create_worktree(root: Path, req: str, base: str) -> None:
    name = "feature-%s" % req
    branch = "feature/%s" % req
    path = root / name
    if path.exists():
        cur = git("rev-parse", "--abbrev-ref", "HEAD", cwd=path, check=False).stdout.strip()
        if cur == branch:
            return
        raise GitError("%s 已存在且不在 %s 上（当前 %s）" % (name, branch, cur))
    has_branch = git("rev-parse", "--verify", "--quiet", "refs/heads/%s" % branch,
                     cwd=root, check=False).returncode == 0
    last = None
    # 同一仓库并发 worktree add 会撞 .git/worktrees 锁，这里用项目锁串行化
    with FileLock(aw_path(root, "locks", "worktree.lock"), timeout=30):
        for attempt in range(5):
            try:
                if has_branch:
                    git("worktree", "add", name, branch, cwd=root)
                else:
                    git("worktree", "add", name, "-b", branch, base, cwd=root)
                return
            except GitError as exc:
                last = exc
                time.sleep(0.3 * (2 ** attempt))
    raise GitError("创建 worktree 失败（重试 5 次）: %s" % last)


def _write_manifest(root: Path, req: str, ident: dict, lease: dict | None = None) -> None:
    wt = root / ("feature-%s" % req)
    if not wt.exists():
        return
    demands = root / "BA" / "demands"
    demand_dir = next((p for p in demands.glob("%s-*" % req)), demands / req) if demands.is_dir() else demands / req
    try:
        demand_rel = demand_dir.relative_to(root).as_posix()
    except ValueError:
        demand_rel = "BA/demands/%s" % req
    manifest = {
        "req": req,
        "branch": "feature/%s" % req,
        "agent_id": ident["agent_id"],
        "session_id": ident["session_id"],
        "owner": ident["agent_id"],
        "base_branch": "develop",
        "created_at": _now(),
        "demand_dir": demand_rel,   # 仓库相对路径，跨机可读
    }
    if lease:
        manifest.update({
            "lease_id": lease.get("lease_id", ""),
            "lease_fence": lease.get("fence", 0),
            "lease_expires_at": lease.get("expires_at", ""),
            "lease_granted_by": lease.get("granted_by", ""),
        })
    write_json(wt / FEATURE_META / "manifest.json", manifest)
    # 把分配记录提交进 feature 分支：既是审计，也让工作区保持干净（便于回收）
    ident_args = ensure_identity(wt)
    git(*ident_args, "add", "%s/manifest.json" % FEATURE_META, cwd=wt, check=False)
    git(*ident_args, "commit", "-q", "-m", "[BA] 分配 %s → %s" % (req, ident["agent_id"]),
        cwd=wt, check=False)


def cmd_claim(args) -> int:
    _reject_subagent("claim")
    root = repo_root()
    ident = resolve_identity(root, role=args.role)
    action = args.action
    aw_init(root)

    if action == "whoami":
        claims = load_claims(root)
        mine = holding_claim(claims, ident["agent_id"])
        print("agent_id  : %s" % ident["agent_id"])
        print("session   : %s" % ident["session_id"])
        print("role      : %s" % ident["role"])
        print("repo      : %s" % root)
        print("holding   : %s" % (mine["req"] if mine else "-"))
        return 0

    if action == "list":
        claims = load_claims(root)
        if not claims:
            print("（无认领）")
            return 0
        rows = []
        for c in claims:
            rows.append([c["req"], c.get("agent_id", "-"), c.get("state", "-"),
                         (c.get("lease_id") or "-"), c.get("worktree", "-"),
                         c.get("claimed_at", "-")[11:19]])
        _table(["REQ", "agent", "state", "lease", "worktree", "claimed"], rows)
        return 0

    if action == "next":
        blocked = _gate_pending(root, ident, getattr(args, "ignore_pending", False))
        if blocked:
            return blocked
        if not getattr(args, "ignore_unread", False):
            unread = _unread_for(root, ident)
            if unread:
                print("UNREAD_MESSAGES %d" % len(unread))
                for m in unread[:5]:
                    print("  %s %s %s" % (m.get("at", ""), m.get("from", ""), m.get("type", "")))
                print("先处理消息：aw.py msg inbox（或让 notifier 读完），再 claim。")
                return 4
        with FileLock(aw_path(root, "locks", "claims.lock")):
            claims = load_claims(root)
            queue = load_queue(root)
            _reap_dead(root, claims, queue)
            claims = load_claims(root)
            mine = holding_claim(claims, ident["agent_id"])
            if mine:
                save_queue(root, queue)
                print("ALREADY_HOLDING %s" % mine["req"])
                return 3
            taken = {c["req"] for c in claims if c.get("state") in CLAIM_STATES}
            candidate = next((q for q in queue if q["req"] not in taken), None)
            if not candidate:
                save_queue(root, queue)
                print("QUEUE_EMPTY")
                return 3
            req = candidate["req"]
            lease, lease_error = _claim_lease_guard(
                root, req, "feature/%s" % req, ident, getattr(args, "lease", ""))
            if lease_error is not None:
                save_queue(root, queue)
                print("%s %s" % lease_error)
                return 3
            claim = {
                "req": req,
                "title": candidate.get("title", ""),
                "agent_id": ident["agent_id"],
                "session_id": ident["session_id"],
                "worktree": "feature-%s" % req,
                "state": "active",
                "claimed_at": _now(),
            }
            claim.update(_lease_fields(lease))
            write_json(claim_path(root, req), claim)
            queue = [q for q in queue if q["req"] != req]
            save_queue(root, queue)
        return _finish_claim(root, req, ident, lease)

    if action == "take":
        blocked = _gate_pending(root, ident, getattr(args, "ignore_pending", False))
        if blocked:
            return blocked
        req = args.req.upper()
        with FileLock(aw_path(root, "locks", "claims.lock")):
            claims = load_claims(root)
            queue = load_queue(root)
            _reap_dead(root, claims, queue)
            claims = load_claims(root)
            mine = holding_claim(claims, ident["agent_id"])
            if mine:
                save_queue(root, queue)
                print("ALREADY_HOLDING %s" % mine["req"])
                return 3
            existing = next((c for c in claims if c["req"] == req and c.get("state") in CLAIM_STATES), None)
            if existing:
                print("TAKEN_BY %s" % existing.get("agent_id", "?"))
                return 3
            lease, lease_error = _claim_lease_guard(
                root, req, "feature/%s" % req, ident, getattr(args, "lease", ""))
            if lease_error is not None:
                save_queue(root, queue)
                print("%s %s" % lease_error)
                return 3
            claim = {
                "req": req,
                "title": next((q.get("title", "") for q in queue if q["req"] == req), ""),
                "agent_id": ident["agent_id"],
                "session_id": ident["session_id"],
                "worktree": "feature-%s" % req,
                "state": "active",
                "claimed_at": _now(),
            }
            claim.update(_lease_fields(lease))
            write_json(claim_path(root, req), claim)
            save_queue(root, [q for q in queue if q["req"] != req])
        return _finish_claim(root, req, ident, lease)

    if action == "adopt":
        if not args.req:
            raise GitError("用法: claim adopt REQ-001 [--branch feature/REQ-001]")
        return _claim_adopt(root, ident, args.req, branch=getattr(args, "branch", ""),
                            lease_id=getattr(args, "lease", ""))
    if action == "release":
        req = args.req.upper()
        released = None
        with FileLock(aw_path(root, "locks", "claims.lock")):
            path = claim_path(root, req)
            claim = read_json(path, None)
            if not claim:
                print("NOT_CLAIMED %s" % req)
                return 3
            if claim.get("agent_id") != ident["agent_id"] and not args.force:
                print("NOT_YOURS %s（属于 %s）" % (req, claim.get("agent_id")))
                return 3
            claim["state"] = "released"
            claim["released_at"] = _now()
            released = dict(claim)
            write_json(aw_path(root, "archive", "%s-%s.json" % (req, _dt.datetime.now().strftime("%Y%m%d%H%M%S"))), claim)
            path.unlink(missing_ok=True)
        if released:
            _release_claim_lease(root, released, ident)
        if args.remove_worktree:
            wt = root / ("feature-%s" % req)
            if wt.exists():
                dirty = git("status", "--porcelain", cwd=wt, check=False).stdout.strip()
                if dirty and not args.force:
                    print("RELEASED %s（worktree 有未提交改动，已保留）" % req)
                    return 0
                git("worktree", "remove", wt.name, cwd=root, check=False)
        print("RELEASED %s" % req)
        return 0

    if action == "doctor":
        claims = load_claims(root)
        queue = load_queue(root)
        sessions = {}
        for p in aw_path(root, "sessions").glob("*.json"):
            data = read_json(p, {})
            if data.get("agent_id"):
                sessions[data["agent_id"]] = data
        problems = []

        by_agent: dict[str, list[dict]] = {}
        for c in claims:
            if c.get("state") in CLAIM_STATES:
                by_agent.setdefault(c.get("agent_id", "?"), []).append(c)
        for agent, items in by_agent.items():
            if len(items) > 1:
                problems.append(("multi-claim", "%s 持有 %s" % (agent, ", ".join(i["req"] for i in items))))

        for c in claims:
            if c.get("state") not in CLAIM_STATES:
                continue
            sess = sessions.get(c.get("agent_id", ""))
            state = _claim_session_state(sess, c)
            if state == "dead":
                problems.append(("dead-session", "%s 由已退出的会话占用（%s）" % (c["req"], c.get("agent_id"))))
            elif state == "superseded":
                problems.append(("superseded-session", "%s 的认领会话 %s 已被 %s 取代（保留认领）"
                                 % (c["req"], c.get("session_id"), (sess or {}).get("session_id"))))
            wt = root / c.get("worktree", "")
            if not wt.exists():
                problems.append(("missing-worktree", "%s 的 worktree 不存在" % c["req"]))

        registered = {c.get("worktree") for c in claims if c.get("state") in CLAIM_STATES}
        for p in root.iterdir():
            if p.is_dir() and p.name.startswith("feature-REQ-") and p.name not in registered:
                problems.append(("orphan-worktree", "%s 没有对应的认领" % p.name))

        if not problems:
            print("OK 没有发现问题（%d 个认领，%d 个会话）" % (len(claims), len(sessions)))
            return 0
        for kind, detail in problems:
            print("[%s] %s" % (kind, detail))
        if not args.repair:
            print("\n加 --repair 可修复 multi-claim / dead-session / 队列")
            return 1

        with FileLock(aw_path(root, "locks", "claims.lock")):
            claims = load_claims(root)
            queue = load_queue(root)
            fixed = 0
            seen: dict[str, dict] = {}
            for c in sorted(claims, key=lambda x: x.get("claimed_at", "")):
                agent = c.get("agent_id", "?")
                sess = read_json(aw_path(root, "sessions", "%s.json" % agent), {})
                state = _claim_session_state(sess, c)
                dead = state == "dead"
                superseded = state == "superseded"
                duplicate = agent in seen
                missing_wt = not (root / c.get("worktree", "")).exists()
                if dead or duplicate or missing_wt:
                    reason = "dead-session" if dead else ("multi-claim" if duplicate else "missing-worktree")
                    requeue(root, c, queue, reason)
                    archive_claim(root, c, reason)
                    fixed += 1
                elif superseded:
                    _mark_superseded(c, sess)
                    seen[agent] = c
                    fixed += 1
                else:
                    seen[agent] = c
            save_queue(root, queue)
        print("已修复 %d 项" % fixed)
        return 0

    raise GitError("未知 claim 动作: %s" % action)


def _claim_adopt(root: Path, ident: dict, req: str, branch: str = "",
                 lease_id: str = "") -> int:
    req = req.strip().upper()
    if not re.match(r"^REQ-[A-Z0-9]+(?:-[A-Z0-9]+)*$", req):
        raise GitError("REQ 格式不合法: %s" % req)
    branch = (branch or ("feature/%s" % req)).strip()
    lease, lease_error = _claim_lease_guard(root, req, branch, ident, lease_id)
    if lease_error is not None:
        print("%s %s" % lease_error)
        return 3
    worktree = root / ("feature-%s" % req)
    with FileLock(aw_path(root, "locks", "claims.lock")):
        claims = load_claims(root)
        queue = load_queue(root)
        mine = holding_claim(claims, ident["agent_id"])
        if mine:
            print("ALREADY_HOLDING %s" % mine["req"])
            return 3
        existing = next((c for c in claims if c["req"] == req and c.get("state") in CLAIM_STATES), None)
        if existing:
            print("TAKEN_BY %s" % existing.get("agent_id", "?"))
            return 3
        if git("show-ref", "--verify", "--quiet", "refs/heads/%s" % branch,
               cwd=root, check=False).returncode != 0:
            print("BRANCH_NOT_FOUND %s" % branch)
            return 3
        if worktree.exists():
            actual = git("rev-parse", "--abbrev-ref", "HEAD", cwd=worktree, check=False).stdout.strip()
            if actual != branch:
                print("WORKTREE_BRANCH_MISMATCH %s: claim=%s actual=%s" % (req, branch, actual))
                return 3
        else:
            proc = git("worktree", "add", str(worktree), branch, cwd=root, check=False, timeout=120)
            if proc.returncode != 0:
                detail = (proc.stderr or proc.stdout or "").strip()
                raise GitError("ADOPT_FAILED 创建 worktree 失败: %s" % detail)
        claim = {
            "req": req,
            "title": next((q.get("title", "") for q in queue if q["req"] == req), ""),
            "agent_id": ident["agent_id"],
            "session_id": ident["session_id"],
            "worktree": worktree.name,
            "state": "active",
            "adopted": True,
            "claimed_at": _now(),
        }
        claim.update(_lease_fields(lease))
        write_json(claim_path(root, req), claim)
        save_queue(root, [q for q in queue if q["req"] != req])
    print("ADOPTED %s" % req)
    print("  agent   : %s" % ident["agent_id"])
    print("  worktree: %s" % worktree)
    print("  branch  : %s" % branch)
    if lease:
        print("  lease   : %s (fence %s, expires %s)" % (
            lease.get("lease_id"), lease.get("fence"), lease.get("expires_at")))
    return 0


def _finish_claim(root: Path, req: str, ident: dict, lease: dict | None = None) -> int:
    base = "develop"
    try:
        _create_worktree(root, req, base)
        _write_manifest(root, req, ident, lease)
    except (GitError, OSError) as exc:
        queue = load_queue(root)
        claim = read_json(claim_path(root, req), None)
        if claim:
            claim["_path"] = str(claim_path(root, req))
            requeue(root, claim, queue, "rollback")
            archive_claim(root, claim, "worktree-failed")
        save_queue(root, queue)
        print("CLAIM_FAILED %s: %s" % (req, exc))
        return 1
    print("CLAIMED %s" % req)
    print("  agent   : %s" % ident["agent_id"])
    print("  worktree: %s" % (root / ("feature-%s" % req)))
    print("  branch  : feature/%s" % req)
    if lease:
        print("  lease   : %s (fence %s, expires %s)" % (
            lease.get("lease_id"), lease.get("fence"), lease.get("expires_at")))
    return 0


# ---------------------------------------------------------------- cross-machine lease
#
# .aw/claims 只锁本机。团队模式（有 active Planner + remote）下，跨机认领必须
# 先由 Planner 在 demand 分支的 dispatch/lease-registry.json 上签发租约。
# 写入用 push 条件竞争：非快进就重新 fetch、重读、重算，保证同一 REQ 只有一个 active lease。

LEASE_FILE = "dispatch/lease-registry.json"
LEASE_DEFAULT_TTL = 8 * 3600
LEASE_MIN_TTL = 60
LEASE_MAX_TTL = 7 * 24 * 3600


def _lease_data(raw) -> dict:
    data = raw if isinstance(raw, dict) else {}
    leases = data.get("leases")
    if not isinstance(leases, list):
        leases = []
    data["version"] = int(data.get("version") or 1)
    data["next_fence"] = max(1, int(data.get("next_fence") or 1))
    data["leases"] = [x for x in leases if isinstance(x, dict) and x.get("req")]
    return data


def _lease_ts(value) -> float | None:
    try:
        return _dt.datetime.fromisoformat(str(value).replace("Z", "+00:00")).timestamp()
    except (TypeError, ValueError):
        return None


def _lease_iso(seconds_from_now: int = 0) -> str:
    moment = _dt.datetime.now(_dt.timezone.utc) + _dt.timedelta(seconds=seconds_from_now)
    return moment.strftime("%Y-%m-%dT%H:%M:%SZ")


def _lease_normalize(data: dict) -> None:
    now = time.time()
    for entry in data["leases"]:
        if entry.get("state") != "active":
            continue
        expires = _lease_ts(entry.get("expires_at"))
        if expires is None or expires <= now:
            entry["state"] = "expired"
            entry["expired_at"] = _lease_iso()


def _lease_is_active(entry: dict) -> bool:
    if entry.get("state") != "active":
        return False
    expires = _lease_ts(entry.get("expires_at"))
    return expires is not None and expires > time.time()


def _lease_active_entries(data: dict, req: str = "", agent: str = "",
                          branch: str = "") -> list[dict]:
    out = []
    for entry in data["leases"]:
        if not _lease_is_active(entry):
            continue
        if req and entry.get("req") != req:
            continue
        if agent and entry.get("agent") != agent:
            continue
        if branch and entry.get("branch") != branch:
            continue
        out.append(entry)
    return out


def _lease_find(data: dict, lease_id: str) -> dict | None:
    for entry in reversed(data["leases"]):
        if entry.get("lease_id") == lease_id:
            return entry
    return None


def _lease_latest(data: dict, req: str, states: tuple[str, ...] = ()) -> dict | None:
    for entry in reversed(data["leases"]):
        if entry.get("req") != req:
            continue
        if states and entry.get("state") not in states:
            continue
        return entry
    return None


def _lease_ttl(value: int | None, fallback: int = LEASE_DEFAULT_TTL) -> int:
    ttl = int(value or fallback or LEASE_DEFAULT_TTL)
    if ttl < LEASE_MIN_TTL or ttl > LEASE_MAX_TTL:
        raise GitError("租约 TTL 必须在 %d..%d 秒之间" % (LEASE_MIN_TTL, LEASE_MAX_TTL))
    return ttl


def _lease_branch(value: str, req: str) -> str:
    branch = (value or "").strip() or ("feature/%s" % req)
    if branch.startswith(("/", "\\")) or ".." in branch or re.search(r"[A-Za-z]:[\\/]", branch):
        raise GitError("分支名不合法: %s" % branch)
    return branch


def _lease_registry_path(root: Path) -> Path:
    return root / "BA" / "dispatch" / "lease-registry.json"


def _read_lease_registry(root: Path, fetch: bool = True) -> dict:
    if not _has_remote(root):
        raise GitError("LEASE_REQUIRES_REMOTE 跨机租约需要 origin remote；单机请直接 claim。")
    if fetch:
        proc = git("fetch", "-q", "origin", "demand", cwd=root, check=False, timeout=20)
        if proc.returncode != 0:
            detail = (proc.stderr or proc.stdout or "").strip()
            raise GitError("LEASE_FETCH_FAILED 无法读取远端 demand: %s" % detail)
    shown = git("show", "origin/demand:%s" % LEASE_FILE, cwd=root, check=False)
    if shown.returncode != 0:
        return _lease_data({})
    try:
        return _lease_data(json.loads(shown.stdout))
    except ValueError as exc:
        raise GitError("LEASE_REGISTRY_INVALID %s: %s" % (LEASE_FILE, exc))


def _demand_lease_update(root: Path, mutate, commit_message: str,
                         attempts: int = 5) -> tuple[bool, object]:
    """在 origin/demand 上做一次 CAS 更新；冲突时 fetch → 重读 → 重算。"""
    if not _has_remote(root):
        return False, ("LEASE_REQUIRES_REMOTE",
                       "跨机租约需要 origin remote；单机请直接 claim。")
    last = ""
    for attempt in range(attempts):
        fetched = git("fetch", "-q", "origin", "demand", cwd=root, check=False, timeout=20)
        if fetched.returncode != 0:
            last = (fetched.stderr or fetched.stdout or "").strip()
            time.sleep(0.3 * (attempt + 1))
            continue
        tmp = Path(tempfile.mkdtemp(prefix="aw-lease-"))
        try:
            added = git("worktree", "add", "--detach", "--quiet", str(tmp),
                        "origin/demand", cwd=root, check=False)
            if added.returncode != 0:
                last = (added.stderr or added.stdout or "").strip()
                continue
            path = tmp / LEASE_FILE
            data = _lease_data(read_json(path, {}))
            _lease_normalize(data)
            error, payload = mutate(data)
            if error is not None:
                return False, error
            if isinstance(payload, dict) and payload.get("_skip"):
                return True, payload
            write_json(path, data)
            ident = ensure_identity(tmp)
            git(*ident, "add", LEASE_FILE, cwd=tmp)
            git(*ident, "commit", "-q", "-m", commit_message, cwd=tmp)
            pushed = git("push", "-q", "origin", "HEAD:refs/heads/demand",
                         cwd=tmp, check=False, timeout=30)
            if pushed.returncode == 0:
                return True, payload
            last = (pushed.stderr or pushed.stdout or "").strip()
        finally:
            git("worktree", "remove", "--force", str(tmp), cwd=root, check=False)
            shutil.rmtree(tmp, ignore_errors=True)
        time.sleep(0.4 * (attempt + 1))
    return False, ("LEASE_CONFLICT",
                   "连续 %d 次抢不到 demand 更新；先 git pull --rebase origin demand 再试。%s"
                   % (attempts, last))


def _team_requires_lease(root: Path) -> bool:
    if not _has_remote(root):
        return False
    return any(
        str(a.get("role") or "") == "planner" and str(a.get("status") or "active") == "active"
        for a in load_roster(root)
    )


def _planner_ids(root: Path) -> list[str]:
    return [
        str(a["id"]) for a in load_roster(root)
        if str(a.get("role") or "") == "planner"
        and str(a.get("status") or "active") == "active"
    ]


def _is_planner(root: Path, ident: dict) -> bool:
    entry = next((a for a in load_roster(root) if a.get("id") == ident.get("agent_id")), None)
    return bool(entry and entry.get("role") == "planner"
                and entry.get("status", "active") == "active")


def _assert_planner(root: Path, ident: dict) -> None:
    if not _is_planner(root, ident):
        raise GitError("PLANNER_ONLY 只有 active Planner 可以签发或强制回收租约。")
    if any(a.get("role") == "planner" and a.get("status", "active") == "active"
           and a.get("token_hash") for a in load_roster(root)):
        supplied = (os.environ.get("AW_AGENT_TOKEN") or "").strip()
        if not planner_token_ok(root, supplied):
            raise GitError("BAD_TOKEN 需要 active Planner 的令牌才能签发租约。")


def _lease_target(root: Path, agent: str) -> dict | None:
    return next((a for a in load_roster(root) if a.get("id") == agent), None)


def _lease_notify(root: Path, ident: dict, to: list[str], msg_type: str,
                  subject: str, body: str) -> None:
    recipients = [x for x in to if x]
    if not recipients:
        return
    try:
        validate_recipients(root, recipients, [])
        meta = {
            "id": _msg_id(), "from": ident["agent_id"], "to": recipients, "cc": [],
            "at": _now_utc(), "type": msg_type, "body": body[:2000],
            "ref": "", "contract": "", "version": "", "deadline": "",
            "thread": "", "priority": "p2", "subject": subject,
            "expect": "none", "reply_by": "",
        }
        result = _deliver_message(root, meta)
        if result.get("bus") == "queued" and not result.get("mqtt"):
            print("warn: 租约通知未送达（已排队），稍后 msg flush", file=sys.stderr)
    except Exception as exc:
        print("warn: 租约通知失败（租约本身已生效）: %s" % exc, file=sys.stderr)


def _claim_lease_guard(root: Path, req: str, branch: str, ident: dict,
                       lease_id: str) -> tuple[dict | None, tuple[str, str] | None]:
    if not _team_requires_lease(root):
        return None, None
    if not lease_id:
        return None, (
            "LEASE_REQUIRED",
            "团队模式必须先申请租约：aw.py lease request %s，"
            "Planner 执行 lease grant 后再带 --lease 认领。" % req,
        )
    try:
        data = _read_lease_registry(root, fetch=True)
    except GitError as exc:
        return None, ("LEASE_FETCH_FAILED", str(exc))
    entry = _lease_find(data, lease_id)
    if entry is None:
        return None, ("LEASE_NOT_FOUND", "找不到租约 %s" % lease_id)
    if not _lease_is_active(entry):
        return None, ("LEASE_INACTIVE", "租约 %s 已过期或已释放。" % lease_id)
    if entry.get("agent") != ident.get("agent_id"):
        return None, ("LEASE_AGENT_MISMATCH",
                      "租约 %s 属于 %s，不是 %s。" % (
                          lease_id, entry.get("agent"), ident.get("agent_id")))
    if entry.get("req") != req:
        return None, ("LEASE_REQ_MISMATCH",
                      "租约 %s 对应 %s，不是 %s。" % (lease_id, entry.get("req"), req))
    if branch and entry.get("branch") and entry.get("branch") != branch:
        return None, ("LEASE_BRANCH_MISMATCH",
                      "租约 %s 绑定 %s，不是 %s。" % (
                          lease_id, entry.get("branch"), branch))
    return entry, None


def _lease_fields(lease: dict | None) -> dict:
    if not lease:
        return {}
    return {
        "lease_id": lease.get("lease_id", ""),
        "lease_fence": lease.get("fence", 0),
        "lease_expires_at": lease.get("expires_at", ""),
    }


def _release_claim_lease(root: Path, claim: dict, ident: dict) -> None:
    lease_id = str(claim.get("lease_id") or "")
    if not lease_id or not _has_remote(root):
        return
    req = str(claim.get("req") or "")

    def mutate(data):
        entry = _lease_find(data, lease_id)
        if entry is None or entry.get("state") != "active":
            return None, {"_skip": True}
        if ident.get("agent_id") != entry.get("agent") and not _is_planner(root, ident):
            return ("LEASE_DENIED", "不能释放别人的租约 %s。" % lease_id), {}
        entry["state"] = "released"
        entry["released_at"] = _lease_iso()
        entry["released_by"] = ident.get("agent_id")
        entry["release_reason"] = "claim-release"
        return None, entry

    ok, payload = _demand_lease_update(
        root, mutate, "[Lease] release %s %s" % (req, lease_id))
    if ok:
        if not (isinstance(payload, dict) and payload.get("_skip")):
            print("LEASE_RELEASED %s %s" % (lease_id, req))
    else:
        code, detail = payload if isinstance(payload, tuple) else ("LEASE_RELEASE_FAILED", "")
        print("warn: %s %s；lease 仍占用，Planner 可 lease release %s --force"
              % (code, detail, req), file=sys.stderr)


def _print_lease_entries(entries: list[dict], as_json: bool, req: str = "") -> None:
    if as_json:
        print(json.dumps({"req": req, "entries": entries}, ensure_ascii=False, indent=2))
        return
    if not entries:
        print("（无租约记录）")
        return
    _table(
        ["state", "REQ", "agent", "lease", "fence", "expires", "requested"],
        [[e.get("state", ""), e.get("req", ""), e.get("agent", ""),
          (e.get("lease_id") or "-"), str(e.get("fence") or "-"),
          (e.get("expires_at") or "-")[:19], (e.get("requested_at") or "-")[:19]]
         for e in entries],
    )


def cmd_lease(args) -> int:
    _reject_subagent("lease")
    root = repo_root()
    action = args.action
    req = (args.req or "").strip().upper()

    if action == "list":
        try:
            data = _read_lease_registry(root, fetch=not getattr(args, "no_fetch", False))
        except GitError as exc:
            print(str(exc), file=sys.stderr)
            return 1
        _lease_normalize(data)
        entries = data["leases"]
        if not getattr(args, "all", False):
            entries = [e for e in entries if e.get("state") in ("active", "pending")]
        if getattr(args, "json", False):
            print(json.dumps({"version": data["version"], "next_fence": data["next_fence"],
                              "leases": entries}, ensure_ascii=False, indent=2))
        else:
            _print_lease_entries(list(reversed(entries)), False)
        return 0

    if action == "show":
        if not req:
            raise GitError("用法: aw.py lease show REQ-001")
        try:
            data = _read_lease_registry(root, fetch=not getattr(args, "no_fetch", False))
        except GitError as exc:
            print(str(exc), file=sys.stderr)
            return 1
        _lease_normalize(data)
        entries = [e for e in data["leases"] if e.get("req") == req]
        _print_lease_entries(list(reversed(entries)), getattr(args, "json", False), req)
        return 0 if entries else 3

    ident = resolve_identity(root, role="planner" if action == "grant" else "ba")
    if action in ("request", "grant", "renew", "release") and not req:
        raise GitError("用法: aw.py lease %s REQ-001" % action)
    if not re.match(r"^REQ-[A-Z0-9]+(?:-[A-Z0-9]+)*$", req):
        raise GitError("REQ 格式不合法: %s" % req)

    if action == "request":
        me = _lease_target(root, ident["agent_id"])
        if (not me or me.get("role") != "ba"
                or me.get("status", "active") != "active"):
            print("LEASE_SENDER_INVALID 只有已注册且 active 的 BA 可以申请租约。")
            return 3
        planners = _planner_ids(root)
        if not planners:
            print("NO_ACTIVE_PLANNER 没有 active Planner；单机直接 claim，不需要租约。")
            return 3
        ttl = _lease_ttl(getattr(args, "ttl", 0))
        branch = _lease_branch(getattr(args, "branch", ""), req)
        note = (getattr(args, "note", "") or "").strip()
        request_id = "Q-%s-%s" % (
            _dt.datetime.now(_dt.timezone.utc).strftime("%Y%m%d%H%M%S"),
            secrets.token_hex(2))

        def mutate(data):
            held = _lease_active_entries(data, req=req)
            if held:
                h = held[0]
                return ("LEASE_HELD", "%s 已由 %s 持有到 %s。" % (
                    req, h.get("agent"), h.get("expires_at"))), {}
            busy = _lease_active_entries(data, agent=ident["agent_id"])
            if busy:
                b = busy[0]
                return ("AGENT_BUSY", "%s 已持有 %s；WIP=1。" % (
                    ident["agent_id"], b.get("req"))), {}
            for entry in data["leases"]:
                if (entry.get("state") == "pending" and entry.get("req") == req
                        and entry.get("agent") == ident["agent_id"]):
                    return None, {"_skip": True, "request": entry, "existing": True}
            entry = {
                "request_id": request_id, "req": req, "agent": ident["agent_id"],
                "branch": branch, "ttl_s": ttl, "state": "pending",
                "requested_at": _lease_iso(), "note": note,
            }
            data["leases"].append(entry)
            return None, {"request": entry, "existing": False}

        ok, payload = _demand_lease_update(
            root, mutate, "[Lease] request %s -> %s" % (req, ident["agent_id"]))
        if not ok:
            code, detail = payload if isinstance(payload, tuple) else ("LEASE_REQUEST_FAILED", "")
            print("%s %s" % (code, detail))
            return 3
        request = payload.get("request") if isinstance(payload, dict) else None
        if not request:
            print("LEASE_REQUEST_FAILED 没有拿到请求记录")
            return 3
        print("LEASE_REQUEST %s %s" % (request.get("request_id"), req))
        if not payload.get("existing"):
            _lease_notify(
                root, ident, planners, "fyi", "LEASE %s" % req,
                "BA %s 申请 %s 租约（branch=%s, ttl=%ss）；"
                "Planner 执行 aw.py lease grant %s。" % (
                    ident["agent_id"], req, branch, ttl, req))
        return 0

    if action == "grant":
        _assert_planner(root, ident)
        target = (getattr(args, "to", "") or "").strip()
        branch_arg = (getattr(args, "branch", "") or "").strip()
        ttl_arg = int(getattr(args, "ttl", 0) or 0)
        note = (getattr(args, "note", "") or "").strip()

        def mutate(data):
            held = _lease_active_entries(data, req=req)
            if held:
                h = held[0]
                return ("LEASE_HELD", "%s 已由 %s 持有到 %s。" % (
                    req, h.get("agent"), h.get("expires_at"))), {}
            pending = [
                e for e in data["leases"]
                if e.get("state") == "pending" and e.get("req") == req
            ]
            if target:
                chosen = next((e for e in pending if e.get("agent") == target), None)
                assignee = target
            else:
                chosen = sorted(pending, key=lambda e: e.get("requested_at") or "")[0] if pending else None
                assignee = (chosen or {}).get("agent", "")
            if not assignee:
                return ("NO_LEASE_REQUEST",
                        "没有待批准的租约申请；先让 BA 执行 lease request %s。" % req), {}
            entry = _lease_target(root, assignee)
            if not entry or entry.get("status", "active") != "active":
                return ("TARGET_NOT_ACTIVE", "目标 agent %s 不在 active 名册。" % assignee), {}
            if entry.get("role") != "ba":
                return ("TARGET_NOT_BA", "目标 %s 的角色是 %s，租约只发给 BA。" % (
                    assignee, entry.get("role"))), {}
            busy = _lease_active_entries(data, agent=assignee)
            if busy:
                b = busy[0]
                return ("AGENT_BUSY", "%s 已持有 %s；WIP=1。" % (assignee, b.get("req"))), {}
            branch = _lease_branch(branch_arg or (chosen or {}).get("branch", ""), req)
            branch_busy = _lease_active_entries(data, branch=branch)
            if branch_busy:
                b = branch_busy[0]
                return ("BRANCH_BUSY", "%s 已绑定 %s。" % (branch, b.get("req"))), {}
            fence = int(data.get("next_fence") or 1)
            data["next_fence"] = fence + 1
            lease_id = "L-%04d-%s" % (fence, secrets.token_hex(3))
            if chosen is None:
                chosen = {
                    "request_id": "", "req": req, "agent": assignee,
                    "requested_at": _lease_iso(),
                }
                data["leases"].append(chosen)
            ttl = _lease_ttl(ttl_arg or int(chosen.get("ttl_s") or 0))
            chosen.update({
                "kind": "lease", "req": req, "agent": assignee, "lease_id": lease_id,
                "fence": fence, "state": "active", "granted_at": _lease_iso(),
                "granted_by": ident["agent_id"], "expires_at": _lease_iso(ttl),
                "ttl_s": ttl, "branch": branch, "note": note or chosen.get("note", ""),
            })
            for other in pending:
                if other is not chosen:
                    other["state"] = "denied"
                    other["denied_at"] = _lease_iso()
                    other["denied_by"] = ident["agent_id"]
            return None, chosen

        ok, payload = _demand_lease_update(
            root, mutate, "[Lease] grant %s -> %s" % (req, target or "pending"))
        if not ok:
            code, detail = payload if isinstance(payload, tuple) else ("LEASE_GRANT_FAILED", "")
            print("%s %s" % (code, detail))
            return 3
        lease = payload if isinstance(payload, dict) else {}
        print("LEASED %s %s -> %s expires=%s fence=%s" % (
            lease.get("lease_id"), req, lease.get("agent"),
            lease.get("expires_at"), lease.get("fence")))
        _lease_notify(
            root, ident, [str(lease.get("agent") or "")], "decision",
            "LEASE %s granted" % req,
            "Planner %s 已签发 %s：lease_id=%s, branch=%s, expires=%s。"
            "认领时带 --lease %s。" % (
                ident["agent_id"], req, lease.get("lease_id"), lease.get("branch"),
                lease.get("expires_at"), lease.get("lease_id")))
        return 0

    if action == "renew":
        ttl_arg = int(getattr(args, "ttl", 0) or 0)

        def mutate(data):
            entry = _lease_latest(data, req, ("active",))
            if not entry or not _lease_is_active(entry):
                return ("NO_ACTIVE_LEASE", "%s 没有 active 租约。" % req), {}
            if ident["agent_id"] != entry.get("agent") and not _is_planner(root, ident):
                return ("LEASE_DENIED", "不能续别人的租约。"), {}
            ttl = _lease_ttl(ttl_arg or int(entry.get("ttl_s") or 0))
            entry["expires_at"] = _lease_iso(ttl)
            entry["renewed_at"] = _lease_iso()
            entry["renewed_by"] = ident["agent_id"]
            entry["ttl_s"] = ttl
            return None, entry

        ok, payload = _demand_lease_update(
            root, mutate, "[Lease] renew %s" % req)
        if not ok:
            code, detail = payload if isinstance(payload, tuple) else ("LEASE_RENEW_FAILED", "")
            print("%s %s" % (code, detail))
            return 3
        lease = payload if isinstance(payload, dict) else {}
        print("LEASE_RENEWED %s %s expires=%s" % (
            lease.get("lease_id"), req, lease.get("expires_at")))
        return 0

    if action == "release":
        claim = read_json(claim_path(root, req), None)
        if (claim and claim.get("state") in CLAIM_STATES and not getattr(args, "force", False)):
            print("CLAIM_STILL_HELD %s；先 aw.py claim release %s（会同步释放租约）" % (req, req))
            return 3

        def mutate(data):
            entry = _lease_latest(data, req, ("active",))
            if not entry or not _lease_is_active(entry):
                return ("NO_ACTIVE_LEASE", "%s 没有 active 租约。" % req), {}
            if ident["agent_id"] != entry.get("agent") and not _is_planner(root, ident):
                return ("LEASE_DENIED", "不能释放别人的租约。"), {}
            if getattr(args, "force", False) and _is_planner(root, ident):
                entry["state"] = "revoked"
                entry["revoked_at"] = _lease_iso()
                entry["revoked_by"] = ident["agent_id"]
            else:
                entry["state"] = "released"
                entry["released_at"] = _lease_iso()
                entry["released_by"] = ident["agent_id"]
            entry["release_reason"] = (getattr(args, "note", "") or "").strip()
            return None, entry

        ok, payload = _demand_lease_update(
            root, mutate, "[Lease] release %s" % req)
        if not ok:
            code, detail = payload if isinstance(payload, tuple) else ("LEASE_RELEASE_FAILED", "")
            print("%s %s" % (code, detail))
            return 3
        lease = payload if isinstance(payload, dict) else {}
        print("LEASE_RELEASED %s %s state=%s" % (
            lease.get("lease_id"), req, lease.get("state")))
        return 0

    raise GitError("未知 lease 动作: %s" % action)


HANDOFF_VERSION = 1


def _handoff_path(root: Path, agent_id: str) -> Path:
    return aw_path(root, "handoff", "%s.json" % agent_id)


def _handoff_message(meta: dict, status: str) -> dict:
    fields = ("id", "from", "to", "cc", "at", "type", "expect", "subject",
              "ref", "thread", "contract", "version", "deadline")
    row = {k: meta.get(k) for k in fields if meta.get(k)}
    row["status"] = status
    return row


def _claim_public(claim: dict | None) -> dict | None:
    if not claim:
        return None
    return {k: v for k, v in claim.items() if k != "_path"}


def _collect_handoff(root: Path, ident: dict, fetch: bool = True) -> dict:
    """收集交接所需状态；只读，不推进已读。"""
    messages = load_all_messages(root, ident["agent_id"], fetch=fetch)
    mine = [m for m in messages if _is_mine(m, ident)]
    read = _read_ids(root, ident["agent_id"], messages)
    answered = {m.get("re") for m in messages if m.get("re")}
    unread_ids = {m.get("id") for m in mine
                  if m.get("id") and m["id"] not in read}
    pending_ids = {
        m.get("id") for m in mine
        if m.get("id") and m.get("from") != ident["agent_id"]
        and m.get("expect") in ("ack", "reply") and m["id"] not in answered
    }
    rows = []
    for m in mine:
        mid = m.get("id")
        if not mid:
            continue
        flags = []
        if mid in unread_ids:
            flags.append("unread")
        if mid in pending_ids:
            flags.append("pending")
        if flags:
            rows.append(_handoff_message(m, "+".join(flags)))
    rows.sort(key=lambda m: (m.get("at", ""), m.get("id", "")))

    claims = [c for c in load_claims(root)
              if c.get("agent_id") == ident["agent_id"]
              and c.get("state") in CLAIM_STATES]
    claim = claims[0] if claims else None
    sess = read_json(aw_path(root, "sessions", "%s.json" % ident["agent_id"]), {})
    return {
        "version": HANDOFF_VERSION,
        "agent_id": ident["agent_id"],
        "from_session_id": ident["session_id"],
        "created_at": _now(),
        "cwd": str(Path.cwd()),
        "claim": _claim_public(claim),
        "current_req": (claim or {}).get("req", ""),
        "unread_ids": sorted(x for x in unread_ids if x),
        "pending_ids": sorted(x for x in pending_ids if x),
        "unresolved": rows,
        "session": sess,
    }


def _clear_notified(root: Path, agent_id: str) -> None:
    """清掉唤醒去重状态，让新会话还能被未读消息叫醒。"""
    path = _notify_state_path(root, agent_id)
    if not path.exists():
        return
    with FileLock(aw_path(root, "locks", "msg-notified.lock"), timeout=30):
        path.unlink(missing_ok=True)


def _agent_handoff(root: Path, ident: dict, args) -> int:
    data = _collect_handoff(root, ident, fetch=not getattr(args, "no_fetch", False))
    data["reason"] = getattr(args, "note", "") or ""
    data["next_step"] = getattr(args, "next_step", "") or ""
    path = _handoff_path(root, ident["agent_id"])
    write_json(path, data)

    sess_path = aw_path(root, "sessions", "%s.json" % ident["agent_id"])
    sess = read_json(sess_path, {})
    if sess:
        sess.update({"status": "offline", "ended_at": _now(), "handoff_at": _now()})
        write_json(sess_path, sess)
    _clear_notified(root, ident["agent_id"])

    if getattr(args, "json", False):
        print(json.dumps(data, ensure_ascii=False, indent=2))
    else:
        n_unread = len(data["unread_ids"])
        n_pending = len(data["pending_ids"])
        print("HANDOFF %s" % ident["agent_id"])
        print("  file      : %s" % path)
        print("  claim     : %s" % (data["current_req"] or "-"))
        print("  unresolved: %d（unread %d / pending %d）"
              % (len(data["unresolved"]), n_unread, n_pending))
        print("  session   : %s -> offline" % ident["session_id"])
        print("  next      : 停止本会话；新会话用同一个 AW_AGENT_ID 启动，然后 agent resume")
    return 0


def _agent_resume(root: Path, ident: dict, args) -> int:
    path = _handoff_path(root, ident["agent_id"])
    data = read_json(path, None)
    if not isinstance(data, dict):
        print("NO_HANDOFF %s（先运行 agent handoff）" % ident["agent_id"])
        return 3
    if data.get("agent_id") and data["agent_id"] != ident["agent_id"]:
        print("HANDOFF_MISMATCH 文件属于 %s，当前是 %s"
              % (data["agent_id"], ident["agent_id"]), file=sys.stderr)
        return 3
    data["resumed_at"] = _now()
    data["resumed_session_id"] = ident["session_id"]
    write_json(path, data)
    _clear_notified(root, ident["agent_id"])

    if getattr(args, "json", False):
        print(json.dumps(data, ensure_ascii=False, indent=2))
    else:
        claim = data.get("claim") or {}
        print("RESUMED %s" % ident["agent_id"])
        print("  session   : %s" % ident["session_id"])
        print("  claim     : %s" % (claim.get("req") or data.get("current_req") or "-"))
        print("  unresolved: %d" % len(data.get("unresolved") or []))
        if data.get("reason"):
            print("  reason    : %s" % data["reason"])
        if data.get("next_step"):
            print("  next step : %s" % data["next_step"])
        ids = [m.get("id") for m in (data.get("unresolved") or []) if m.get("id")]
        if ids:
            print("  messages  : %s" % ", ".join(ids[:10]))
            print("  next      : msg show <id> / msg inbox（先别清空未处理消息）")
    return 0


def cmd_agent(args) -> int:
    _reject_subagent("agent")
    root = repo_root()
    aw_init(root)
    action = args.action or "whoami"
    anchor = terminal_anchor()
    key = _binding_key(anchor) if anchor else ""

    if action == "roster":
        agents = load_roster(root)
        if not agents:
            print("（roster 为空；用 aw.py agent register <name> 注册）")
            return 0
        payload = []
        for a in sorted(agents, key=lambda x: x["id"]):
            sess = read_json(aw_path(root, "sessions", "%s.json" % a["id"]), {})
            payload.append({
                "id": a["id"],
                "role": a.get("role", "ba"),
                "status": a.get("status", "active"),
                "host": a.get("host", ""),
                "session_alive": bool(_session_alive(sess)),
            })
        active_planners = [x for x in payload
                           if x["role"] == "planner" and x["status"] == "active"]
        mode = "team" if active_planners else "solo"
        if getattr(args, "json", False):
            print(json.dumps({"mode": mode, "agents": payload}, ensure_ascii=False, indent=2))
        else:
            if mode == "solo":
                print("mode: solo（没有 active Planner；BA 可代行规划）")
                if len([x for x in payload if x["role"] == "ba" and x["status"] == "active"]) > 1:
                    print("提示: 已有多个 BA，但没有 Planner；建议登记一个 planner 或指定一个 BA 兼规划。")
            else:
                print("mode: team（Planner: %s）" % ", ".join(x["id"] for x in active_planners))
            _table(["agent", "role", "status", "host", "session"],
                   [[x["id"], x["role"], x["status"], x["host"] or "-",
                     "alive" if x["session_alive"] else "-"] for x in payload])
        return 0

    if action == "presence":
        rows = _presence_rows(root)
        if getattr(args, "json", False):
            print(json.dumps({"agents": rows}, ensure_ascii=False, indent=2))
        else:
            if not rows:
                print("（没有 session；agent 运行过命令后才会出现）")
            _table(["agent", "role", "status", "host", "source", "last_seen"],
                   [[r["agent"], r["role"], r["status"], r["host"] or "-",
                     r["source"], (r["last_seen"] or "")[:19]] for r in rows])
        return 0

    if action in ("register", "activate", "deactivate", "bootstrap"):
        cwd = Path.cwd().resolve()
        ba = (root / "BA").resolve()
        allowed = cwd == root.resolve() or cwd == ba or ba in cwd.parents
        if not allowed:
            print("请在仓库根或 BA/ 下执行（roster 属于 demand 分支）", file=sys.stderr)
            return 2
        name = (args.name or "").strip()
        if not name:
            print("用法: aw.py agent %s <name>" % action, file=sys.stderr)
            return 2
        agents = load_roster(root)
        by_id = {a["id"]: a for a in agents}
        if action == "bootstrap":
            if agents:
                print("名册非空，禁止 bootstrap；请用 register + Planner 令牌", file=sys.stderr)
                return 3
            name = (args.name or "planner-1").strip()
            with FileLock(aw_path(root, "locks", "roster.lock"), timeout=10):
                if load_roster(root):
                    print("名册已被其他进程初始化", file=sys.stderr)
                    return 3
                token = secrets.token_hex(12)
                entry = {
                    "id": name, "role": "planner", "host": args.host or socket.gethostname(),
                    "status": "active", "registered_at": _now(), "updated_at": _now(),
                    "token_hash": hash_token(token), "token_issued_at": _now(),
                    "bootstrap": True,
                }
                save_roster(root, [entry])
                write_json(aw_path(root, "bootstrap.json"), {
                    "name": name, "host": socket.gethostname(), "at": _now(),
                })
            print("BOOTSTRAP %s" % name)
            print("TOKEN %s %s" % (name, token))
            print("⚠ 只允许在名册为空时执行一次；请立刻 agent publish 并保护 demand 分支。")
            return 0
        if action == "register":
            supplied = (getattr(args, "agent_token", None)
                        or os.environ.get("AW_AGENT_TOKEN") or "").strip()
            planners_with_token = [
                a for a in agents
                if a.get("role") == "planner" and a.get("status", "active") == "active"
                and a.get("token_hash")
            ]
            is_planner = planner_token_ok(root, supplied)
            existing = by_id.get(name)
            if existing is not None:
                own = bool(existing.get("token_hash")) and hash_token(supplied) == existing["token_hash"]
                if existing.get("token_hash") and not (own or is_planner):
                    print("REGISTER_DENIED 该名字已存在；需要本人 token 或 Planner token",
                          file=sys.stderr)
                    return 3
                entry = existing
                if is_planner:
                    entry["status"] = "active"
            else:
                entry = {"id": name, "registered_at": _now()}
                # 团队模式（有带令牌的 Planner）下，自注册先 pending，由 Planner 激活
                entry["status"] = ("active" if (not planners_with_token or is_planner)
                                   else "pending")
            entry["role"] = args.role or entry.get("role", "ba")
            entry["host"] = args.host or entry.get("host", socket.gethostname())
            entry["updated_at"] = _now()
            token = (args.token or "").strip()
            if not token and getattr(args, "issue_token", False) and not entry.get("token_hash"):
                token = secrets.token_hex(12)
            if token:
                entry["token_hash"] = hash_token(token)
                entry["token_issued_at"] = _now()
            if name not in by_id:
                agents.append(entry)
            save_roster(root, agents)
            print("REGISTERED %s (%s, %s)" % (name, entry["role"], entry["status"]))
            if token:
                print("TOKEN %s %s" % (name, token))
                print("请把 token 只交给对应的 agent（写进它的提示或私有配置），不要提交到仓库。")
            return 0
        if name not in by_id:
            print("未注册的 agent: %s" % name, file=sys.stderr)
            return 3
        if action == "token":
            token = secrets.token_hex(12)
            by_id[name]["token_hash"] = hash_token(token)
            by_id[name]["token_issued_at"] = _now()
            save_roster(root, agents)
            print("TOKEN %s %s" % (name, token))
            return 0
        planners_with_token = [
            a for a in agents
            if a.get("role") == "planner" and a.get("status", "active") == "active"
            and a.get("token_hash")
        ]
        if planners_with_token:
            supplied = (getattr(args, "agent_token", None)
                        or os.environ.get("AW_AGENT_TOKEN") or "").strip()
            if not planner_token_ok(root, supplied):
                print("需要 Planner 令牌才能 %s" % action, file=sys.stderr)
                return 3
        by_id[name]["status"] = "active" if action == "activate" else "inactive"
        by_id[name]["updated_at"] = _now()
        save_roster(root, agents)
        print("%s %s" % ("ACTIVE" if action == "activate" else "INACTIVE", name))
        return 0

    if action == "publish":
        ba = root / "BA"
        if not ba.is_dir():
            print("找不到 BA/ 工作区", file=sys.stderr)
            return 2
        rel = "plan/agents.json"
        if not (ba / rel).exists():
            print("名册不存在：先 agent register", file=sys.stderr)
            return 3
        dirty = git("status", "--porcelain", rel, cwd=ba, check=False).stdout.strip()
        if not dirty:
            print("NO_CHANGES")
            return 0
        git("add", rel, cwd=ba)
        ident_args = ensure_identity(ba)
        git(*ident_args, "commit", "-q", "-m", args.message or "[BA] 更新 agent 名册", cwd=ba)
        if not _has_remote(ba):
            print("COMMITTED_LOCAL")
            return 0
        for attempt in range(3):
            pushed = git("push", "-q", "origin", "demand", cwd=ba, check=False, timeout=30)
            if pushed.returncode == 0:
                print("PUBLISHED")
                return 0
            git("pull", "--rebase", "-q", "origin", "demand", cwd=ba, check=False, timeout=30)
            time.sleep(0.5 * (2 ** attempt))
        print("PUSH_FAILED（本地已提交，稍后重试 push）", file=sys.stderr)
        return 3

    if action == "exit":
        ident = resolve_identity(root)
        claims = [c for c in load_claims(root)
                  if c.get("agent_id") == ident["agent_id"] and c.get("state") in CLAIM_STATES]
        if claims and not args.force:
            print("还有认领未释放: %s" % ", ".join(c["req"] for c in claims), file=sys.stderr)
            print("先 claim release，或加 --force 强制退出（认领会变成死会话）", file=sys.stderr)
            return 3
        if not args.force:
            pending = _pending_messages(root, ident)
            if pending:
                print("还有 %d 条消息未回复：%s" % (
                    len(pending), ", ".join(m.get("id", "?") for m in pending[:5])), file=sys.stderr)
                print("先 msg_reply / msg_ack，或加 --force 强制退出", file=sys.stderr)
                return 3
        sess_path = aw_path(root, "sessions", "%s.json" % ident["agent_id"])
        sess = read_json(sess_path, {})
        sess["status"] = "offline"
        sess["ended_at"] = _now()
        write_json(sess_path, sess)
        if not args.keep_binding and key:
            bindings = load_bindings(root)
            bindings.pop(key, None)
            save_bindings(root, bindings)
        print("EXITED %s" % ident["agent_id"])
        print("  claims : %d" % len(claims))
        print("  binding: %s" % ("kept" if args.keep_binding else ("removed" if key else "-")))
        return 0

    if action in ("bind", "unbind"):
        if not anchor:
            print("当前环境没有终端锚点（WT_SESSION / TERM_SESSION_ID / TTY），只能用 --agent。",
                  file=sys.stderr)
            return 2
        if action == "bind":
            name = (args.name or "").strip()
            if not name:
                print("用法: aw.py agent bind <name> [--force]", file=sys.stderr)
                return 2
            ok, old = bind_identity(root, key, name, force=args.force)
            if not ok:
                print("这个终端已经绑定 %s；要改绑加 --force" % old, file=sys.stderr)
                return 3
            print("BOUND %s" % name)
            print("  anchor: %s" % anchor)
            try:
                resolve_identity(root)
            except (GitError, IdentityError) as exc:
                print("warn: 绑定后刷新会话失败: %s" % exc, file=sys.stderr)
            return 0
        bindings = load_bindings(root)
        bindings.pop(key, None)
        save_bindings(root, bindings)
        print("UNBOUND %s" % anchor)
        return 0

    if action in ("handoff", "resume"):
        ident = resolve_identity(root)
        if action == "handoff":
            return _agent_handoff(root, ident, args)
        return _agent_resume(root, ident, args)

    if action == "whoami" and not getattr(args, "agent", None):
        session = (getattr(args, "session", None) or os.environ.get("AW_SESSION_ID") or "").strip()
        if session:
            mapped = _lookup_session_agent(root, session)
            declared = (os.environ.get("AW_AGENT_ID") or "").strip()
            if mapped and declared and mapped != declared:
                print("warn: session %s 属于 %s，与声明的身份 %s 冲突；保留已声明身份"
                      % (session, mapped, declared), file=sys.stderr)
            elif mapped and not declared:
                os.environ["AW_AGENT_ID"] = mapped
                os.environ["AW_AGENT_SOURCE"] = "session-map"
                os.environ["AW_AGENT_RESOLVED_BY"] = "session-map"

    ident = resolve_identity(root)
    reg = next((a for a in load_roster(root) if a["id"] == ident["agent_id"]), None)
    if getattr(args, "json", False) and action == "whoami":
        print(json.dumps({
            "agent_id": ident["agent_id"],
            "session_id": ident["session_id"],
            "role": ident["role"],
            "repo": str(root),
            "holding": (holding_claim(load_claims(root), ident["agent_id"]) or {}).get("req", ""),
            "source": ident.get("source", "unknown"),
            "session_source": ident.get("session_source", ""),
            "session_authoritative": bool(ident.get("session_authoritative", True)),
            "anchor": anchor or "",
            "roster": reg.get("status", "active") if reg else "unregistered",
            "resolved_by": ident.get("resolved_by") or "identity",
        }, ensure_ascii=False, indent=2))
        return 0
    print("agent_id : %s" % ident["agent_id"])
    print("session  : %s" % ident["session_id"])
    print("role     : %s" % ident["role"])
    print("repo     : %s" % root)
    print("source   : %s" % ident.get("source", "unknown"))
    print("anchor   : %s" % (anchor or "（无终端锚点）"))
    print("roster   : %s" % (reg.get("status", "active") if reg else "未注册"))
    return 0


def cmd_queue(args) -> int:
    root = repo_root()
    aw_init(root)
    queue = load_queue(root)
    if args.action == "list":
        if not queue:
            print("（队列为空）")
            return 0
        _table(["REQ", "title", "added"], [[q["req"], q.get("title", ""), q.get("added_at", "")[:10]] for q in queue])
        return 0
    if args.action == "add":
        req = args.req.upper()
        if any(q["req"] == req for q in queue):
            print("ALREADY_QUEUED %s" % req)
            return 3
        queue.append({"req": req, "title": args.title or "", "added_at": _now(), "source": "manual"})
        save_queue(root, queue)
        print("QUEUED %s" % req)
        return 0
    if args.action == "sync":
        demands = root / "BA" / "demands"
        added = 0
        existing = {q["req"] for q in queue}
        claims = {c["req"] for c in load_claims(root) if c.get("state") in CLAIM_STATES}
        if demands.is_dir():
            for d in sorted(demands.iterdir()):
                if not d.is_dir() or not d.name.startswith("REQ-"):
                    continue
                req = d.name.split("-", 1)[0] + "-" + d.name.split("-")[1] if d.name.count("-") >= 1 else d.name
                status = d / "status.md"
                text = status.read_text(encoding="utf-8") if status.exists() else ""
                if "已就绪" not in text:
                    continue
                if req in existing or req in claims:
                    continue
                queue.append({"req": req, "title": d.name, "added_at": _now(), "source": "demands"})
                existing.add(req)
                added += 1
        save_queue(root, queue)
        print("SYNCED %d（队列共 %d）" % (added, len(queue)))
        return 0
    raise GitError("未知 queue 动作: %s" % args.action)


# ---------------------------------------------------------------- msg bus
#
# 消息通道：本地 inbox（投递缓存）→ MQTT（可选实时）→ bus（审计 + 兜底）。
# - 本地 inbox：.aw/inbox/<agent>/<id>.json，同机立即可读
# - bus：空的 orphan 分支 + 空 commit，消息体就是 commit message
# - MQTT：可选实时与 presence；失败自动降级 bus
# - 不 checkout、不碰工作区：用 commit-tree 直接造 commit
# - 永不 rebase / force：冲突时基于最新 origin/bus 重放本地队列
# - 离线可用：先落 .aw/outbox/，flush 时再推

BUS_BRANCH = "bus"
EMPTY_TREE = "4b825dc642cb6eb9a060e54bf8d69288fbee4904"
MSG_TYPES = ("fyi", "question", "blocker", "handoff", "contract-change", "contract-ack", "decision")
_BUS_WARNED = False
EXPECTS = ("none", "ack", "reply")
EXPECT_DEFAULT = {
    "fyi": "none",
    "decision": "none",
    "contract-ack": "none",
    "question": "reply",
    "blocker": "reply",
    "handoff": "reply",
    "contract-change": "ack",
}


def _now_utc() -> str:
    return _dt.datetime.now(_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _msg_id() -> str:
    return secrets.token_hex(4)


ABS_PATH_PATTERNS = (
    re.compile(r"(?<![A-Za-z0-9+.-])[A-Za-z]:[\\/]"),   # C:\ 或 C:/（不误伤 https://）
    re.compile(r"^\\\\"),                             # UNC \\server\share
    re.compile(r"(?<![A-Za-z0-9:.])/(?:Users|home|root|mnt)/"),  # /Users/x /home/x
)


_CODE_FENCE = re.compile(r"```.*?```", re.S)


def _strip_code_fences(text: str) -> str:
    """检查绝对路径时跳过 fenced code block（日志/示例里常有本机路径）。"""
    return _CODE_FENCE.sub("", text or "")


def _has_abs_path(text: str) -> bool:
    return any(p.search(text or "") for p in ABS_PATH_PATTERNS)


def normalize_ref(ref: str) -> str:
    """ref 必须是仓库相对路径；拒绝本机绝对路径，统一用 /。"""
    value = (ref or "").strip().replace("\\", "/")
    if not value:
        return ""
    value = re.sub(r"^<repo-root>/", "", value)
    value = re.sub(r"^\./", "", value)
    if _has_abs_path(value) or value.startswith("/"):
        raise GitError(
            "ref 不能是本机绝对路径（跨机器不可读，也会泄露目录结构）。\n"
            "请改成仓库相对路径，例如：BA/contracts/user-api/v3.md"
        )
    if value.startswith("../"):
        raise GitError("ref 请用仓库相对路径（如 BA/contracts/x.md），不要用 ../ 回到仓库根。")
    return value


def parse_message(text: str) -> dict | None:
    lines = text.replace("\r\n", "\n").split("\n")
    if lines and lines[0].startswith("[msg]"):
        lines = lines[1:]
    while lines and not lines[0].strip():
        lines.pop(0)
    if not lines or lines[0].strip() != "---":
        return None
    try:
        end = next(i for i in range(1, len(lines)) if lines[i].strip() == "---")
    except StopIteration:
        return None
    meta: dict = {}
    for line in lines[1:end]:
        if ":" not in line:
            continue
        key, value = line.split(":", 1)
        key, value = key.strip(), value.strip()
        if value.startswith("[") and value.endswith("]"):
            meta[key] = [v.strip() for v in value[1:-1].split(",") if v.strip()]
        else:
            meta[key] = value
    meta["body"] = "\n".join(lines[end + 1:]).strip()
    return meta


def render_message(meta: dict) -> str:
    to = meta.get("to") or []
    cc = meta.get("cc") or []
    subject = (meta.get("subject") or "").strip()
    head = [
        "[msg] %s%s -> %s" % (meta.get("type", "fyi"),
                              (" " + subject) if subject else "",
                              ", ".join(to) or "-"),
        "",
        "---",
        "id: %s" % meta["id"],
        "from: %s" % meta["from"],
        "to: [%s]" % ", ".join(to),
    ]
    if cc:
        head.append("cc: [%s]" % ", ".join(cc))
    head.append("at: %s" % meta["at"])
    head.append("type: %s" % meta["type"])
    for key in ("ref", "contract", "version", "deadline", "thread", "priority",
                "expect", "reply_by", "re", "result"):
        if meta.get(key):
            head.append("%s: %s" % (key, meta[key]))
    head += ["---", meta.get("body", "")]
    return "\n".join(head) + "\n"


def _remote_bus_sha(root: Path) -> str | None:
    """用 ls-remote 廉价探测远端 bus 的最新 sha（只查引用，不传对象）。"""
    if not _has_remote(root):
        return None
    try:
        proc = git("ls-remote", "origin", "refs/heads/%s" % BUS_BRANCH,
                   cwd=root, check=False, timeout=10)
    except GitError:
        return None
    if proc.returncode != 0:
        return None
    for line in proc.stdout.splitlines():
        parts = line.split()
        if len(parts) >= 2 and parts[1].endswith("/" + BUS_BRANCH):
            return parts[0]
    return None


def _bus_fetch(root: Path, force: bool = False) -> None:
    """拉取 bus；先用 ls-remote 探测远端 tip，未变化就跳过 fetch。

    远端不可达或无 remote 时静默降级，继续读本地已有 bus。
    """
    remote_sha = _remote_bus_sha(root)
    if remote_sha is None:
        return
    if not force and remote_sha == _bus_tip(root):
        return
    last_error = ""
    for attempt in range(2):
        try:
            proc = git("fetch", "-q", "origin", BUS_BRANCH, cwd=root,
                       check=False, timeout=20)
        except GitError as exc:
            last_error = str(exc)
        else:
            if proc.returncode == 0:
                return
            last_error = (proc.stderr or "").strip() or "git fetch 返回 %s" % proc.returncode
        if attempt == 0:
            time.sleep(0.5)
    if last_error:
        print("warn: bus fetch 失败，继续读本地旧 ref（stale）: %s" % last_error,
              file=sys.stderr)


def _bus_tip(root: Path) -> str | None:
    for ref in ("refs/remotes/origin/%s" % BUS_BRANCH, "refs/heads/%s" % BUS_BRANCH):
        sha = git("rev-parse", "-q", "--verify", ref, cwd=root, check=False).stdout.strip()
        if sha:
            return sha
    return None


def _has_remote(root: Path) -> bool:
    return bool(git("remote", cwd=root, check=False).stdout.strip())


def _commit_message(root: Path, text: str, parent: str | None, at: str) -> str:
    aw_init(root)
    tmp = aw_path(root, "outbox", ".tmp-msg")
    write_text(tmp, text)
    env = dict(os.environ)
    if at:
        env["GIT_AUTHOR_DATE"] = at
        env["GIT_COMMITTER_DATE"] = at
    args = ["commit-tree", EMPTY_TREE]
    if parent:
        args += ["-p", parent]
    args += ["-F", str(tmp)]
    proc = subprocess.run(["git", "-c", "core.quotepath=false", *ensure_identity(root), *args],
                          cwd=str(root), capture_output=True, text=True,
                          encoding="utf-8", errors="replace", env=env,
                          **_win_no_window())
    tmp.unlink(missing_ok=True)
    if proc.returncode != 0:
        raise GitError("commit-tree 失败: %s" % proc.stderr.strip())
    return proc.stdout.strip()


def bus_flush(root: Path, quiet: bool = False) -> str:
    """把 outbox 里的消息按顺序重放到 bus 上并推送。返回 ok / queued / local。"""
    outbox = aw_path(root, "outbox")
    outbox.mkdir(parents=True, exist_ok=True)
    pending = sorted(p for p in outbox.glob("*.md"))
    if not pending:
        return "ok"
    if not _has_remote(root):
        landed = {m.get("id") for m in load_bus_messages(root, fetch=False)}
        pending = [p for p in pending
                   if (parse_message(p.read_text(encoding="utf-8")) or {}).get("id")
                   not in landed]
        if not pending:
            return "ok"
        base = _bus_tip(root)
        for path in pending:
            meta = parse_message(path.read_text(encoding="utf-8")) or {}
            base = _commit_message(root, path.read_text(encoding="utf-8"), base, meta.get("at", ""))
            path.unlink(missing_ok=True)
        git("update-ref", "refs/heads/%s" % BUS_BRANCH, base, cwd=root, check=False)
        return "local"

    last_err = ""
    for attempt in range(4):
        try:
            _bus_fetch(root)
            landed = {m.get("id") for m in load_bus_messages(root, fetch=False)}
            pending = [p for p in pending
                       if (parse_message(p.read_text(encoding="utf-8")) or {}).get("id")
                       not in landed]
            if not pending:
                return "ok"
            base = _bus_tip(root)
            created = base
            for path in pending:
                text = path.read_text(encoding="utf-8")
                meta = parse_message(text) or {}
                created = _commit_message(root, text, created, meta.get("at", ""))
            pushed = git("push", "-q", "origin", "%s:refs/heads/%s" % (created, BUS_BRANCH),
                         cwd=root, check=False, timeout=30)
            if pushed.returncode == 0:
                git("update-ref", "refs/heads/%s" % BUS_BRANCH, created, cwd=root, check=False)
                for path in pending:
                    path.unlink(missing_ok=True)
                return "ok"
            last_err = pushed.stderr.strip()
        except (GitError, OSError):
            pass
        time.sleep(0.4 * (2 ** attempt))
    if not quiet:
        print("推送失败，消息已排队（下次 send/inbox 会自动重试）", file=sys.stderr)
        if last_err:
            print(last_err, file=sys.stderr)
    return "queued"


def _bus_ref(root: Path) -> str | None:
    for ref in ("refs/remotes/origin/%s" % BUS_BRANCH, "refs/heads/%s" % BUS_BRANCH):
        if git("rev-parse", "-q", "--verify", ref, cwd=root, check=False).returncode == 0:
            return ref.replace("refs/remotes/", "").replace("refs/heads/", "")
    return None


BUS_CACHE_VERSION = 1


def _bus_cache_paths(root: Path) -> tuple[Path, Path]:
    """本地解析缓存的两个文件：消息快照（ndjson）与已解析到的 commit 游标。"""
    base = aw_path(root, "bus-cache")
    return base / "messages.ndjson", base / "cursor.json"


def _load_bus_cache(root: Path) -> tuple[list[dict], str]:
    """读取本地缓存，返回 (消息列表, 上次解析到的 sha)。

    按消息 id 去重：即使上次"写入缓存后、推进游标前"进程被杀，
    下次也不会把同一条消息重复加进列表。
    """
    msgs_file, cursor_file = _bus_cache_paths(root)
    messages: list[dict] = []
    seen: set[str] = set()
    if msgs_file.exists():
        for line in msgs_file.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                meta = json.loads(line)
            except ValueError:
                continue  # 单行损坏不影响其余消息
            mid = meta.get("id")
            if mid and mid in seen:
                continue
            if mid:
                seen.add(mid)
            messages.append(meta)
    cursor = ""
    if cursor_file.exists():
        data = read_json(cursor_file, {})
        if data.get("version") == BUS_CACHE_VERSION:
            cursor = data.get("sha") or ""
    return messages, cursor


def _save_bus_cache(root: Path, messages: list[dict], tip: str,
                    rebuild: bool = False) -> None:
    """把新解析的消息写入缓存并推进游标；rebuild=True 时整体重写。"""
    msgs_file, cursor_file = _bus_cache_paths(root)
    msgs_file.parent.mkdir(parents=True, exist_ok=True)
    with msgs_file.open("w" if rebuild else "a", encoding="utf-8", newline="\n") as fh:
        for meta in messages:
            fh.write(json.dumps(meta, ensure_ascii=False) + "\n")
    write_text(cursor_file, json.dumps(
        {"version": BUS_CACHE_VERSION, "sha": tip}, ensure_ascii=False))


def _commit_exists(root: Path, sha: str) -> bool:
    """判断游标指向的 commit 是否仍存在（用于检测历史被改写）。"""
    if not sha:
        return False
    return git("cat-file", "-e", "%s^{commit}" % sha,
               cwd=root, check=False, timeout=10).returncode == 0


def _parse_bus_log(out: str) -> tuple[list[dict], int]:
    """解析 `git log --format=%H%x1f%B%x1f` 的输出。

    返回 (「旧 → 新」的消息列表, 无法解析的条数)。
    """
    chunks = out.split("\x1f")
    messages = []
    bad = 0
    for i in range(0, len(chunks) - 1, 2):
        sha = chunks[i].strip().splitlines()[-1] if chunks[i].strip() else ""
        meta = parse_message(chunks[i + 1])
        if meta and meta.get("id"):
            meta["_sha"] = sha
            messages.append(meta)
        else:
            bad += 1
    # git log 是「新 → 旧」，反转成「旧 → 新」：顺序等于提交顺序，不受时钟影响
    messages.reverse()
    return messages, bad


def load_bus_messages(root: Path, fetch: bool = True) -> list[dict]:
    """读取全部 bus 消息（旧 → 新）。

    只解析游标之后的新提交（`<cursor>..bus`），结果追加到本地缓存，
    因此单次读取的成本与"新增消息数"成正比，而不是与历史总量成正比。
    缓存游标失效（历史被改写）时自动退回全量重建。
    """
    if fetch:
        _bus_fetch(root)
    ref = _bus_ref(root)
    if not ref:
        return []

    cached, cursor = _load_bus_cache(root)
    if cursor and not _commit_exists(root, cursor):
        cached, cursor = [], ""  # 游标已失效：丢弃缓存，按全量重建

    rev_range = "%s..%s" % (cursor, ref) if cursor else ref
    out = git("log", rev_range, "--format=%H%x1f%B%x1f", cwd=root, check=False).stdout
    fresh, bad = _parse_bus_log(out)
    global _BUS_WARNED
    if bad and not _BUS_WARNED:
        _BUS_WARNED = True
        print("警告：%d 条 bus 消息无法解析（缺首行 --- 或字段不完整），已忽略；"
              "运行 aw.py msg doctor 查看" % bad, file=sys.stderr)

    if fresh:
        known = {m.get("id") for m in cached if m.get("id")}
        fresh = [m for m in fresh if m.get("id") not in known]
    if fresh:
        tip = git("rev-parse", ref, cwd=root, check=False).stdout.strip()
        _save_bus_cache(root, fresh, tip, rebuild=not cursor)
        messages = cached + fresh
    else:
        messages = cached

    for idx, meta in enumerate(messages):
        meta["_seq"] = idx
    return messages



# ---------------------------------------------------------------- transport
#
# 消息通道分三层，任意一层先到都能读，按消息 id 去重：
#   - 本地 inbox：.aw/inbox/<agent>/<id>.json，先落盘、离线可读、MQTT 到达即写
#   - Git bus：orphan 分支，跨机审计事实 + MQTT/bus 失败时的兜底投递
#   - MQTT：可选实时投递与 presence；配置在 .aw/config.json
#
# mode=auto（默认）：
#   - 有 mqtt.host 且连接成功 → 本地 inbox + MQTT 实时 + bus 审计
#   - 没有 MQTT 或连接失败 → 本地 inbox + bus（与旧版本行为兼容）
# mode=bus 只走 bus；mode=mqtt 强制 MQTT（失败报错）；mode=local 不写 bus、只走本地。

TRANSPORT_MODES = ("auto", "mqtt", "bus", "local")


def _safe_agent(value) -> str:
    text = str(value or "").strip()
    return text if re.fullmatch(r"[A-Za-z0-9._-]{1,64}", text) else ""


def _safe_msg_id(value) -> str:
    text = str(value or "").strip()
    return text if re.fullmatch(r"[A-Za-z0-9._-]{1,64}", text) else ""


def _inbox_messages(root: Path, agent: str) -> list[dict]:
    """本地已投递消息（旧 → 新）。总线仍在时，同 id 以 bus 内容为准。"""
    agent = _safe_agent(agent)
    if not agent:
        return []
    folder = aw_path(root, "inbox", agent)
    messages: list[dict] = []
    if not folder.is_dir():
        return messages
    for path in folder.glob("*.json"):
        data = read_json(path, None)
        if isinstance(data, dict) and data.get("id"):
            messages.append(data)
    messages.sort(key=lambda m: (m.get("at", ""), str(m.get("id"))))
    return messages


def _inbox_write(root: Path, agent: str, meta: dict) -> bool:
    """幂等写本地 inbox：同 id 已存在就不覆盖（bus/MQTT 可能重复到达）。"""
    agent = _safe_agent(agent)
    mid = _safe_msg_id((meta or {}).get("id"))
    if not agent or not mid:
        return False
    path = aw_path(root, "inbox", agent, "%s.json" % mid)
    if path.exists():
        return False
    write_json(path, meta)
    return True


def _message_targets(meta: dict, roster: list[dict]) -> list[str]:
    """把 all / role:x 展开成具体 agent；保留发送者自己（inbox 需要看见自发消息）。"""
    active = {a["id"] for a in roster if a.get("status", "active") == "active"}
    roles = {a["id"]: (a.get("role") or "ba") for a in roster}
    targets: set[str] = set()
    for token in (meta.get("to") or []) + (meta.get("cc") or []):
        token = str(token or "").strip()
        if not token:
            continue
        if token == "all":
            targets |= active or {"*"}
        elif token.startswith("role:"):
            role = token[5:]
            targets |= {i for i in active if roles.get(i) == role} or {"*"}
        else:
            targets.add(token)
    return sorted(t for t in targets if t)


def _agent_is_local(root: Path, agent: str) -> bool:
    """只在有 session 文件、或 roster.host 等于本机时才写本地 inbox。"""
    agent = _safe_agent(agent)
    if not agent:
        return False
    if aw_path(root, "sessions", "%s.json" % agent).exists():
        return True
    roster = load_roster(root)
    if not roster:
        return True  # 未配置名册：保持旧行为，按本机处理
    entry = next((a for a in roster if a.get("id") == agent), None)
    if not entry:
        return False
    return str(entry.get("host") or "").strip().lower() == socket.gethostname().lower()


def _local_targets(root: Path, meta: dict) -> list[str]:
    return [a for a in _message_targets(meta, load_roster(root))
            if a != "*" and _agent_is_local(root, a)]


def _deliver_local(root: Path, meta: dict) -> int:
    count = 0
    for agent in _local_targets(root, meta):
        if _inbox_write(root, agent, meta):
            count += 1
    return count


def load_all_messages(root: Path, agent: str, fetch: bool = True) -> list[dict]:
    """bus + 本地 inbox 的并集（bus 优先、按 id 去重），供 inbox/wait/watch 使用。

    bus 消息保持提交顺序；只在本地 inbox、还没进 bus 的消息（MQTT 先到）按时间
    追加在末尾。等 bus 追上后同 id 自动去重，位置回到 bus 顺序。
    """
    bus = load_bus_messages(root, fetch=fetch)
    known = {m.get("id") for m in bus if m.get("id")}
    local = [m for m in _inbox_messages(root, agent) if m.get("id") not in known]
    merged = bus + local
    for idx, meta in enumerate(merged):
        meta["_seq"] = idx
    return merged


# ---- 传输配置 / project 身份

def transport_config_path(root: Path) -> Path:
    return aw_path(root, "config.json")


def load_transport_config(root: Path) -> dict:
    raw = read_json(transport_config_path(root), {})
    if not isinstance(raw, dict):
        raw = {}
    trans = raw.get("transport") if isinstance(raw.get("transport"), dict) else {}
    mode = str(trans.get("mode") or "auto").strip().lower()
    if mode not in TRANSPORT_MODES:
        mode = "auto"
    bus = trans.get("bus") if isinstance(trans.get("bus"), dict) else {}
    mqtt = raw.get("mqtt") if isinstance(raw.get("mqtt"), dict) else {}
    return {
        "raw": raw,
        "mode": mode,
        "bus_enabled": bool(bus.get("enabled", True)),
        "audit_bus": bool(trans.get("audit_bus", True)),
        "mqtt": mqtt,
        "project_id": str(raw.get("project_id") or ""),
        "project_alias": str(raw.get("project_alias") or ""),
    }


def _transport_repo_root(root: Path) -> Path:
    """project_id 从代码仓库 remote 推导；workspace 里优先 code/。"""
    code = root / "code"
    return code if (code / ".git").exists() else root


def _project_identity(repo_root: Path) -> dict:
    return aw_core.project_identity(repo_root, GitError)


def _transport_cfg(root: Path) -> dict:
    cfg = load_transport_config(root)
    if not cfg.get("project_id"):
        try:
            info = _project_identity(_transport_repo_root(root))
            cfg["project_id"] = info["project_id"]
            cfg["project_alias"] = info["project_alias"]
            cfg["project_source"] = info["project_source"]
        except GitError:
            pass
    return cfg


def _project_ok(root: Path, cfg: dict) -> bool:
    configured = str(cfg.get("project_id") or "").strip()
    if not configured:
        return True
    try:
        return configured == _project_identity(_transport_repo_root(root))["project_id"]
    except GitError:
        return False


# ---- MQTT（可选，paho 从 skill/vendor 加载）

def _mqtt_connect(cfg: dict, suffix: str = "client"):
    m = cfg.get("mqtt") or {}
    if not str(cfg.get("project_id") or "").strip():
        raise GitError("project_id 为空：仓库没有 remote 或根 commit，无法连 MQTT")
    client = _mqtt_client(cfg, suffix)
    client.connect(str(m["host"]), int(m.get("port", 1883)),
                   int(m.get("keepalive", 30)))
    client.loop_start()
    return client


def _mqtt_targets(root: Path, meta: dict) -> list[str]:
    return [a for a in _message_targets(meta, load_roster(root))
            if a != "*" and _safe_agent(a)]


def _mqtt_publish_message(cfg: dict, root: Path, meta: dict) -> int:
    client = _mqtt_connect(cfg, "send")
    try:
        payload = dict(meta)
        payload["v"] = 2
        payload["project"] = cfg.get("project_id", "")
        targets = _mqtt_targets(root, meta)
        if not targets:
            raise GitError("没有可解析的 MQTT 收件人（all / role:x 需要 roster）")
        count = 0
        for target in targets:
            info = client.publish(_mqtt_topic(cfg, target, "inbox"),
                                  json.dumps(payload, ensure_ascii=False),
                                  qos=1, retain=False)
            info.wait_for_publish(timeout=5)
            count += 1
        return count
    finally:
        try:
            client.disconnect()
        except Exception:
            pass
        client.loop_stop()


TRANSPORT_STATE_VERSION = 1


def _transport_state_path(root: Path) -> Path:
    return aw_path(root, "transport-state.json")


def _mqtt_mark_down(root: Path, exc: Exception) -> None:
    write_json(_transport_state_path(root), {
        "version": TRANSPORT_STATE_VERSION,
        "mqtt_down_until": time.time() + 60,
        "mqtt_last_error": str(exc)[:300],
        "updated_at": _now(),
    })


def _mqtt_marked_down(root: Path) -> bool:
    data = read_json(_transport_state_path(root), {})
    return float(data.get("mqtt_down_until") or 0) > time.time()


def _mqtt_mark_up(root: Path) -> None:
    path = _transport_state_path(root)
    if path.exists():
        data = read_json(path, {})
        data.update({"mqtt_down_until": 0, "mqtt_last_error": "", "updated_at": _now()})
        write_json(path, data)


def _presence_payload(root: Path, agent: str) -> dict | None:
    agent = _safe_agent(agent)
    if not agent:
        return None
    sess = read_json(aw_path(root, "sessions", "%s.json" % agent), {})
    if not isinstance(sess, dict) or not sess:
        return None
    online = bool(_session_alive(sess))
    return {
        "agent": agent,
        "role": sess.get("role", "ba"),
        "status": "online" if online else "offline",
        "session": sess.get("session_id", ""),
        "host": sess.get("host", socket.gethostname()),
        "pid": int(sess.get("pid") or 0),
        "ts": _now_utc(),
        "ttl_s": 90,
    }


def _publish_presence(root: Path, cfg: dict, client) -> None:
    folder = aw_path(root, "sessions")
    if not folder.is_dir():
        return
    for path in folder.glob("*.json"):
        if path.name.endswith(".map.json"):
            continue
        agent = _safe_agent(path.stem)
        if not agent:
            continue
        payload = _presence_payload(root, agent)
        if not payload:
            continue
        payload["project"] = cfg.get("project_id", "")
        client.publish(_mqtt_topic(cfg, agent, "presence"),
                       json.dumps(payload, ensure_ascii=False),
                       qos=1, retain=True)


def _start_mqtt_bridge(root: Path, cfg: dict, on_event):
    """watcher 内的订阅端：收 inbox 写本地，收 presence 写缓存。"""
    m = cfg.get("mqtt") or {}
    client = _mqtt_client(cfg, "watch")
    prefix = str(m.get("topic_prefix") or "aw/v1").strip("/")
    project = str(cfg.get("project_id") or "")

    def on_connect(client, userdata, flags, reason_code, properties):
        client.subscribe("%s/%s/agent/+/inbox" % (prefix, project), qos=1)
        client.subscribe("%s/%s/agent/+/presence" % (prefix, project), qos=1)

    def on_message(client, userdata, message):
        try:
            data = json.loads(message.payload.decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            return
        if not isinstance(data, dict):
            return
        if data.get("project") and data["project"] != project:
            return
        parts = str(message.topic or "").split("/")
        if len(parts) < 2:
            return
        agent = _safe_agent(parts[-2])
        if not agent:
            return
        if parts[-1] == "inbox":
            if not data.get("id"):
                return
            # 主题可能是具体 agent，也可能是 all / role:ba（其它客户端按 to 原样发布）
            targets = [agent]
            if agent == "all" or agent.startswith("role:"):
                targets = _local_targets(root, {"to": [agent]})
            wrote = False
            for target in targets:
                if _agent_is_local(root, target) and _inbox_write(root, target, data):
                    wrote = True
            if wrote:
                on_event()
        elif parts[-1] == "presence":
            write_json(aw_path(root, "presence", "%s.json" % agent), data)

    client.on_connect = on_connect
    client.on_message = on_message
    try:
        client.connect(str(m["host"]), int(m.get("port", 1883)),
                       int(m.get("keepalive", 30)))
        client.loop_start()
        _publish_presence(root, cfg, client)
    except Exception:
        try:
            client.loop_stop()
        except Exception:
            pass
        raise
    return client


def _stop_mqtt_bridge(root: Path, cfg: dict, client) -> None:
    # 不补发 offline：watcher 停了但 agent 可能还活着；让 presence 按 ttl_s 自然 stale。
    try:
        client.disconnect()
    except Exception:
        pass
    try:
        client.loop_stop()
    except Exception:
        pass


def _presence_rows(root: Path) -> list[dict]:
    """本地 session + MQTT presence 缓存合并；本地 session 优先。"""
    rows: dict[str, dict] = {}
    sessions = aw_path(root, "sessions")
    if sessions.is_dir():
        for path in sessions.glob("*.json"):
            if path.name.endswith(".map.json"):
                continue
            agent = _safe_agent(path.stem)
            sess = read_json(path, {})
            if not agent or not isinstance(sess, dict) or not sess:
                continue
            online = bool(_session_alive(sess))
            rows[agent] = {
                "agent": agent,
                "role": sess.get("role", "ba"),
                "host": sess.get("host", socket.gethostname()),
                "pid": int(sess.get("pid") or 0),
                "session": sess.get("session_id", ""),
                "status": "online" if online else "offline",
                "last_seen": sess.get("last_seen", ""),
                "source": "local",
            }
    cache = aw_path(root, "presence")
    if cache.is_dir():
        for path in cache.glob("*.json"):
            data = read_json(path, {})
            if not isinstance(data, dict):
                continue
            agent = _safe_agent(data.get("agent") or path.stem)
            if not agent or agent in rows:
                continue
            age = _age_seconds(data.get("ts"))
            ttl = int(data.get("ttl_s") or 90)
            status = "online" if (data.get("status") == "online" and age is not None
                                  and age <= ttl) else "stale"
            rows[agent] = {
                "agent": agent,
                "role": data.get("role", "ba"),
                "host": data.get("host", ""),
                "pid": int(data.get("pid") or 0),
                "session": data.get("session", ""),
                "status": status,
                "last_seen": data.get("ts", ""),
                "source": "mqtt",
            }
    return [rows[k] for k in sorted(rows)]


def cmd_transport(args) -> int:
    root = repo_root()
    aw_init(root)
    action = args.action
    path = transport_config_path(root)
    raw = read_json(path, {})
    if not isinstance(raw, dict):
        raw = {}
    cfg = _transport_cfg(root)
    mqtt = _mqtt_config(cfg)

    if action == "status":
        paho_ok = True
        paho_error = ""
        try:
            _load_paho()
        except Exception as exc:
            paho_ok = False
            paho_error = str(exc)
        data = {
            "config": str(path),
            "config_exists": path.exists(),
            "mode": cfg["mode"],
            "bus_enabled": cfg["bus_enabled"],
            "audit_bus": cfg["audit_bus"],
            "mqtt_configured": bool(mqtt),
            "mqtt_host": str((mqtt or {}).get("host") or ""),
            "mqtt_port": int((mqtt or {}).get("port") or 1883),
            "mqtt_tls": bool((mqtt or {}).get("tls", False)),
            "mqtt_down": _mqtt_marked_down(root),
            "project_id": cfg.get("project_id", ""),
            "project_alias": cfg.get("project_alias", ""),
            "paho": paho_ok,
            "paho_error": paho_error,
        }
        if args.json:
            print(json.dumps(data, ensure_ascii=False, indent=2))
        else:
            print("mode      : %s" % data["mode"])
            print("bus       : %s (audit_bus=%s)" % (
                "enabled" if data["bus_enabled"] else "disabled", data["audit_bus"]))
            if data["mqtt_configured"]:
                print("mqtt      : %s:%s tls=%s%s" % (
                    data["mqtt_host"], data["mqtt_port"], data["mqtt_tls"],
                    " (recent failure, cooling down)" if data["mqtt_down"] else ""))
            else:
                print("mqtt      : 未配置（auto 会走 bus）")
            print("project   : %s %s" % (data["project_id"] or "-",
                                         data["project_alias"] or ""))
            print("paho      : %s%s" % ("ok" if data["paho"] else "missing",
                                        (" (%s)" % data["paho_error"]) if data["paho_error"] else ""))
            print("config    : %s%s" % (data["config"],
                                        "" if data["config_exists"] else "（不存在，使用默认值）"))
        return 0

    if action == "set":
        trans = raw.get("transport") if isinstance(raw.get("transport"), dict) else {}
        bus = trans.get("bus") if isinstance(trans.get("bus"), dict) else {}
        mqtt_raw = raw.get("mqtt") if isinstance(raw.get("mqtt"), dict) else {}
        if args.mode:
            trans["mode"] = args.mode
        if getattr(args, "audit_bus", None) is not None:
            trans["audit_bus"] = bool(args.audit_bus)
        if getattr(args, "bus_enabled", None) is not None:
            bus["enabled"] = bool(args.bus_enabled)
        if getattr(args, "mqtt_host", ""):
            mqtt_raw["host"] = args.mqtt_host.strip()
            mqtt_raw["enabled"] = True
        if getattr(args, "mqtt_port", 0):
            mqtt_raw["port"] = int(args.mqtt_port)
        if getattr(args, "mqtt_tls", None) is not None:
            mqtt_raw["tls"] = bool(args.mqtt_tls)
        if getattr(args, "mqtt_username", ""):
            mqtt_raw["username"] = args.mqtt_username
        if getattr(args, "mqtt_password_env", ""):
            mqtt_raw["password_env"] = args.mqtt_password_env
        if getattr(args, "mqtt_topic_prefix", ""):
            mqtt_raw["topic_prefix"] = args.mqtt_topic_prefix
        if getattr(args, "mqtt_disable", False):
            mqtt_raw["enabled"] = False
        if trans:
            trans["bus"] = bus
            raw["transport"] = trans
        if mqtt_raw:
            raw["mqtt"] = mqtt_raw
        try:
            info = _project_identity(_transport_repo_root(root))
            if getattr(args, "reset_project", False) or not raw.get("project_id"):
                raw["project_id"] = info["project_id"]
                raw["project_alias"] = info["project_alias"]
        except GitError:
            pass
        write_json(path, raw)
        _transport_state_path(root).unlink(missing_ok=True)
        print("TRANSPORT_CONFIG %s" % path)
        return 0

    if action == "test":
        if not mqtt:
            print("MQTT_NOT_CONFIGURED 先在 .aw/config.json 配置 mqtt，或 transport set --mqtt-host ...")
            return 3
        if not _project_ok(root, cfg):
            print("PROJECT_MISMATCH 配置的 project_id 与 git remote 不一致")
            return 1
        client = None
        try:
            client = _mqtt_connect(cfg, "test")
            for _ in range(30):
                if client.is_connected():
                    break
                time.sleep(0.1)
            if not client.is_connected():
                raise GitError("未连接")
            _publish_presence(root, cfg, client)
            _mqtt_mark_up(root)
            print("TRANSPORT_OK mqtt %s:%s project=%s" % (
                mqtt.get("host"), int(mqtt.get("port") or 1883), cfg.get("project_id")))
            return 0
        except Exception as exc:
            _mqtt_mark_down(root, exc)
            print("TRANSPORT_FAIL %s" % exc)
            return 1
        finally:
            if client is not None:
                try:
                    client.disconnect()
                except Exception:
                    pass
                try:
                    client.loop_stop()
                except Exception:
                    pass

    raise GitError("未知 transport 动作: %s" % action)


def _deliver_message(root: Path, meta: dict) -> dict:
    """统一投递：本地 inbox → MQTT（实时）→ bus（审计/兜底）。返回各层结果。"""
    cfg = _transport_cfg(root)
    mode = cfg["mode"]
    mqtt = _mqtt_config(cfg)
    if mode == "mqtt" and not mqtt:
        raise GitError("transport.mode=mqtt，但 .aw/config.json 里的 mqtt 未配置")
    result = {"mode": mode, "local": 0, "mqtt": 0, "bus": "skipped"}
    result["local"] = _deliver_local(root, meta)
    if mode == "local" and result["local"] == 0:
        raise GitError("local 模式没有可投递的本机收件人；检查 --to，或改用 bus/mqtt")

    mqtt_error: Exception | None = None
    if mode in ("mqtt", "auto") and mqtt:
        if _mqtt_marked_down(root):
            if mode == "mqtt":
                mqtt_error = GitError("MQTT 最近连接失败，60 秒内不重试；检查 broker 或运行 transport test")
        elif not _project_ok(root, cfg):
            if mode == "mqtt":
                mqtt_error = GitError("project_id 与当前 git remote 不一致，拒绝 MQTT")
            else:
                print("warn: project_id 与 remote 不一致，跳过 MQTT", file=sys.stderr)
        else:
            try:
                result["mqtt"] = _mqtt_publish_message(cfg, root, meta)
                _mqtt_mark_up(root)
            except Exception as exc:
                _mqtt_mark_down(root, exc)
                if mode == "mqtt":
                    mqtt_error = exc
                else:
                    print("warn: MQTT 发送失败，已降级 bus/local: %s" % exc, file=sys.stderr)

    use_bus = cfg["bus_enabled"] and mode != "local" and (mode != "mqtt" or cfg["audit_bus"])
    if use_bus:
        text = render_message(meta)
        path = aw_path(root, "outbox", "%s-%s.md" % (
            meta["at"].replace(":", "").replace("-", ""), meta["id"]))
        write_text(path, text)
        result["bus"] = bus_flush(root)
    if mqtt_error is not None:
        raise GitError("MQTT 发送失败: %s\n（bus 状态: %s；消息已落本地 inbox）"
                       % (mqtt_error, result["bus"]))
    targets = _message_targets(meta, load_roster(root))
    remote = [t for t in targets if t != "*" and not _agent_is_local(root, t)]
    if remote and not result["mqtt"] and result["bus"] in ("skipped", "local"):
        raise GitError(
            "远端收件人无法收到：没有可用的 MQTT，bus 也没有 remote。\n"
            "收件人: %s\n"
            "处理：配置 MQTT（transport set --mqtt-host ...），或给仓库加 origin。"
            % ", ".join(remote[:5]))
    return result


def _is_mine(meta: dict, ident: dict) -> str | None:
    to = meta.get("to") or []
    cc = meta.get("cc") or []
    tokens = {"all", "role:%s" % ident.get("role", "ba"), ident["agent_id"]}
    if tokens & set(to):
        return "to"
    if tokens & set(cc):
        return "cc"
    return None


def _fmt_recipient(meta: dict, ident: dict) -> str:
    kind = _is_mine(meta, ident)
    if kind == "to":
        return "me"
    if kind == "cc":
        return "me(cc)"
    to = ", ".join(meta.get("to") or [])
    return to or "-"


def _msg_line(meta: dict, ident: dict, full: bool = False) -> str:
    who = _fmt_recipient(meta, ident)
    label = "→ %-12s" % who
    extra = meta.get("contract", "")
    if meta.get("version"):
        extra += "@%s" % meta["version"]
    line = "%s %-20s %-14s %-18s %s" % (
        (meta.get("at") or "")[:19], meta.get("from", "?"), label,
        meta.get("type", "?"), extra)
    if meta.get("expect") in ("ack", "reply"):
        line += "  ↩%s" % meta["expect"]
    if full:
        line += "\n    id=%s ref=%s\n    %s" % (
            meta.get("id"), meta.get("ref", "-"), meta.get("body", "").replace("\n", "\n    "))
    return line


def _pending_messages(root: Path, ident: dict, fetch: bool = False) -> list[dict]:
    """发给我的、要求反馈、且还没有 re 回复的消息。"""
    messages = load_all_messages(root, ident["agent_id"], fetch=fetch)
    answered = {m.get("re") for m in messages if m.get("re")}
    return [
        m for m in messages
        if _is_mine(m, ident) and m.get("from") != ident["agent_id"]
        and m.get("expect") in ("ack", "reply") and m.get("id") not in answered
    ]


def _gate_pending(root: Path, ident: dict, ignore: bool) -> int:
    if ignore:
        return 0
    pending = _pending_messages(root, ident)
    if not pending:
        return 0
    print("PENDING_REPLIES %d" % len(pending))
    for m in pending[:5]:
        print("  " + _msg_line(m, ident))
    print("先 msg_reply / msg_ack 结清，或加 --ignore-pending 跳过。")
    return 4


def _read_ids(root: Path, agent_id: str, messages: list[dict]) -> set[str]:
    """已读集合（按消息 id，而不是时间戳）。

    旧版本用 (at, id) 游标，会被"更早时间戳、更晚到达"的消息绕过导致丢消息；
    这里在首次读取时把旧游标转换成等价 id 集合，保持向后兼容。
    """
    path = aw_path(root, "msg-read", "%s.json" % agent_id)
    if path.exists():
        return set(read_json(path, {}).get("ids") or [])
    at, mid = _read_cursor(root, agent_id)
    migrated: set[str] = set()
    if at or mid:
        for m in messages:
            if (m.get("at", ""), m.get("id", "")) <= (at, mid) and m.get("id"):
                migrated.add(m["id"])
        _write_read_ids(root, agent_id, migrated, {m.get("id") for m in messages if m.get("id")})
    return migrated


def _write_read_ids(root: Path, agent_id: str, ids: set[str], universe: set[str]) -> None:
    path = aw_path(root, "msg-read", "%s.json" % agent_id)
    with FileLock(aw_path(root, "locks", "msg-read.lock")):
        current = set(read_json(path, {}).get("ids") or [])
        keep = (current & universe) if universe else current
        merged = keep | set(ids)
        write_json(path, {"ids": sorted(merged), "updated_at": _now()})


def _unread_for(root: Path, ident: dict) -> list[dict]:
    messages = [m for m in load_all_messages(root, ident["agent_id"]) if _is_mine(m, ident)]
    read = _read_ids(root, ident["agent_id"], messages)
    return [m for m in messages if m.get("id") not in read]


def _read_cursor(root: Path, agent_id: str) -> tuple[str, str]:
    data = read_json(aw_path(root, "msg-cursor.json"), {})
    entry = data.get(agent_id, {})
    return entry.get("at", ""), entry.get("id", "")


def _write_cursor(root: Path, agent_id: str, at: str, mid: str) -> None:
    path = aw_path(root, "msg-cursor.json")
    data = read_json(path, {})
    data[agent_id] = {"at": at, "id": mid}
    write_json(path, data)


def _validate_message(meta: dict) -> list[str]:
    errors: list[str] = []
    for field in ("id", "from", "to", "at", "type"):
        if not meta.get(field):
            errors.append("缺 %s" % field)
    if meta.get("id") and not re.fullmatch(r"[0-9a-f]{8}", str(meta["id"])):
        errors.append("id 不是 8 位 hex")
    if meta.get("type") and meta["type"] not in MSG_TYPES:
        errors.append("非法 type: %s" % meta["type"])
    need = EXPECT_DEFAULT.get(meta.get("type"))
    if need and need != "none" and not meta.get("expect"):
        errors.append("%s 缺 expect" % meta["type"])
    body = meta.get("body") or ""
    if len(body) > 2000:
        errors.append("body %d 字符 > 2000" % len(body))
    if _has_abs_path(meta.get("ref") or "") or _has_abs_path(_strip_code_fences(body)):
        errors.append("含本机绝对路径")
    return errors


def _scan_bus(root: Path) -> tuple[list[dict], list[tuple[str, str]]]:
    ref = _bus_ref(root)
    if not ref:
        return [], []
    out = git("log", ref, "--format=%H%x1f%B%x1f", cwd=root, check=False).stdout
    chunks = out.split("\x1f")
    good: list[dict] = []
    bad: list[tuple[str, str]] = []
    for i in range(0, len(chunks) - 1, 2):
        sha = chunks[i].strip().splitlines()[-1] if chunks[i].strip() else ""
        text = chunks[i + 1]
        meta = parse_message(text)
        if not meta:
            bad.append((sha, "缺结构化头（首行不是 ---）"))
            continue
        errors = _validate_message(meta)
        if errors:
            bad.append((sha, "；".join(errors)))
        else:
            good.append(meta)
    return good, bad


HOOK_MARKER = "agent-workspace pre-push"
PRE_COMMIT_MARKER = "agent-workspace pre-commit"


def _pre_push_path(root: Path) -> Path:
    common = _to_path(git_out("rev-parse", "--git-common-dir", cwd=root), base=root)
    return common / "hooks" / "pre-push"


def _install_pre_push(root: Path, force: bool = False) -> tuple[Path, bool]:
    path = _pre_push_path(root)
    if path.exists():
        text = path.read_text(encoding="utf-8", errors="replace")
        if HOOK_MARKER in text and not force and '"$@"' not in text:
            return path, False
        if not force and HOOK_MARKER not in text:
            raise GitError("已存在 %s；用 --force 覆盖" % path)
    path.parent.mkdir(parents=True, exist_ok=True)
    aw_py = Path(__file__).resolve()
    script = (
        "#!/bin/sh\n"
        "# %s\n"
        'exec "%s" "%s" msg pre-push-hook\n'
        % (HOOK_MARKER, sys.executable, aw_py)
    )
    write_text(path, script)
    try:
        os.chmod(path, 0o755)
    except OSError:
        pass
    return path, True


def _install_pre_commit(root: Path, force: bool = False) -> tuple[Path, bool]:
    path = _pre_push_path(root).with_name("pre-commit")
    if path.exists():
        text = path.read_text(encoding="utf-8", errors="replace")
        if PRE_COMMIT_MARKER in text and not force:
            return path, False
        if PRE_COMMIT_MARKER not in text and not force:
            raise GitError("已存在 %s；用 --force 覆盖" % path)
    path.parent.mkdir(parents=True, exist_ok=True)
    aw_py = Path(__file__).resolve().parent / "aw.py"
    script = (
        "#!/bin/sh\n"
        "# %s\n"
        'exec "%s" "%s" --repo "%s" lint comments --staged\n'
        % (PRE_COMMIT_MARKER, sys.executable, aw_py, root.resolve())
    )
    write_text(path, script)
    try:
        os.chmod(path, 0o755)
    except OSError:
        pass
    return path, True


def cmd_hook(args) -> int:
    root = repo_root()
    pre_commit = bool(getattr(args, "pre_commit", False))
    path = _pre_push_path(root).with_name("pre-commit") if pre_commit else _pre_push_path(root)
    marker = PRE_COMMIT_MARKER if pre_commit else HOOK_MARKER
    if args.action == "status":
        if path.exists() and marker in path.read_text(encoding="utf-8", errors="replace"):
            print("INSTALLED %s" % path)
            return 0
        print("MISSING %s" % path)
        return 3
    try:
        if pre_commit:
            path, changed = _install_pre_commit(root, force=args.force)
        else:
            path, changed = _install_pre_push(root, force=args.force)
    except GitError as exc:
        print(str(exc), file=sys.stderr)
        return 3
    print("%s %s" % ("INSTALLED" if changed else "ALREADY", path))
    return 0


def _pre_push_hook(root: Path) -> int:
    bad = 0
    for line in sys.stdin:
        parts = line.split()
        if len(parts) < 4:
            continue
        local_ref, local_sha, _remote_ref, _remote_sha = parts[:4]
        if not local_ref.endswith("/" + BUS_BRANCH) or set(local_sha) == {"0"}:
            continue
        for sha in git("rev-list", local_sha, "--not", "--remotes",
                       cwd=root, check=False).stdout.split():
            text = git("log", "-1", "--format=%B", sha, cwd=root, check=False).stdout
            meta = parse_message(text)
            errors = ["缺结构化头（首行不是 ---）"] if not meta else _validate_message(meta)
            if errors:
                bad += 1
                print("bus 消息不合规 %s: %s" % (sha[:8], "；".join(errors)), file=sys.stderr)
    if bad:
        print("拒绝推送：%d 条 bus 消息未通过格式校验" % bad, file=sys.stderr)
        return 1
    return 0


def _notify_state_path(root: Path, agent_id: str) -> Path:
    return aw_path(root, "msg-notified", "%s.json" % agent_id)


def _notified_state(root: Path, agent_id: str) -> dict:
    """通知状态：`ids` 是已通知过、`baseline` 是常驻首启的历史基线。

    两者都与"已读"解耦：`msg watch` 只负责叫醒，不推进已读。
    """
    return read_json(_notify_state_path(root, agent_id), {})


def _write_notified_ids(root: Path, agent_id: str, ids: set[str],
                        universe: set[str], baseline: set[str] | None = None,
                        locked: bool = False) -> None:
    """合并写通知状态；`locked=True` 表示调用方已持有该锁（避免重复加锁死等）。"""
    path = _notify_state_path(root, agent_id)
    lock = None if locked else FileLock(aw_path(root, "locks", "msg-notified.lock"))
    if lock is not None:
        lock.__enter__()
    try:
        current = read_json(path, {})
        known = set(current.get("ids") or [])
        seen = set(current.get("baseline") or [])
        if universe:
            known &= universe
            seen &= universe
        write_json(path, {
            "ids": sorted(known | set(ids)),
            "baseline": sorted(seen | set(baseline or ())),
            "updated_at": _now(),
        })
    finally:
        if lock is not None:
            lock.__exit__(None, None, None)


def _watch_poll(root: Path, ident: dict, args,
                exclude_baseline: bool = False) -> list[dict]:
    """扫一轮 bus，返回「发给我、未读、且还没通知过」的消息。

    只看未读：已经被 `msg inbox` 消费的消息不再叫醒，避免 `--once` 重复输出。
    `exclude_baseline=True` 用于常驻模式，跳过首启基线里的历史积压。
    """
    messages = load_all_messages(root, ident["agent_id"])
    state = _notified_state(root, ident["agent_id"])
    skip = set(state.get("ids") or [])
    if exclude_baseline:
        skip |= set(state.get("baseline") or [])
    read = _read_ids(root, ident["agent_id"], messages)
    fresh = []
    for meta in messages:
        if not _is_mine(meta, ident):
            continue
        if meta.get("from") == ident["agent_id"]:
            continue  # 自己的消息不叫醒自己
        mid = meta.get("id")
        if not mid or mid in skip or mid in read:
            continue
        if args.sender and meta.get("from") != args.sender:
            continue
        if args.type and meta.get("type") != args.type:
            continue
        fresh.append(meta)
    return fresh


def _claim_watch(root: Path, ident: dict, args, exclude_baseline: bool,
                 record_baseline: bool = False) -> list[dict]:
    """原子领取待通知消息：加锁 → 扫描 → 标记。

    并发监听同一个 agent 时，只有一个进程能拿到同一批消息，避免重复投递。
    `record_baseline=True` 时把命中项记为基线并返回空列表（常驻首启不补发积压）。
    """
    with FileLock(aw_path(root, "locks", "msg-notified.lock"), timeout=60):
        fresh = _watch_poll(root, ident, args, exclude_baseline)
        if not fresh:
            return []
        ids = {m["id"] for m in fresh if m.get("id")}
        universe = {m.get("id") for m in load_all_messages(root, ident["agent_id"], fetch=False)
                    if m.get("id")}
        if record_baseline:
            _write_notified_ids(root, ident["agent_id"], set(), universe,
                                baseline=ids, locked=True)
            return []
        _write_notified_ids(root, ident["agent_id"], ids, universe, locked=True)
        return fresh


def _emit_watch(ident: dict, messages: list[dict], as_json: bool) -> None:
    """把新消息打印到 stdout，供 agent 直接读取。

    `--json` 输出结构化结果，便于脚本解析；默认输出与 `msg inbox` 一致的紧凑行。
    """
    if as_json:
        fields = ("id", "from", "to", "cc", "at", "type", "subject", "contract",
                  "version", "ref", "deadline", "thread", "priority", "expect",
                  "reply_by", "body")
        print(json.dumps({"found": True, "count": len(messages),
                          "messages": [{k: m.get(k) for k in fields if m.get(k)}
                                       for m in messages]},
                         ensure_ascii=False, indent=2))
        return
    for meta in messages:
        print(_msg_line(meta, ident))


def cmd_msg(args) -> int:
    _reject_subagent("msg")
    root = repo_root()
    action = args.action
    aw_init(root)

    if action == "lint":
        text = git("log", "-1", "--format=%B", args.rev, cwd=root, check=False).stdout
        meta = parse_message(text)
        errors = ["缺结构化头（首行不是 ---）"] if not meta else _validate_message(meta)
        if errors:
            print("INVALID %s: %s" % (args.rev[:8], "；".join(errors)))
            return 1
        print("OK %s" % args.rev[:8])
        return 0

    if action == "doctor":
        good, bad = _scan_bus(root)
        counts: dict[str, int] = {}
        for m in good:
            mid = str(m.get("id") or "")
            if mid:
                counts[mid] = counts.get(mid, 0) + 1
        for mid, n in counts.items():
            if n > 1:
                bad.append((mid, "duplicate id x%d" % n))
        if args.json:
            print(json.dumps({"valid": len(good), "invalid": len(bad),
                              "samples": [{"sha": s, "reason": r} for s, r in bad[:20]]},
                             ensure_ascii=False, indent=2))
        else:
            print("bus messages: %d valid, %d invalid" % (len(good), len(bad)))
            for sha, reason in bad[:20]:
                print("  %s %s" % (sha[:8], reason))
        return 1 if bad else 0

    if action == "pre-push-hook":
        return _pre_push_hook(root)

    ident = resolve_identity(root)

    if action == "report":
        roster = load_roster(root)
        active = active_agents(root)
        planners = [
            str(a.get("id"))
            for a in roster
            if str(a.get("role") or "") == "planner" and str(a.get("id")) in active
        ]
        args.to = ",".join(planners) if planners else "all"
        args.type = args.type or "fyi"
        action = "send"

    if action == "send":
        _assert_bus_writer(root, ident)
        to = [t.strip() for t in (args.to or "").split(",") if t.strip()]
        cc = [t.strip() for t in (args.cc or "").split(",") if t.strip()]
        if not to:
            raise GitError("--to 不能为空（可以是 all / role:ba / agent_id）")
        msg_type = args.type or "fyi"
        if msg_type not in MSG_TYPES:
            raise GitError("type 必须是: %s" % ", ".join(MSG_TYPES))
        body = (args.body or "").strip()
        if not body:
            raise GitError("--body 不能为空")
        expect = (getattr(args, "expect", "") or "").strip()
        if expect and expect not in EXPECTS:
            raise GitError("expect 必须是: %s" % " / ".join(EXPECTS))
        if not expect:
            expect = EXPECT_DEFAULT.get(msg_type, "none")
        default_expect = EXPECT_DEFAULT.get(msg_type, "none")
        if ((getattr(args, "expect", "") or "").strip()
                and default_expect == "reply" and expect in ("ack", "none")):
            print(
                "提示: %s 默认 expect=reply；本条被降级为 %s，收件方只会被要求确认收到，\n"
                "      不会进入「必须实质回复」清单。若只做通知请改用 --type fyi。"
                % (msg_type, expect), file=sys.stderr)
        if len(body) > 2000:
            raise GitError(
                "body %d 字符，超过 2000 上限。\n"
                "请把正文写到 BA/demands/<REQ>/notes.md 或 BA/contracts/，\n"
                "消息里只保留 3 行摘要 + ref。" % len(body)
            )
        ref = normalize_ref(args.ref)
        if _has_abs_path(_strip_code_fences(body)):
            raise GitError(
                "消息正文里不要放本机绝对路径（跨机器不可读，也会泄露目录结构）。\n"
                "用仓库相对路径，例如：BA/contracts/user-api/v3.md"
            )
        validate_recipients(root, to, cc, force=getattr(args, "force", False))
        roster = load_roster(root)
        if roster and not getattr(args, "force", False):
            me = next((a for a in roster if a["id"] == ident["agent_id"]), None)
            if not me:
                raise GitError("发送者未注册: %s（先 aw.py agent register）" % ident["agent_id"])
            if me.get("status") != "active":
                raise GitError("发送者不是 active: %s" % ident["agent_id"])
        meta = {
            "id": _msg_id(), "from": ident["agent_id"], "to": to, "cc": cc,
            "at": _now_utc(), "type": msg_type, "body": body,
            "ref": ref, "contract": args.contract or "",
            "version": args.version or "", "deadline": args.deadline or "",
            "thread": args.thread or "", "priority": args.priority or "p2",
            "subject": args.subject or (args.contract or ""),
            "expect": expect, "reply_by": getattr(args, "reply_by", "") or "",
        }
        result = _deliver_message(root, meta)
        suffix = " expect=%s%s" % (
            expect, (" by " + meta["reply_by"]) if meta.get("reply_by") else "")
        state = result["bus"]
        if state == "queued" and not result["mqtt"]:
            print("QUEUED %s%s" % (meta["id"], suffix))
            return 3
        if state == "queued":
            print("warn: bus 审计推送失败，消息已通过 MQTT 送达，稍后 msg flush 补审计",
                  file=sys.stderr)
        if result["mqtt"]:
            print("SENT %s%s" % (meta["id"], suffix))
        elif state == "ok":
            print("SENT %s%s" % (meta["id"], suffix))
        elif state == "local":
            print("SENT_LOCAL %s%s（仓库没有 remote，消息只在本机可见）" % (meta["id"], suffix))
        else:
            print("SENT_LOCAL %s%s（transport=%s，未写 bus）" % (
                meta["id"], suffix, result["mode"]))
        return 0

    if action == "flush":
        _assert_bus_writer(root, ident)
        cfg = _transport_cfg(root)
        if cfg["mode"] == "local" or not cfg["bus_enabled"]:
            print("FLUSH local（transport=%s，没有 bus 队列）" % cfg["mode"])
            return 0
        state = bus_flush(root)
        print("FLUSH %s" % state)
        return 0 if state in ("ok", "local") else 3

    if action in ("inbox", "list"):
        messages = load_all_messages(root, ident["agent_id"], fetch=not args.no_fetch)
        if not args.all:
            messages = [m for m in messages if _is_mine(m, ident)]
        if args.sender:
            messages = [m for m in messages if m.get("from") == args.sender]
        if args.since:
            messages = [m for m in messages if (m.get("at") or "") >= args.since]
        messages.sort(key=lambda m: m.get("_seq", 0))
        universe = {m.get("id") for m in messages if m.get("id")}
        if action == "inbox" and not args.all:
            read = _read_ids(root, ident["agent_id"], messages)
            messages = [m for m in messages if m.get("id") not in read]
            if args.limit:
                # 未读时取最旧的 N 条，避免"只显示最新、旧的被永久跳过"
                show = messages[:args.limit]
            else:
                show = messages
        else:
            show = messages[-args.limit:] if args.limit else messages
        if args.json:
            fields = ("id", "from", "to", "cc", "at", "type", "subject", "contract",
                      "version", "ref", "deadline", "thread", "priority",
                      "expect", "reply_by", "re", "result", "body")
            payload = [{k: m.get(k) for k in fields if m.get(k)} for m in show]
            print(json.dumps({"count": len(payload), "messages": payload},
                             ensure_ascii=False, indent=2))
        else:
            if not show:
                print("（无消息）")
            for meta in show:
                print(_msg_line(meta, ident, full=args.full))
        if show and action == "inbox" and not args.no_advance and not args.all:
            _write_read_ids(root, ident["agent_id"],
                            {m["id"] for m in show if m.get("id")}, universe)
        return 0

    if action == "watch":
        interval = max(1, int(args.interval))
        deadline = time.time() + args.watch_timeout if args.watch_timeout > 0 else None
        state_path = _notify_state_path(root, ident["agent_id"])
        bootstrapped = state_path.exists() or args.once
        while True:
            # 首启基线：只压制常驻模式的首批弹窗，不写成"已通知"，
            # 这样积压消息之后仍能被 `--once` 补出来。
            fresh = _claim_watch(root, ident, args,
                                 exclude_baseline=not args.once,
                                 record_baseline=not bootstrapped)
            bootstrapped = True
            if fresh:
                _emit_watch(ident, fresh, args.json)
            if args.once:
                return 0 if fresh else 3
            if deadline and time.time() >= deadline:
                return 0
            time.sleep(interval)

    if action == "wait":
        deadline = time.time() + max(1, int(args.timeout))
        interval = max(1, int(args.interval))
        while True:
            candidates = _unread_for(root, ident)
            if args.thread:
                candidates = [m for m in candidates if m.get("thread") == args.thread]
            if args.contract:
                candidates = [m for m in candidates if m.get("contract") == args.contract]
            if args.type:
                candidates = [m for m in candidates if m.get("type") == args.type]
            if args.sender:
                candidates = [m for m in candidates if m.get("from") == args.sender]
            if candidates:
                if args.json:
                    fields = ("id", "from", "to", "at", "type", "subject", "contract",
                              "version", "ref", "thread", "expect", "reply_by", "body")
                    print(json.dumps({"found": True, "count": len(candidates),
                                      "messages": [{k: m.get(k) for k in fields if m.get(k)}
                                                   for m in candidates]},
                                     ensure_ascii=False, indent=2))
                else:
                    for m in candidates:
                        print(_msg_line(m, ident, full=True))
                if args.consume:
                    _write_read_ids(root, ident["agent_id"],
                                    {m["id"] for m in candidates if m.get("id")},
                                    {m["id"] for m in load_bus_messages(root, fetch=False) if m.get("id")})
                return 0
            remaining = deadline - time.time()
            if remaining <= 0:
                if args.json:
                    print(json.dumps({"found": False, "count": 0, "messages": []},
                                     ensure_ascii=False))
                else:
                    print("WAIT_TIMEOUT")
                return 3
            time.sleep(min(interval, remaining))

    if action == "pending":
        pending = _pending_messages(root, ident, fetch=not args.no_fetch)
        overdue = getattr(args, "overdue", None)
        if overdue is not None:
            if overdue == -1:
                thresholds = {"reply": 2.0, "ack": 24.0}
            else:
                thresholds = {"reply": float(overdue), "ack": float(overdue)}
            pending = [m for m in pending
                       if (_age_seconds(m.get("at")) or 0)
                       >= thresholds.get(m.get("expect"), 0) * 3600]
        pending.sort(key=lambda m: m.get("_seq", 0))
        groups = {"reply": [m for m in pending if m.get("expect") == "reply"],
                  "ack": [m for m in pending if m.get("expect") == "ack"]}

        def row_of(m: dict) -> dict:
            fields = ("id", "from", "at", "type", "subject", "contract", "version",
                      "expect", "reply_by", "ref", "thread")
            row = {k: m.get(k) for k in fields if m.get(k)}
            age = _age_seconds(m.get("at"))
            row["age_hours"] = round(age / 3600, 1) if age is not None else None
            default = EXPECT_DEFAULT.get(m.get("type"), "none")
            row["expect_default"] = default
            row["override"] = m.get("expect") != default
            return row

        if args.json:
            print(json.dumps({
                "count": len(pending),
                "groups": {k: len(v) for k, v in groups.items()},
                "messages": [row_of(m) for m in pending],
            }, ensure_ascii=False, indent=2))
        else:
            if not pending:
                print("PENDING 0")
            for key, title in (("reply", "需回复（reply）"), ("ack", "需回执（ack）")):
                items = groups[key]
                if not items:
                    continue
                print("%s %d 条" % (title, len(items)))
                for m in items:
                    print(_msg_line(m, ident, full=True))
                    age = _age_seconds(m.get("at"))
                    default = EXPECT_DEFAULT.get(m.get("type"), "none")
                    mark = ""
                    if m.get("expect") != default:
                        mark = "  [覆盖默认: %s 默认 %s]" % (m.get("type"), default)
                    print("    age=%s%s%s" % (
                        _fmt_age(age),
                        (" reply_by=" + m["reply_by"]) if m.get("reply_by") else "",
                        mark))
        return 0

    if action == "show":
        target = next((m for m in load_all_messages(root, ident["agent_id"], fetch=not args.no_fetch)
                       if m.get("id") == args.id), None)
        if not target:
            print("NOT_FOUND %s" % args.id)
            return 3
        print(json.dumps(target, ensure_ascii=False, indent=2))
        return 0

    if action == "ack":
        _assert_bus_writer(root, ident)
        target = next((m for m in load_all_messages(root, ident["agent_id"])
                       if m.get("id") == args.id), None)
        if not target:
            print("NOT_FOUND %s" % args.id)
            return 3
        ok = args.ok or not args.reject
        body = args.note or ("同意" if ok else "不同意")
        meta = {
            "id": _msg_id(), "from": ident["agent_id"], "to": [target.get("from", "")],
            "cc": target.get("cc") or [], "at": _now_utc(), "type": "contract-ack",
            "body": body, "re": target.get("id"), "result": "ok" if ok else "no",
            "contract": target.get("contract", ""), "version": target.get("version", ""),
            "subject": "ack %s" % target.get("id"),
            "thread": target.get("thread") or target.get("id"),
        }
        result = _deliver_message(root, meta)
        print("ACK %s -> %s %s" % (meta["id"], target.get("id"), "ok" if ok else "no"))
        return 3 if result["bus"] == "queued" and not result["mqtt"] else 0

    if action == "reply":
        _assert_bus_writer(root, ident)
        target = next((m for m in load_all_messages(root, ident["agent_id"], fetch=not args.no_fetch)
                       if m.get("id") == args.id), None)
        if not target:
            print("NOT_FOUND %s" % args.id)
            return 3
        body = (args.body or args.note or "").strip()
        if not body:
            raise GitError("--body 不能为空（回复内容）")
        meta = {
            "id": _msg_id(), "from": ident["agent_id"], "to": [target.get("from", "")],
            "cc": target.get("cc") or [], "at": _now_utc(), "type": args.type or "fyi",
            "body": body, "re": target.get("id"),
            "thread": target.get("thread") or target.get("id"),
            "contract": target.get("contract", ""), "version": target.get("version", ""),
            "ref": args.ref or target.get("ref", ""),
            "subject": "re: %s" % (target.get("subject") or target.get("id")),
            "expect": "none",
        }
        result = _deliver_message(root, meta)
        print("REPLIED %s -> %s" % (meta["id"], target.get("id")))
        return 3 if result["bus"] == "queued" and not result["mqtt"] else 0

    raise GitError("未知 msg 动作: %s" % action)


# ---------------------------------------------------------------- doctor / stats

def _age_seconds(iso: str) -> float | None:
    try:
        ts = _dt.datetime.fromisoformat(str(iso).replace("Z", "+00:00")).timestamp()
        return max(0.0, time.time() - ts)
    except (TypeError, ValueError):
        return None


def _fmt_age(seconds: float | None) -> str:
    if seconds is None:
        return "-"
    if seconds < 3600:
        return "%dm" % int(seconds // 60)
    if seconds < 86400:
        return "%dh" % int(seconds // 3600)
    return "%dd" % int(seconds // 86400)


def _watch_status_data(root: Path) -> dict:
    state = read_json(aw_path(root, "watch-state.json"), {})
    if not state:
        return {"status": "UNKNOWN", "pid": 0, "age_seconds": None,
                "interval": 0, "wake_dir": "", "seen": 0, "transport": ""}
    pid = int(state.get("pid") or 0)
    interval = float(state.get("interval") or 5)
    last = state.get("last_fetch") or state.get("updated_at") or state.get("seeded_at")
    age = _age_seconds(last) if last else None
    alive = bool(pid and pid_alive(pid))
    if alive and (age is None or age <= max(60.0, interval * 6)):
        status = "RUNNING"
    elif alive:
        status = "STALE"
    else:
        status = "STOPPED"
    return {
        "status": status,
        "pid": pid,
        "age_seconds": round(age, 1) if age is not None else None,
        "interval": interval,
        "wake_dir": state.get("wake_dir") or "",
        "seen": len(state.get("seen") or []),
        "last_wake": state.get("last_wake") or "",
        "transport": state.get("transport") or "",
    }


def _watch_status(root: Path, as_json: bool) -> int:
    data = _watch_status_data(root)
    if as_json:
        print(json.dumps(data, ensure_ascii=False, indent=2))
    else:
        print("watcher: %s" % data["status"])
        print("  pid      : %s" % (data["pid"] or "-"))
        print("  heartbeat: %s" % _fmt_age(data["age_seconds"]))
        print("  interval : %ss" % data["interval"])
        print("  wake_dir : %s" % (data["wake_dir"] or "-"))
        print("  transport: %s" % (data.get("transport") or "-"))
        print("  seen     : %d" % data["seen"])
    return 0 if data["status"] == "RUNNING" else 3


def cmd_doctor(args) -> int:
    root = repo_root()
    aw_init(root)
    rows, fails, warns = [], [], []
    branch = branch_of(root)
    files = sorted(p for p in git_out("ls-files", cwd=root).splitlines() if p)

    if branch == "workspace" and files == sorted(ROOT_FILES):
        rows.append((OK, "workspace", "2 个跟踪文件"))
    else:
        rows.append((FAIL, "workspace", "%s / %d 个跟踪文件" % (branch, len(files))))
        fails.append("workspace")

    try:
        hook = _pre_push_path(root)
        if hook.exists() and HOOK_MARKER in hook.read_text(encoding="utf-8", errors="replace"):
            rows.append((OK, "hook", "pre-push 已安装"))
        else:
            rows.append((WARN, "hook", "未安装；运行 aw.py hook install"))
            warns.append("hook")
    except (GitError, OSError):
        rows.append((WARN, "hook", "无法检查"))
        warns.append("hook")

    watcher = _watch_status_data(root)
    if watcher["status"] == "RUNNING":
        rows.append((OK, "watcher", "pid %s，心跳 %s" % (
            watcher["pid"], _fmt_age(watcher["age_seconds"]))))
    else:
        rows.append((WARN, "watcher", "%s；首个 agent 可 aw.py watch --ensure，或用 supervisor"
                     % watcher["status"]))
        warns.append("watcher")

    trees = worktrees(root)
    nested = [e["path"].name for e in trees if e["path"] != root and e["path"].exists()
              and e["path"].parent != root]
    have = {e["path"].name for e in trees}
    missing = [d for d in ("code", "BA", "Deploy") if d not in have]
    if nested or missing:
        rows.append((FAIL, "拓扑", "嵌套 %s / 缺 %s" % (nested, missing)))
        fails.append("拓扑")
    else:
        rows.append((OK, "拓扑", "%d 个 worktree，全部平铺" % len(trees)))

    claims = load_claims(root)
    active = [c for c in claims if c.get("state") in CLAIM_STATES]
    by_agent: dict[str, int] = {}
    dead = 0
    no_wt = 0
    for c in active:
        by_agent[c.get("agent_id", "?")] = by_agent.get(c.get("agent_id", "?"), 0) + 1
        sess = read_json(aw_path(root, "sessions", "%s.json" % c.get("agent_id", "")), {})
        if not _session_alive(sess):
            dead += 1
        if not (root / c.get("worktree", "")).exists():
            no_wt += 1
    multi = {a: n for a, n in by_agent.items() if n > 1}
    if multi or no_wt:
        rows.append((FAIL, "认领", "多领 %s / 缺 worktree %d" % (multi, no_wt)))
        fails.append("认领")
    elif dead:
        rows.append((WARN, "认领", "%d active，其中 %d 个会话已退出" % (len(active), dead)))
        warns.append("认领")
    else:
        rows.append((OK, "认领", "%d active，%d 个 agent" % (len(active), len(by_agent))))

    queue = load_queue(root)
    ages = [_age_seconds(q.get("added_at")) for q in queue]
    oldest = max([a for a in ages if a is not None], default=None)
    row = "队列 %d（最老 %s）" % (len(queue), _fmt_age(oldest))
    if queue and oldest and oldest > 3 * 86400:
        rows.append((WARN, "队列", row + "，积压超过 3 天"))
        warns.append("队列")
    else:
        rows.append((OK, "队列", row))

    contracts = load_contracts(root)
    if contracts:
        features = load_feature_pins(root)
        bad = 0
        for c in contracts:
            if c.get("error"):
                bad += 1
                continue
            for f in features:
                if c["name"] in f["pins"] and f["pins"][c["name"]] < (c.get("current") or 0):
                    bad += 1
        if bad:
            rows.append((FAIL, "契约", "%d 个契约，%d 个问题" % (len(contracts), bad)))
            fails.append("契约")
        else:
            rows.append((OK, "契约", "%d 个契约，pin 一致" % len(contracts)))

    roster = load_roster(root)
    if roster:
        active_planners = [a for a in roster
                           if a.get("role") == "planner" and a.get("status", "active") == "active"]
        mode = "team" if active_planners else "solo"
        bas = [a for a in roster if a.get("role") == "ba" and a.get("status", "active") == "active"]
        if mode == "solo" and len(bas) > 1:
            rows.append((WARN, "模式", "solo，但有 %d 个 BA" % len(bas)))
            warns.append("模式")
        else:
            rows.append((OK, "模式", mode))

    tcfg = _transport_cfg(root)
    mqtt = _mqtt_config(tcfg)
    if mqtt:
        try:
            _load_paho()
            rows.append((OK, "通道", "mqtt %s:%s + bus 审计" % (
                mqtt.get("host"), int(mqtt.get("port") or 1883))))
        except Exception:
            rows.append((WARN, "通道", "配置了 mqtt 但 paho 不可用，已退回 bus"))
            warns.append("通道")
    else:
        rows.append((OK, "通道", "bus（未配置 MQTT）"))

    _table(["级别", "检查", "结果"], [[r[0], r[1], r[2]] for r in rows])
    print("\n结论: %s" % ("%d FAIL / %d WARN" % (len(fails), len(warns))
                         if fails or warns else "正常"))
    return 1 if fails else 0


def collect_stats(root: Path, no_fetch: bool = False) -> tuple[dict, list[dict]]:
    claims = [c for c in load_claims(root) if c.get("state") in CLAIM_STATES]
    by_agent: dict[str, int] = {}
    claim_ages = []
    for c in claims:
        by_agent[c.get("agent_id", "?")] = by_agent.get(c.get("agent_id", "?"), 0) + 1
        age = _age_seconds(c.get("claimed_at"))
        if age is not None:
            claim_ages.append(age)

    queue = load_queue(root)
    queue_ages = [a for a in (_age_seconds(q.get("added_at")) for q in queue) if a is not None]

    sessions = []
    for p in aw_path(root, "sessions").glob("*.json"):
        data = read_json(p, {})
        if data.get("agent_id"):
            sessions.append(data)
    alive = sum(1 for s in sessions if _session_alive(s))

    messages = load_bus_messages(root, fetch=not no_fetch)
    by_id = {m.get("id"): m for m in messages if m.get("id")}
    ack_latency = []
    for m in messages:
        if m.get("type") == "contract-ack" and m.get("re") and m["re"] in by_id:
            t0 = _dt.datetime.fromisoformat(by_id[m["re"]]["at"].replace("Z", "+00:00")).timestamp()
            t1 = _dt.datetime.fromisoformat(m["at"].replace("Z", "+00:00")).timestamp()
            if t1 >= t0:
                ack_latency.append(t1 - t0)
    ack_latency.sort()
    median_ack = ack_latency[len(ack_latency) // 2] if ack_latency else None

    question_total = 0
    question_recent = 0
    question_by_req: dict[str, int] = {}
    cutoff = time.time() - 7 * 86400
    for m in messages:
        if m.get("type") != "question":
            continue
        question_total += 1
        found = re.search(r"REQ-[0-9]+", m.get("ref") or "")
        key = found.group(0) if found else "(no-ref)"
        question_by_req[key] = question_by_req.get(key, 0) + 1
        try:
            ts = _dt.datetime.fromisoformat(m["at"].replace("Z", "+00:00")).timestamp()
            if ts >= cutoff:
                question_recent += 1
        except (KeyError, ValueError):
            pass
    answered_ids = {m.get("re") for m in messages if m.get("re")}
    obligations = [
        m for m in messages
        if m.get("expect") in ("ack", "reply") and m.get("id") not in answered_ids
    ]
    tracked = {c.get("req") for c in claims if c.get("req")}
    tracked |= {q.get("req") for q in queue if q.get("req")}
    tracked |= {k for k in question_by_req if k != "(no-ref)"}

    data = {
        "claims_active": len(claims),
        "claims_by_agent": by_agent,
        "oldest_claim_seconds": max(claim_ages) if claim_ages else None,
        "queue_length": len(queue),
        "oldest_queue_seconds": max(queue_ages) if queue_ages else None,
        "sessions_total": len(sessions),
        "sessions_alive": alive,
        "messages_total": len(messages),
        "ack_samples": len(ack_latency),
        "ack_latency_median_seconds": median_ack,
        "worktrees": len(worktrees(root)),
        "questions_total": question_total,
        "questions_last_7d": question_recent,
        "questions_by_req": dict(sorted(question_by_req.items(), key=lambda kv: -kv[1])[:20]),
        "reqs_tracked": len(tracked),
        "questions_per_req": round(question_total / max(1, len(tracked)), 2),
        "obligations_pending": len(obligations),
    }
    return data, messages


def cmd_stats(args) -> int:
    root = repo_root()
    aw_init(root)
    data, _messages = collect_stats(root, args.no_fetch)

    if args.json:
        print(json.dumps(data, ensure_ascii=False, indent=2))
        return 0

    _table(["指标", "值"], [
        ["active claims", data["claims_active"]],
        ["oldest claim", _fmt_age(data["oldest_claim_seconds"])],
        ["queue", "%d（最老 %s）" % (data["queue_length"], _fmt_age(data["oldest_queue_seconds"]))],
        ["sessions", "%d / %d alive" % (data["sessions_alive"], data["sessions_total"])],
        ["messages", data["messages_total"]],
        ["ack median", _fmt_age(data["ack_latency_median_seconds"]) if data["ack_samples"] else "-"],
        ["worktrees", data["worktrees"]],
        ["questions", "%d（7d %d · %.2f/REQ）" % (
            data["questions_total"], data["questions_last_7d"], data["questions_per_req"])],
        ["pending replies", data["obligations_pending"]],
    ])
    return 0


# ---------------------------------------------------------------- watch

def _wake_targets(message: dict, roster: list[dict]) -> list[str]:
    """叫醒目标：all / role:x 展开，去掉发送者自己。"""
    return [t for t in _message_targets(message, roster)
            if t != message.get("from", "")]


def _stop_watch(root: Path) -> int:
    state = _watch_status_data(root)
    pid = state.get("pid") or 0
    if not pid or not pid_alive(pid):
        print("WATCH_STOPPED 当前没有运行中的 watcher")
        return 0
    if os.name == "nt":
        subprocess.run(["taskkill", "/PID", str(pid), "/F"],
                       capture_output=True, text=True, check=False, **_win_no_window())
    else:
        try:
            os.kill(pid, 15)
        except OSError:
            pass
    for _ in range(20):
        time.sleep(0.2)
        if _watch_status_data(root)["status"] != "RUNNING":
            print("WATCH_STOPPED pid=%s" % pid)
            return 0
    print("WATCH_STOP_FAILED pid=%s" % pid, file=sys.stderr)
    return 3


def _ensure_watch(root: Path, args) -> int:
    state = _watch_status_data(root)
    if state["status"] == "RUNNING":
        print("WATCH_RUNNING pid=%s" % state["pid"])
        return 0

    wake = args.wake_dir or ".aw/wake"
    cmd = [sys.executable, str(Path(__file__).resolve()), "watch",
           "--interval", str(args.interval), "--wake-dir", wake]
    if args.no_fetch:
        cmd.append("--no-fetch")
    if args.exec:
        cmd += ["--exec", args.exec]

    log = aw_path(root, "watch.log")
    err = aw_path(root, "watch.err.log")
    log.parent.mkdir(parents=True, exist_ok=True)
    out_handle = open(log, "a", encoding="utf-8")
    err_handle = open(err, "a", encoding="utf-8")
    proc = None
    try:
        kwargs: dict = {"cwd": str(root), "stdin": subprocess.DEVNULL,
                        "stdout": out_handle, "stderr": err_handle}
        if os.name == "nt":
            base = getattr(subprocess, "DETACHED_PROCESS", 0x00000008)
            base |= getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0x00000200)
            breakaway = getattr(subprocess, "CREATE_BREAKAWAY_FROM_JOB", 0x01000000)
            try:
                proc = subprocess.Popen(cmd, creationflags=base | breakaway, **kwargs)
            except OSError:
                # Job 不允许 breakaway（常见于 Electron/DSH）：回退
                proc = subprocess.Popen(cmd, creationflags=base, **kwargs)
        else:
            kwargs["start_new_session"] = True
            proc = subprocess.Popen(cmd, **kwargs)
    finally:
        out_handle.close()
        err_handle.close()

    # 首次 fetch 可能 6-12s；给 20s，并同时看 pid
    for _ in range(80):
        time.sleep(0.25)
        if proc.poll() is not None:
            break
        state = _watch_status_data(root)
        if state["status"] == "RUNNING":
            if args.json:
                print(json.dumps({"status": "STARTED", "pid": state["pid"],
                                  "wake_dir": state["wake_dir"]}, ensure_ascii=False))
            else:
                print("WATCH_STARTED pid=%s wake_dir=%s" % (state["pid"], state["wake_dir"]))
            return 0
    if proc.poll() is None:
        if args.json:
            print(json.dumps({"status": "STARTED", "pid": proc.pid,
                              "wake_dir": str(root / wake), "state": "pending"},
                             ensure_ascii=False))
        else:
            print("WATCH_STARTED pid=%s（状态尚未写入，见 %s）" % (proc.pid, err))
        return 0
    tail = ""
    try:
        tail = err.read_text(encoding="utf-8", errors="replace")[-1000:]
    except OSError:
        pass
    print("WATCH_START_FAILED 见 %s%s" % (err, ("\n" + tail) if tail else ""), file=sys.stderr)
    return 3


def cmd_lint(args) -> int:
    root = repo_root()
    return aw_core.cmd_lint(root, args, root)


def cmd_path(args) -> int:
    return aw_core.cmd_path(repo_root(), args.path, "repo")


def cmd_watch(args) -> int:
    _reject_subagent("watch")
    root = repo_root()
    aw_init(root)
    state_path = aw_path(root, "watch-state.json")
    if getattr(args, "status", False):
        return _watch_status(root, bool(args.json))
    if getattr(args, "stop", False):
        return _stop_watch(root)
    if getattr(args, "ensure", False):
        return _ensure_watch(root, args)
    lock = FileLock(aw_path(root, "locks", "watch.lock"), timeout=0.5)
    try:
        with lock:
            return _watch_loop(root, state_path, args)
    except TimeoutError:
        print("WATCH_RUNNING 本机已经有一个 watcher 在跑", file=sys.stderr)
        return 3


def _local_inbox_ids(root: Path) -> set[str]:
    ids: set[str] = set()
    folder = aw_path(root, "inbox")
    if not folder.is_dir():
        return ids
    for sub in folder.iterdir():
        if not sub.is_dir():
            continue
        for path in sub.glob("*.json"):
            data = read_json(path, {})
            if isinstance(data, dict) and data.get("id"):
                ids.add(str(data["id"]))
    return ids


def _fresh_local_inbox(root: Path, seen: set[str]) -> list[dict]:
    """本地 inbox 里还没叫醒过的消息，带 _agent 字段。"""
    folder = aw_path(root, "inbox")
    if not folder.is_dir():
        return []
    out: list[dict] = []
    for sub in sorted(folder.iterdir()):
        agent = _safe_agent(sub.name)
        if not agent or not sub.is_dir():
            continue
        for path in sub.glob("*.json"):
            data = read_json(path, None)
            if not isinstance(data, dict) or not data.get("id"):
                continue
            if str(data["id"]) in seen:
                continue
            data["_agent"] = agent
            out.append(data)
    out.sort(key=lambda m: (m.get("at", ""), str(m.get("id"))))
    return out


def _watch_loop_body(root: Path, state_path: Path, args) -> int:
    state = read_json(state_path, {})
    seen = set(state.get("seen") or [])
    first = not state_path.exists()

    wake_dir = None
    if getattr(args, "wake_dir", ""):
        wake_dir = Path(args.wake_dir)
        if not wake_dir.is_absolute():
            wake_dir = root / wake_dir
        wake_dir.mkdir(parents=True, exist_ok=True)

    # 先写 pid/心跳：首次 fetch 可能 6-12s，--status 不能一直 UNKNOWN
    state.update({
        "pid": os.getpid(),
        "started_at": state.get("started_at") or _now(),
        "interval": args.interval,
        "wake_dir": str(wake_dir or ""),
        "last_fetch": _now(),
    })
    write_json(state_path, state)

    cfg = _transport_cfg(root)
    mqtt_cfg = _mqtt_config(cfg)
    event = threading.Event()
    client = None
    if mqtt_cfg and cfg["mode"] in ("auto", "mqtt") and not args.once:
        try:
            if not _project_ok(root, cfg):
                raise GitError("project_id 与 git remote 不一致")
            client = _start_mqtt_bridge(root, cfg, event.set)
            state["transport"] = "mqtt"
        except Exception as exc:
            if cfg["mode"] == "mqtt":
                print("WATCH_FATAL MQTT 连接失败: %s" % exc, file=sys.stderr)
                return 1
            print("WARN MQTT 连接失败，降级 bus: %s" % exc, file=sys.stderr)
            client = None
    if client is None:
        state["transport"] = "bus" if cfg["bus_enabled"] else "local"
    write_json(state_path, state)

    messages = load_bus_messages(root, fetch=not args.no_fetch)
    if first:
        seen = {m.get("id") for m in messages if m.get("id")}
        seen |= _local_inbox_ids(root)
        state["seeded_at"] = _now()
        print("WATCH_READY 已初始化，跳过 %d 条历史消息" % len(seen), file=sys.stderr)

    children: list[subprocess.Popen] = []
    last_presence = 0.0
    try:
        while True:
            children = [c for c in children if c.poll() is None]
            # MQTT 有事件立刻醒；没有则按 interval 轮询（bus 兜底）
            if client is not None:
                event.wait(timeout=max(1, args.interval))
                event.clear()
            else:
                time.sleep(max(1, args.interval))

            if not args.no_fetch:
                _bus_fetch(root)  # 内部先用 ls-remote 探测，tip 未变不 fetch
            messages = load_bus_messages(root, fetch=False)
            roster = load_roster(root)
            new = [m for m in messages if m.get("id") and m["id"] not in seen]
            new_ids = {m["id"] for m in new if m.get("id")}
            local_new = [m for m in _fresh_local_inbox(root, seen)
                         if m.get("id") not in new_ids]

            wake_batch: dict[str, list[dict]] = {}

            def emit(agent: str, m: dict) -> None:
                payload = {
                    "agent": agent, "id": m.get("id"), "from": m.get("from"),
                    "type": m.get("type"), "subject": m.get("subject", ""),
                    "expect": m.get("expect", "none"), "at": m.get("at"),
                }
                if args.json:
                    print(json.dumps(payload, ensure_ascii=False), flush=True)
                else:
                    print("WAKE %s %s %s %s" % (
                        agent, m.get("id"), m.get("type"), (m.get("subject") or "")[:60]),
                        flush=True)
                if wake_dir and agent != "*":
                    wake_batch.setdefault(agent, []).append(payload)
                if args.exec:
                    env = dict(os.environ)
                    env.update({
                        "AW_WAKE_AGENT": agent,
                        "AW_WAKE_MSG_ID": str(m.get("id")),
                        "AW_WAKE_TYPE": str(m.get("type")),
                        "AW_WAKE_FROM": str(m.get("from")),
                    })
                    if os.name == "nt":
                        children.append(subprocess.Popen(
                            args.exec, shell=True, env=env, cwd=str(root),
                            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL,
                            creationflags=subprocess.CREATE_NEW_PROCESS_GROUP))
                    else:
                        children.append(subprocess.Popen(
                            args.exec, shell=True, env=env, cwd=str(root),
                            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL, start_new_session=True))

            for m in new:
                for agent in _wake_targets(m, roster):
                    emit(agent, m)
            for m in local_new:
                emit(str(m.get("_agent")), m)

            for agent, items in wake_batch.items():
                path = wake_dir / ("%s.json" % agent)
                existing = read_json(path, {})
                msgs = (existing.get("messages") or []) + items
                write_json(path, {"agent": agent, "updated_at": _now(), "messages": msgs[-20:]})
            if wake_batch:
                state["last_wake"] = _now()

            if new:
                seen |= new_ids
            if local_new:
                seen |= {str(m["id"]) for m in local_new if m.get("id")}
            state["seen"] = sorted(seen)[-5000:]
            state["last_fetch"] = _now()
            write_json(state_path, state)

            if client is not None and time.time() - last_presence >= 30:
                _publish_presence(root, cfg, client)
                last_presence = time.time()

            if args.once:
                return 0
    finally:
        if client is not None:
            _stop_mqtt_bridge(root, cfg, client)

def _watch_loop(root: Path, state_path: Path, args) -> int:
    import traceback

    if getattr(args, "once", False):
        try:
            return _watch_loop_body(root, state_path, args)
        except Exception:
            traceback.print_exc()
            print("WATCH_FATAL 单轮 watcher 异常退出（见 stderr / watch.err.log）",
                  file=sys.stderr)
            return 1

    streak = 0
    while True:
        try:
            return _watch_loop_body(root, state_path, args)
        except KeyboardInterrupt:
            return 0
        except Exception as exc:
            streak += 1
            traceback.print_exc()
            delay = min(60, 2 * streak)
            print("WATCH_CYCLE_FAILED %s: %s；%ds 后重启"
                  % (type(exc).__name__, exc, delay), file=sys.stderr)
            time.sleep(delay)


# ---------------------------------------------------------------- schema

CLI_ONLY = [
    {"name": "init", "summary": "建 workspace 项目", "audience": "human"},
    {"name": "migrate", "summary": "迁移已有仓库", "audience": "human"},
    {"name": "upgrade", "summary": "旧项目升级检查（只读）", "audience": "human"},
    {"name": "hook install", "summary": "安装 pre-push 校验", "audience": "human"},
    {"name": "watch", "summary": "消息监听；--ensure 首个 agent 后台起，--status 查心跳", "audience": "any"},
    {"name": "transport status", "summary": "查看消息通道：mode / bus / mqtt / project_id", "audience": "any"},
    {"name": "transport set", "summary": "写 .aw/config.json（mqtt host/port/tls、mode、bus）", "audience": "human"},
    {"name": "transport test", "summary": "测试 MQTT 连接", "audience": "human"},
    {"name": "agent presence", "summary": "本地 session + MQTT presence 缓存", "audience": "any"},
    {"name": "msg watch", "summary": "单 agent 收件箱监听（--once exit 0/3）", "audience": "agent"},
    {"name": "mcp", "summary": "检测 / 安装 MCP 配置", "audience": "human"},
    {"name": "agent bootstrap", "summary": "名册为空时抢占第一个 Planner", "audience": "human"},
    {"name": "agent handoff", "summary": "换班：记录未读/claim，保留 claim", "audience": "agent"},
    {"name": "agent resume", "summary": "新会话恢复 handoff，不消费消息", "audience": "agent"},
    {"name": "agent token", "summary": "轮换 agent 令牌", "audience": "human"},
    {"name": "schema", "summary": "输出本清单（机器可读）", "audience": "any"},
]


def cmd_schema(args) -> int:
    tools: list[dict] = []
    try:
        import importlib.util

        spec = importlib.util.spec_from_file_location("aw_mcp_schema", MCP_SERVER)
        module = importlib.util.module_from_spec(spec)  # type: ignore[arg-type]
        spec.loader.exec_module(module)  # type: ignore[union-attr]
        tools = module.TOOLS
    except Exception as exc:  # schema 本身不能因为 MCP 缺失而失败
        tools = [{"error": "无法读取 aw_mcp.py: %s" % exc}]
    data = {
        "version": skill_version(),
        "mcp_tools": tools,
        "cli_only": CLI_ONLY,
        "rules": [
            "agent 运行时用 MCP 工具；不要 shell 调 aw.py",
            "init / migrate / upgrade / hook / watch / bootstrap / token 由人或 supervisor 执行",
            "不要读 aw.py 源码来实现功能；先看本清单或 --help",
            "消息监听用 aw.py watch（bus + 本地 inbox + 可选 MQTT），不要自己写轮询",
            "MQTT 只是实时层；bus 仍是审计事实，auto 模式会自动降级",
        ],
    }
    print(json.dumps(data, ensure_ascii=False, indent=2))
    return 0


# ---------------------------------------------------------------- onboard

def cmd_onboard(args) -> int:
    data: dict = {"initialized": False, "questions": [], "next": []}
    try:
        root = repo_root()
        aw_init(root)
        branch = branch_of(root)
    except (GitError, IdentityError):
        data["questions"] = [
            "这是新项目（init）还是已有仓库（migrate）？",
            "本地模式还是远程模式（有 origin）？",
        ]
        data["next"] = ["aw.py init <dir> --name ... [--remote ...]", "或 aw.py migrate --main <branch>"]
        if args.json:
            print(json.dumps(data, ensure_ascii=False, indent=2))
        else:
            print("状态: 不是 workspace 仓库")
            for q in data["questions"]:
                print("  问用户: " + q)
        return 0

    files = sorted(p for p in git("ls-files", cwd=root, check=False).stdout.splitlines() if p)
    remote = git("remote", "get-url", "origin", cwd=root, check=False).stdout.strip()
    roster = load_roster(root)
    active = [a for a in roster if a.get("status", "active") == "active"]
    planners = [a for a in active if a.get("role") == "planner"]
    hook_path = _pre_push_path(root)
    hook_ok = hook_path.exists() and HOOK_MARKER in hook_path.read_text(
        encoding="utf-8", errors="replace")
    queue = load_queue(root)
    ident = (os.environ.get("AW_AGENT_ID") or "").strip()
    watch = _watch_status_data(root)
    tcfg = _transport_cfg(root)
    mqtt = _mqtt_config(tcfg)

    mode = "remote" if remote else "local"
    team = "team" if planners else "solo"
    questions = []
    if not remote:
        questions.append("本地模式（不 push、不跨机）还是补一个 origin？")
    if not roster:
        questions.append("BA 叫什么名字？单人 solo 还是 Planner + 多 BA？")
    elif not planners and len(active) > 1:
        questions.append("已有多个 BA 但没有 Planner：指定一个 Planner，还是保持 solo？")
    if not ident:
        questions.append("本终端用哪个 agent_id？（如 pcA-ba-1）")
    if not hook_ok:
        questions.append("是否安装 pre-push 校验？（aw.py hook install）")
    if watch["status"] != "RUNNING":
        questions.append("watcher 未运行：首个 agent 执行 aw.py watch --ensure，还是交给 supervisor？")

    data.update({
        "initialized": True,
        "root": str(root),
        "branch": branch,
        "mode": mode,
        "remote": remote,
        "team": team,
        "identity": ident,
        "roster": {"total": len(roster), "active": len(active),
                   "planner": planners[0]["id"] if planners else None},
        "hook": hook_ok,
        "watch": watch,
        "transport": {"mode": tcfg["mode"], "mqtt": bool(mqtt),
                      "project_id": tcfg.get("project_id", "")},
        "queue": len(queue),
        "questions": questions,
        "next": [],
    })
    if not ident:
        data["next"].append("aw.py agent register <name> --role ba（solo 可直接 active）")
    if not hook_ok:
        data["next"].append("aw.py hook install")
    if watch["status"] != "RUNNING":
        data["next"].append("aw.py watch --ensure --interval 5 --wake-dir .aw/wake")
    if not mqtt:
        data["next"].append("aw.py transport status（默认 bus；需要实时再配 MQTT）")
    data["next"].append("aw.py doctor")

    if args.json:
        print(json.dumps(data, ensure_ascii=False, indent=2))
    else:
        print("Agent Workspace 接入检查")
        print("  repo   : %s (%s)" % (root, branch))
        print("  mode   : %s%s" % (mode, ("  origin=" + remote) if remote else ""))
        print("  team   : %s%s" % (team, ("  planner=" + data["roster"]["planner"])
                                   if planners else ""))
        print("  identity: %s" % (ident or "MISSING"))
        print("  roster : %d active / %d total" % (len(active), len(roster)))
        print("  hook   : %s" % ("OK" if hook_ok else "MISSING"))
        print("  watch  : %s" % watch["status"])
        print("  channel: %s%s" % (
            tcfg["mode"],
            ("  mqtt=%s:%s" % (mqtt.get("host"), int(mqtt.get("port") or 1883))) if mqtt else "  (bus)"))
        print("  queue  : %d" % len(queue))
        if questions:
            print("\n需要问用户：")
            for q in questions:
                print("  - " + q)
        if data["next"]:
            print("\n下一步：")
            for n in data["next"]:
                print("  " + n)
    return 0


# ---------------------------------------------------------------- mcp setup

MCP_SERVER = Path(__file__).resolve().parent / "aw_mcp.py"


def _mcp_candidates(root: Path) -> list[tuple[str, Path]]:
    home = Path.home()
    appdata = os.environ.get("APPDATA")
    items: list[tuple[str, Path]] = []
    if appdata:
        items.append(("claude", Path(appdata) / "Claude" / "claude_desktop_config.json"))
    items.append(("claude", home / "Library" / "Application Support" / "Claude" / "claude_desktop_config.json"))
    items.append(("claude", home / ".config" / "Claude" / "claude_desktop_config.json"))
    items.append(("cursor", home / ".cursor" / "mcp.json"))
    items.append(("cursor", root / ".cursor" / "mcp.json"))
    items.append(("claude-code", root / ".mcp.json"))
    items.append(("vscode", root / ".vscode" / "mcp.json"))
    return items


def _mcp_config_key(client: str) -> str:
    return "servers" if client == "vscode" else "mcpServers"


def _mcp_wrapper(root: Path) -> Path:
    folder = aw_path(root, "mcp")
    folder.mkdir(parents=True, exist_ok=True)
    if os.name == "nt":
        path = folder / "aw-mcp.cmd"
        content = '@echo off\r\ncd /d "%s"\r\n"%s" "%s" %%*\r\n' % (root, sys.executable, MCP_SERVER)
    else:
        path = folder / "aw-mcp.sh"
        content = '#!/bin/sh\ncd "%s" && exec "%s" "%s" "$@"\n' % (root, sys.executable, MCP_SERVER)
    write_text(path, content)
    if os.name != "nt":
        try:
            os.chmod(path, 0o755)
        except OSError:
            pass
    return path


def _mcp_entry(client: str, wrapper: Path) -> dict:
    entry = {"command": str(wrapper), "args": []}
    if client == "vscode":
        entry = {"type": "stdio", **entry}
    return entry


def _install_mcp(client: str, path: Path, root: Path, dry_run: bool = False) -> dict:
    key = _mcp_config_key(client)
    wrapper = _mcp_wrapper(root)
    entry = _mcp_entry(client, wrapper)
    data = read_json(path, {})
    if not isinstance(data, dict):
        data = {}
    servers = data.get(key)
    if not isinstance(servers, dict):
        servers = {}
    had = "aw" in servers
    unchanged = servers.get("aw") == entry
    servers["aw"] = entry
    data[key] = servers
    if not dry_run and not unchanged:
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.exists():
            backup = path.with_name(path.name + ".bak-" + _dt.datetime.now().strftime("%Y%m%d%H%M%S"))
            shutil.copy2(path, backup)
        write_json(path, data)
    return {"client": client, "path": str(path), "key": key, "replaced": had,
            "unchanged": unchanged, "wrapper": str(wrapper)}


def cmd_mcp(args) -> int:
    root = repo_root()
    aw_init(root)
    action = args.action

    if action == "print":
        wrapper = _mcp_wrapper(root)
        print(json.dumps({"mcpServers": {"aw": _mcp_entry("claude", wrapper)}},
                         ensure_ascii=False, indent=2))
        print("\n# 把 cwd 设成 %s，或直接使用上面的 wrapper" % root, file=sys.stderr)
        return 0

    if action == "status":
        rows = []
        for client, path in _mcp_candidates(root):
            data = read_json(path, {}) if path.exists() else {}
            servers = data.get(_mcp_config_key(client)) if isinstance(data, dict) else {}
            has = isinstance(servers, dict) and "aw" in servers
            rows.append({"client": client, "path": str(path),
                         "exists": path.exists(), "installed": has})
        if args.json:
            print(json.dumps({"root": str(root), "candidates": rows}, ensure_ascii=False, indent=2))
        else:
            _table(["client", "exists", "installed", "path"],
                   [[r["client"], "yes" if r["exists"] else "-",
                     "yes" if r["installed"] else "-", r["path"]] for r in rows])
        return 0

    # install / ensure
    client = args.client or "auto"
    path: Path | None = Path(args.path).expanduser().resolve() if args.path else None

    if path is None:
        candidates = _mcp_candidates(root)
        if client != "auto":
            candidates = [(c, p) for c, p in candidates if c == client]
        existing = [(c, p) for c, p in candidates if p.exists()]
        if existing:
            client, path = existing[0]
        elif client != "auto" and candidates:
            # 显式客户端：允许创建配置（父目录一起创建）
            client, path = candidates[0]
        else:
            print("没有检测到已存在的 MCP 客户端配置。\n"
                  "请显式指定，例如：\n"
                  "  aw.py mcp install --client cursor --path ~/.cursor/mcp.json\n"
                  "  aw.py mcp install --client claude", file=sys.stderr)
            return 3

    result = _install_mcp(client, path, root, dry_run=args.dry_run)
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        if result["unchanged"] and not args.dry_run:
            print("ALREADY INSTALLED %s" % path)
            print("  wrapper: %s" % result["wrapper"])
            return 0
        verb = "WOULD INSTALL" if args.dry_run else "INSTALLED"
        print("%s %s" % (verb, path))
        print("  client : %s" % client)
        print("  key    : %s" % result["key"])
        print("  wrapper: %s" % result["wrapper"])
        print("\n重启客户端后 MCP 工具才会出现；环境里需要带 AW_AGENT_ID。")
    return 0
# ---------------------------------------------------------------- contract check

def _ver_num(value) -> int:
    return int(re.sub(r"[^0-9]", "", str(value)) or 0)


def _parse_contract_file(path: Path | None) -> dict:
    meta: dict = {"consumers": []}
    if path is None or not path.exists():
        return meta
    for line in path.read_text(encoding="utf-8", errors="ignore").splitlines():
        m = re.match(r"^\s*-\s*([A-Za-z_]+)\s*:\s*(.+?)\s*$", line)
        if not m:
            continue
        key, value = m.group(1).lower(), m.group(2).strip()
        if key in ("consumers", "cc"):
            inner = value[1:-1] if value.startswith("[") and value.endswith("]") else value
            meta[key] = [v.strip() for v in inner.split(",") if v.strip()]
        else:
            meta[key] = value
    return meta


def load_contracts(root: Path) -> list[dict]:
    base = root / "BA" / "contracts"
    if not base.is_dir():
        return []
    contracts = []
    for folder in sorted(base.iterdir()):
        if not folder.is_dir():
            continue
        versions = {_ver_num(p.stem): p for p in folder.glob("v*.md")}
        entry = {"name": folder.name, "versions": versions, "meta": {"consumers": []}}
        current_file = folder / "CURRENT"
        if not current_file.exists():
            entry["error"] = "缺 CURRENT 文件"
            contracts.append(entry)
            continue
        current = _ver_num(current_file.read_text(encoding="utf-8", errors="ignore").strip())
        entry["current"] = current
        if current not in versions:
            entry["error"] = "CURRENT=v%d 但 v%d.md 不存在" % (current, current)
        entry["meta"] = _parse_contract_file(versions.get(current))
        contracts.append(entry)
    return contracts


def load_feature_pins(root: Path) -> list[dict]:
    features = []
    for e in worktrees(root):
        if not e["path"].name.startswith("feature-") or not e["path"].exists():
            continue
        manifest = e["path"] / FEATURE_META / "manifest.json"
        if not manifest.exists():
            manifest = e["path"] / LEGACY_FEATURE_META / "manifest.json"
        data = read_json(manifest, {}) if manifest.exists() else {}
        pins = data.get("contracts") or {}
        features.append({
            "name": e["path"].name,
            "agent_id": data.get("agent_id", ""),
            "pins": {str(k): _ver_num(v) for k, v in pins.items()},
            "has_manifest": manifest.exists(),
        })
    return features


def _contract_acks(root: Path, fetch: bool) -> list[dict]:
    return [m for m in load_bus_messages(root, fetch=fetch) if m.get("type") == "contract-ack"]


def cmd_contract(args) -> int:
    root = repo_root()
    contracts = load_contracts(root)
    if not contracts:
        print("未启用契约管理（BA/contracts/ 不存在或为空）")
        return 0

    features = load_feature_pins(root)
    messages = load_bus_messages(root, fetch=not args.no_fetch)
    acks = [m for m in messages if m.get("type") == "contract-ack"]
    changes = [m for m in messages if m.get("type") == "contract-change"]

    fails, warns, rows = [], [], []
    now = _dt.datetime.now(_dt.timezone.utc)

    for c in contracts:
        name = c["name"]
        current = c.get("current")
        consumers = c.get("meta", {}).get("consumers", [])
        if c.get("error"):
            fails.append("%s: %s" % (name, c["error"]))
        pinning = []
        for f in features:
            if name in f["pins"]:
                pinning.append("%s(v%d)" % (f["name"], f["pins"][name]))
                if current and f["pins"][name] < current:
                    fails.append("%s: %s pin v%d < current v%d" % (name, f["name"], f["pins"][name], current))
                elif current and f["pins"][name] > current:
                    fails.append("%s: %s pin v%d > current v%d（版本超前）" % (name, f["name"], f["pins"][name], current))
        for f in features:
            if f["agent_id"] and f["agent_id"] in consumers and name not in f["pins"]:
                fails.append("%s: %s 的消费者 %s 未在 manifest 里 pin 该契约" % (name, f["name"], f["agent_id"]))
        if not consumers:
            warns.append("%s: 未声明 consumers，无法判断谁需要确认" % name)
        rows.append([name, "v%s" % current if current else "?", ", ".join(consumers) or "-",
                     ", ".join(pinning) or "-"])

        latest_change = next((m for m in reversed(changes)
                              if m.get("contract") == name
                              and (not current or _ver_num(m.get("version", 0)) == current)), None)
        # changes 是「旧 → 新」，reversed 后第一个匹配即最新一次变更
        if latest_change:
            acked = {m.get("from") for m in acks
                     if m.get("contract") == name
                     and _ver_num(m.get("version", 0)) == _ver_num(latest_change.get("version", 0))}
            missing = [x for x in consumers if x not in acked]
            if missing:
                deadline = latest_change.get("deadline") or ""
                overdue = False
                if deadline:
                    try:
                        overdue = _dt.datetime.fromisoformat(deadline.replace("Z", "+00:00")) < now
                    except ValueError:
                        overdue = False
                msg = "%s v%s 等待 ack: %s" % (name, latest_change.get("version"), ", ".join(missing))
                (fails if overdue else warns).append(msg)

    if args.json:
        print(json.dumps({"contracts": rows, "fails": fails, "warns": warns},
                         ensure_ascii=False, indent=2))
    else:
        print("契约检查  （%s）" % root)
        if rows:
            _table(["契约", "current", "consumers", "已 pin 的 feature"], rows)
        for item in fails:
            print("[FAIL] %s" % item)
        for item in warns:
            print("[WARN] %s" % item)
        print("\n结论: %d FAIL / %d WARN" % (len(fails), len(warns)))

    if fails:
        return 1
    if args.strict and warns:
        return 1
    return 0


# ---------------------------------------------------------------- upgrade (只读检查)

REMOVED_REFS = {
    "worktree-audit.md": "references/lifecycle/audit.md",
    "worktree-cleanup.md": "references/lifecycle/cleanup.md",
}


def skill_version(path: Path | None = None) -> str:
    target = path or (SKILL_DIR / "SKILL.md")
    try:
        text = target.read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return "unknown"
    m = re.search(r"(?m)^\s*version:\s*(\S+)\s*$", text)
    return m.group(1) if m else "unknown"


def _scan_refs(root: Path, limit: int = 600) -> list[tuple[str, str, str]]:
    skip = {".git", "node_modules", ".local", "dist", "build", ".venv", "__pycache__", ".aw"}
    hits, seen = [], 0
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in skip]
        for name in filenames:
            if not name.endswith((".md", ".txt", ".yaml", ".yml")):
                continue
            seen += 1
            if seen > limit:
                return hits
            path = Path(dirpath) / name
            try:
                text = path.read_text(encoding="utf-8", errors="ignore")
            except OSError:
                continue
            for old, new in REMOVED_REFS.items():
                if old in text:
                    hits.append((str(path.relative_to(root)), old, new))
    return hits


def cmd_upgrade(args) -> int:
    root = repo_root()
    installed = skill_version()
    add, clean, adjust = [], [], []

    if not (root / "code").is_dir() and branch_of(root) != "workspace":
        print("当前目录不是 workspace 项目，upgrade 不适用: %s" % root, file=sys.stderr)
        return 2

    # 1. 布局
    if branch_of(root) != "workspace":
        adjust.append(("根分支", "当前 %s，应为 workspace" % branch_of(root), "git checkout workspace"))
    files = sorted(p for p in git_out("ls-files", cwd=root).splitlines() if p)
    if files != sorted(ROOT_FILES):
        extra = [f for f in files if f not in ROOT_FILES]
        adjust.append(("根容器跟踪文件", "多余 %d 项: %s" % (len(extra), ", ".join(extra[:5])),
                       "git rm -r --cached <path> 后提交 [Workspace] cleanup"))

    wt = worktrees(root)
    for e in wt:
        if e["path"] == root:
            continue
        if not e["path"].exists() or e.get("prunable"):
            clean.append(("失效 worktree", str(e["path"]), "git worktree prune"))
        elif e["path"].parent != root:
            clean.append(("worktree 位置违规", str(e["path"]), "移到仓库根下一层后 git worktree repair"))

    if (root / "workspaces").exists():
        clean.append(("中间目录 workspaces/", "违反平铺约束", "清空后删除目录，worktree 重建到仓库根"))

    # 2. 补 bootstrap
    bootstrap = [
        ("BA/README.md", "ba-readme.md.tpl"),
        ("BA/bugs/buglist.md", "buglist.md.tpl"),
        ("BA/dispatch/rules.md", "dispatch-rules.md.tpl"),
        ("BA/dispatch/agent-registry.md", "agent-registry.md.tpl"),
        ("BA/dispatch/req-registry.md", "req-registry.md.tpl"),
        ("BA/dispatch/lease-registry.json", "lease-registry.json.tpl"),
        ("BA/dispatch/cleanup-log.md", "cleanup-log.md.tpl"),
        ("Deploy/README.md", "deploy-readme.md.tpl"),
    ]
    for rel, tpl in bootstrap:
        if not (root / rel).exists():
            add.append((rel, "cp <skill>/assets/templates/%s %s" % (tpl, rel)))

    # 3. .gitignore
    gi = root / ".gitignore"
    gi_text = gi.read_text(encoding="utf-8", errors="ignore") if gi.exists() else ""
    if "/*/" not in gi_text:
        adjust.append((".gitignore 缺少 /*/", "第一层子目录未被屏蔽，git add -A 可能污染 workspace 分支",
                       "按 assets/templates/root-gitignore.tpl 补齐"))
    for e in wt:
        local = e["path"] / ".local"
        if not local.is_dir():
            continue
        wgi = e["path"] / ".gitignore"
        text = wgi.read_text(encoding="utf-8", errors="ignore") if wgi.exists() else ""
        if ".local/" not in text:
            adjust.append(("%s/.gitignore" % (e["path"].name), "有 .local/ 但未忽略", "追加一行 .local/ 并提交"))

    # 4. feature 产物
    for e in wt:
        if not e["path"].name.startswith("feature-"):
            continue
        meta = e["path"] / FEATURE_META / "manifest.json"
        old = e["path"] / LEGACY_FEATURE_META / "manifest.json"
        if meta.exists():
            continue
        if old.exists():
            adjust.append(("%s/%s" % (e["path"].name, LEGACY_FEATURE_META),
                           "旧隐藏目录 .feature", "git mv .feature %s 并提交" % FEATURE_META))
        else:
            add.append(("%s/%s/manifest.json" % (e["path"].name, FEATURE_META),
                        "缺少分配记录",
                        "补 manifest（agent_id / base_commit）"))

    # 5. 僵尸 worktree
    for e in wt:
        name = e["path"].name
        if not name.startswith(("feature-", "hotfix-")) or not e["path"].exists():
            continue
        try:
            age_hours = (time.time() - e["path"].stat().st_ctime) / 3600
        except OSError:
            age_hours = 0
        if age_hours < args.idle_hours:
            continue  # 刚建的 worktree 天然"已合并"，不算僵尸
        br = e["branch"] or ""
        try:
            dirty = git("status", "--porcelain", cwd=e["path"], check=False).stdout.strip()
        except OSError:
            continue
        merged = br in git("branch", "--merged", "develop", "--format=%(refname:short)",
                           cwd=root, check=False).stdout.split()
        if merged and not dirty:
            clean.append(("已合并未回收", name, "aw.py claim release %s --remove-worktree（或手工 worktree remove）"
                          % name.replace("feature-", "")))

    # 6. 旧引用 / vendored skill
    for rel, old, new in _scan_refs(root):
        adjust.append((rel, "引用了已改名的 %s" % old, "改为 %s" % new))

    for candidate in ("skills/agent-workspace", ".agents/skills/agent-workspace"):
        skill_md = root / candidate / "SKILL.md"
        if skill_md.exists():
            adjust.append((candidate, "项目内 vendor 了 skill（版本 %s）" % skill_version(skill_md),
                           "建议改为外部安装 + 版本指针，避免多项目版本漂移"))

    # 7. 版本记录
    record = aw_path(root, "version.json")
    recorded = read_json(record, {}).get("skill_version")
    if recorded and recorded != installed:
        add.append((".aw/version.json", "记录 %s，当前 skill %s" % (recorded, installed),
                    "升级完成后更新记录"))

    if args.json:
        print(json.dumps({"root": str(root), "installed": installed, "recorded": recorded,
                          "add": add, "clean": clean, "adjust": adjust}, ensure_ascii=False, indent=2))
    else:
        print("Agent Workspace 升级检查")
        print("  项目       : %s" % root)
        print("  技能版本   : %s" % installed)
        print("  项目记录   : %s" % (recorded or "（未记录）"))
        for title, items, mark in (("需要补", add, "+"), ("需要清", clean, "-"), ("需要改", adjust, "~")):
            print("\n[%s %d 项]" % (title, len(items)))
            if not items:
                print("  （无）")
            for item in items:
                print("  %s %-34s %s" % (mark, item[0][:34], item[1]))
                if len(item) > 2 and item[2]:
                    print("      → %s" % item[2])
        print("\n[不要动]")
        print("  - 不要重建仓库、rebase、改分支名")
        print("  - 已合并 worktree 的清理走 claim release 或 worktree remove，不要 rm -rf")
        print("\n结论: %d 补 / %d 清 / %d 改" % (len(add), len(clean), len(adjust)))

    return 0 if not (add or clean or adjust) else 1


# ---------------------------------------------------------------- main

def _subparser_list(parser: argparse.ArgumentParser) -> list[argparse.ArgumentParser]:
    for action in parser._actions:
        if isinstance(action, argparse._SubParsersAction):
            return list(action.choices.values())
    return []


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="aw.py", description="Agent Workspace 工具")
    parser.add_argument("--agent", default=None, help="agent_id（优先于 AW_AGENT_ID）")
    parser.add_argument("--session", default=None,
                        help="session_id（优先于 AW_SESSION_ID / PI_SESSION_ID / DSH_SESSION_ID）")
    parser.add_argument("--repo", default=None, help="仓库根路径（优先于进程 cwd）")
    parser.add_argument("--agent-token", default=None, help="agent 令牌（优先于 AW_AGENT_TOKEN）")
    parser.add_argument("--no-bind", action="store_true", help="不读写终端绑定（一个终端跑多个 agent 时用）")
    sub = parser.add_subparsers(dest="command", required=True)

    p_init = sub.add_parser("init", help="初始化一个新的 workspace 项目")
    p_init.add_argument("dir")
    p_init.add_argument("--name", default=None)
    p_init.add_argument("--description", default=None)
    p_init.add_argument("--remote", default=None)
    p_init.add_argument("--push", action="store_true", help="初始化后直接 push（外部可见动作）")
    p_init.set_defaults(func=cmd_init)

    p_mig = sub.add_parser("migrate", help="把已有仓库原地迁移为 workspace 布局")
    p_mig.add_argument("--main", default=None, help="现有主分支名，默认当前分支")
    p_mig.add_argument("--backup", default=None)
    p_mig.add_argument("--no-backup", action="store_true")
    p_mig.add_argument("--yes", action="store_true")
    p_mig.set_defaults(func=cmd_migrate)

    p_ver = sub.add_parser("verify", help="校验 workspace 硬约束")
    p_ver.add_argument("--strict", action="store_true", help="WARN 也视为失败")
    p_ver.add_argument("--json", action="store_true")
    p_ver.set_defaults(func=cmd_verify)

    p_aud = sub.add_parser("audit", help="只读巡检")
    p_aud.add_argument("--stale-minutes", type=int, default=120)
    p_aud.set_defaults(func=cmd_audit)

    p_req = sub.add_parser("next-req", help="计算/预留下一个可用 REQ 编号")
    p_req.add_argument("--reserve", action="store_true",
                       help="在 demand 上占位并 push（跨机安全，冲突自动重试）")
    p_req.add_argument("--no-fetch", action="store_true", help="不 fetch origin/demand")
    p_req.set_defaults(func=cmd_next_req)

    p_claim = sub.add_parser("claim", help="任务认领（每个 agent 同时只允许 1 个）")
    p_claim.add_argument("action", choices=["whoami", "next", "take", "release", "adopt", "list", "doctor"])
    p_claim.add_argument("req", nargs="?", default="")
    p_claim.add_argument("--branch", default="")
    p_claim.add_argument("--role", default="ba")
    p_claim.add_argument("--force", action="store_true")
    p_claim.add_argument("--remove-worktree", action="store_true")
    p_claim.add_argument("--repair", action="store_true")
    p_claim.add_argument("--ignore-unread", action="store_true", help="忽略未读消息强制认领")
    p_claim.add_argument("--ignore-pending", action="store_true", help="忽略未回复消息强制认领")
    p_claim.add_argument("--lease", default="", help="跨机认领使用的 Planner 租约 id")
    p_claim.set_defaults(func=cmd_claim)

    p_lease = sub.add_parser("lease", help="跨机认领租约（Planner 签发，BA 申请后认领）")
    p_lease.add_argument("action", choices=["request", "grant", "renew", "release",
                                            "list", "show"])
    p_lease.add_argument("req", nargs="?", default="")
    p_lease.add_argument("--to", default="", help="grant 指定 BA；缺省取最早的 pending 申请")
    p_lease.add_argument("--ttl", type=int, default=0, help="租约秒数，默认 28800（8h）")
    p_lease.add_argument("--branch", default="", help="绑定分支，默认 feature/<REQ>")
    p_lease.add_argument("--note", default="")
    p_lease.add_argument("--force", action="store_true", help="Planner 强制回收 active 租约")
    p_lease.add_argument("--json", action="store_true")
    p_lease.add_argument("--all", action="store_true", help="list 显示历史记录")
    p_lease.add_argument("--no-fetch", action="store_true", help="读取本地 origin/demand")
    p_lease.set_defaults(func=cmd_lease)

    p_agent = sub.add_parser("agent", help="查看/绑定当前 agent 身份")
    p_agent.add_argument("action",
                         choices=["whoami", "check", "bind", "unbind", "register", "roster",
                                  "activate", "deactivate", "exit", "publish", "token",
                                   "bootstrap", "presence", "handoff", "resume"],
                         nargs="?", default="whoami")
    p_agent.add_argument("name", nargs="?", default="")
    p_agent.add_argument("--force", action="store_true", help="bind 强制改绑 / exit 强制退出")
    p_agent.add_argument("--role", default="", help="register 时的角色")
    p_agent.add_argument("--host", default="", help="register 时的机器名")
    p_agent.add_argument("--keep-binding", action="store_true", help="exit 时保留终端绑定")
    p_agent.add_argument("--json", action="store_true", help="roster 输出 JSON")
    p_agent.add_argument("--message", default="", help="publish 的提交信息")
    p_agent.add_argument("--token", default="", help="register 时指定 token（启用校验）")
    p_agent.add_argument("--issue-token", action="store_true", help="register 时自动生成 token")
    p_agent.add_argument("--note", default="", help="handoff 备注（换班原因 / 上下文）")
    p_agent.add_argument("--next-step", default="", help="handoff 下一步")
    p_agent.add_argument("--no-fetch", action="store_true", help="handoff 不 fetch bus")
    p_agent.set_defaults(func=cmd_agent)

    p_doctor = sub.add_parser("doctor", help="一页巡检：workspace/拓扑/认领/队列/契约")
    p_doctor.set_defaults(func=cmd_doctor)

    p_onboard = sub.add_parser("onboard", help="首次接入检查：模式 / 身份 / 名册 / hook / 待问问题")
    p_onboard.add_argument("--json", action="store_true")
    p_onboard.set_defaults(func=cmd_onboard)

    p_schema = sub.add_parser("schema", help="输出工具清单（JSON）：MCP 工具 + 仅 CLI 命令")
    p_schema.set_defaults(func=cmd_schema)

    p_hook = sub.add_parser("hook", help="安装/查看 git hooks（pre-push 校验 bus 格式）")
    p_hook.add_argument("action", choices=["install", "status"])
    p_hook.add_argument("--pre-commit", action="store_true")
    p_hook.add_argument("--force", action="store_true")
    p_hook.set_defaults(func=cmd_hook)

    p_lint = sub.add_parser("lint", help="代码规范检查")
    p_lint.add_argument("action", choices=["comments"])
    p_lint.add_argument("paths", nargs="*")
    p_lint.add_argument("--staged", action="store_true")
    p_lint.add_argument("--json", action="store_true")
    p_lint.set_defaults(func=cmd_lint)

    p_path = sub.add_parser("path", help="写入路径边界检查")
    p_path.add_argument("action", choices=["check"])
    p_path.add_argument("path")
    p_path.set_defaults(func=cmd_path)

    p_watch = sub.add_parser("watch", help="消息监听：MQTT 实时 + bus 兜底，有新消息时唤醒 agent")
    p_watch.add_argument("--interval", type=int, default=5, help="fetch 间隔秒数")
    p_watch.add_argument("--once", action="store_true", help="只扫一遍就退出")
    p_watch.add_argument("--json", action="store_true", help="每行一个 JSON")
    p_watch.add_argument("--exec", default="", help="收到消息时执行的命令（env: AW_WAKE_AGENT / AW_WAKE_MSG_ID）")
    p_watch.add_argument("--no-fetch", action="store_true")
    p_watch.add_argument("--wake-dir", default="", help="把唤醒事件写到 <dir>/<agent>.json")
    p_watch.add_argument("--status", action="store_true", help="查看 watcher 状态（pid / 心跳 / wake_dir）")
    p_watch.add_argument("--ensure", action="store_true", help="没有 watcher 就在后台起一个（幂等）")
    p_watch.add_argument("--stop", action="store_true", help="停止本机 watcher")
    p_watch.set_defaults(func=cmd_watch)

    p_stats = sub.add_parser("stats", help="运营指标（JSON / 表格）")
    p_stats.add_argument("--json", action="store_true")
    p_stats.add_argument("--no-fetch", action="store_true")
    p_stats.set_defaults(func=cmd_stats)

    p_mcp = sub.add_parser("mcp", help="MCP 客户端配置：status / install / print")
    p_mcp.add_argument("action", choices=["status", "install", "ensure", "print"])
    p_mcp.add_argument("--client", choices=["auto", "claude", "cursor", "vscode", "claude-code"], default="auto")
    p_mcp.add_argument("--path", default="")
    p_mcp.add_argument("--dry-run", action="store_true")
    p_mcp.add_argument("--json", action="store_true")
    p_mcp.set_defaults(func=cmd_mcp)

    p_contract = sub.add_parser("contract", help="契约一致性检查")
    p_contract.add_argument("action", choices=["check", "list"])
    p_contract.add_argument("--strict", action="store_true")
    p_contract.add_argument("--no-fetch", action="store_true")
    p_contract.add_argument("--json", action="store_true")
    p_contract.set_defaults(func=cmd_contract)

    p_transport = sub.add_parser(
        "transport", help="消息传输：status / set / test（auto / mqtt / bus / local）")
    p_transport.add_argument("action", choices=["status", "set", "test"])
    p_transport.add_argument("--mode", choices=list(TRANSPORT_MODES), default="")
    p_transport.add_argument("--mqtt-host", default="")
    p_transport.add_argument("--mqtt-port", type=int, default=0)
    p_transport.add_argument("--mqtt-tls", dest="mqtt_tls", action="store_true", default=None)
    p_transport.add_argument("--no-mqtt-tls", dest="mqtt_tls", action="store_false")
    p_transport.add_argument("--mqtt-username", default="")
    p_transport.add_argument("--mqtt-password-env", default="")
    p_transport.add_argument("--mqtt-topic-prefix", default="")
    p_transport.add_argument("--mqtt-disable", action="store_true")
    p_transport.add_argument("--bus-enable", dest="bus_enabled", action="store_true", default=None)
    p_transport.add_argument("--bus-disable", dest="bus_enabled", action="store_false")
    p_transport.add_argument("--audit-bus", dest="audit_bus", action="store_true", default=None)
    p_transport.add_argument("--no-audit-bus", dest="audit_bus", action="store_false")
    p_transport.add_argument("--reset-project", action="store_true",
                            help="按当前 git remote 重写 project_id（remote 变更后用）")
    p_transport.add_argument("--json", action="store_true")
    p_transport.set_defaults(func=cmd_transport)

    p_msg = sub.add_parser("msg", help="BA 间消息（bus 审计 + 本地 inbox + 可选 MQTT）")
    p_msg.add_argument("action", choices=["send", "report", "inbox", "list", "pending", "reply",
                                          "ack", "flush", "show", "wait", "watch",
                                          "lint", "doctor", "pre-push-hook"])
    p_msg.add_argument("--json", action="store_true", help="机器可读输出")
    p_msg.add_argument("id", nargs="?", default="")
    p_msg.add_argument("--to", default="", help="收件人，逗号分隔；支持 all / role:ba / agent_id")
    p_msg.add_argument("--cc", default="")
    p_msg.add_argument("--type", default="", choices=["", *MSG_TYPES],
                       help="消息类型；send 缺省为 fyi，其余动作缺省不过滤")
    p_msg.add_argument("--expect", default="", choices=["", *EXPECTS],
                       help="是否需要反馈（默认按 type 推导）")
    p_msg.add_argument("--reply-by", default="", help="期望回复时间（自由文本，如 2026-10-25T18:00Z）")
    p_msg.add_argument("--rev", default="", help="lint 时的 commit sha")
    p_msg.add_argument("--overdue", type=float, nargs="?", const=-1, default=None,
                       help="pending 只看超期消息；不带值=reply 2h/ack 24h，带值=统一 N 小时")
    p_msg.add_argument("--body", default="")
    p_msg.add_argument("--subject", default="")
    p_msg.add_argument("--ref", default="")
    p_msg.add_argument("--contract", default="")
    p_msg.add_argument("--version", default="")
    p_msg.add_argument("--deadline", default="")
    p_msg.add_argument("--thread", default="")
    p_msg.add_argument("--priority", default="p2")
    p_msg.add_argument("--all", action="store_true", help="包含不是发给我的消息")
    p_msg.add_argument("--sender", default="", help="只看某个发送者")
    p_msg.add_argument("--since", default="", help="只看某个 UTC 时间之后")
    p_msg.add_argument("--limit", type=int, default=50)
    p_msg.add_argument("--full", action="store_true")
    p_msg.add_argument("--no-fetch", action="store_true")
    p_msg.add_argument("--no-advance", action="store_true", help="只读，不推进游标（Notifier 用）")
    p_msg.add_argument("--force", action="store_true", help="跳过收件人注册校验")
    p_msg.add_argument("--timeout", type=int, default=120, help="wait 最长秒数（默认 120）")
    p_msg.add_argument("--interval", type=int, default=5, help="wait / watch 轮询间隔秒数")
    p_msg.add_argument("--consume", action="store_true", help="wait 命中后标记已读")
    p_msg.add_argument("--once", action="store_true",
                       help="watch 只扫一轮：有消息 exit 0，无消息 exit 3")
    p_msg.add_argument("--watch-timeout", type=int, default=0,
                       help="watch 常驻模式最长运行秒数，0 表示一直运行")
    p_msg.add_argument("--ok", action="store_true", help="ack 时表示同意（默认）")
    p_msg.add_argument("--note", default="", help="ack 附言")
    p_msg.add_argument("--reject", action="store_true", help="ack 时表示不同意")
    p_msg.set_defaults(func=cmd_msg)

    p_up = sub.add_parser("upgrade", help="升级检查（只读，不改任何文件）")
    p_up.add_argument("--json", action="store_true")
    p_up.add_argument("--idle-hours", type=float, default=1.0, help="worktree 存活多久才算僵尸，默认 1 小时")
    p_up.set_defaults(func=cmd_upgrade)

    p_queue = sub.add_parser("queue", help="待认领队列")
    p_queue.add_argument("action", choices=["add", "list", "sync"])
    p_queue.add_argument("req", nargs="?", default="")
    p_queue.add_argument("--title", default="")
    p_queue.set_defaults(func=cmd_queue)

    # 允许 --agent 写在子命令后面：aw.py msg inbox --agent ba-1
    for subparser in _subparser_list(parser):
        subparser.add_argument("--agent", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
        subparser.add_argument("--session", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
        subparser.add_argument("--repo", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
        subparser.add_argument("--agent-token", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
        subparser.add_argument("--no-bind", action="store_true", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    return parser


def main(argv: list[str] | None = None) -> int:
    global _REPO_OVERRIDE
    _init_console()
    parser = build_parser()
    args = parser.parse_args(argv)
    _REPO_OVERRIDE = None
    if getattr(args, "repo", None):
        raw_repo = str(args.repo)
        candidate = Path(raw_repo).expanduser().resolve()
        if not candidate.is_dir():
            print("--repo 指向的目录不存在: %s" % raw_repo, file=sys.stderr)
            return 2
        try:
            resolved = repo_root(candidate)
        except GitError as exc:
            print("--repo 指向的目录不是 git 仓库: %s（%s）" % (raw_repo, exc),
                  file=sys.stderr)
            return 2
        if not (resolved / ".aw").is_dir():
            print("--repo 指向的目录不是 agent-workspace 仓库（缺 .aw）: %s" % raw_repo,
                  file=sys.stderr)
            return 2
        _REPO_OVERRIDE = resolved
    if getattr(args, "agent", None):
        os.environ["AW_AGENT_ID"] = args.agent
        os.environ["AW_AGENT_SOURCE"] = "--agent"
    elif os.environ.get("AW_AGENT_ID"):
        os.environ.setdefault("AW_AGENT_SOURCE", "env AW_AGENT_ID")
    if getattr(args, "session", None):
        os.environ["AW_SESSION_ID"] = args.session
        os.environ["AW_SESSION_SOURCE"] = "--session"
    elif os.environ.get("AW_SESSION_ID"):
        os.environ.setdefault("AW_SESSION_SOURCE", "AW_SESSION_ID")
    if getattr(args, "no_bind", False):
        os.environ["AW_NO_BIND"] = "1"
    if getattr(args, "agent_token", None):
        os.environ["AW_AGENT_TOKEN"] = args.agent_token
    if getattr(args.func, "__name__", "") in ("cmd_agent", "cmd_claim", "cmd_lease"):
        os.environ["AW_MAP_WRITE"] = "1"
    try:
        return args.func(args)
    except IdentityError as exc:
        print(str(exc), file=sys.stderr)
        return 2
    except TimeoutError as exc:
        print(str(exc), file=sys.stderr)
        return 1
    except GitError as exc:
        print("错误: %s" % exc, file=sys.stderr)
        return 1
    except OSError as exc:
        print("系统错误: %s" % exc, file=sys.stderr)
        print("提示: 请确认路径存在、未被占用（OneDrive/杀毒软件可能锁文件），且磁盘可写。", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
