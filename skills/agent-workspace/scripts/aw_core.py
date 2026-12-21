#!/usr/bin/env python3
"""aw_core: aw_workspace / aw_single 共用的底层件。

只放两套后端行为一致的东西：错误类型、文件锁、控制台、JSON、git、
remote 归一、project identity、MQTT 客户端、注释 lint / 路径守卫。
有语义差异的命令（claim / msg / handoff / init）仍留在各自后端。
"""

from __future__ import annotations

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
    """CLI 顶层统一错误；code 决定进程退出码。"""

    def __init__(self, message: str, code: int = 1):
        super().__init__(message)
        self.code = code


class FileLock:
    """跨进程排他锁：Windows 用 msvcrt，POSIX 用 fcntl，进程退出自动释放。"""

    def __init__(self, path: Path, timeout: float = 10.0):
        self.path = path
        self.timeout = timeout
        self.fd: int | None = None

    def __enter__(self) -> "FileLock":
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

    def __exit__(self, *exc) -> None:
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
    """Windows 下避免 git/python 子进程弹控制台窗口。"""
    if os.name != "nt":
        return {}
    return {"creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)}


def subagent_session() -> bool:
    """omp 把子 agent 的 transcript 放进「父会话文件」同名目录：

        <sessions>/<project>/<ts>_<主会话>.jsonl            ← 主会话
        <sessions>/<project>/<ts>_<主会话>.jsonl/<Name>.jsonl ← 子 agent

    子 agent 的工具进程继承父进程环境，AW_SUBAGENT 不会被注入（同一进程无法
    按会话隔离 env），PI_SESSION_ID 也变成了子会话自己的 id；只有这个路径形状
    能把两者分开。
    """
    path = (os.environ.get("PI_SESSION_FILE") or "").strip()
    if not path:
        return False
    return Path(path).parent.suffix == ".jsonl"


def is_subagent() -> bool:
    value = (os.environ.get("AW_SUBAGENT") or os.environ.get("AW_NO_MSG") or "").strip().lower()
    if value in ("1", "true", "yes", "on"):
        return True
    return subagent_session()


def reject_subagent(action: str, error_cls=AwError, code: int = 1) -> None:
    if is_subagent():
        raise error_cls(
            "SUBAGENT_NO_%s: 子 Agent 不接消息、不 watch、不 claim；"
            "只执行任务卡，结果交回父会话" % action.upper(), code
        )


def init_console() -> None:
    """让 Windows 控制台按 UTF-8 输出中文（cmd.exe 默认 cp936 会乱码）。"""
    if os.name == "nt":
        try:
            import ctypes

            kernel32 = ctypes.windll.kernel32
            kernel32.SetConsoleOutputCP(65001)
            kernel32.SetConsoleCP(65001)
        except Exception:
            pass
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[attr-defined]
        except Exception:
            pass


def now() -> str:
    import datetime as _dt

    return _dt.datetime.now().astimezone().isoformat(timespec="seconds")


def read_json(path: Path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def write_json(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    # 唯一临时名：并发写同一文件时不会互相踩（Windows 上固定 .tmp 会 WinError 32）
    tmp = path.with_name("%s.%d.%s.tmp" % (path.name, os.getpid(), secrets.token_hex(2)))
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8", newline="\n")
    # Windows 上目标文件被其他进程打开时 os.replace 会报 PermissionError（WinError 5/32），
    # 读方关闭后即可替换；短暂重试，避免 watcher 因一次共享冲突退出。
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
    """超时清理：连同子进程一起杀，不能只杀直接子进程。

    git 在 SSH 传输下会派生 ssh；只 kill git 会让 ssh 继续持有 stdout/stderr
    管道，后续排空永远等不到 EOF（watcher 主循环因此永久卡住）。
    """
    if proc.poll() is None:
        if os.name == "nt":
            try:
                subprocess.run(
                    ["taskkill", "/F", "/T", "/PID", str(proc.pid)],
                    capture_output=True, timeout=5, **win_no_window(),
                )
            except (OSError, subprocess.SubprocessError):
                pass
        elif own_group:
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
                encoding: str | None = None, errors: str | None = None,
                **extra) -> subprocess.CompletedProcess:
    """带超时的子进程：输出落临时文件，超时杀整棵进程树。

    不用 stdout=PIPE：git 派生的 ssh 若在 git 被终止后继续存活，会持有管道写端，
    主线程排空管道就永远等不到 EOF（watcher 因此卡死）。临时文件没有这个依赖。
    """
    out_file = tempfile.TemporaryFile()
    err_file = tempfile.TemporaryFile()
    in_file = None
    try:
        if input is not None:
            in_file = tempfile.TemporaryFile()
            charset = encoding or locale.getpreferredencoding(False)
            data = input.encode(charset, errors or "strict") if isinstance(input, str) else input
            in_file.write(data)
            in_file.seek(0)
        kwargs = {
            "cwd": str(cwd) if cwd else None,
            "env": env,
            "stdout": out_file,
            "stderr": err_file,
        }
        if in_file is not None:
            kwargs["stdin"] = in_file
        own_group = False
        if timeout is not None and os.name != "nt" and "start_new_session" not in extra:
            extra = {**extra, "start_new_session": True}
        if extra.get("start_new_session"):
            own_group = True
        kwargs.update(extra)
        proc = subprocess.Popen(cmd, **kwargs)
        try:
            proc.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            kill_process_tree(proc, own_group=own_group)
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
        out = out_file.read()
        err = err_file.read()
        if text or encoding or errors:
            charset = encoding or locale.getpreferredencoding(False)
            codec_errors = errors or "strict"
            out = out.decode(charset, codec_errors)
            err = err.decode(charset, codec_errors)
        return subprocess.CompletedProcess(cmd, proc.returncode, out, err)
    finally:
        for stream in (in_file, out_file, err_file):
            if stream is not None:
                try:
                    stream.close()
                except OSError:
                    pass


def git(*args: str, cwd: Path | str | None = None, check: bool = True,
        timeout: float | None = None, error_cls=AwError) -> subprocess.CompletedProcess:
    # core.quotepath=false：中文/空格文件名按原样输出，避免 "\346\226\207" 这类转义
    cmd = ["git", "-c", "core.quotepath=false", *args]
    try:
        proc = run_process(
            cmd, cwd=cwd, timeout=timeout, text=True,
            encoding="utf-8", errors="replace", **win_no_window(),
        )
    except subprocess.TimeoutExpired:
        raise error_cls("git %s 超时（%ss）" % (" ".join(args), timeout))
    if check and proc.returncode != 0:
        raise error_cls(
            "git %s 失败 (code %s)\n%s" % (" ".join(args), proc.returncode, proc.stderr.strip())
        )
    return proc


def normalize_remote(url: str) -> str:
    """把 git remote 归一成 host/owner/repo；本地路径返回空。"""
    text = (url or "").strip()
    if not text or text.startswith("file://") or text.startswith("/") or re.match(r"^[A-Za-z]:[\\/]", text):
        return ""
    scheme = ""
    port = None
    path = ""
    if "://" in text:
        try:
            parsed = urlparse(text)
        except ValueError:
            return ""
        scheme = (parsed.scheme or "").lower()
        host = (parsed.hostname or "").lower()
        try:
            port = parsed.port
        except ValueError:
            port = None
        path = parsed.path or ""
    else:
        match = re.match(r"^(?:[^@/]+@)?([^:/]+):(.+)$", text)
        if not match:
            return ""
        host = match.group(1).lower()
        path = match.group(2)
    if port and not (scheme == "https" and port == 443) and not (scheme == "http" and port == 80) \
            and not (scheme in ("ssh", "git+ssh") and port == 22):
        host = "%s:%d" % (host, port)
    path = path.strip("/")
    if path.endswith(".git"):
        path = path[:-4]
    if not host or not path:
        return ""
    return host + "/" + path


def project_identity(root: Path, error_cls=AwError, code: int = 1) -> dict:
    import hashlib

    remotes = git("remote", cwd=root, check=False, error_cls=error_cls).stdout.split()
    name = "origin" if "origin" in remotes else (remotes[0] if remotes else "")
    if name:
        url = git("remote", "get-url", name, cwd=root, check=False, error_cls=error_cls).stdout.strip()
        alias = normalize_remote(url)
        if alias:
            return {
                "project_id": "p-" + hashlib.sha256(alias.encode("utf-8")).hexdigest()[:12],
                "project_alias": alias,
                "project_source": "git:%s" % name,
            }
    roots = git("rev-list", "--max-parents=0", "HEAD", cwd=root, check=False, error_cls=error_cls)
    shas = [x.strip() for x in roots.stdout.splitlines() if x.strip()]
    if not shas:
        raise error_cls("无法从 remote 或根 commit 推导 project_id: %s" % root, code)
    root_sha = sorted(shas)[0]
    alias = "root:" + root_sha
    return {
        "project_id": "p-" + hashlib.sha256(alias.encode("utf-8")).hexdigest()[:12],
        "project_alias": alias,
        "project_source": "git:root-commit",
    }


def session_index_path(root: Path, session_id: str) -> Path:
    import hashlib

    key = hashlib.sha256(session_id.encode("utf-8")).hexdigest()[:16]
    return root / STATE_DIR / "sessions" / "by-session" / ("%s.json" % key)


def load_paho():
    if VENDOR_DIR.is_dir() and str(VENDOR_DIR) not in sys.path:
        sys.path.insert(0, str(VENDOR_DIR))
    import paho.mqtt.client as mqtt
    return mqtt


def mqtt_config(cfg: dict) -> dict | None:
    mqtt = cfg.get("mqtt") if isinstance(cfg.get("mqtt"), dict) else {}
    if not mqtt.get("enabled") or not str(mqtt.get("host") or "").strip():
        return None
    return mqtt


def mqtt_topic(cfg: dict, agent: str, suffix: str) -> str:
    mqtt = cfg.get("mqtt") or {}
    prefix = str(mqtt.get("topic_prefix") or "aw/v1").strip("/")
    project = str(cfg.get("project_id") or "")
    return "%s/%s/agent/%s/%s" % (prefix, project, agent, suffix)


def mqtt_client(cfg: dict, suffix: str):
    mqtt = load_paho()
    m = cfg.get("mqtt") or {}
    client_id = str(m.get("client_id") or "").strip()
    if not client_id:
        # 唯一 id：同一台机器上多个 watch / send 进程不能互相顶下线
        client_id = "aw-%s-%s-%s-%d-%s" % (
            str(cfg.get("project_id") or "local"), socket.gethostname(),
            suffix, os.getpid(), secrets.token_hex(2))
    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=client_id)
    username = str(m.get("username") or "").strip()
    password = os.environ.get(str(m.get("password_env") or "AW_MQTT_PASSWORD"), "")
    if username:
        client.username_pw_set(username, password or None)
    if m.get("tls", False):
        ca = str(m.get("ca_file") or "").strip()
        if ca:
            client.tls_set(ca_certs=ca)
        else:
            client.tls_set()
    return client


def cmd_path(root: Path, raw: str, label: str = "repo") -> int:
    target = Path(raw).expanduser()
    if not target.is_absolute():
        target = Path.cwd() / target
    target = target.resolve()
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
    root = root.resolve()
    base = Path.cwd().resolve()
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
