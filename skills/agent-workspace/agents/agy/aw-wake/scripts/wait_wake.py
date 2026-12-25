#!/usr/bin/env python3
"""One-shot blocking waiter for .aw/wake/<agent>.json (for agy CLI background tasks)."""

from __future__ import annotations

import argparse
import os
import pathlib
import signal
import sys
import time

SCRIPT_DIR = pathlib.Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

import aw_wake_core as core  # noqa: E402

_STOPPING = False


def _handle_signal(signum: int, _frame: object) -> None:
    global _STOPPING
    _STOPPING = True
    core.note(f"wait-signal sig={signum} pid={os.getpid()}")


def _stop_pid(pid: int, wait_s: float = 2.0) -> None:
    if pid <= 0 or pid == os.getpid() or not core.pid_alive(pid):
        return
    try:
        os.kill(pid, signal.SIGTERM)
        deadline = time.monotonic() + wait_s
        while time.monotonic() < deadline and core.pid_alive(pid):
            time.sleep(0.05)
    except OSError as exc:
        core.note(f"wait-stop-error pid={pid} err={exc!r}")


def _write_pid_file(pid_file: pathlib.Path, pid: int) -> None:
    pid_file.parent.mkdir(parents=True, exist_ok=True)
    tmp = pid_file.with_name(f".{pid_file.name}.{pid}.tmp")
    tmp.write_text(f"{pid}\n", encoding="utf-8")
    os.replace(tmp, pid_file)


def _release_waiter_pid(pid_file: pathlib.Path | None) -> None:
    if pid_file is None:
        return
    try:
        if core.read_pid(pid_file) == os.getpid():
            pid_file.unlink(missing_ok=True)
    except OSError:
        pass


def _print_status(root: pathlib.Path | None, agent: str, conv_id: str) -> int:
    print(f"root          : {root or '-'}")
    print(f"agent         : {agent or '-'}")
    print(f"session       : {conv_id or '-'}")
    print(f"log           : {core.log_path()}")
    disabled, reason = core.is_disabled()
    print(f"disabled      : {disabled}" + (f" ({reason})" if reason else ""))
    print(f"is_subagent   : {core.is_subagent(conv_id)}")
    if root:
        watcher = core.watcher_status(root)
        wstate = "stopped"
        if watcher["running"] and watcher["stale"]:
            wstate = "stale"
        elif watcher["running"]:
            wstate = "running"
        elif watcher["exists"]:
            wstate = "dead"
        print(
            f"watcher       : {wstate} (pid={watcher['pid'] or '-'}, "
            f"transport={watcher['transport'] or '-'}, age={watcher['age_seconds']}s)"
        )
    if root and agent:
        ok, route_err, warnings = core.validate_route(root, agent, conv_id)
        route_str = "ok" if ok else f"error:{route_err}"
        if warnings:
            route_str += f" ({'; '.join(warnings)})"
        wpath = core.wake_path(root, agent)
        spath = core.seen_path(root, agent)
        state = core.load_state(root, agent)
        standby = core.get_standby(root, agent)
        pid, alive = core.waiter_alive(root, agent)
        print(f"mode          : {'single' if core.is_single(root) else 'workspace'}")
        print(f"route         : {route_str}")
        print(f"wake_file     : {wpath} (exists={wpath.exists()})")
        print(f"seen_file     : {spath} (seen={len(state['seen'])}, pending={len(state['pending'])})")
        print(f"read_count    : {len(core.read_ids(root, agent))}")
        print(f"standby       : {bool(standby.get('enabled'))} (conv={standby.get('conversation_id') or '-'})")
        print(f"waiter_pid    : {pid or '-'} (alive={alive})")
        print(f"mismatch      : {core.session_mismatch(root, agent, conv_id)}")
    lpath = core.log_path()
    print("--- recent log ---")
    if lpath.exists():
        try:
            lines = lpath.read_text(encoding="utf-8", errors="replace").splitlines()
            for line in lines[-20:]:
                print(line)
        except OSError as exc:
            print(f"(failed to read log: {exc})")
    else:
        print("(no log file yet)")
    return 0


def _cmd_check(root: pathlib.Path, agent: str, conv_id: str) -> int:
    ok, route_err, warnings = core.validate_route(root, agent, conv_id)
    if not ok:
        print(f"route-error: {route_err} (agent={agent} root={root} session={conv_id or '-'})", file=sys.stderr)
        return 1
    msgs, env_err = core.read_wake_envelope(root, agent)
    if env_err:
        print(f"envelope-error: {env_err}", file=sys.stderr)
        return 1
    watcher = core.watcher_status(root)
    warn_suffix = f" warnings={len(warnings)}" if warnings else ""
    print(
        f"route-ok agent={agent} root={root} wake-file-ids={len(msgs)} "
        f"watcher_running={watcher['running']} watcher_stale={watcher['stale']}{warn_suffix}"
    )
    for w in warnings:
        print(f"warning: {w}", file=sys.stderr)
    return 0


def _cmd_standby_off(root: pathlib.Path, agent: str, conv_id: str) -> int:
    core.set_standby(root, agent, conv_id, enabled=False)
    pid, alive = core.waiter_alive(root, agent)
    if alive:
        _stop_pid(pid)
        core.note(f"standby-off stopped-waiter agent={agent} pid={pid} root={root}")
    else:
        core.note(f"standby-off agent={agent} root={root}")
    print(f"AW_WAKE_STANDBY_OFF agent={agent} root={root}")
    return 0


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Wait once for new .aw/wake/<agent>.json messages.")
    parser.add_argument("--root", default="", help="Workspace repository root containing .aw/")
    parser.add_argument("--agent", default="", help="Agent ID (defaults to AW_AGENT_ID or by-session map)")
    parser.add_argument("--session", default="", help="Session/conversation ID (defaults to ANTIGRAVITY_CONVERSATION_ID)")
    parser.add_argument("--poll", type=float, default=1.5, help="Poll interval in seconds (default: 1.5)")
    parser.add_argument("--timeout", type=float, default=0.0, help="Optional timeout in seconds (0 = no timeout)")
    parser.add_argument("--debounce", type=float, default=0.6, help="Micro-batch debounce window in seconds (default: 0.6)")
    parser.add_argument("--include-existing", action="store_true", help="Include existing wake IDs on initial seed")
    parser.add_argument("--no-standby", action="store_true", help="Do not mark session standby for Stop auto re-arm")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--status", action="store_true", help="Print status and recent logs, then exit")
    mode.add_argument("--check", action="store_true", help="Validate route/watcher/envelope without mutating state")
    mode.add_argument("--once", action="store_true", help="Process one snapshot and exit")
    mode.add_argument("--seed-only", action="store_true", help="Seed seen baseline from current wake file and exit")
    mode.add_argument("--standby-off", action="store_true", help="Disable standby flag and stop any live waiter")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    conv_id = core.effective_session(args.session)
    root = core.find_root([os.getcwd()], explicit_root=args.root or None)
    agent = (
        core.resolve_agent(root, conv_id, explicit_agent=args.agent or None)
        if root
        else (args.agent or os.environ.get("AW_AGENT_ID") or "").strip()
    )

    if args.status:
        return _print_status(root, agent, conv_id)

    if root is None:
        print("AW_WAKE_ERROR: could not find .aw workspace root (pass --root or set AW_REPO_ROOT)", file=sys.stderr)
        return 2

    if not agent:
        print("AW_WAKE_ERROR: missing agent id (pass --agent or set AW_AGENT_ID)", file=sys.stderr)
        return 2

    if args.standby_off:
        return _cmd_standby_off(root, agent, conv_id)

    if args.check:
        return _cmd_check(root, agent, conv_id)

    disabled, reason = core.is_disabled()
    if disabled:
        print(f"AW_WAKE_DISABLED ({reason})", file=sys.stderr)
        core.note(f"wait skip disabled={reason} agent={agent or '-'}")
        return 0

    if core.is_subagent(conv_id):
        print("AW_WAKE_SKIP_SUBAGENT", file=sys.stderr)
        core.note(f"wait skip not-main agent={agent or '-'} session={conv_id or '-'}")
        return 0

    ok, route_err, _ = core.validate_route(root, agent, conv_id)
    if not ok:
        print(f"AW_WAKE_ROUTE_ERROR: {route_err} agent={agent} session={conv_id or '-'}", file=sys.stderr)
        core.note(f"wait skip route-error={route_err} agent={agent} root={root} session={conv_id or '-'}")
        return 1

    core.ensure_seeded(root, agent, include_existing=args.include_existing)
    if args.seed_only:
        print(f"AW_WAKE_SEEDED agent={agent} root={root}")
        return 0

    if args.once:
        messages = core.stage_new_messages(root, agent)
        if not messages:
            print("idle", flush=True)
            return 0
        ids_list = [str(m.get("id") or "") for m in messages]
        ok, route_err, _ = core.validate_route(root, agent, conv_id)
        if not ok:
            print(f"AW_WAKE_ROUTE_ERROR: {route_err}", file=sys.stderr)
            return 1
        print(core.format_wake_text(agent, root, messages, source_label="local", include_rearm_hint=False), flush=True)
        core.commit_pending_messages(root, agent, ids_list)
        core.note(f"wait-once-hit agent={agent} ids={','.join(ids_list)} root={root} session={conv_id or '-'}")
        return 0

    signal.signal(signal.SIGTERM, _handle_signal)
    signal.signal(signal.SIGINT, _handle_signal)

    poll_s = max(0.1, float(args.poll))
    timeout_s = max(0.0, float(args.timeout))
    debounce_s = max(0.0, float(args.debounce))
    deadline = (time.monotonic() + timeout_s) if timeout_s > 0 else None

    old_pid, old_alive = core.waiter_alive(root, agent)
    if old_alive and old_pid != os.getpid():
        core.note(f"wait-replace agent={agent} old_pid={old_pid} new_pid={os.getpid()}")
        _stop_pid(old_pid)

    lock_path = core.waiter_lock_path(root, agent)
    pid_file = core.waiter_pid_path(root, agent)
    try:
        with core.FileLock(lock_path, timeout=2.5):
            _write_pid_file(pid_file, os.getpid())
            try:
                if not args.no_standby:
                    core.set_standby(root, agent, conv_id, enabled=True)
                core.note(
                    f"wait-start agent={agent} root={root} pid={os.getpid()} poll={poll_s} "
                    f"timeout={timeout_s} debounce={debounce_s} standby={not args.no_standby} session={conv_id or '-'}"
                )
                while not _STOPPING:
                    ok, route_err, _ = core.validate_route(root, agent, conv_id)
                    if not ok:
                        print(f"AW_WAKE_ROUTE_ERROR: {route_err} agent={agent} session={conv_id or '-'}", flush=True)
                        core.note(f"wait-exit route-error={route_err} agent={agent} root={root} session={conv_id or '-'}")
                        return 0
                    messages = core.stage_new_messages(root, agent)
                    if messages:
                        if debounce_s > 0 and not _STOPPING:
                            time.sleep(debounce_s)
                            if _STOPPING:
                                core.note(f"wait-stopped-before-commit agent={agent} root={root} pid={os.getpid()}")
                                return 0
                            messages = core.stage_new_messages(root, agent)
                        ok, route_err, _ = core.validate_route(root, agent, conv_id)
                        if not ok:
                            print(f"AW_WAKE_ROUTE_ERROR: {route_err} agent={agent} session={conv_id or '-'}", flush=True)
                            core.note(f"wait-exit route-error={route_err} agent={agent} root={root} session={conv_id or '-'}")
                            return 0
                        if _STOPPING:
                            core.note(f"wait-stopped-before-commit agent={agent} root={root} pid={os.getpid()}")
                            return 0
                        ids_list = [str(m.get("id") or "") for m in messages]
                        ids = ",".join(ids_list)
                        print(
                            core.format_wake_text(
                                agent,
                                root,
                                messages,
                                source_label="local",
                                include_rearm_hint=(not args.no_standby),
                            ),
                            flush=True,
                        )
                        core.commit_pending_messages(root, agent, ids_list)
                        core.note(f"wait-hit agent={agent} ids={ids} root={root} pid={os.getpid()} session={conv_id or '-'}")
                        return 0
                    if deadline is not None and time.monotonic() >= deadline:
                        print("AW_WAKE_TIMEOUT", flush=True)
                        core.note(f"wait-timeout agent={agent} root={root} pid={os.getpid()}")
                        return 0
                    time.sleep(poll_s)
                core.note(f"wait-stopped agent={agent} root={root} pid={os.getpid()}")
                return 0
            finally:
                _release_waiter_pid(pid_file)
    except TimeoutError as exc:
        print(f"AW_WAKE_LOCK_TIMEOUT: {exc}", file=sys.stderr)
        core.note(f"wait-lock-timeout agent={agent} root={root} err={exc!r}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
