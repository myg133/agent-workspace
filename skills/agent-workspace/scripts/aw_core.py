#!/usr/bin/env python3
"""aw_core：workspace / single 共用的底层件（错误、锁、进程、git、MQTT、lint）。"""

from __future__ import annotations

import datetime as _dt
import hashlib
import json
import locale
import os
import re
import secrets
import signal
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from urllib.parse import urlparse

sys.path.insert(0, str(Path(__file__).resolve().parent))
from aw_comments import check as check_comments, report as report_comments

SKILL_DIR = Path(__file__).resolve().parent.parent
VENDOR_DIR = SKILL_DIR / "vendor"
STATE_DIR = ".aw"
REQ_RE = re.compile(r"^REQ-[A-Z0-9]+(?:-[A-Z0-9]+)*$")
REQ_FORMAT_HINT = "REQ 格式应为 REQ-001 / REQ-ONT-C1"


class AwError(RuntimeError):
    def __init__(self, message: str, code: int = 1):
        super().__init__(message)
        self.code = code


class FileLock:
    """跨进程排他锁；Windows msvcrt、POSIX fcntl，进程退出自动释放。"""

    def __init__(self, path: Path, timeout: float = 10.0):
        self.path, self.timeout, self.fd = path, timeout, None

    def __enter__(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.fd = os.open(str(self.path), os.O_RDWR | os.O_CREAT, 0o644)
        deadline = time.time() + self.timeout
        while True:
            try:
                if os.name == "nt":
                    import msvcrt
                    msvcrt.locking(self.fd, msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(self.fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                return self
            except OSError:
                if time.time() >= deadline:
                    os.close(self.fd)
                    self.fd = None
                    raise TimeoutError("等待锁超时: %s" % self.path)
                time.sleep(0.05)

    def __exit__(self, *exc):
        if self.fd is None:
            return
        try:
            if os.name == "nt":
                import msvcrt
                os.lseek(self.fd, 0, os.SEEK_SET)
                msvcrt.locking(self.fd, msvcrt.LK_UNLCK, 1)
            else:
                import fcntl
                fcntl.flock(self.fd, fcntl.LOCK_UN)
        finally:
            os.close(self.fd)
            self.fd = None


def win_no_window() -> dict:
    return {"creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)} if os.name == "nt" else {}


def subagent_session() -> bool:
    path = (os.environ.get("PI_SESSION_FILE") or "").strip()
    if bool(path) and Path(path).parent.suffix == ".jsonl":
        return True
    root_id = (os.environ.get("ANTIGRAVITY_ROOT_CONVERSATION_ID") or "").strip()
    conv_id = (os.environ.get("ANTIGRAVITY_CONVERSATION_ID") or "").strip()
    return bool(root_id and conv_id and root_id != conv_id)


def is_subagent() -> bool:
    value = (os.environ.get("AW_SUBAGENT") or os.environ.get("AW_NO_MSG") or "").strip().lower()
    return value in ("1", "true", "yes", "on") or subagent_session()


def reject_subagent(action: str, error_cls=AwError, code: int = 1) -> None:
    if is_subagent():
        raise error_cls(
            "SUBAGENT_NO_%s: 子 Agent 不接消息、不 watch、不 claim；只执行任务卡，结果交回父会话"
            % action.upper(), code)


def init_console() -> None:
    if os.name == "nt":
        try:
            import ctypes
            k = ctypes.windll.kernel32
            k.SetConsoleOutputCP(65001)
            k.SetConsoleCP(65001)
        except Exception:
            pass
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass


def now() -> str:
    return _dt.datetime.now().astimezone().isoformat(timespec="seconds")


def read_json(path: Path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def write_json(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name("%s.%d.%s.tmp" % (path.name, os.getpid(), secrets.token_hex(2)))
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8", newline="\n")
    for attempt in range(20):
        try:
            os.replace(tmp, path)
            return
        except PermissionError:
            if os.name != "nt" or attempt == 19:
                tmp.unlink(missing_ok=True)
                raise
            time.sleep(0.05 * (attempt + 1))


def kill_process_tree(proc: subprocess.Popen, own_group: bool = False) -> None:
    if proc.poll() is None and os.name == "nt":
        try:
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(proc.pid)],
                           capture_output=True, timeout=5, **win_no_window())
        except (OSError, subprocess.SubprocessError):
            pass
    elif proc.poll() is None and own_group:
        try:
            os.killpg(os.getpgid(proc.pid), getattr(signal, "SIGKILL", signal.SIGTERM))
        except OSError:
            pass
    if proc.poll() is None:
        try:
            proc.kill()
        except OSError:
            pass


def run_process(cmd, *, cwd: Path | str | None = None, env=None, input=None,
                timeout: float | None = None, text: bool = False,
                encoding: str | None = None, errors: str | None = None, **extra):
    """输出走临时文件，超时杀整棵进程树；避免孙进程持有管道导致父进程等 EOF。"""
    out_file, err_file, in_file = tempfile.TemporaryFile(), tempfile.TemporaryFile(), None
    try:
        if input is not None:
            in_file = tempfile.TemporaryFile()
            charset = encoding or locale.getpreferredencoding(False)
            in_file.write(input.encode(charset, errors or "strict") if isinstance(input, str) else input)
            in_file.seek(0)
        kwargs = {"cwd": str(cwd) if cwd else None, "env": env, "stdout": out_file, "stderr": err_file}
        if in_file is not None:
            kwargs["stdin"] = in_file
        if timeout is not None and os.name != "nt" and "start_new_session" not in extra:
            extra = {**extra, "start_new_session": True}
        kwargs.update(extra)
        proc = subprocess.Popen(cmd, **kwargs)
        try:
            proc.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            kill_process_tree(proc, own_group=bool(extra.get("start_new_session")))
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                try:
                    proc.kill()
                except OSError:
                    pass
            raise
        out_file.seek(0)
        err_file.seek(0)
        out, err = out_file.read(), err_file.read()
        if text or encoding or errors:
            charset, codec_errors = encoding or locale.getpreferredencoding(False), errors or "strict"
            out, err = out.decode(charset, codec_errors), err.decode(charset, codec_errors)
        return subprocess.CompletedProcess(cmd, proc.returncode, out, err)
    finally:
        for stream in (in_file, out_file, err_file):
            if stream is not None:
                try:
                    stream.close()
                except OSError:
                    pass


def git(*args: str, cwd: Path | str | None = None, check: bool = True,
        timeout: float | None = None, error_cls=AwError):
    cmd = ["git", "-c", "core.quotepath=false", *args]
    try:
        proc = run_process(cmd, cwd=cwd, timeout=timeout, text=True,
                           encoding="utf-8", errors="replace", **win_no_window())
    except subprocess.TimeoutExpired:
        raise error_cls("git %s 超时（%ss）" % (" ".join(args), timeout))
    if check and proc.returncode != 0:
        raise error_cls("git %s 失败 (code %s)\n%s" % (" ".join(args), proc.returncode, proc.stderr.strip()))
    return proc


def normalize_remote(url: str) -> str:
    text = (url or "").strip()
    if not text or text.startswith(("file://", "/")) or re.match(r"^[A-Za-z]:[\\/]", text):
        return ""
    scheme, port, path = "", None, ""
    if "://" in text:
        try:
            p = urlparse(text)
            scheme, host, path = (p.scheme or "").lower(), (p.hostname or "").lower(), p.path or ""
            try:
                port = p.port
            except ValueError:
                port = None
        except ValueError:
            return ""
    else:
        m = re.match(r"^(?:[^@/]+@)?([^:/]+):(.+)$", text)
        if not m:
            return ""
        host, path = m.group(1).lower(), m.group(2)
    if port and not (scheme == "https" and port == 443) and not (scheme == "http" and port == 80) \
            and not (scheme in ("ssh", "git+ssh") and port == 22):
        host = "%s:%d" % (host, port)
    path = path.strip("/")
    if path.endswith(".git"):
        path = path[:-4]
    return host + "/" + path if host and path else ""


def project_identity(root: Path, error_cls=AwError, code: int = 1) -> dict:
    remotes = git("remote", cwd=root, check=False, error_cls=error_cls).stdout.split()
    name = "origin" if "origin" in remotes else (remotes[0] if remotes else "")
    if name:
        url = git("remote", "get-url", name, cwd=root, check=False, error_cls=error_cls).stdout.strip()
        alias = normalize_remote(url)
        if alias:
            return {"project_id": "p-" + hashlib.sha256(alias.encode()).hexdigest()[:12],
                    "project_alias": alias, "project_source": "git:%s" % name}
    shas = [x.strip() for x in git("rev-list", "--max-parents=0", "HEAD", cwd=root,
                                   check=False, error_cls=error_cls).stdout.splitlines() if x.strip()]
    if not shas:
        raise error_cls("无法从 remote 或根 commit 推导 project_id: %s" % root, code)
    alias = "root:" + sorted(shas)[0]
    return {"project_id": "p-" + hashlib.sha256(alias.encode()).hexdigest()[:12],
            "project_alias": alias, "project_source": "git:root-commit"}


def session_index_path(root: Path, session_id: str) -> Path:
    key = hashlib.sha256(session_id.encode("utf-8")).hexdigest()[:16]
    return root / STATE_DIR / "sessions" / "by-session" / ("%s.json" % key)


def load_paho():
    if VENDOR_DIR.is_dir() and str(VENDOR_DIR) not in sys.path:
        sys.path.insert(0, str(VENDOR_DIR))
    import paho.mqtt.client as mqtt
    return mqtt


def mqtt_config(cfg: dict) -> dict | None:
    m = cfg.get("mqtt") if isinstance(cfg.get("mqtt"), dict) else {}
    return m if m.get("enabled") and str(m.get("host") or "").strip() else None


def mqtt_topic(cfg: dict, agent: str, suffix: str) -> str:
    m = cfg.get("mqtt") or {}
    return "%s/%s/agent/%s/%s" % (str(m.get("topic_prefix") or "aw/v1").strip("/"),
                                   str(cfg.get("project_id") or ""), agent, suffix)


def mqtt_client(cfg: dict, suffix: str):
    mqtt = load_paho()
    m = cfg.get("mqtt") or {}
    client_id = str(m.get("client_id") or "").strip() or "aw-%s-%s-%s-%d-%s" % (
        str(cfg.get("project_id") or "local"), socket.gethostname(), suffix, os.getpid(), secrets.token_hex(2))
    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=client_id)
    username = str(m.get("username") or "").strip()
    if username:
        client.username_pw_set(username, os.environ.get(str(m.get("password_env") or "AW_MQTT_PASSWORD"), "") or None)
    if m.get("tls", False):
        client.tls_set(ca_certs=str(m.get("ca_file") or "").strip() or None) if m.get("ca_file") else client.tls_set()
    return client


def cmd_path(root: Path, raw: str, label: str = "repo") -> int:
    target = (Path.cwd() / Path(raw).expanduser()).resolve() if not Path(raw).expanduser().is_absolute() \
        else Path(raw).expanduser().resolve()
    try:
        rel = target.relative_to(root.resolve())
    except ValueError:
        print("DENIED outside %s: %s" % (label, target), file=sys.stderr)
        return 1
    if ".git" in rel.parts:
        print("DENIED .git path: %s" % rel, file=sys.stderr)
        return 1
    print("ALLOWED %s" % (rel.as_posix() if str(rel) != "." else "."))
    return 0


def cmd_lint(root: Path, args, fallback_base: Path) -> int:
    root, base = root.resolve(), Path.cwd().resolve()
    try:
        base.relative_to(root)
    except ValueError:
        base = root
    if getattr(args, "staged", False):
        proc = git("rev-parse", "--show-toplevel", cwd=Path.cwd(), check=False)
        if proc.returncode == 0 and proc.stdout.strip():
            candidate = Path(proc.stdout.strip()).resolve()
            try:
                candidate.relative_to(root)
                base = candidate
            except ValueError:
                base = Path(fallback_base).resolve()
    findings, skipped, errors = check_comments(
        root, staged=getattr(args, "staged", False),
        paths=getattr(args, "paths", None) or None, git_root=base)
    return report_comments(findings, skipped, errors, getattr(args, "json", False))
