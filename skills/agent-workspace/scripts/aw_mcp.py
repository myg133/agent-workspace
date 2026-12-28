#!/usr/bin/env python3
from __future__ import annotations

import datetime as _dt
import hashlib
import json
import os
import re
import subprocess
import sys
import threading
import time
from pathlib import Path

import aw_core

AW = Path(__file__).resolve().with_name("aw.py")
VERSION, PROTOCOL = "1.8.0", "2024-11-05"

def _arg_value(flag):
    for i, arg in enumerate(sys.argv[1:], 1):
        if arg == flag and i + 1 < len(sys.argv):
            return sys.argv[i + 1]
        if arg.startswith(flag + "="):
            return arg.split("=", 1)[1]
    return ""


AGENT = (_arg_value("--agent") or os.getenv("AW_AGENT_ID") or "").strip()
_SUBAGENT = (os.getenv("AW_SUBAGENT") or os.getenv("AW_NO_MSG") or "").strip().lower() in ("1", "true", "yes", "on")
NOTIFY = ("--no-notify" not in sys.argv and not _SUBAGENT
          and os.getenv("AW_MCP_NOTIFY", "").strip().lower() not in ("0", "false", "off", "no"))
WRITE_LOCK, _AGENT_LOCK = threading.Lock(), threading.Lock()
READY, _NOTIFY_STARTED = threading.Event(), threading.Event()
_NOTIFY_SEEN = set()

def log(*args):
    print(*args, file=sys.stderr, flush=True)

def _window_flags():
    return {"creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)} if os.name == "nt" else {}

def run_aw(argv, agent=None, token=None, timeout=180):
    env = dict(os.environ)
    identity = (agent or AGENT or "").strip()
    if identity:
        env["AW_AGENT_ID"] = identity
    if token:
        env["AW_AGENT_TOKEN"] = token
    env.setdefault("AW_AGENT_PID", str(os.getpid()))
    env["AW_FROM_MCP"] = "1"
    if (os.getenv("AW_SESSION_ID") or "").strip():
        env["AW_SESSION_ID"] = os.environ["AW_SESSION_ID"]
        env.setdefault("AW_SESSION_SOURCE", os.getenv("AW_SESSION_SOURCE") or "AW_SESSION_ID")
    else:
        for key in ("PI_SESSION_ID", "DSH_SESSION_ID", "CLAUDE_SESSION_ID", "ANTIGRAVITY_CONVERSATION_ID"):
            if value := os.getenv(key, "").strip():
                env.update(AW_SESSION_ID=value, AW_SESSION_SOURCE=key)
                break
        else:
            env.update(AW_SESSION_ID=f"proc-{os.getpid()}", AW_SESSION_SOURCE="mcp")
    return aw_core.run_process([sys.executable, str(AW), *argv], text=True, encoding="utf-8",
                               errors="replace", env=env, timeout=timeout, cwd=os.getcwd(), **_window_flags())


STR, BOOL, INT = ({"type": t} for t in ("string", "boolean", "integer"))
TYPES = {"?": BOOL, "#": INT}
MESSAGE_TYPE = dict(STR, enum="fyi question blocker handoff contract-change contract-ack decision".split())
COMMON = {k: dict(STR, description=d) for k, d in (
    ("agent_id", "Identity if no AW_AGENT_ID"), ("token", "Registration token"),
    ("session", "Pass --session without mapping writes"), ("repo", "Repo root; defaults to cwd"),
)}
SPECIAL = {
    "lease": dict(STR, description="Planner lease ID (required in team mode)"),
    "expect": dict(STR, enum=["none", "ack", "reply"]),
    "timeout": dict(INT, minimum=1, maximum=120),
}
TOOLS, COMMANDS = [], {}

def _tool(name, desc, fields="", *, tail=None, options=None, **overrides):
    """Register fields (! required, ? bool, # int, + stringify) and CLI :field slots."""
    props, required, flags = COMMON.copy(), [], []
    for field in fields.split():
        key = field.lstrip("!?#+")
        if field.startswith("!"):
            required.append(key)
            field = field[1:]
        else:
            flags.append("+" + key if field[0] == "#" else field)
        props[key] = overrides.get(key, SPECIAL.get(key, TYPES.get(field[0], STR)))
    TOOLS.append(dict(name=name, description=desc, inputSchema=dict(
        type="object", properties=props, required=required, additionalProperties=False)))
    command = "next-req" if name == "next_req" else name.replace("_", " ", 1)
    args = (tail.split() if tail is not None else [":" + key for key in required])
    COMMANDS[name] = command.split() + args, flags if options is None else options.split()

_tool("agent_roster", "List roster and sessions", tail="--json")
_tool("agent_register", "Register in BA/plan/agents.json", "!name role host")
_tool("agent_activate", "Activate agent", "!name")
_tool("agent_deactivate", "Deactivate agent and stop delivery", "!name")
_tool("agent_publish", "Push roster to demand", "message")
_tool("agent_exit", "Set offline and unbind", "?force ?keep_binding")
_tool("next_req", "Get or reserve next REQ", "?reserve")
_tool("lease_request", "BA requests a lease", "!req #ttl +branch +note")
_tool("lease_grant", "Grant earliest pending lease", "!req +to #ttl +branch +note",
     to=dict(STR, description="BA; defaults to earliest request"))
_tool("lease_renew", "Owner/Planner renew lease", "!req #ttl")
_tool("lease_release", "Owner/Planner release lease", "!req ?force +note")
_tool("lease_list", "List leases; all includes history", "?json ?all ?no_fetch")
_tool("claim_next", "Claim queue head; check WIP and inbox", "?ignore_unread ?ignore_pending +lease", ignore_unread=dict(BOOL, description="Ignore unread"),
     ignore_pending=dict(BOOL, description="Ignore pending replies"))
_tool("claim_take", "Claim REQ (WIP=1)", "!req ?ignore_pending +lease")
_tool("claim_adopt", "Claim branch and create worktree", "!req +branch +lease")
_tool("claim_release", "Release claim; optionally remove worktree", "!req ?remove_worktree ?force")
_tool("claim_list", "List claims")
_tool("msg_send", "Send via inbox, bus, optional MQTT",
     "!to !body type cc subject ref contract version deadline thread priority expect reply_by ?force",
      tail="--to :to --body :body", options="type +cc +subject +ref +contract +version +deadline +thread +priority +reply_by expect ?force",
     to=dict(STR, description="Comma-separated agent_id / all / role:ba"), type=MESSAGE_TYPE,
     force=dict(BOOL, description="Skip recipient registration check"))
_tool("msg_report", "Report user intent (team: user-delegate only) or broadcast", "!body subject type ref", tail="--body :body", type=MESSAGE_TYPE)
_tool("msg_inbox", "Read unread messages", "?all #limit ?full ?no_advance ?json", options="?all ?full ?no_advance ?json +limit")
_tool("msg_wait", "Wait up to 120s without consuming",
     "#timeout #interval thread contract type sender ?consume ?json",
      tail="--timeout :timeout --json", options="+interval +thread +contract +type +sender ?consume")
_tool("msg_ack", "Ack contract change", "!id ?reject note", tail=":id")
_tool("msg_list", "List bus and inbox messages", "?all #limit ?json", options="?all +limit --json")
_tool("msg_pending", "List outstanding ack/reply", "#overdue", tail="--json",
     overdue=dict(INT, description="Older than N hours"))
_tool("msg_reply", "Reply; preserve recipient and thread", "!id !body type", tail=":id --body :body")
_tool("contract_check", "Check pins, consumers and pending acks", "?strict ?no_fetch ?json")
_tool("verify", "Verify workspace", "?strict ?json")
_tool("doctor", "Inspect workspace")
_tool("stats", "WIP, queue age, median ack", tail="--json")
_tool("audit", "Audit topology, worktrees and sessions", "#stale_minutes")

def build_argv(name: str, args: dict) -> list[str]:
    if not isinstance(name, str) or name not in COMMANDS:
        raise ValueError("unknown tool: %s" % name)
    words, options = COMMANDS[name]
    a = args or {}
    argv = [str(min(120, max(1, int(a.get("timeout", 120))))) if w == ":timeout"
            else a[w[1:]] if w.startswith(":") else w for w in words]
    for option in options:
        if option.startswith("--"):
            argv.append(option)
            continue
        key = option.lstrip("?+")
        value = a.get(key)
        if key == "reply_by" and not value:
            value = a.get("replyBy")
        if value:
            argv.append("--" + key.replace("_", "-"))
            if option[0] != "?":
                argv.append(str(value) if option[0] == "+" else value)
    return argv

def _repo_root():
    try:
        out = subprocess.run(["git", "rev-parse", "--path-format=absolute", "--git-common-dir"],
                             cwd=os.getcwd(), capture_output=True, text=True, encoding="utf-8",
                             errors="replace", **_window_flags()).stdout.strip()
        if os.name == "nt" and (m := re.match(r"^/([A-Za-z])/(.*)$", out)):
            out = f"{m[1].upper()}:/{m[2]}"
        return Path(out).resolve().parent if out else None
    except Exception:
        return None

def _json(path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}

def _roster_entry(agent):
    root = _repo_root()
    if root:
        for entry in _json(root / "BA/plan/agents.json").get("agents") or []:
            if entry.get("id") == agent:
                return entry

def _wake_path(agent):
    if env := os.getenv("AW_WAKE_DIR", "").strip():
        return Path(env).expanduser().resolve() / f"{agent}.json"
    if root := _repo_root():
        return root / ".aw/wake" / f"{agent}.json"

def _wake_ids(path):
    return {str(m.get("id")) for m in _json(path).get("messages") or [] if m.get("id")}

def _seed_notify(agent):
    path = _wake_path(agent)
    if path and path.exists():
        _NOTIFY_SEEN.update(_wake_ids(path))

def _bind_agent(identity):
    global AGENT
    if not identity:
        return
    with _AGENT_LOCK:
        if not AGENT:
            AGENT = identity
            log(f"notify: 身份绑定 {identity}")
        elif AGENT != identity:
            log(f"notify: 本进程已绑定 {AGENT}，忽略 {identity}")
            return
        if not NOTIFY or _NOTIFY_STARTED.is_set():
            return
        _seed_notify(AGENT)
        _NOTIFY_STARTED.set()
    threading.Thread(target=notify_loop, daemon=True).start()

def notify_loop():
    if not NOTIFY:
        return
    if not AGENT:
        log("notify: 没有身份（env AW_AGENT_ID / --agent / 首次调用 agent_id 均未提供），通知已禁用")
        return
    path = _wake_path(AGENT)
    repo = str(path.parent.parent.parent) if path and path.parent.name == "wake" and path.parent.parent.name == ".aw" else ""
    seen = set(_NOTIFY_SEEN)
    if not READY.wait(timeout=30):
        log("notify: 等待 initialize 超时，通知未启动")
        return
    log(f"notify: watching {path}")
    while True:
        if path is None:
            path = _wake_path(AGENT)
        if path and path.exists():
            for m in _json(path).get("messages") or []:
                mid = str(m.get("id") or "")
                if not mid or mid in seen:
                    continue
                seen.add(mid)
                notify_message({"agent": m.get("agent") or AGENT, "repo": repo, "id": mid,
                                "from": m.get("from", ""), "type": m.get("type", ""), "subject": m.get("subject", ""),
                                "expect": m.get("expect", "none"), "at": m.get("at", "")})
            if len(seen) > 1000:
                seen = set(list(seen)[-500:])
        time.sleep(2)

def _session_map_agent(session_id):
    if root := _repo_root():
        key = hashlib.sha256(session_id.encode("utf-8")).hexdigest()[:16]
        return str(_json(root / ".aw/sessions/by-session" / f"{key}.json").get("agent_id") or "").strip()
    return ""

def _content(text, error=True):
    return {"content": [{"type": "text", "text": text}], "isError": error}

_LEASE_GRANT_LINE = re.compile(
    r"^LEASED (L-\d{4}-[0-9a-f]{6}) (REQ-[A-Z0-9]+(?:-[A-Z0-9]+)*) -> (\S+) expires=(\S+) fence=(\d+)$")

def _lease_grant_problem(stdout: str, args: dict) -> str:
    """Require a single clean structured LEASED line (warnings must go to stderr)."""
    lines = [line for line in (stdout or "").splitlines() if line.strip()]
    if len(lines) != 1:
        return "lease_grant stdout 不是单行结构化结果"
    match = _LEASE_GRANT_LINE.fullmatch(lines[0].strip())
    if not match:
        return "lease_grant 缺少有效 LEASED/lease_id 结果"
    expected_req = str((args or {}).get("req") or "").strip().upper()
    if not expected_req:
        return "lease_grant 缺少 REQ 参数"
    if match.group(2) != expected_req:
        return "lease_grant REQ 不匹配: %s != %s" % (match.group(2), expected_req)
    expected_to = str((args or {}).get("to") or "").strip()
    if not match.group(3).strip():
        return "lease_grant 缺少签发对象 agent"
    if expected_to and match.group(3) != expected_to:
        return "lease_grant 目标不匹配: %s != %s" % (match.group(3), expected_to)
    fence_raw = match.group(5)
    try:
        fence = int(fence_raw)
    except (TypeError, ValueError):
        fence = 0
    if fence < 1:
        return "lease_grant fence 无效（要求正整数）: %s" % fence_raw
    expires_raw = match.group(4)
    try:
        expires = _dt.datetime.fromisoformat(expires_raw.replace("Z", "+00:00"))
        expires_ts = expires.timestamp()
    except (TypeError, ValueError, OverflowError, OSError):
        return "lease_grant expires 无效: %s" % expires_raw
    if expires_ts <= time.time():
        return "lease_grant expires 已过期: %s" % expires_raw
    return ""

def call_tool(name, args):
    session = str(args.get("session") or "").strip()
    explicit = str(args.get("agent_id") or "").strip()
    identity = explicit or (session and _session_map_agent(session)) or AGENT
    if not identity:
        return _content("MISSING_AGENT_ID\n没有 agent 身份。二选一：\n"
                        "  1) 每次调用带参数 agent_id（桌面端推荐）\n"
                        "  2) 启动环境设置 AW_AGENT_ID=pcA-ba-1")
    _bind_agent(identity)
    digest = (_roster_entry(identity) or {}).get("token_hash")
    token = str(args.get("token") or "").strip() or os.getenv("AW_AGENT_TOKEN", "").strip()
    if digest and (not token or hashlib.sha256(token.encode("utf-8")).hexdigest() != digest):
        return _content("BAD_TOKEN\n该 agent 已启用令牌校验。请带上注册时打印的 token，或设置 AW_AGENT_TOKEN。")
    try:
        argv = build_argv(name, args)
        repo = str(args.get("repo") or "").strip()
        prefix = ["--repo", repo] if repo else []
        prefix += ["--agent", identity]
        if session:
            prefix += ["--session", session]
    except (KeyError, ValueError) as exc:
        return _content(f"参数错误: {exc}")
    try:
        proc = run_aw([*prefix, *argv], agent=identity, token=token)
    except subprocess.TimeoutExpired:
        return _content(f"命令超时: {name}")
    ok = proc.returncode == 0
    payload = dict(ok=ok, exit_code=proc.returncode, stdout=proc.stdout.strip(),
                   stderr=proc.stderr.strip(), agent=identity)
    if ok and name == "lease_grant":
        problem = _lease_grant_problem(proc.stdout, args or {})
        if problem:
            ok = False
            payload["ok"] = False
            payload["validation_error"] = problem
    return _content(json.dumps(payload, ensure_ascii=False), not ok)

def _write(obj):
    line = json.dumps(obj, ensure_ascii=False) + "\n"
    with WRITE_LOCK:
        print(line, end="", flush=True)

def reply(msg_id, result=None, error=None):
    key, value = ("result", result) if error is None else ("error", error)
    _write({"jsonrpc": "2.0", "id": msg_id, key: value})

def notify_message(data):
    _write(dict(jsonrpc="2.0", method="notifications/message", params=dict(level="info", logger="aw", data=data)))

def handle(msg):
    method, mid, params = msg.get("method"), msg.get("id"), msg.get("params") or {}
    if method == "initialize":
        reply(mid, dict(protocolVersion=params.get("protocolVersion") or PROTOCOL,
                        capabilities={"tools": {}, "logging": {}}, serverInfo=dict(name="aw-mcp", version=VERSION)))
        READY.set()
    elif method == "notifications/initialized":
        READY.set()
    elif method == "ping":
        reply(mid, {})
    elif method == "tools/list":
        reply(mid, {"tools": TOOLS})
    elif method == "tools/call":
        reply(mid, call_tool(params.get("name"), params.get("arguments") or {}))
    elif method != "notifications/cancelled" and mid is not None:
        reply(mid, error=dict(code=-32601, message=f"method not found: {method}"))

def main():
    for stream in (sys.stdin, sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
    log(f"aw-mcp {VERSION} starting; agent={AGENT or '(missing)'} pid={os.getpid()} notify={NOTIFY}")
    if NOTIFY and AGENT:
        _bind_agent(AGENT)
    elif NOTIFY:
        log("notify: 未绑定身份，等首次 tools/call 的 agent_id 后再启动")
    for line in sys.stdin:
        try:
            msg = json.loads(line.strip())
        except json.JSONDecodeError:
            continue
        if "id" not in msg:
            continue
        try:
            handle(msg)
        except Exception as exc:
            log("error:", exc)
            reply(msg.get("id"), error=dict(code=-32603, message=str(exc)))
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
