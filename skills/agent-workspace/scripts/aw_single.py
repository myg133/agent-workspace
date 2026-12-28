#!/usr/bin/env python3
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import secrets
import subprocess
import sys
import threading
import time
from contextlib import suppress
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import aw_core
from aw_core import (FileLock, REQ_FORMAT_HINT, REQ_RE, STATE_DIR, init_console,
                     mqtt_client, mqtt_config, mqtt_topic, now, read_json, write_json)

class ToolError(aw_core.AwError):
    pass

def reject_subagent(action):
    aw_core.reject_subagent(action, ToolError, 3)

def git(*args, cwd=None, check=True, timeout=None):
    return aw_core.git(*args, cwd=cwd, check=check, timeout=timeout, error_cls=ToolError)

def say(text, code=0):
    print(text)
    return code

def warn(text):
    print(text, file=sys.stderr)

def dump(data, indent=2):
    return json.dumps(data, ensure_ascii=False, indent=indent)

def state(root, folder, key):
    return root / STATE_DIR / folder / f"{key}.json"

def fields(row, *keys, default=None):
    return tuple(row.get(key, default) for key in keys)

def public(row):
    return {k: v for k, v in row.items() if k != "_path"}

def records(folder, ordered=False):
    paths = folder.glob("*.json")
    for path in sorted(paths) if ordered else paths:
        row = read_json(path, None)
        if isinstance(row, dict):
            yield path, row

def win_options(detach=False):
    if os.name != "nt":
        return {"start_new_session": True} if detach else {}
    info = subprocess.STARTUPINFO()
    info.dwFlags |= subprocess.STARTF_USESHOWWINDOW
    info.wShowWindow = getattr(subprocess, "SW_HIDE", 0)
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
    if detach:
        flags |= getattr(subprocess, "DETACHED_PROCESS", 8)
        flags |= getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0x200)
    return {"creationflags": flags, "startupinfo": info}

def _find_config(args):
    explicit = getattr(args, "config", None) or os.getenv("AW_SINGLE_CONFIG")
    if explicit:
        path = Path(explicit).expanduser()
        if path.is_dir():
            path /= STATE_DIR + "/config.json"
        if not path.is_file():
            raise ToolError(f"配置文件不存在: {path}", 2)
        return path.resolve()
    cwd = Path.cwd().resolve()
    for parent in (cwd, *cwd.parents):
        path = parent / STATE_DIR / "config.json"
        if path.is_file():
            return path
    raise ToolError("找不到 .aw/config.json；先运行 aw_single.py init", 2)

def require_dir(key, path):
    if not Path(path).is_dir(): raise ToolError(f"{key} 不存在: {path}", 2)

def load_config(args):
    path = _find_config(args)
    cfg = read_json(path, None)
    if not isinstance(cfg, dict): raise ToolError(f"配置文件不是合法 JSON: {path}", 2)
    root = path.parent.parent
    paths = "code_root docs_root worktree_root".split()
    missing = [k for k in "code_root docs_root base_branch worktree_root".split() if not str(cfg.get(k) or "").strip()]
    if missing: raise ToolError("配置缺字段: " + ", ".join(missing), 2)
    for k in paths: cfg[k] = str((root / Path(str(cfg[k])).expanduser()).resolve())
    cfg.setdefault("branch_prefix", "feature/")
    cfg.setdefault("demand_dir", "demands")
    for k in paths[:2]: require_dir(k, cfg[k])
    return root, cfg

def git_at(code, *args, timeout=None):
    return git(*args, cwd=code, check=False, timeout=timeout)

def base_sha(code, branch):
    p = git_at(code, "rev-parse", "--verify", branch)
    if p.returncode: raise ToolError(f"base_branch 不存在: {branch}", 2)
    return p.stdout.strip()

def project(code):
    require_dir("code_root", code)
    return aw_core.project_identity(code, ToolError, 2)

def cmd_init(args):
    root, code, docs = (Path(p).expanduser().resolve() for p in (args.root, args.code_root, args.docs_root))
    require_dir("code_root", code)
    require_dir("docs_root", docs)
    p = git_at(code, "rev-parse", "--show-toplevel")
    if p.returncode: raise ToolError(f"code_root 不是 git 仓库: {code}", 2)
    top = Path(p.stdout.strip()).resolve()
    if top != code: raise ToolError(f"code_root 必须是 git 仓库根: {top}", 2)
    base_sha(code, args.base_branch)
    local = root / STATE_DIR
    path = local / "config.json"
    if path.exists(): raise ToolError(f"已经初始化: {path}", 2)
    for d in ("claims", "sessions", "locks", "archive"): (local / d).mkdir(parents=True, exist_ok=True)
    wt = (root / Path(args.worktree_root or "worktrees").expanduser()).resolve()
    wt.mkdir(parents=True, exist_ok=True)
    cfg = dict(profile="single", version=1, code_root=str(code), **project(code), docs_root=str(docs), worktree_root=str(wt))
    cfg.update((k, getattr(args, k)) for k in ("base_branch", "branch_prefix", "demand_dir"))
    host = args.mqtt_host.strip()
    mqtt = dict(enabled=bool(host))
    if host:
        mqtt.update(host=host, port=args.mqtt_port, tls=not args.mqtt_no_tls, ca_file=args.mqtt_ca.strip(),
                    username=args.mqtt_username.strip(), client_id=args.mqtt_client_id.strip(),
                    password_env="AW_MQTT_PASSWORD", keepalive=30, topic_prefix="aw/v1")
    bus = dict(enabled=True, branch="bus", push=True, poll_seconds=30)
    write_json(path, dict(cfg, transport=dict(mode=args.transport, audit_bus=True, bus=bus), mqtt=mqtt))
    if not (root / QUEUE).exists(): write_json(root / QUEUE, [])
    return say(f"INITIALIZED {root}")

def _identity(args):
    agent = (getattr(args, "agent", None) or os.getenv("AW_AGENT_ID") or "").strip()
    if not agent:
        raise ToolError("MISSING_AGENT_ID\n提供 --agent 或设置 AW_AGENT_ID", 2)
    for key in ("AW_SESSION_ID", "PI_SESSION_ID", "DSH_SESSION_ID", "CLAUDE_SESSION_ID", "ANTIGRAVITY_CONVERSATION_ID"):
        sid = os.getenv(key, "").strip()
        if sid:
            return dict(agent_id=agent, session_id=sid, session_source=key)
    return dict(agent_id=agent, session_id=f"proc-{os.getpid()}", session_source="generated")

def _record_session(root, ident):
    if aw_core.is_subagent():
        return
    path = state(root, "sessions", ident["agent_id"])
    old = read_json(path, {})
    record = dict(ident)
    if ident["session_source"] == "generated" and old.get("session_id") and old.get("session_source") != "generated":
        record.update(session_id=old["session_id"], session_source=old.get("session_source") or "generated")
    pid = os.getpid()
    host = os.uname().nodename if hasattr(os, "uname") else os.getenv("COMPUTERNAME", "")
    record.update(started_at=old.get("started_at") or now(), last_seen=now(), pid=pid,
                  pid_started_at=_process_start(pid), role=os.getenv("AW_ROLE", ""), host=host)
    write_json(path, record)
    _write_session_map(root, record)

def _write_session_map(root, row):
    sid = str(row.get("session_id") or "").strip()
    agent = str(row.get("agent_id") or "")
    source = str(row.get("session_source") or "")
    if source in ("generated", "mcp") or not agent or not sid or sid.startswith("proc-"): return
    path = state(root, "sessions", agent + ".map")
    reverse = aw_core.session_index_path(root, sid)
    old = read_json(path, {})
    if old.get("session_id") == sid and old.get("map_version") == 2 and reverse.exists():
        with suppress(ValueError):
            stamp = dt.datetime.fromisoformat(old.get("updated_at", ""))
            if (dt.datetime.now().astimezone() - stamp).total_seconds() < 60: return
    owner = str(read_json(reverse, {}).get("agent_id") or "").strip()
    entry = dict(session_id=sid, source=source)
    hist = old.get("sessions")
    hist = [s for s in hist if isinstance(s, dict) and s.get("session_id") != sid] if isinstance(hist, list) else []
    hist.append(dict(entry, at=now()))
    authoritative = owner in ("", agent)
    data = dict(agent_id=agent, session_id=sid, session_source=source, session_authoritative=authoritative,
                sessions=hist[-8:], host=row.get("host", ""), cwd=str(Path.cwd()), pid=0, updated_at=now(), map_version=2)
    try:
        write_json(path, data)
        if authoritative: write_json(reverse, dict(entry, agent_id=agent, updated_at=now()))
        else: warn(f"warn: session {sid} 已属于 {owner}，{agent} 的映射标记为非权威")
    except OSError as exc:
        warn(f"warn: 写 session map 失败（不影响命令）: {exc}")

def identify(root, args):
    ident = _identity(args)
    _record_session(root, ident)
    return ident

def cmd_whoami(args):
    reject_subagent("whoami")
    root, _ = load_config(args)
    ident = identify(root, args)
    agent, sid, source = fields(ident, "agent_id", "session_id", "session_source")
    return say(f"agent_id  : {agent}\nsession   : {sid}\nsource    : {source}\nrepo      : {root}")


QUEUE = STATE_DIR + "/queue.json"
CLAIM_LOCK = STATE_DIR + "/locks/claims.lock"

def queue(root):
    rows = read_json(root / QUEUE, [])
    return rows if isinstance(rows, list) else []

def requirement(value):
    req = value.strip().upper()
    if not REQ_RE.match(req): raise ToolError(REQ_FORMAT_HINT, 2)
    return req

def claims(root):
    return (row for _, row in records(root / STATE_DIR / "claims", True) if row.get("req"))

def cmd_queue(args):
    reject_subagent("queue")
    root, _ = load_config(args)
    if args.action == "list":
        rows = queue(root)
        for row in rows:
            print("%s\t%s\t%s" % fields(row, "req", "title", "added_at", default=""))
        return 0 if rows else say("（队列为空）")
    req = requirement(args.req)
    with FileLock(root / CLAIM_LOCK):
        rows = queue(root)
        if any(q.get("req") == req for q in rows): return say(f"ALREADY_QUEUED {req}", 3)
        rows.append(dict(req=req, title=args.title or "", added_at=now()))
        write_json(root / QUEUE, rows)
    return say(f"QUEUED {req}")

def has_branch(code, branch):
    return not git_at(code, "show-ref", "--verify", "--quiet", f"refs/heads/{branch}").returncode

def current_branch(wt):
    return git_at(wt, "rev-parse", "--abbrev-ref", "HEAD").stdout.strip()

def add_tree(code, *args):
    p = git_at(code, "worktree", "add", *args, timeout=120)
    return (p.stderr or p.stdout or "").strip() if p.returncode else None

def pick_claim(root, cfg, ident, args):
    mode = args.action
    req = None if mode == "next" else requirement(args.req)
    adopt = mode == "adopt"
    code, base = Path(cfg["code_root"]), cfg["base_branch"]
    with FileLock(root / CLAIM_LOCK):
        active = {}
        for c in claims(root):
            if c.get("state") != "active": continue
            if c.get("agent_id") == ident["agent_id"]: return say(f"ALREADY_HOLDING {c['req']}", 3)
            active.setdefault(c["req"], c)
        if req in active: return say(f"TAKEN_BY {active[req].get('agent_id', '?')}", 3)
        rows = queue(root)
        if req is None:
            entry = next((q for q in rows if q.get("req") not in active), None)
            if not entry: return say("QUEUE_EMPTY", 3)
            req = entry["req"]
        else:
            entry = next((q for q in rows if q.get("req") == req), {})
        branch = f"{cfg['branch_prefix']}{req}"
        wt = Path(cfg["worktree_root"]) / req
        if adopt:
            branch = (args.branch or branch).strip()
            if not has_branch(code, branch): return say(f"BRANCH_NOT_FOUND {branch}", 3)
            if wt.exists():
                actual = current_branch(wt)
                if actual != branch: return say(f"WORKTREE_BRANCH_MISMATCH {req}: claim={branch} actual={actual}", 3)
            else:
                wt.parent.mkdir(parents=True, exist_ok=True)
                err = add_tree(code, str(wt), branch)
                if err is not None: raise ToolError(f"ADOPT_FAILED 创建 worktree 失败: {err}", 1)
        title = entry.get("title", "")
        claim = dict(req=req, title=title, **ident, branch=branch, worktree=str(wt), base_branch=base,
                     base_sha=base_sha(code, base), state="active", claimed_at=now())
        if adopt: claim["adopted"] = True
        path = state(root, "claims", req)
        write_json(path, claim)
        write_json(root / QUEUE, [q for q in rows if q.get("req") != req])
    if adopt: return say(f"ADOPTED {req} {branch}")
    if wt.exists(): error = ToolError(f"worktree 已存在: {wt}", 3)
    elif has_branch(code, branch): error = ToolError(f"分支已存在: {branch}", 3)
    else:
        wt.parent.mkdir(parents=True, exist_ok=True)
        err = add_tree(code, "-b", branch, str(wt), base)
        if err is None: return say(f"CLAIMED {req}")
        error = ToolError(f"CLAIM_FAILED 创建 worktree 失败: {err}", 1)
    with suppress(OSError): path.unlink(missing_ok=True)
    rows = queue(root)
    if not any(q.get("req") == req for q in rows):
        rows.append(dict(req=req, title=title, added_at=now()))
        write_json(root / QUEUE, rows)
    raise error

def release(root, cfg, ident, args):
    req = args.req.strip().upper()
    path = state(root, "claims", req)
    claim = read_json(path, None)
    if not isinstance(claim, dict): return say(f"NOT_CLAIMED {req}", 3)
    owner = claim.get("agent_id")
    if owner != ident["agent_id"] and not args.force: return say(f"NOT_YOURS {req}（属于 {owner}）", 3)
    with FileLock(root / CLAIM_LOCK):
        claim.update(state="released", released_at=now())
        write_json(state(root, "archive", f"{req}-{dt.datetime.now():%Y%m%d%H%M%S}"), claim)
        path.unlink(missing_ok=True)
    if args.remove_worktree:
        wt = Path(claim["worktree"])
        if wt.exists():
            if git_at(wt, "status", "--porcelain").stdout.strip() and not args.force:
                return say(f"RELEASED {req}（worktree 有未提交改动，已保留）")
            git_at(cfg["code_root"], "worktree", "remove", str(wt))
    return say(f"RELEASED {req}")

def claim_list(rows):
    if not rows: return say("（无认领）")
    table = [("REQ", "agent", "state", "branch", "worktree")]
    table.extend(fields(c, "req", "agent_id", "state", "branch", "worktree", default="-") for c in rows)
    widths = [max(len(str(cell)) for cell in col) for col in zip(*table)]
    for row in table:
        print("  ".join(str(cell).ljust(width) for cell, width in zip(row, widths)))
    return 0

def doctor(rows, worktree_root):
    agents, active, problems = {}, set(), []
    for c in rows:
        if c.get("state") != "active": continue
        req, wt = c["req"], Path(c.get("worktree", ""))
        active.add(req)
        agents.setdefault(c.get("agent_id", "?"), []).append(req)
        if not wt.is_dir():
            problems.append(f"[missing-worktree] {req} {wt}")
        else:
            branch = current_branch(wt)
            if branch and c.get("branch") and branch != c["branch"]:
                problems.append(f"[branch-mismatch] {req}: claim={c['branch']} actual={branch}")
    problems.extend(f"[multi-claim] {a}: {', '.join(reqs)}" for a, reqs in agents.items() if len(reqs) > 1)
    if worktree_root.is_dir():
        problems.extend(f"[orphan-worktree] {p}" for p in worktree_root.iterdir()
                        if p.is_dir() and REQ_RE.match(p.name) and p.name not in active)
    return say("\n".join(problems), 1) if problems else say(f"OK 没有发现问题（{len(rows)} 个认领）")

def cmd_claim(args):
    reject_subagent("claim")
    root, cfg = load_config(args)
    action = args.action
    if action == "list": return claim_list(list(claims(root)))
    if action == "doctor": return doctor(list(claims(root)), Path(cfg["worktree_root"]))
    ident = identify(root, args)
    if action != "next" and not args.req:
        extra = " [--branch feature/REQ-001]" if action == "adopt" else ""
        raise ToolError(f"用法: claim {action} REQ-001{extra}", 2)
    return (release if action == "release" else pick_claim)(root, cfg, ident, args)


TTL = 90

def process_query(pid, start=False):
    import ctypes as c
    from ctypes.wintypes import FILETIME
    kernel = c.windll.kernel32
    handle = kernel.OpenProcess(0x1000, False, int(pid))
    if not handle: return None
    try:
        if not start:
            code = c.c_ulong()
            return bool(kernel.GetExitCodeProcess(handle, c.byref(code))) and code.value == 259
        times = [FILETIME() for _ in range(4)]
        if kernel.GetProcessTimes(handle, *(c.byref(t) for t in times)):
            t = times[0]
            return (((t.dwHighDateTime << 32) | t.dwLowDateTime) - 116444736000000000) / 10_000_000
    finally:
        kernel.CloseHandle(handle)

def _pid_alive(pid):
    if not pid or pid <= 0: return False
    if os.name == "nt": return bool(process_query(pid))
    with suppress(OSError):
        os.kill(pid, 0)
        return True
    return False

def _process_start(pid):
    if not pid or pid <= 0: return ""
    stamp = None
    if os.name == "nt":
        with suppress(Exception):
            stamp = process_query(pid, start=True)
            if stamp is not None:
                return dt.datetime.fromtimestamp(stamp, dt.timezone.utc).isoformat(timespec="seconds")
        return ""
    else:
        with suppress(OSError, ValueError, IndexError):
            ticks = int(Path(f"/proc/{pid}/stat").read_text(encoding="utf-8").split()[21])
            for line in Path("/proc/stat").read_text(encoding="utf-8").splitlines():
                if line.startswith("btime "):
                    stamp = int(line.split()[1]) + ticks / os.sysconf("SC_CLK_TCK")
                    break
    return "" if stamp is None else dt.datetime.fromtimestamp(stamp, dt.timezone.utc).isoformat(timespec="seconds")

def session_alive(row):
    pid = int(row.get("pid") or 0)
    if not _pid_alive(pid): return False
    a, b = row.get("pid_started_at"), _process_start(pid)
    if a and b:
        with suppress(ValueError):
            start, actual = (dt.datetime.fromisoformat(str(t).replace("Z", "+00:00")) for t in (a, b))
            return abs((start - actual).total_seconds()) <= 5
    return True

def _update_presence(root):
    for path in (root / STATE_DIR / "sessions").glob("*.json"):
        if path.name.endswith(".map.json"): continue
        row = read_json(path, None)
        if not isinstance(row, dict) or not row.get("agent_id"): continue
        agent = str(row["agent_id"])
        target = state(root, "presence", agent)
        status = "online" if session_alive(row) else "offline"
        if status == "offline" and read_json(target, {}).get("status") == status: continue
        data = {k: row.get(k, "") for k in ("role", "host", "pid_started_at", "last_seen")}
        data.update(agent=agent, status=status, session=row.get("session_id", ""), pid=row.get("pid", 0),
                    updated_at=now(), ttl_s=TTL)
        write_json(target, data)

def presence(root):
    _update_presence(root)
    return (r for _, r in records(root / STATE_DIR / "presence", True))

def cmd_presence(args):
    rows = list(presence(load_config(args)[0]))
    if args.json: return say(dump(rows))
    for r in rows: print("%s\t%s\t%s\tpid=%s\t%s" % fields(r, "agent", "role", "status", "pid", "updated_at", default=""))
    return 0 if rows else say("（无 presence）")

def cmd_project(args):
    cfg = load_config(args)[1]
    info = project(Path(cfg["code_root"]))
    if args.action != "check": return say(info[f"project_{args.action}"])
    saved, current = str(cfg.get("project_id") or "").strip(), info["project_id"]
    if not saved: return say("PROJECT_MISSING config.project_id", 1)
    if saved != current: return say(f"PROJECT_MISMATCH config={saved} current={current}", 1)
    return say(f"PROJECT_OK {current} {info['project_alias']}")

def handoff_data(root, ident):
    agent = ident["agent_id"]
    inbox, read = messages(root, agent), read_ids(root, agent)
    answered = {m["re"] for m in inbox if m.get("re")}
    unread = {str(m["id"]) for m in inbox} - read
    pending = {str(m["id"]) for m in inbox if m.get("from") != agent
               and m.get("expect") in ("ack", "reply") and str(m["id"]) not in answered}
    rows = []
    fields_to_keep = "id from to at type expect subject ref thread".split()
    for m in inbox:
        mid = str(m["id"])
        flags = [k for k, ids in (("unread", unread), ("pending", pending)) if mid in ids]
        if flags:
            row = {k: m[k] for k in fields_to_keep if m.get(k)}
            rows.append(dict(row, status="+".join(flags)))
    claim = next((public(c) for c in claims(root) if c.get("agent_id") == agent), None)
    rows.sort(key=lambda m: (m.get("at", ""), m.get("id", "")))
    return dict(version=1, agent_id=agent, from_session_id=ident["session_id"], created_at=now(), cwd=str(Path.cwd()),
                claim=claim, current_req=(claim or {}).get("req", ""), unread_ids=sorted(unread),
                pending_ids=sorted(pending), unresolved=rows, session=read_json(state(root, "sessions", agent), {}))

def cmd_handoff(args):
    reject_subagent(args.command)
    root, _ = load_config(args)
    ident = identify(root, args)
    agent, sid = ident["agent_id"], ident["session_id"]
    path = state(root, "handoff", agent)
    resume = args.command == "resume"
    if resume:
        data = read_json(path, None)
        if not isinstance(data, dict): return say(f"NO_HANDOFF {agent}（先运行 handoff）", 3)
        owner = data.get("agent_id")
        if owner and owner != agent:
            warn(f"HANDOFF_MISMATCH 文件属于 {owner}，当前是 {agent}")
            return 3
        data.update(resumed_at=now(), resumed_session_id=sid)
    else:
        data = handoff_data(root, ident)
        data.update(reason=args.note or "", next_step=args.next_step or "")
    write_json(path, data)
    if not resume:
        sess = state(root, "sessions", agent)
        row = read_json(sess, {})
        if row:
            row.update(status="offline", pid=0, ended_at=now(), handoff_at=now())
            write_json(sess, row)
    save_ids(state(root, "wake-seen", agent), read_ids(root, agent), 2000)
    _update_presence(root)
    if args.json: return say(dump(data))
    claim = (data.get("claim") or {}).get("req") or data.get("current_req") or "-"
    rows = data.get("unresolved") or []
    if not resume:
        print(f"HANDOFF {agent}\n  file      : {path}\n  claim     : {claim}")
        counts = len(rows), len(data["unread_ids"]), len(data["pending_ids"])
        print("  unresolved: %d（unread %d / pending %d）" % counts)
        return say(f"  session   : {sid} -> offline\n  next      : 停止本会话；新会话用同一个 AW_AGENT_ID，然后 resume")
    print(f"RESUMED {agent}\n  session   : {sid}\n  claim     : {claim}\n  unresolved: {len(rows)}")
    for k, label in (("reason", "reason   "), ("next_step", "next step")):
        if data.get(k): print(f"  {label} : {data[k]}")
    ids = [m["id"] for m in rows if m.get("id")]
    if ids: print(f"  messages  : {', '.join(ids[:10])}\n  next      : msg inbox / msg ack（先别清空未处理消息）")
    return 0


def inbox_path(root, agent):
    text = (agent or "").strip()
    if not re.match(r"^[A-Za-z0-9._-]{1,64}$", text):
        raise ToolError(f"agent_id 非法: {agent!r}", 2)
    return root / STATE_DIR / "inbox" / text

def ids_at(path):
    return set(map(str, read_json(path, {}).get("ids") or []))

def read_ids(root, agent):
    return ids_at(state(root, "msg-read", agent))

def save_ids(path, ids, limit):
    write_json(path, {"ids": sorted(ids)[-limit:]})

def messages(root, agent):
    rows = []
    for path, row in records(inbox_path(root, agent)):
        if row.get("id"):
            row["_path"] = str(path)
            rows.append(row)
    rows.sort(key=lambda m: (m.get("at", ""), m["id"]))
    return rows

def unread(root, agent):
    read = read_ids(root, agent)
    return [m for m in messages(root, agent) if str(m["id"]) not in read]

def deliver(root, msg, local=False):
    count = 0
    for to in msg.get("to") or []:
        path = inbox_path(root, to if local else str(to)) / f"{msg['id']}.json"
        if local or not path.exists():
            write_json(path, dict(msg, to=[to.strip()]) if local else msg)
            count += 1
    return count

def options(cfg, name):
    value = cfg.get(name)
    return value if isinstance(value, dict) else {}

def mode(cfg):
    return str(options(cfg, "transport").get("mode") or "auto")

def bus_options(cfg):
    return options(options(cfg, "transport"), "bus")

def bus_branch(cfg):
    return str(bus_options(cfg).get("branch") or "bus")

def bus_enabled(cfg):
    return mode(cfg) != "local" and bool(bus_options(cfg).get("enabled", True))

def git_raw(code, *args, data=None, env=None):
    try:
        p = aw_core.run_process(["git", "-c", "core.quotepath=false", *args], cwd=code,
                                input=data, timeout=120, env=env, **win_options())
    except subprocess.TimeoutExpired:
        raise ToolError(f"git {' '.join(args)} 超时（120s）")
    if p.returncode:
        detail = (p.stderr or p.stdout or b"").decode("utf-8", "replace").strip()
        raise ToolError(f"git {' '.join(args)} 失败: {detail}")
    return p.stdout

def _bus_write(root, cfg, msg):
    code = Path(cfg["code_root"])
    ref = f"refs/heads/{bus_branch(cfg)}"
    body = dump(msg).encode()
    limit = int(cfg.get("transport", {}).get("max_body_bytes", 8 * 1024 * 1024))
    if len(body) > limit: raise ToolError(f"消息过大: {len(body)} > {limit}", 2)
    p = git_at(code, "rev-parse", "--verify", ref)
    parent = p.stdout.strip() if not p.returncode else ""
    index = root / STATE_DIR / "locks" / f"bus-index-{os.getpid()}-{secrets.token_hex(3)}"
    index.parent.mkdir(parents=True, exist_ok=True)
    env = dict(os.environ, GIT_INDEX_FILE=str(index))

    def run(*args):
        return git_raw(code, *args, env=env).strip().decode()

    try:
        run("read-tree", parent or "--empty")
        blob = git_raw(code, "hash-object", "-w", "--stdin", data=body).strip().decode()
        mid = msg["id"]
        run("update-index", "--add", "--cacheinfo", f"100644,{blob},messages/{mid}.json")
        tree = run("write-tree")
        subject = "[aw] %s %s -> %s %s" % (mid, msg.get("from", ""), ",".join(msg.get("to") or []), msg.get("type", ""))
        args = ["-p", parent] if parent else []
        sha = run("-c", "user.name=aw-single", "-c", "user.email=aw-single@local", "commit-tree", tree, *args, "-m", subject)
        run("update-ref", ref, sha, *args[1:])
        return sha
    finally:
        with suppress(OSError): index.unlink()

def bus_sync(root, cfg, push=False):
    code, opts = Path(cfg["code_root"]), bus_options(cfg)
    if push and not opts.get("push", True): return
    if not git_at(code, "remote").stdout.strip(): return
    branch = bus_branch(cfg)
    if push:
        ref = f"refs/heads/{branch}"
        p = git_at(code, "push", "-q", "origin", f"{ref}:{ref}", timeout=30)
        if p.returncode: warn(f"warn: bus push 失败，稍后重试: {(p.stderr or '').strip()}")
    else:
        stamp = root / STATE_DIR / "bus-last-fetch"
        interval = max(5, int(opts.get("poll_seconds", 30)))
        with suppress(OSError):
            if time.time() - stamp.stat().st_mtime < interval: return
        git_at(code, "fetch", "-q", "origin", branch, timeout=30)
        with suppress(OSError): stamp.write_text(str(time.time()), encoding="utf-8")

def _bus_messages(cfg):
    code, branch = Path(cfg["code_root"]), bus_branch(cfg)
    for prefix in ("refs/remotes/origin", "refs/heads"):
        ref = f"{prefix}/{branch}"
        if not git_at(code, "rev-parse", "--verify", ref).returncode: break
    else:
        return []
    shas = []
    for line in git_at(code, "ls-tree", "-r", ref, "messages/").stdout.splitlines():
        meta, _, name = line.partition("\t")
        cols = meta.split()
        if name.endswith(".json") and len(cols) >= 3 and cols[1] == "blob": shas.append(cols[2])
    if not shas: return []
    batch = git_raw(code, "cat-file", "--batch", data=("\n".join(shas) + "\n").encode("ascii"))
    pos, rows = 0, []
    for _ in shas:
        end = batch.find(b"\n", pos)
        if end < 0: break
        header = batch[pos:end].split()
        pos = end + 1
        if len(header) < 3: continue
        try:
            end = pos + int(header[2])
        except ValueError:
            break
        content = batch[pos:end]
        pos = end + (batch[end:end + 1] == b"\n")
        with suppress(ValueError):
            row = json.loads(content)
            if isinstance(row, dict) and row.get("id"): rows.append(row)
    return rows

def _bus_import(root, cfg):
    if not bus_enabled(cfg): return 0
    bus_sync(root, cfg)
    return sum(deliver(root, msg) for msg in _bus_messages(cfg))

def cmd_bus(args):
    reject_subagent("bus")
    _, cfg = load_config(args)
    if args.action == "show" and not args.id: raise ToolError("用法: bus show <id>", 2)
    for msg in _bus_messages(cfg):
        if args.action == "log":
            print("%s\t%s\t%s\t%s\t%s" % (*fields(msg, "id", "at", "from", "type"), ",".join(msg.get("to") or [])))
        elif str(msg["id"]) == args.id:
            return say(dump(msg))
    return 0 if args.action == "log" else say(f"NOT_FOUND {args.id}", 3)

def _project_ok(cfg):
    with suppress(ToolError):
        return str(cfg.get("project_id") or "") == project(Path(cfg["code_root"]))["project_id"]
    return False

PROJECT_MISMATCH = "project_id 与 git remote 不一致，拒绝 MQTT"

def mqtt_mode(cfg, transport):
    ready = mqtt_config(cfg)
    if transport == "mqtt" and not ready: raise ToolError("transport.mode=mqtt，但 mqtt 未配置", 2)
    return ready and transport in ("auto", "mqtt")

def connect(cfg, suffix, callbacks=None):
    m = cfg.get("mqtt") or {}
    client = mqtt_client(cfg, suffix)
    if callbacks:
        client.on_connect, client.on_message = callbacks
    client.connect(str(m["host"]), int(m.get("port", 8883)), int(m.get("keepalive", 30)))
    client.loop_start()
    return client

def close_mqtt(client, sending=False):
    if client is not None:
        with suppress(Exception):
            client.disconnect()
            if not sending: client.loop_stop()
        if sending: client.loop_stop()

def _mqtt_publish_message(cfg, msg, bus_sha=""):
    client = connect(cfg, f"send-{os.getpid()}")
    try:
        body = dump(dict(msg, project=cfg.get("project_id", ""), bus_sha=bus_sha), None)
        for target in msg.get("to") or []:
            info = client.publish(mqtt_topic(cfg, str(target), "inbox"), body, qos=1, retain=False)
            info.wait_for_publish(timeout=5)
    finally:
        close_mqtt(client, sending=True)

def _publish_presence(root, cfg, client):
    for _, row in records(root / STATE_DIR / "presence"):
        if row.get("agent"):
            body = dump(dict(row, project=cfg.get("project_id", ""), ts=now(), ttl_s=TTL), None)
            client.publish(mqtt_topic(cfg, str(row["agent"]), "presence"), body, qos=1, retain=True)

def _start_mqtt_bridge(root, cfg):
    lock = threading.Lock()
    def on_connect(client, userdata, flags, reason_code, properties):
        prefix = str((cfg.get("mqtt") or {}).get("topic_prefix") or "aw/v1").strip("/")
        client.subscribe(f"{prefix}/{cfg.get('project_id', '')}/agent/+/inbox", qos=1)
    def on_message(client, userdata, message):
        try:
            row = json.loads(message.payload.decode("utf-8"))
        except ValueError:
            return
        if row.get("project") and row["project"] != cfg.get("project_id"): return
        if not str(row.get("id") or ""): return
        with lock:
            deliver(root, row)
            _scan_wake(root)
    client = connect(cfg, "watch", (on_connect, on_message))
    _publish_presence(root, cfg, client)
    return client


def envelope(agent, to, kind, body, expect, subject):
    return {"id": secrets.token_hex(4), "from": agent, "to": to, "at": now(),
            "type": kind, "expect": expect, "body": body, "subject": subject}

def send(root, cfg, agent, args):
    to = [v for v in map(str.strip, (args.to or "").split(",")) if v]
    body = (args.body or "").strip()
    if not to or not body: raise ToolError(f"--{'to' if not to else 'body'} 不能为空", 2)
    kind = args.type
    expect = args.expect or ("reply" if kind in ("question", "blocker", "handoff") else "none")
    msg = envelope(agent, to, kind, body, expect, args.subject or "")
    deliver(root, msg, local=True)
    transport = mode(cfg)
    mqtt = mqtt_mode(cfg, transport)
    msg = {"id": msg["id"], "project": cfg.get("project_id", ""), "from": agent, "to": to, "at": now(),
           "type": kind, "expect": expect, "subject": msg["subject"], "body": body}
    sha = ""
    if bus_enabled(cfg) and (transport in ("bus", "auto") or options(cfg, "transport").get("audit_bus", True)):
        try:
            sha = _bus_write(root, cfg, msg)
            bus_sync(root, cfg, push=True)
        except ToolError as exc:
            warn(f"warn: bus 写入失败，消息仅本地可见: {exc}")
    if mqtt and _project_ok(cfg):
        try:
            _mqtt_publish_message(cfg, msg, sha)
        except Exception as exc:
            warn(f"MQTT 发送失败: {exc}" if transport == "mqtt" else f"warn: MQTT 发送失败，已降级 bus: {exc}")
            if transport == "mqtt": return 1
    elif mqtt:
        if transport == "mqtt": raise ToolError(PROJECT_MISMATCH, 1)
        warn("warn: project_id 不一致，跳过 MQTT，已写 bus")
    return say(f"SENT {msg['id']}")

def consume(root, agent, rows):
    path = state(root, "msg-read", agent)
    save_ids(path, ids_at(path) | {str(m["id"]) for m in rows}, 5000)

def cmd_msg(args):
    read_only = (aw_core.is_subagent()
                 and (os.environ.get("AW_MSG_READ") or "").strip().lower() in ("1", "true", "yes", "on")
                 and args.action in (None, "inbox"))
    if not read_only:
        reject_subagent("msg")
    root, cfg = load_config(args)
    agent = identify(root, args)["agent_id"]
    action = args.action
    if action == "report":
        others = [r for r in presence(root) if r.get("status") == "online" and str(r.get("agent")) != agent]
        targets = [str(r["agent"]) for r in others if str(r.get("role") or "") == "planner"]
        targets = targets or [str(r["agent"]) for r in others]
        if not targets: raise ToolError("NO_ACTIVE_AGENTS: 没有可报备的 Planner 或 active agent", 3)
        args.to, action = ",".join(targets), "send"
    if action == "send": return send(root, cfg, agent, args)
    if action == "ack":
        mid = (args.id or "").strip()
        if not mid: raise ToolError("用法: msg ack <id>", 2)
        found = next((m for m in messages(root, agent) if str(m["id"]) == mid), None)
        if not found: return say(f"NOT_FOUND {mid}", 3)
        found.update(ack_at=now(), acked_by=agent)
        write_json(Path(found.pop("_path")), found)
        if found.get("from") and found["from"] != agent:
            deliver(root, envelope(agent, [found["from"]], "ack", f"ACK {mid}", "none", "ACK"), local=True)
        return say(f"ACKED {mid}")
    if action == "wait":
        deadline = time.time() + max(1, int(args.timeout or 120))
        while not (rows := unread(root, agent)):
            if time.time() >= deadline: return say("NO_MESSAGES", 3)
            time.sleep(1)
        if args.json: print(dump(rows))
        else:
            for m in rows: print("%s\t%s\t%s\t%s" % (m["id"], m["from"], m["type"], m.get("subject") or ""))
        if args.consume: consume(root, agent, rows)
        return 0
    rows = messages(root, agent) if args.all else unread(root, agent)
    if args.limit: rows = rows[:args.limit]
    if args.json: print(dump([public(m) for m in rows]))
    elif not rows: print("（无消息）")
    else:
        for m in rows:
            print("%s\t%s\t%s\t%s\t%s\t%s" % (*fields(m, "id", "at", "from", "type", "expect"), m.get("subject") or ""))
    if rows and not args.peek and not read_only: consume(root, agent, rows)
    return 0


WATCH_STATE = STATE_DIR + "/watch-state.json"
WATCH_STOP = STATE_DIR + "/watch.stop"

def _scan_wake(root, seed_read=False):
    events = []
    inbox = root / STATE_DIR / "inbox"
    if not inbox.is_dir(): return events
    keys = ("id", "from", "type", "expect", "subject", "at")
    for folder in sorted(inbox.iterdir()):
        if not folder.is_dir(): continue
        agent = folder.name
        path = state(root, "wake-seen", agent)
        seen = ids_at(path)
        if seed_read: seen.update(read_ids(root, agent))
        fresh = [m for m in messages(root, agent) if str(m["id"]) not in seen]
        if fresh:
            rows = [dict(zip(keys, fields(m, *keys)), subject=m.get("subject") or "") for m in fresh[-20:]]
            events.append(dict(agent=agent, messages=rows))
            write_json(state(root, "wake", agent), dict(agent=agent, updated_at=now(), messages=rows))
            seen.update(str(m["id"]) for m in fresh)
        if fresh or seed_read: save_ids(path, seen, 2000)
    return events

def watch_pid(root):
    return read_json(root / WATCH_STATE, {}).get("pid") or 0

def wait_for_stop(pid, count):
    for _ in range(count):
        time.sleep(0.1)
        if not _pid_alive(pid): return True
    return False

def _watch_stop(root):
    pid, stop = int(watch_pid(root)), root / WATCH_STOP
    if not _pid_alive(pid):
        stop.unlink(missing_ok=True)
        return say("WATCH_STOPPED")
    stop.write_text("stop\n", encoding="utf-8")
    done = wait_for_stop(pid, 100)
    if not done:
        with suppress(OSError):
            if os.name == "nt":
                subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True, **win_options())
            else: os.kill(pid, 15)
        done = wait_for_stop(pid, 30)
    stop.unlink(missing_ok=True)
    if done: return say(f"WATCH_STOPPED pid={pid}")
    warn(f"WATCH_STOP_FAILED pid={pid}")
    return 1

def ensure_watch(root, args):
    (root / WATCH_STOP).unlink(missing_ok=True)
    pid = watch_pid(root)
    if _pid_alive(int(pid)): return say(f"WATCH_RUNNING pid={pid}")
    cmd = [sys.executable, str(Path(__file__).resolve()), "watch", "--interval", str(args.interval)]
    if args.exec: cmd.extend(("--exec", args.exec))
    if args.json: cmd.append("--json")
    log, err = (root / STATE_DIR / f"watch{s}.log" for s in ("", ".err"))
    with log.open("a", encoding="utf-8") as out, err.open("a", encoding="utf-8") as errors:
        proc = subprocess.Popen(cmd, cwd=str(root), stdin=subprocess.DEVNULL, stdout=out, stderr=errors,
                                **win_options(detach=True))
    for _ in range(80):
        time.sleep(0.25)
        if proc.poll() is not None: break
        pid = watch_pid(root)
        if _pid_alive(int(pid)): return say(f"WATCH_STARTED pid={pid}")
    warn(f"WATCH_START_FAILED 见 {err}")
    return 1

def _run_watch_once(root, args, seed_read=False):
    _update_presence(root)
    cfg = load_config(args)[1]
    try:
        _bus_import(root, cfg)
    except ToolError as exc:
        warn(f"warn: bus 同步失败: {exc}")
    events = _scan_wake(root, seed_read)
    for event in events:
        if args.json: print(dump(event, None), flush=True)
        else:
            for m in event["messages"]:
                print("WAKE %s %s %s" % (event["agent"], *fields(m, "id", "type")), flush=True)
    if args.exec:
        for event in events:
            msg = event["messages"][0]
            env = dict(os.environ, AW_WAKE_AGENT=event["agent"], AW_WAKE_MSG_ID=str(msg.get("id", "")),
                       AW_WAKE_TYPE=str(msg.get("type", "")), AW_WAKE_FROM=str(msg.get("from", "")))
            subprocess.Popen(args.exec, shell=True, env=env, cwd=str(root), stdin=subprocess.DEVNULL,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **win_options())
    return 0 if events else 3

def cmd_watch(args):
    reject_subagent("watch")
    root, cfg = load_config(args)
    if args.status:
        row = read_json(root / WATCH_STATE, {})
        pid = int(row.get("pid") or 0)
        if not _pid_alive(pid): return say("WATCH_STOPPED")
        age = dt.datetime.now().timestamp() - float(row.get("heartbeat") or 0)
        return say(f"WATCH_RUNNING pid={pid} age={max(0, int(age))}s")
    if args.stop: return _watch_stop(root)
    if args.ensure: return ensure_watch(root, args)
    transport = mode(cfg)
    mqtt = mqtt_mode(cfg, transport)
    stop, path = root / WATCH_STOP, root / WATCH_STATE
    heartbeat = dict(pid=os.getpid(), interval=args.interval)
    if not args.once:
        stop.unlink(missing_ok=True)
        old = read_json(path, {})
        write_json(path, dict(heartbeat, started_at=now(), heartbeat=time.time()))
    client = None
    if mqtt and _project_ok(cfg):
        try:
            client = _start_mqtt_bridge(root, cfg)
        except Exception as exc:
            warn(f"MQTT 连接失败: {exc}" if transport == "mqtt" else f"warn: MQTT 连接失败，使用 bus: {exc}")
            if transport == "mqtt": return 1
    elif mqtt and not args.once:
        warn(PROJECT_MISMATCH if transport == "mqtt" else "warn: project_id 不一致，使用 bus")
        if transport == "mqtt": return 1
    if args.once:
        result = _run_watch_once(root, args, seed_read=True)
        close_mqtt(client)
        return result
    streak, last, seed = 0, "", True
    try:
        while True:
            try:
                _run_watch_once(root, args, seed_read=seed)
                streak, last = 0, ""
            except Exception as exc:
                streak += 1
                msg = f"{type(exc).__name__}: {exc}"
                if msg != last or streak in (1, 10, 100):
                    import traceback
                    traceback.print_exc()
                    warn(f"warn: watch cycle failed (#{streak}): {msg}")
                last = msg
            finally:
                try:
                    write_json(path, dict(heartbeat, started_at=old.get("started_at") or now(), heartbeat=time.time()))
                except OSError as exc:
                    warn(f"warn: 写 watch 心跳失败: {exc}")
            if not seed and client is not None:
                try:
                    _publish_presence(root, cfg, client)
                except Exception as exc:
                    warn(f"warn: presence 发布失败: {exc}")
            seed = False
            time.sleep(max(1, args.interval))
            if stop.exists():
                stop.unlink(missing_ok=True)
                return 0
    except KeyboardInterrupt:
        return 0
    finally:
        close_mqtt(client)

SINGLE_HOOK_MARKER = "agent-workspace-single pre-commit"

def cmd_hook(args):
    root, cfg = load_config(args)
    code = Path(cfg["code_root"]).resolve()
    common = git_at(code, "rev-parse", "--git-common-dir").stdout.strip()
    base = Path(common) if common else code / ".git"
    path = (base if base.is_absolute() else (code / base).resolve()) / "hooks" / "pre-commit"
    exists = path.exists()
    installed = exists and SINGLE_HOOK_MARKER in path.read_text(encoding="utf-8", errors="replace")
    if args.action == "status": return say(f"INSTALLED {path}") if installed else say(f"MISSING {path}", 3)
    if exists and not args.force:
        if installed: return say(f"ALREADY {path}")
        raise ToolError(f"已存在 {path}；用 --force 覆盖", 3)
    path.parent.mkdir(parents=True, exist_ok=True)
    aw = Path(__file__).resolve().with_name("aw.py")
    script = f'#!/bin/sh\n# {SINGLE_HOOK_MARKER}\nexec "{sys.executable}" "{aw}" --repo "{root.resolve()}" lint comments --staged\n'
    path.write_text(script, encoding="utf-8")
    with suppress(OSError): os.chmod(path, 0o755)
    return say(f"INSTALLED {path}")

def cmd_lint(args):
    root, cfg = load_config(args)
    return aw_core.cmd_lint(root, args, Path(cfg["code_root"]))

def cmd_path(args):
    return aw_core.cmd_path(load_config(args)[0], args.path, "local-root")


def build_parser():
    p = argparse.ArgumentParser(prog="aw_single.py", description="单机双仓 Agent 协作")
    globals_ = {"config": ".aw/config.json 或其目录", "agent": "agent_id（优先于 AW_AGENT_ID）", "session": "session_id"}
    for k, text in globals_.items(): p.add_argument("--" + k, help=text)
    sub = p.add_subparsers(dest="command", required=True)

    def add(name, func, actions="", pos="", flags="", help_text=None, **opts):
        parser = sub.add_parser(name, **({"help": help_text} if help_text else {}))
        parser.set_defaults(func=func)
        if actions: parser.add_argument("action", choices=actions.split())
        if pos:
            arg, nargs = pos[:-1], pos[-1]
            parser.add_argument(arg, nargs=nargs, **({"default": ""} if nargs == "?" else {}))
        for key, val in opts.items():
            kw = val if isinstance(val, dict) else {"default": val}
            if type(val) is int: kw["type"] = int
            parser.add_argument("--" + key.replace("_", "-"), **kw)
        for key in flags.split(): parser.add_argument("--" + key, action="store_true")
        for key in globals_: parser.add_argument("--" + key, default=argparse.SUPPRESS, help=argparse.SUPPRESS)
        return parser

    required = {"required": True}
    init = add("init", cmd_init, help_text="初始化本地 .aw 配置", root=dict(default=".", help="本地根目录，默认当前目录"),
               code_root=required, docs_root=required, base_branch="develop", worktree_root=None, branch_prefix="feature/",
               demand_dir="demands", transport=dict(choices="auto mqtt bus local".split(), default="auto"),
               mqtt_host=dict(default="", help="MQTT broker 主机；省略=仅本地"), mqtt_port=8883)
    init.add_argument("--mqtt-no-tls", action="store_true", help="不使用 TLS（不推荐）")
    for key in ("username", "ca", "client-id"): init.add_argument("--mqtt-" + key, default="")
    add("whoami", cmd_whoami)
    add("handoff", cmd_handoff, help_text="交接当前 agent：写 handoff 文件，保留 claim",
        note=dict(default="", help="换班原因 / 上下文"), next_step=dict(default="", help="下一步"), flags="json")
    add("resume", cmd_handoff, help_text="新会话恢复：读 handoff，不消费消息", flags="json")
    add("queue", cmd_queue, "add list", "req?", title="")
    add("claim", cmd_claim, "next take release adopt list doctor", "req?", "force remove-worktree", branch="")
    add("msg", cmd_msg, "send report inbox ack wait", "id?", "all peek consume json", "本地消息",
        to="", type="fyi", body="", subject="", expect="", limit=0, timeout=120)
    add("bus", cmd_bus, "log show", "id?", help_text="Git bus 审计")
    add("project", cmd_project, "id alias check", help_text="项目身份（MQTT 用）")
    add("presence", cmd_presence, flags="json", help_text="查看本地 agent 在线状态")
    add("hook", cmd_hook, "install status", flags="pre-commit force", help_text="Git hooks")
    add("lint", cmd_lint, "comments", "paths*", "staged json", "代码规范检查")
    add("path", cmd_path, "check", help_text="写入路径边界检查").add_argument("path")
    add("watch", cmd_watch, flags="once ensure status stop json", help_text="本地消息唤醒", interval=5, exec="")
    return p

def main(argv=None):
    init_console()
    args = build_parser().parse_args(argv)
    if args.session: os.environ["AW_SESSION_ID"] = args.session
    try:
        return args.func(args)
    except ToolError as exc:
        warn(str(exc))
        return exc.code
    except (TimeoutError, OSError) as exc:
        warn(str(exc) if isinstance(exc, TimeoutError) else f"系统错误: {exc}")
        return 1

if __name__ == "__main__":
    raise SystemExit(main())
