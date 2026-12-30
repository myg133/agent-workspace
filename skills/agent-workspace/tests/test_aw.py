#!/usr/bin/env python3
"""Agent Workspace 自测套件。

运行：
    python -m unittest discover -s skills/agent-workspace/tests -v
只依赖 git 与 Python 标准库；全部在临时目录里跑，不碰当前仓库。
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

AW = Path(__file__).resolve().parent.parent / "scripts" / "aw.py"


def run(args, cwd, agent="ba-test", extra_env=None):
    env = dict(os.environ)
    env.pop("AW_AGENT_ID", None)
    env.pop("AW_SESSION_ID", None)
    for key in ("WT_SESSION", "TERM_SESSION_ID", "TMUX_PANE", "SSH_TTY", "TTY"):
        env.pop(key, None)
    if agent:
        env["AW_AGENT_ID"] = agent
        env["AW_SESSION_ID"] = "sess-" + agent
    if extra_env:
        env.update(extra_env)
    return subprocess.run(
        [sys.executable, str(AW), *args],
        cwd=str(cwd), capture_output=True, text=True,
        encoding="utf-8", errors="replace", env=env,
    )


def git(args, cwd):
    return subprocess.run(["git", *args], cwd=str(cwd), capture_output=True,
                          text=True, encoding="utf-8", errors="replace")


MCP = AW.parent / "aw_mcp.py"


def mcp_exchange(proc, payload):
    proc.stdin.write(json.dumps(payload, ensure_ascii=False) + "\n")
    proc.stdin.flush()
    return json.loads(proc.stdout.readline())


class WorkspaceCase(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="awtest-"))
        self.repo = self.tmp / "proj"
        out = run(["init", str(self.repo), "--name", "Test"], self.tmp)
        self.assertEqual(out.returncode, 0, out.stderr)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    # ---- 基础布局 ----
    def test_init_layout(self):
        files = git(["ls-files"], self.repo).stdout.split()
        self.assertEqual(sorted(files), [".gitignore", "README.md"])
        wt = git(["worktree", "list", "--porcelain"], self.repo).stdout
        self.assertIn("branch refs/heads/develop", wt)
        self.assertIn("branch refs/heads/demand", wt)
        self.assertIn("branch refs/heads/deploy", wt)
        self.assertTrue((self.repo / "BA" / "dispatch" / "agent-registry.md").exists())
        self.assertTrue((self.repo / "BA" / "dispatch" / "lease-registry.json").exists())
        self.assertTrue((self.repo / "BA" / "bugs" / "buglist.md").exists())
        self.assertIn("Bug 台账", (self.repo / "BA" / "bugs" / "buglist.md").read_text(encoding="utf-8"))

    def test_comment_lint_and_pre_commit(self):
        code = self.repo / "code"
        (code / "bad.py").write_text("# bad\nx = 1 # bad\n", encoding="utf-8")
        out = run(["lint", "comments", "bad.py"], code)
        self.assertEqual(out.returncode, 1)
        self.assertIn("bad.py:1", out.stdout)
        (code / "bad.rs").write_text("/// docs\n// SAFETY: caller upholds x\n// bad\nfn main() {}\n", encoding="utf-8")
        rust = run(["lint", "comments", "bad.rs"], code)
        self.assertEqual(rust.returncode, 1)
        self.assertIn("bad.rs:3", rust.stdout)
        self.assertNotIn("SAFETY", rust.stdout)
        (code / "bad.py").write_text("#!/usr/bin/env python3\nx = 1\n", encoding="utf-8")
        out = run(["lint", "comments", "bad.py"], code)
        self.assertEqual(out.returncode, 0, out.stderr)
        installed = run(["hook", "install", "--pre-commit"], self.repo)
        self.assertEqual(installed.returncode, 0, installed.stderr)
        hook = self.repo / ".git" / "hooks" / "pre-commit"
        self.assertTrue(hook.exists())
        self.assertIn("lint comments --staged", hook.read_text(encoding="utf-8"))
        (code / "bad.py").write_text("# bad\n", encoding="utf-8")
        git(["add", "bad.py"], code)
        staged = run(["lint", "comments", "--staged"], code)
        self.assertEqual(staged.returncode, 1)
        self.assertIn("bad.py:1", staged.stdout)

    def test_path_check_boundaries(self):
        inside = run(["path", "check", str(self.repo / "tmp.txt")], self.repo, agent=None)
        self.assertEqual(inside.returncode, 0, inside.stderr)
        self.assertIn("ALLOWED", inside.stdout)
        outside = run(["path", "check", str(self.tmp / "escape.txt")], self.repo, agent=None)
        self.assertNotEqual(outside.returncode, 0)
        self.assertIn("DENIED", outside.stderr)

    def test_subagent_blocks_messages_watch_claim(self):
        for args in (["msg", "watch", "--once"], ["watch", "--once"],
                     ["claim", "next"], ["agent", "whoami"]):
            out = run(args, self.repo, extra_env={"AW_SUBAGENT": "1"})
            self.assertNotEqual(out.returncode, 0, args)
            self.assertIn("SUBAGENT_NO_", out.stderr, args)

    def test_subagent_session_shape_blocks_and_keeps_slot(self):
        # omp 的 task 子 agent 与父会话同进程，env 不带 AW_SUBAGENT；
        # 只有 PI_SESSION_FILE 落在「父会话文件」同名目录下能区分。
        shape = {"PI_SESSION_FILE": str(self.repo / "2026-01-01T00-00-00Z_sess.jsonl" / "Child.jsonl")}
        out = run(["msg", "watch", "--once"], self.repo, extra_env=shape)
        self.assertNotEqual(out.returncode, 0)
        self.assertIn("SUBAGENT_NO_", out.stderr)

        # 主会话形状（文件直接放在项目会话目录下）不触发
        main = run(["msg", "inbox"], self.repo,
                   extra_env={"PI_SESSION_FILE": str(self.repo / "sess.jsonl")})
        self.assertEqual(main.returncode, 0, main.stderr)

        # 子会话不得改写槽位的会话记录
        run(["agent", "whoami"], self.repo)
        path = self.repo / ".aw" / "sessions" / "ba-test.json"
        before = json.loads(path.read_text(encoding="utf-8"))["session_id"]
        run(["doctor"], self.repo, extra_env=shape)
        after = json.loads(path.read_text(encoding="utf-8"))["session_id"]
        self.assertEqual(before, after)

    def test_subagent_msg_read_only_needs_flag(self):
        run(["agent", "register", "ba-1"], self.repo / "BA", agent=None)
        run(["msg", "send", "--to", "all", "--body", "hello"], self.repo, agent="ba-1")
        out = run(["msg", "inbox"], self.repo, agent="ba-1",
                  extra_env={"AW_SUBAGENT": "1"})
        self.assertNotEqual(out.returncode, 0)
        self.assertIn("SUBAGENT_NO_", out.stderr)

        ro = run(["msg", "inbox", "--full"], self.repo, agent="ba-1",
                 extra_env={"AW_SUBAGENT": "1", "AW_MSG_READ": "1"})
        self.assertEqual(ro.returncode, 0, ro.stderr)
        self.assertIn("hello", ro.stdout)
        mid = ro.stdout.split("id=")[1].split()[0]
        shown = run(["msg", "show", mid], self.repo, agent="ba-1",
                    extra_env={"AW_SUBAGENT": "1", "AW_MSG_READ": "1"})
        self.assertEqual(shown.returncode, 0, shown.stderr)
        pending = run(["msg", "pending"], self.repo, agent="ba-1",
                      extra_env={"AW_SUBAGENT": "1", "AW_MSG_READ": "1"})
        self.assertEqual(pending.returncode, 0, pending.stderr)

        # 只读：不推进已读
        again = run(["msg", "inbox", "--full"], self.repo, agent="ba-1")
        self.assertIn("hello", again.stdout)
        blocked = run(["msg", "send", "--to", "all", "--body", "x"], self.repo,
                      agent="ba-1", extra_env={"AW_SUBAGENT": "1", "AW_MSG_READ": "1"})
        self.assertNotEqual(blocked.returncode, 0)
        self.assertIn("SUBAGENT_NO_", blocked.stderr)

    def test_planner_inbox_shows_triage_card(self):
        self._register("ba-1")
        run(["agent", "register", "planner-1", "--role", "planner"], self.repo / "BA", agent=None)
        run(["msg", "send", "--to", "planner-1", "--type", "question", "--body", "check this"],
            self.repo, agent="ba-1")
        out = run(["msg", "inbox"], self.repo, agent="planner-1",
                  extra_env={"AW_ROLE": "planner"})
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn("再用 Explore 角色子 Agent 读文件", out.stdout)
        self.assertIn(".aw/tmp/triage/inbox.json", out.stdout)
        self.assertIn("角色契约", out.stdout)
        self.assertNotIn('agent="scout"', out.stdout)
        self.assertNotIn("AW_MSG_READ=1", out.stdout)
        ba = run(["msg", "inbox", "--all", "--no-advance"], self.repo, agent="ba-1")
        self.assertNotIn("Explore 角色子 Agent", ba.stdout)

    def test_repo_option_selects_other_workspace(self):
        other = self.tmp / "other"
        run(["init", str(other), "--name", "Other"], self.tmp)
        run(["agent", "whoami"], other, agent="ba-1")
        out = run(["--repo", str(other), "agent", "whoami", "--json"],
                  self.repo, agent="ba-1")
        self.assertEqual(out.returncode, 0, out.stderr)
        data = json.loads(out.stdout)
        self.assertEqual(data["repo"], str(other.resolve()))

    def test_repo_omitted_keeps_cwd_workspace(self):
        out = run(["agent", "whoami", "--json"], self.repo, agent="ba-1")
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertEqual(json.loads(out.stdout)["repo"], str(self.repo))

    def test_repo_missing_dir_exits_2(self):
        missing = self.tmp / "missing-repo"
        out = run(["--repo", str(missing), "agent", "whoami"],
                  self.repo, agent="ba-1")
        self.assertEqual(out.returncode, 2)
        self.assertIn(str(missing), out.stderr)

    def test_repo_without_aw_exits_2(self):
        plain = self.tmp / "plain"
        plain.mkdir()
        git(["init", "-q"], plain)
        out = run(["--repo", str(plain), "agent", "whoami"],
                  self.repo, agent="ba-1")
        self.assertEqual(out.returncode, 2)
        self.assertIn("缺 .aw", out.stderr)

    def test_repo_with_agent_and_session(self):
        other = self.tmp / "other"
        run(["init", str(other), "--name", "Other"], self.tmp)
        run(["agent", "whoami"], other, agent="ba-1")
        out = run(["--repo", str(other), "--agent", "ba-1",
                   "--session", "repo-sess", "agent", "whoami", "--json"],
                  self.repo, agent=None)
        self.assertEqual(out.returncode, 0, out.stderr)
        data = json.loads(out.stdout)
        self.assertEqual(data["repo"], str(other.resolve()))
        self.assertEqual(data["agent_id"], "ba-1")
        self.assertEqual(data["session_id"], "repo-sess")

    def test_mcp_repo_reads_target_bus(self):
        other = self.tmp / "other"
        run(["init", str(other), "--name", "Other"], self.tmp)
        run(["agent", "whoami"], other, agent="ba-1")
        sent = run(["msg", "send", "--to", "ba-2", "--type", "fyi",
                    "--body", "B-only"], other, agent="ba-1")
        self.assertEqual(sent.returncode, 0, sent.stderr)
        proc = self._mcp(agent="ba-1")
        try:
            targeted = self._mcp_tool(proc, "msg_list",
                                      {"repo": str(other), "all": True}, rid=20)
            payload = json.loads(targeted["result"]["content"][0]["text"])
            self.assertEqual(payload["exit_code"], 0, payload)
            self.assertIn("B-only", payload["stdout"])
            local = self._mcp_tool(proc, "msg_list", {"all": True}, rid=21)
            local_payload = json.loads(local["result"]["content"][0]["text"])
            self.assertNotIn("B-only", local_payload["stdout"])
        finally:
            self._stop_mcp(proc)

    @staticmethod
    def _stop_mcp(proc):
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
        for stream in (proc.stdin, proc.stdout, proc.stderr):
            try:
                stream.close()
            except Exception:
                pass

    def _mcp(self, agent="ba-1", extra_env=None):
        env = {k: v for k, v in os.environ.items()
               if k not in ("AW_AGENT_ID", "AW_SESSION_ID", "AW_AGENT_PID",
                            "AW_MCP_NOTIFY", "AW_WAKE_DIR")}
        if agent:
            env["AW_AGENT_ID"] = agent
        if extra_env:
            env.update(extra_env)
        return subprocess.Popen(
            [sys.executable, str(MCP)], cwd=str(self.repo), env=env,
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            text=True, encoding="utf-8", errors="replace", bufsize=1,
        )

    def test_mcp_handshake_and_surface(self):
        proc = self._mcp()
        try:
            init = mcp_exchange(proc, {"jsonrpc": "2.0", "id": 1, "method": "initialize",
                                       "params": {"protocolVersion": "2024-11-05"}})
            self.assertEqual(init["result"]["serverInfo"]["name"], "aw-mcp")
            tools = mcp_exchange(proc, {"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
            names = {t["name"] for t in tools["result"]["tools"]}
            self.assertEqual(len(names), 30)
            for name in ("claim_next", "claim_adopt", "lease_request", "lease_grant",
                         "lease_list", "msg_send", "msg_report", "msg_wait", "msg_list",
                         "doctor", "stats", "agent_roster"):
                self.assertIn(name, names)
            for name in ("agent_whoami", "agent_check", "agent_presence", "schema",
                         "onboard", "queue_add", "msg_show", "msg_flush"):
                self.assertNotIn(name, names)
            call = self._mcp_tool(proc, "claim_list", {}, rid=3)
            payload = json.loads(call["result"]["content"][0]["text"])
            self.assertEqual(payload["exit_code"], 0)
            self.assertEqual(payload["agent"], "ba-1")
            self.assertFalse(call["result"]["isError"])
        finally:
            self._stop_mcp(proc)

    def test_mcp_call_marks_session_non_authoritative(self):
        proc = self._mcp(extra_env={
            "PI_SESSION_ID": "", "DSH_SESSION_ID": "", "CLAUDE_SESSION_ID": "",
            "ANTIGRAVITY_CONVERSATION_ID": "", "ANTIGRAVITY_ROOT_CONVERSATION_ID": ""})
        try:
            call = self._mcp_tool(proc, "claim_list", {})
            payload = json.loads(call["result"]["content"][0]["text"])
            self.assertEqual(payload["exit_code"], 0, payload)
        finally:
            self._stop_mcp(proc)
        data = json.loads((self.repo / ".aw" / "sessions" / "ba-1.json")
                          .read_text(encoding="utf-8"))
        self.assertEqual(data["agent_id"], "ba-1")
        self.assertEqual(data["session_source"], "mcp")
        self.assertFalse(data["session_authoritative"])

    def test_schema_lists_tools(self):
        out = run(["schema"], self.repo, agent=None)
        data = json.loads(out.stdout)
        self.assertIn("version", data)
        names = {t["name"] for t in data["mcp_tools"]}
        self.assertIn("claim_next", names)
        self.assertIn("claim_adopt", names)
        self.assertIn("lease_request", names)
        self.assertIn("lease_grant", names)
        self.assertNotIn("schema", names)
        self.assertNotIn("agent_whoami", names)
        cli = {c["name"] for c in data["cli_only"]}
        for name in ("watch", "schema", "agent whoami", "agent presence", "msg show",
                     "queue add", "queue sync", "onboard"):
            self.assertIn(name, cli)

    def test_onboard_local(self):
        out = run(["onboard", "--json"], self.repo, agent=None)
        data = json.loads(out.stdout)
        self.assertTrue(data["initialized"])
        self.assertEqual(data["mode"], "local")
        self.assertEqual(data["team"], "solo")
        self.assertFalse(data["hook"])
        self.assertTrue(data["questions"])

    def test_onboard_not_repo(self):
        plain = self.tmp / "plain"
        plain.mkdir()
        out = run(["onboard", "--json"], plain, agent=None)
        data = json.loads(out.stdout)
        self.assertFalse(data["initialized"])
        self.assertTrue(data["questions"])

    def test_doctor_and_stats(self):
        clean = run(["doctor"], self.repo, agent=None)
        self.assertEqual(clean.returncode, 0, clean.stdout + clean.stderr)
        run(["queue", "add", "REQ-001"], self.repo, agent="ba-1")
        run(["claim", "next"], self.repo, agent="ba-1")
        run(["msg", "send", "--to", "all", "--type", "question",
             "--ref", "REQ-001", "--body", "这样拆行不行？"], self.repo, agent="ba-1")
        out = run(["stats", "--json"], self.repo, agent=None)
        data = json.loads(out.stdout)
        self.assertEqual(data["claims_active"], 1)
        self.assertEqual(data["worktrees"], 5)
        self.assertEqual(data["questions_total"], 1)
        self.assertEqual(data["questions_by_req"]["REQ-001"], 1)
        self.assertEqual(data["questions_per_req"], 1.0)

    def test_roster_mode_solo_and_team(self):
        run(["agent", "register", "ba-1", "--role", "ba"], self.repo / "BA", agent=None)
        solo = run(["agent", "roster", "--json"], self.repo, agent=None)
        self.assertEqual(json.loads(solo.stdout)["mode"], "solo")
        run(["agent", "register", "planner-1", "--role", "planner"],
            self.repo / "BA", agent=None)
        team = run(["agent", "roster", "--json"], self.repo, agent=None)
        self.assertEqual(json.loads(team.stdout)["mode"], "team")

    def test_self_register_pending_until_activated(self):
        boot = run(["agent", "bootstrap", "planner-1"], self.repo / "BA", agent=None)
        token = re.search(r"TOKEN planner-1 ([0-9a-f]+)", boot.stdout).group(1)
        reg = run(["agent", "register", "ba-1", "--role", "ba"],
                  self.repo / "BA", agent=None)
        self.assertIn("pending", reg.stdout)
        blocked = run(["msg", "send", "--to", "all", "--body", "x"], self.repo, agent="ba-1")
        self.assertEqual(blocked.returncode, 1)
        self.assertIn("尚未激活", blocked.stderr)
        act = run(["agent", "activate", "ba-1", "--agent-token", token],
                  self.repo / "BA", agent=None)
        self.assertEqual(act.returncode, 0, act.stderr)
        ok = run(["msg", "send", "--to", "all", "--body", "x"], self.repo, agent="ba-1")
        self.assertEqual(ok.returncode, 0, ok.stderr)

    def test_team_user_authority_only_from_delegate(self):
        boot = run(["agent", "bootstrap", "planner-1"], self.repo / "BA", agent=None)
        token = re.search(r"TOKEN planner-1 ([0-9a-f]+)", boot.stdout).group(1)
        run(["agent", "register", "ba-1", "--role", "ba"], self.repo / "BA", agent=None)
        run(["agent", "register", "ud-1", "--role", "user-delegate"],
            self.repo / "BA", agent=None)
        for name in ("ba-1", "ud-1"):
            act = run(["agent", "activate", name, "--agent-token", token],
                      self.repo / "BA", agent=None)
            self.assertEqual(act.returncode, 0, act.stderr)
        bad = run(["msg", "report", "--subject", "new task", "--body", "REQ-001"],
                  self.repo, agent="ba-1")
        self.assertEqual(bad.returncode, 1)
        self.assertIn("TEAM_AUTHORITY", bad.stderr)
        spoof = run(["msg", "report", "--subject", "new task", "--body", "REQ-001"],
                    self.repo, agent="ba-1", extra_env={"AW_ROLE": "user-delegate"})
        self.assertEqual(spoof.returncode, 1)
        self.assertIn("TEAM_AUTHORITY", spoof.stderr)
        bad_dec = run(["msg", "send", "--to", "planner-1", "--type", "decision",
                       "--body", "改优先级"], self.repo, agent="ba-1")
        self.assertEqual(bad_dec.returncode, 1)
        self.assertIn("TEAM_AUTHORITY", bad_dec.stderr)
        ok_q = run(["msg", "send", "--to", "planner-1", "--type", "question",
                    "--body", "这个接口要不要拆"], self.repo, agent="ba-1")
        self.assertEqual(ok_q.returncode, 0, ok_q.stderr)
        ok = run(["msg", "report", "--subject", "new task", "--body", "REQ-001"],
                 self.repo, agent="ud-1")
        self.assertEqual(ok.returncode, 0, ok.stderr)
        dec = run(["msg", "send", "--to", "planner-1", "--type", "decision",
                   "--body", "按 P1 排"], self.repo, agent="ud-1")
        self.assertEqual(dec.returncode, 0, dec.stderr)
        planner_inbox = list((self.repo / ".aw" / "inbox" / "planner-1").glob("*.json"))
        self.assertEqual(len(planner_inbox), 3)
        no_claim = run(["claim", "next"], self.repo, agent="ud-1")
        self.assertEqual(no_claim.returncode, 1)
        self.assertIn("USER_DELEGATE_NO_CLAIM", no_claim.stderr)

    def test_report_solo_ba_unchanged(self):
        run(["agent", "register", "ba-1", "--role", "ba"], self.repo / "BA", agent=None)
        out = run(["msg", "report", "--subject", "new task", "--body", "REQ-001"],
                  self.repo, agent="ba-1")
        self.assertEqual(out.returncode, 0, out.stderr)

    def test_register_cannot_change_role_without_planner_token(self):
        boot = run(["agent", "bootstrap", "planner-1"], self.repo / "BA", agent=None)
        self.assertEqual(boot.returncode, 0, boot.stderr)
        reg = run(["agent", "register", "ba-1", "--role", "ba", "--issue-token"],
                  self.repo / "BA", agent=None)
        ba_token = re.search(r"TOKEN ba-1 ([0-9a-f]+)", reg.stdout).group(1)
        denied = run(["agent", "register", "ba-1", "--role", "user-delegate",
                      "--agent-token", ba_token], self.repo / "BA", agent=None)
        self.assertEqual(denied.returncode, 3)
        self.assertIn("REGISTER_DENIED", denied.stderr)

    def test_agent_register_issues_token(self):
        out = run(["agent", "register", "ba-1", "--issue-token"], self.repo / "BA", agent=None)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn("TOKEN ba-1", out.stdout)
        data = json.loads((self.repo / "BA" / "plan" / "agents.json").read_text(encoding="utf-8"))
        self.assertTrue(data["agents"][0]["token_hash"])

    def test_cli_requires_token(self):
        run(["agent", "register", "ba-1", "--token", "s3cret"], self.repo / "BA", agent=None)
        blocked = run(["agent", "whoami"], self.repo, agent="ba-1")
        self.assertEqual(blocked.returncode, 1)
        self.assertIn("BAD_TOKEN", blocked.stderr)
        ok = run(["agent", "whoami", "--agent-token", "s3cret"], self.repo, agent="ba-1")
        self.assertEqual(ok.returncode, 0, ok.stderr)

    def test_mcp_requires_valid_token(self):
        run(["agent", "register", "ba-1", "--token", "s3cret"],
            self.repo / "BA", agent=None)
        proc = self._mcp(agent=None)
        try:
            bad = self._mcp_tool(proc, "claim_list", {"agent_id": "ba-1"})
            self.assertTrue(bad["result"]["isError"])
            self.assertIn("BAD_TOKEN", bad["result"]["content"][0]["text"])
            good = self._mcp_tool(proc, "claim_list",
                                  {"agent_id": "ba-1", "token": "s3cret"}, rid=12)
            payload = json.loads(good["result"]["content"][0]["text"])
            self.assertEqual(payload["exit_code"], 0, payload)
            self.assertFalse(good["result"]["isError"])
        finally:
            self._stop_mcp(proc)

    def test_mcp_doctor_tool(self):
        proc = self._mcp()
        try:
            call = self._mcp_tool(proc, "doctor", {})
            payload = json.loads(call["result"]["content"][0]["text"])
            self.assertEqual(payload["exit_code"], 0, payload)
            self.assertIn("workspace", payload["stdout"])
        finally:
            self._stop_mcp(proc)

    def test_mcp_per_call_agent_id(self):
        proc = self._mcp(agent=None)
        try:
            call = self._mcp_tool(proc, "claim_list", {"agent_id": "pcA-ba-1"})
            payload = json.loads(call["result"]["content"][0]["text"])
            self.assertEqual(payload["exit_code"], 0, payload)
            self.assertEqual(payload["agent"], "pcA-ba-1")
        finally:
            self._stop_mcp(proc)

    def test_mcp_first_call_records_session(self):
        proc = self._mcp(agent=None, extra_env={
            "PI_SESSION_ID": "", "DSH_SESSION_ID": "", "CLAUDE_SESSION_ID": "",
            "ANTIGRAVITY_CONVERSATION_ID": "", "ANTIGRAVITY_ROOT_CONVERSATION_ID": ""})
        try:
            call = self._mcp_tool(proc, "claim_list", {"agent_id": "ba-lazy"})
            payload = json.loads(call["result"]["content"][0]["text"])
            self.assertEqual(payload["exit_code"], 0, payload)
        finally:
            self._stop_mcp(proc)
        session = json.loads((self.repo / ".aw" / "sessions" / "ba-lazy.json")
                             .read_text(encoding="utf-8"))
        self.assertTrue(session["session_id"].startswith("proc-"))
        self.assertEqual(session["session_source"], "mcp")
        self.assertFalse(session["session_authoritative"])
        self.assertFalse((self.repo / ".aw" / "sessions" / "by-session").exists())

    def test_mcp_requires_agent_id(self):
        proc = self._mcp(agent=None)
        try:
            call = mcp_exchange(proc, {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                                       "params": {"name": "claim_list", "arguments": {}}})
            self.assertTrue(call["result"]["isError"])
            self.assertIn("MISSING_AGENT_ID", call["result"]["content"][0]["text"])
        finally:
            self._stop_mcp(proc)

    def _mcp_tool(self, proc, name, args, rid=10):
        return mcp_exchange(proc, {"jsonrpc": "2.0", "id": rid, "method": "tools/call",
                                   "params": {"name": name, "arguments": args}})

    def test_mcp_notify_message(self):
        wake = self.tmp / "wake"
        wake.mkdir()
        # 不设 AW_MCP_NOTIFY：验证默认开启
        proc = self._mcp(extra_env={"AW_WAKE_DIR": str(wake)})
        timer = None
        try:
            mcp_exchange(proc, {"jsonrpc": "2.0", "id": 1, "method": "initialize",
                                "params": {"protocolVersion": "2024-11-05"}})
            (wake / "ba-1.json").write_text(json.dumps({
                "agent": "ba-1",
                "messages": [{"id": "abc12345", "from": "ba-2", "type": "question",
                              "subject": "ping", "expect": "reply",
                              "at": "2026-11-10T08:00:00Z"}],
            }, ensure_ascii=False), encoding="utf-8")
            timer = threading.Timer(10, proc.kill)
            timer.start()
            data = json.loads(proc.stdout.readline())
            self.assertEqual(data["method"], "notifications/message")
            self.assertEqual(data["params"]["data"]["id"], "abc12345")
        finally:
            if timer is not None:
                timer.cancel()
            self._stop_mcp(proc)

    def test_mcp_msg_send_reply_by_flags(self):
        proc = self._mcp()
        try:
            for rid, args in enumerate((
                {"to": "all", "body": "snake", "type": "question",
                 "reply_by": "2026-11-11T00:00:00Z"},
                {"to": "all", "body": "camel", "type": "question",
                 "replyBy": "2026-11-11T00:00:00Z"},
            ), start=20):
                call = self._mcp_tool(proc, "msg_send", args, rid=rid)
                payload = json.loads(call["result"]["content"][0]["text"])
                self.assertEqual(payload["exit_code"], 0, payload)
                self.assertNotIn("unrecognized arguments", payload["stderr"])
        finally:
            self._stop_mcp(proc)

    def test_mcp_install_config(self):
        cfg = self.tmp / "claude.json"
        out = run(["mcp", "install", "--client", "claude", "--path", str(cfg)], self.repo, agent=None)
        self.assertEqual(out.returncode, 0, out.stderr)
        data = json.loads(cfg.read_text(encoding="utf-8"))
        entry = data["mcpServers"]["aw"]
        self.assertTrue(Path(entry["command"]).exists())
        again = run(["mcp", "install", "--client", "claude", "--path", str(cfg)], self.repo, agent=None)
        self.assertEqual(again.returncode, 0)
        self.assertIn("ALREADY", again.stdout)

    def test_mcp_install_dry_run(self):
        cfg = self.tmp / "dry.json"
        out = run(["mcp", "install", "--client", "claude", "--path", str(cfg), "--dry-run"],
                  self.repo, agent=None)
        self.assertEqual(out.returncode, 0)
        self.assertIn("WOULD INSTALL", out.stdout)
        self.assertFalse(cfg.exists())

    def test_mcp_register_and_roster(self):
        proc = self._mcp()
        try:
            reg = self._mcp_tool(proc, "agent_register", {"name": "pcA-ba-1", "role": "ba"})
            payload = json.loads(reg["result"]["content"][0]["text"])
            self.assertEqual(payload["exit_code"], 0, payload)
            roster = self._mcp_tool(proc, "agent_roster", {}, rid=11)
            data = json.loads(json.loads(roster["result"]["content"][0]["text"])["stdout"])
            self.assertEqual(data["agents"][0]["id"], "pcA-ba-1")
        finally:
            self._stop_mcp(proc)

    def test_agent_publish_commits_roster(self):
        run(["agent", "register", "pcA-ba-1"], self.repo / "BA", agent=None)
        out = run(["agent", "publish"], self.repo, agent=None)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn("COMMITTED_LOCAL", out.stdout)
        log = git(["log", "--oneline", "-1"], self.repo / "BA").stdout
        self.assertIn("agent 名册", log)

    def test_verify_clean(self):
        out = run(["verify"], self.repo)
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)

    def test_audit_lists_external_worktree(self):
        external = self.tmp / "external-wt"
        git(["worktree", "add", "--detach", str(external), "HEAD"], self.repo)
        out = run(["audit"], self.repo, agent=None)
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        self.assertIn(str(external), out.stdout)

    def test_verify_flags_legacy_feature_meta(self):
        run(["queue", "add", "REQ-001"], self.repo, agent="ba-1")
        run(["claim", "next"], self.repo, agent="ba-1")
        wt = self.repo / "feature-REQ-001"
        (wt / "feature-meta").rename(wt / ".feature")
        out = run(["verify"], self.repo, agent=None)
        self.assertEqual(out.returncode, 0, out.stdout)
        self.assertIn("旧 .feature", out.stdout)

    def test_verify_detects_pollution(self):
        (self.repo / "leak.md").write_text("x", encoding="utf-8")
        git(["add", "-f", "leak.md"], self.repo)
        out = run(["verify"], self.repo)
        self.assertEqual(out.returncode, 1)
        self.assertIn("FAIL", out.stdout)

    # ---- 认领 ----
    def test_claim_adopt_existing_branch_worktree(self):
        run(["queue", "add", "REQ-001"], self.repo, agent="ba-1")
        branch = "feature/REQ-001"
        git(["branch", branch], self.repo)
        worktree = self.repo / "feature-REQ-001"
        out = git(["worktree", "add", str(worktree), branch], self.repo)
        self.assertEqual(out.returncode, 0, out.stderr)
        (worktree / "wip.txt").write_text("wip\n", encoding="utf-8")
        adopted = run(["claim", "adopt", "REQ-001"], self.repo, agent="ba-1")
        self.assertEqual(adopted.returncode, 0, adopted.stderr)
        self.assertIn("ADOPTED REQ-001", adopted.stdout)
        claim = json.loads((self.repo / ".aw" / "claims" / "REQ-001.json").read_text(encoding="utf-8"))
        self.assertEqual(claim["agent_id"], "ba-1")
        self.assertEqual(claim["worktree"], "feature-REQ-001")
        self.assertTrue(claim.get("adopted"))

    def _team_with_remote(self):
        self._with_remote()
        run(["agent", "register", "planner-1", "--role", "planner"],
            self.repo / "BA", agent=None)
        run(["agent", "register", "ba-1", "--role", "ba"],
            self.repo / "BA", agent=None)
        run(["agent", "register", "ba-2", "--role", "ba"],
            self.repo / "BA", agent=None)

    def test_claim_requires_lease_in_team_remote(self):
        self._team_with_remote()
        run(["queue", "add", "REQ-001"], self.repo, agent="ba-1")
        blocked = run(["claim", "next"], self.repo, agent="ba-1")
        self.assertEqual(blocked.returncode, 3)
        self.assertIn("LEASE_REQUIRED", blocked.stdout)

    def test_lease_request_grant_claim_and_release(self):
        self._team_with_remote()
        run(["queue", "add", "REQ-001"], self.repo, agent="ba-1")
        requested = run(["lease", "request", "REQ-001"], self.repo, agent="ba-1")
        self.assertEqual(requested.returncode, 0, requested.stderr)
        self.assertIn("LEASE_REQUEST", requested.stdout)
        granted = run(["lease", "grant", "REQ-001"], self.repo, agent="planner-1")
        self.assertEqual(granted.returncode, 0, granted.stderr)
        self.assertIn("LEASED", granted.stdout)
        lease_id = re.search(r"LEASED (L-\S+)", granted.stdout).group(1)
        run(["msg", "inbox"], self.repo, agent="ba-1")
        claimed = run(["claim", "next", "--lease", lease_id], self.repo, agent="ba-1")
        self.assertEqual(claimed.returncode, 0, claimed.stderr)
        self.assertIn("CLAIMED REQ-001", claimed.stdout)
        manifest = json.loads((self.repo / "feature-REQ-001" / "feature-meta"
                               / "manifest.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest["lease_id"], lease_id)
        again = run(["lease", "grant", "REQ-001"], self.repo, agent="planner-1")
        self.assertEqual(again.returncode, 3)
        self.assertIn("LEASE_HELD", again.stdout)
        released = run(["claim", "release", "REQ-001"], self.repo, agent="ba-1")
        self.assertEqual(released.returncode, 0, released.stderr)
        self.assertIn("LEASE_RELEASED", released.stdout)
        shown = run(["lease", "show", "REQ-001", "--json"], self.repo, agent=None)
        self.assertIn('"state": "released"', shown.stdout)

    def test_lease_agent_busy_and_mismatch(self):
        self._team_with_remote()
        run(["queue", "add", "REQ-001"], self.repo, agent="ba-1")
        run(["lease", "request", "REQ-001"], self.repo, agent="ba-1")
        granted = run(["lease", "grant", "REQ-001"], self.repo, agent="planner-1")
        lease_id = re.search(r"LEASED (L-\S+)", granted.stdout).group(1)
        mismatch = run(["claim", "take", "REQ-001", "--lease", lease_id],
                       self.repo, agent="ba-2")
        self.assertEqual(mismatch.returncode, 3)
        self.assertIn("LEASE_AGENT_MISMATCH", mismatch.stdout)
        run(["msg", "inbox"], self.repo, agent="ba-1")
        run(["claim", "next", "--lease", lease_id], self.repo, agent="ba-1")
        run(["queue", "add", "REQ-002"], self.repo, agent="ba-2")
        run(["lease", "request", "REQ-002"], self.repo, agent="ba-2")
        busy = run(["lease", "grant", "REQ-002", "--to", "ba-1"],
                   self.repo, agent="planner-1")
        self.assertEqual(busy.returncode, 3)
        self.assertIn("AGENT_BUSY", busy.stdout)

    def test_lease_grant_verifies_remote_and_prevents_duplicate(self):
        self._team_with_remote()
        run(["queue", "add", "REQ-001"], self.repo, agent="ba-1")
        requested = run(["lease", "request", "REQ-001"], self.repo, agent="ba-1")
        self.assertEqual(requested.returncode, 0, requested.stderr)
        granted = run(["lease", "grant", "REQ-001"], self.repo, agent="planner-1")
        self.assertEqual(granted.returncode, 0, granted.stderr)
        lines = [line for line in granted.stdout.splitlines() if line.strip()]
        self.assertEqual(len(lines), 1, granted.stdout)
        match = re.fullmatch(
            r"LEASED (L-\d{4}-[0-9a-f]{6}) REQ-001 -> ba-1 expires=\S+ fence=\d+",
            lines[0])
        self.assertIsNotNone(match, granted.stdout)
        lease_id = match.group(1)
        registry = json.loads(git(["show", "origin/demand:dispatch/lease-registry.json"],
                                  self.repo).stdout)
        active = [e for e in registry["leases"]
                  if e.get("lease_id") == lease_id and e.get("state") == "active"]
        self.assertEqual(len(active), 1)
        self.assertEqual(
            (active[0]["req"], active[0]["agent"], active[0]["branch"], active[0]["state"]),
            ("REQ-001", "ba-1", "feature/REQ-001", "active"))
        # Retry before release must fail and must not mint another lease/fence.
        again = run(["lease", "grant", "REQ-001"], self.repo, agent="planner-1")
        self.assertEqual(again.returncode, 3)
        self.assertIn("LEASE_HELD", again.stdout)
        self.assertNotIn("LEASED", again.stdout)
        registry2 = json.loads(git(["show", "origin/demand:dispatch/lease-registry.json"],
                                   self.repo).stdout)
        self.assertEqual(registry2["next_fence"], registry["next_fence"])
        self.assertEqual(len([e for e in registry2["leases"]
                              if e.get("req") == "REQ-001" and e.get("state") == "active"]), 1)
        run(["msg", "inbox"], self.repo, agent="ba-1")
        claimed = run(["claim", "next", "--lease", lease_id], self.repo, agent="ba-1")
        self.assertEqual(claimed.returncode, 0, claimed.stdout + claimed.stderr)

    def test_lease_grant_failure_has_no_success_line(self):
        self._team_with_remote()
        failed = run(["lease", "grant", "REQ-002"], self.repo, agent="planner-1")
        self.assertEqual(failed.returncode, 3)
        self.assertIn("NO_LEASE_REQUEST", failed.stdout)
        self.assertNotIn("LEASED", failed.stdout + failed.stderr)
        registry = json.loads(git(["show", "origin/demand:dispatch/lease-registry.json"],
                                  self.repo).stdout)
        self.assertEqual([e for e in registry["leases"] if e.get("req") == "REQ-002"], [])

    def test_lease_grant_validation_helpers_reject_empty_and_mismatch(self):
        sys.path.insert(0, str(AW.parent))
        import aw_mcp
        import aw_workspace
        valid = {
            "lease_id": "L-0001-abcdef", "req": "REQ-001", "agent": "ba-1",
            "branch": "feature/REQ-001", "state": "active", "fence": 1,
            "expires_at": aw_workspace._lease_iso(3600),
        }
        self.assertEqual(aw_workspace._lease_grant_problem(valid, "REQ-001"), "")
        for mutate in (
            lambda x: x.update(lease_id=""),
            lambda x: x.update(lease_id="L-bad"),
            lambda x: x.update(req="REQ-002"),
            lambda x: x.update(agent=""),
            lambda x: x.update(branch=""),
            lambda x: x.update(state="released"),
            lambda x: x.update(fence=0),
            lambda x: x.update(expires_at="2020-01-01T00:00:00Z"),
        ):
            bad = dict(valid)
            mutate(bad)
            self.assertNotEqual(aw_workspace._lease_grant_problem(bad, "REQ-001"), "", bad)
        orig = aw_workspace._read_lease_registry
        try:
            aw_workspace._read_lease_registry = lambda root, fetch=True: {
                "version": 1, "next_fence": 1, "leases": []}
            self.assertIn("无 lease_id",
                          aw_workspace._verify_remote_lease_grant(self.repo, valid, "REQ-001"))
            mismatch = dict(valid, agent="ba-2")
            aw_workspace._read_lease_registry = lambda root, fetch=True: {
                "version": 1, "next_fence": 2, "leases": [mismatch]}
            self.assertIn("不一致",
                          aw_workspace._verify_remote_lease_grant(self.repo, valid, "REQ-001"))
        finally:
            aw_workspace._read_lease_registry = orig
        future = aw_workspace._lease_iso(3600)
        clean = ("LEASED L-0001-abcdef REQ-001 -> ba-1 expires=%s fence=1" % future)
        self.assertEqual(aw_mcp._lease_grant_problem(clean, {"req": "REQ-001", "to": "ba-1"}), "")
        for bad_stdout, args in (
            ("", {"req": "REQ-001"}),
            ("NO_LEASE_REQUEST 没有待批准的租约申请", {"req": "REQ-001"}),
            ("警告：1 条 bus 消息无法解析\n" + clean, {"req": "REQ-001"}),
            ("LEASED  REQ-001 -> ba-1 expires=x fence=1", {"req": "REQ-001"}),
            ("LEASED L-0001-abcdef REQ-002 -> ba-1 expires=%s fence=1" % future,
             {"req": "REQ-001"}),
            ("LEASED L-0001-abcdef REQ-001 -> ba-2 expires=%s fence=1" % future,
             {"req": "REQ-001", "to": "ba-1"}),
            ("LEASED L-0001-abcdef REQ-001 -> ba-1 expires=N/A fence=1",
             {"req": "REQ-001", "to": "ba-1"}),
            ("LEASED L-0001-abcdef REQ-001 -> ba-1 expires=2000-01-01T00:00:00Z fence=1",
             {"req": "REQ-001", "to": "ba-1"}),
            ("LEASED L-0001-abcdef REQ-001 -> ba-1 expires=%s fence=0" % future,
             {"req": "REQ-001", "to": "ba-1"}),
        ):
            self.assertNotEqual(aw_mcp._lease_grant_problem(bad_stdout, args), "", bad_stdout)

    def test_mcp_lease_grant_rejects_synthetic_invalid_results(self):
        sys.path.insert(0, str(AW.parent))
        import aw_mcp
        import aw_workspace
        from subprocess import CompletedProcess
        from unittest.mock import patch
        future = aw_workspace._lease_iso(3600)
        valid = "LEASED L-0001-abcdef REQ-001 -> ba-1 expires=%s fence=1" % future

        def call(text):
            with patch.object(aw_mcp, "run_aw", return_value=CompletedProcess([], 0, text, "")):
                result = aw_mcp.call_tool("lease_grant", {
                    "req": "REQ-001", "to": "ba-1", "agent_id": "planner-1",
                    "repo": str(self.repo),
                })
            return result, json.loads(result["content"][0]["text"])

        for bad in (
            valid.replace("expires=%s" % future, "expires=N/A"),
            valid.replace("expires=%s" % future, "expires=2000-01-01T00:00:00Z"),
            valid.replace("fence=1", "fence=0"),
        ):
            result, payload = call(bad)
            self.assertTrue(result["isError"], bad)
            self.assertFalse(payload["ok"], bad)
            self.assertIn("validation_error", payload, bad)
        result, payload = call(valid)
        self.assertFalse(result["isError"])
        self.assertTrue(payload["ok"])

    def test_claim_wip_is_one(self):
        run(["queue", "add", "REQ-001"], self.repo)
        run(["queue", "add", "REQ-002"], self.repo)
        first = run(["claim", "next"], self.repo, agent="ba-1")
        self.assertIn("CLAIMED", first.stdout)
        second = run(["claim", "next"], self.repo, agent="ba-1")
        self.assertEqual(second.returncode, 3)
        self.assertIn("ALREADY_HOLDING", second.stdout)

    def test_claim_survives_restart(self):
        run(["queue", "add", "REQ-001"], self.repo)
        run(["claim", "next"], self.repo, agent="ba-1")
        again = run(["claim", "next"], self.repo, agent="ba-1",
                    extra_env={"AW_SESSION_ID": "restarted-session"})
        self.assertIn("ALREADY_HOLDING", again.stdout)

    def test_claim_concurrent_distinct(self):
        for i in range(1, 4):
            run(["queue", "add", "REQ-%03d" % i], self.repo)
        procs = []
        for i in range(1, 4):
            env = {k: v for k, v in os.environ.items()
                   if k not in ("WT_SESSION", "TERM_SESSION_ID", "TMUX_PANE", "SSH_TTY", "TTY")}
            env.update(AW_AGENT_ID="slot-%d" % i, AW_SESSION_ID="s%d" % i,
                       WT_SESSION="test-term-%d" % i)
            procs.append(subprocess.Popen(
                [sys.executable, str(AW), "claim", "next"], cwd=str(self.repo),
                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                encoding="utf-8", errors="replace", env=env))
        results = [(p.communicate(), p.returncode) for p in procs]
        outs = [r[0][0] for r in results]
        claimed = sorted(line.split()[1] for line in outs for line in [line] if "CLAIMED" in line)
        self.assertEqual(len(claimed), 3, [(o, e, rc) for ((o, e), rc) in results])
        self.assertEqual(len(set(claimed)), 3, outs)

    # ---- 身份 ----
    def test_missing_agent_id(self):
        out = run(["claim", "next"], self.repo, agent=None)
        self.assertEqual(out.returncode, 2, out.stdout)
        self.assertIn("MISSING_AGENT_ID", out.stderr)

    def test_session_arg_records_source(self):
        out = run(["--session", "foo", "agent", "whoami"], self.repo, agent="ba-1")
        self.assertEqual(out.returncode, 0, out.stderr)
        data = json.loads((self.repo / ".aw" / "sessions" / "ba-1.json")
                          .read_text(encoding="utf-8"))
        self.assertEqual(data["session_id"], "foo")
        self.assertEqual(data["session_source"], "--session")

    def test_session_from_pi_env(self):
        run(["agent", "whoami"], self.repo, agent="ba-2",
            extra_env={"AW_SESSION_ID": "", "PI_SESSION_ID": "pi-9"})
        data = json.loads((self.repo / ".aw" / "sessions" / "ba-2.json")
                          .read_text(encoding="utf-8"))
        self.assertEqual(data["session_id"], "pi-9")
        self.assertEqual(data["session_source"], "PI_SESSION_ID")

    def test_session_generated_is_proc_pid(self):
        run(["agent", "whoami"], self.repo, agent="ba-3", extra_env={
            "AW_SESSION_ID": "", "PI_SESSION_ID": "",
            "DSH_SESSION_ID": "", "CLAUDE_SESSION_ID": "",
            "ANTIGRAVITY_CONVERSATION_ID": "", "ANTIGRAVITY_ROOT_CONVERSATION_ID": ""})
        data = json.loads((self.repo / ".aw" / "sessions" / "ba-3.json")
                          .read_text(encoding="utf-8"))
        self.assertTrue(data["session_id"].startswith("proc-"))
        self.assertEqual(data["session_source"], "generated")

    def test_session_map_real_and_generated(self):
        run(["--session", "map-real", "agent", "whoami"], self.repo, agent="tree")
        map_path = self.repo / ".aw" / "sessions" / "tree.map.json"
        first = json.loads(map_path.read_text(encoding="utf-8"))
        self.assertEqual(first["session_id"], "map-real")
        self.assertEqual(first["session_source"], "--session")
        self.assertEqual(first["session_authoritative"], True)
        self.assertEqual(first["map_version"], 2)
        self.assertEqual(first["pid"], 0)
        self.assertEqual(first["sessions"][0]["session_id"], "map-real")
        key = hashlib.sha256(b"map-real").hexdigest()[:16]
        reverse = json.loads((self.repo / ".aw" / "sessions" / "by-session" / (key + ".json"))
                             .read_text(encoding="utf-8"))
        self.assertEqual(reverse["session_id"], "map-real")
        self.assertEqual(reverse["agent_id"], "tree")

        # generated 进程不得覆盖真实 session_id
        run(["agent", "whoami"], self.repo, agent="tree", extra_env={
            "AW_SESSION_ID": "", "PI_SESSION_ID": "",
            "DSH_SESSION_ID": "", "CLAUDE_SESSION_ID": "",
            "ANTIGRAVITY_CONVERSATION_ID": "", "ANTIGRAVITY_ROOT_CONVERSATION_ID": "",
            "AW_FROM_MCP": "1"})
        second = json.loads(map_path.read_text(encoding="utf-8"))
        self.assertEqual(second["session_id"], "map-real")
        sess = json.loads((self.repo / ".aw" / "sessions" / "tree.json")
                          .read_text(encoding="utf-8"))
        self.assertEqual(sess["session_id"], "map-real")
        self.assertTrue(sess["session_authoritative"])
        self.assertTrue(sess.get("mcp_session_id", "").startswith("proc-"))

    def test_session_map_mcp_five_calls_does_not_change(self):
        run(["--session", "keep-me", "agent", "whoami"], self.repo, agent="tree")
        map_path = self.repo / ".aw" / "sessions" / "tree.map.json"
        before = json.loads(map_path.read_text(encoding="utf-8"))["session_id"]
        proc = self._mcp(agent=None, extra_env={
            "PI_SESSION_ID": "", "DSH_SESSION_ID": "", "CLAUDE_SESSION_ID": "",
            "ANTIGRAVITY_CONVERSATION_ID": "", "ANTIGRAVITY_ROOT_CONVERSATION_ID": ""})
        try:
            for rid in range(30, 35):
                call = self._mcp_tool(proc, "claim_list", {"agent_id": "tree"}, rid=rid)
                self.assertFalse(call["result"]["isError"])
        finally:
            self._stop_mcp(proc)
        after = json.loads(map_path.read_text(encoding="utf-8"))
        self.assertEqual(after["session_id"], before)
        self.assertTrue(after["session_authoritative"])

    def test_session_map_two_agents_and_update(self):
        run(["--session", "s-tree", "agent", "whoami"], self.repo, agent="tree")
        run(["--session", "s-tree2", "agent", "whoami"], self.repo, agent="tree2")
        one = json.loads((self.repo / ".aw" / "sessions" / "tree.map.json")
                         .read_text(encoding="utf-8"))
        two = json.loads((self.repo / ".aw" / "sessions" / "tree2.map.json")
                         .read_text(encoding="utf-8"))
        self.assertEqual(one["session_id"], "s-tree")
        self.assertEqual(two["session_id"], "s-tree2")

        third = run(["--session", "s-tree-new", "agent", "whoami"],
                    self.repo, agent="tree")
        self.assertIn("多个会话", third.stderr)
        fresh = json.loads((self.repo / ".aw" / "sessions" / "tree.map.json")
                           .read_text(encoding="utf-8"))
        self.assertEqual(fresh["session_id"], "s-tree-new")
        self.assertEqual(len(fresh["sessions"]), 2)
        key = hashlib.sha256(b"s-tree-new").hexdigest()[:16]
        self.assertTrue((self.repo / ".aw" / "sessions" / "by-session" / (key + ".json"))
                        .exists())

    def test_by_session_gc_cap(self):
        folder = self.repo / ".aw" / "sessions" / "by-session"
        folder.mkdir(parents=True, exist_ok=True)
        for i in range(501):
            (folder / ("old-%03d.json" % i)).write_text("{}", encoding="utf-8")
        run(["--session", "gc-real", "agent", "whoami"], self.repo, agent="tree")
        self.assertLessEqual(len(list(folder.glob("*.json"))), 500)

    def test_reverse_session_map_resolves_agent(self):
        run(["--session", "rev-1", "agent", "whoami"], self.repo, agent="tree")
        out = run(["agent", "whoami", "--session", "rev-1", "--json"],
                  self.repo, agent=None)
        self.assertEqual(out.returncode, 0, out.stderr)
        data = json.loads(out.stdout)
        self.assertEqual(data["agent_id"], "tree")
        self.assertEqual(data["session_id"], "rev-1")
        self.assertEqual(data["resolved_by"], "session-map")

    def test_by_session_conflict_not_overwritten(self):
        run(["--session", "shared", "agent", "whoami"], self.repo, agent="tree")
        out = run(["--agent", "tree2", "--session", "shared",
                   "agent", "whoami", "--json"], self.repo, agent=None)
        self.assertIn("已属于", out.stderr)
        other = json.loads((self.repo / ".aw" / "sessions" / "tree2.map.json")
                           .read_text(encoding="utf-8"))
        self.assertFalse(other["session_authoritative"])
        key = hashlib.sha256(b"shared").hexdigest()[:16]
        reverse = json.loads((self.repo / ".aw" / "sessions" / "by-session" / (key + ".json"))
                             .read_text(encoding="utf-8"))
        self.assertEqual(reverse["agent_id"], "tree")
        session = json.loads((self.repo / ".aw" / "sessions" / "tree2.json")
                             .read_text(encoding="utf-8"))
        self.assertFalse(session["session_authoritative"])

    def test_cli_env_agent_not_overridden_by_session_map(self):
        run(["--agent", "tree", "--session", "cli-sid", "agent", "whoami"],
            self.repo, agent=None)
        out = run(["--session", "cli-sid", "agent", "whoami", "--json"],
                  self.repo, agent="other")
        self.assertEqual(out.returncode, 0, out.stderr)
        data = json.loads(out.stdout)
        self.assertEqual(data["agent_id"], "other")
        self.assertEqual(data["resolved_by"], "identity")
        self.assertIn("保留已声明身份", out.stderr)
        key = hashlib.sha256(b"cli-sid").hexdigest()[:16]
        reverse = json.loads((self.repo / ".aw" / "sessions" / "by-session" / (key + ".json"))
                             .read_text(encoding="utf-8"))
        self.assertEqual(reverse["agent_id"], "tree")

    def test_mcp_session_map_resolves_agent(self):
        run(["--session", "mcp-sid", "agent", "whoami"], self.repo, agent="tree")
        proc = self._mcp(agent=None)
        try:
            call = self._mcp_tool(proc, "claim_list", {"session": "mcp-sid"})
            payload = json.loads(call["result"]["content"][0]["text"])
            self.assertEqual(payload["exit_code"], 0, payload)
            self.assertEqual(payload["agent"], "tree")
        finally:
            self._stop_mcp(proc)

    def test_session_map_pi_source(self):
        run(["agent", "whoami"], self.repo, agent="tree", extra_env={
            "AW_SESSION_ID": "", "PI_SESSION_ID": "pi-map"})
        data = json.loads((self.repo / ".aw" / "sessions" / "tree.map.json")
                          .read_text(encoding="utf-8"))
        self.assertEqual(data["session_id"], "pi-map")
        self.assertEqual(data["session_source"], "PI_SESSION_ID")

    def test_mcp_session_param_writes_session_not_map(self):
        proc = self._mcp(agent=None)
        try:
            call = self._mcp_tool(proc, "msg_send", {
                "agent_id": "tree", "session": "mcp-sess",
                "to": "all", "body": "x", "type": "fyi"}, rid=40)
            payload = json.loads(call["result"]["content"][0]["text"])
            self.assertEqual(payload["exit_code"], 0, payload)
        finally:
            self._stop_mcp(proc)
        sess = json.loads((self.repo / ".aw" / "sessions" / "tree.json")
                          .read_text(encoding="utf-8"))
        self.assertEqual(sess["session_id"], "mcp-sess")
        self.assertFalse((self.repo / ".aw" / "sessions" / "tree.map.json").exists())

    def test_session_write_failure_is_soft(self):
        sessions = self.repo / ".aw" / "sessions"
        sessions.mkdir(parents=True, exist_ok=True)
        (sessions / "ba-1.json").mkdir()
        (sessions / "ba-1.map.json").mkdir()
        out = run(["claim", "list"], self.repo, agent="ba-1")
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        self.assertEqual(out.stderr.count("warn:"), 1, out.stderr)

    def test_claim_superseded_kept(self):
        run(["queue", "add", "REQ-001"], self.repo)
        run(["claim", "next"], self.repo, agent="ba-1")
        out = run(["--session", "new-sess", "claim", "doctor", "--repair"],
                  self.repo, agent="ba-1")
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        claim = json.loads((self.repo / ".aw" / "claims" / "REQ-001.json")
                           .read_text(encoding="utf-8"))
        self.assertTrue(claim.get("superseded"))
        self.assertFalse(any(q.get("req") == "REQ-001" for q in
                             json.loads((self.repo / ".aw" / "queue.json")
                                        .read_text(encoding="utf-8"))))

    def _register(self, *names):
        for name in names:
            out = run(["agent", "register", name], self.repo / "BA", agent=None)
            self.assertEqual(out.returncode, 0, out.stderr)

    def test_bus_rejects_subagent_send(self):
        run(["agent", "register", "dev-1", "--role", "dev"], self.repo / "BA", agent=None)
        bad = run(["msg", "send", "--to", "all", "--body", "x"], self.repo, agent="dev-1")
        self.assertEqual(bad.returncode, 1)
        self.assertIn("不能使用 bus", bad.stderr)

    def test_bus_rejects_aw_role_dev(self):
        bad = run(["msg", "send", "--to", "all", "--body", "x"], self.repo,
                  agent="ba-1", extra_env={"AW_ROLE": "dev"})
        self.assertEqual(bad.returncode, 1)
        self.assertIn("只允许 BA", bad.stderr)

    def test_bus_allows_planner(self):
        self._register("planner-1")
        run(["agent", "register", "planner-1", "--role", "planner"], self.repo / "BA", agent=None)
        out = run(["msg", "send", "--to", "all", "--body", "plan"], self.repo, agent="planner-1")
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn("SENT", out.stdout)

    def test_roster_rejects_unknown_recipient(self):
        self._register("ba-1")
        bad = run(["msg", "send", "--to", "ghost", "--body", "x"], self.repo, agent="ba-1")
        self.assertEqual(bad.returncode, 1)
        self.assertIn("未注册", bad.stderr)

    def test_roster_rejects_inactive(self):
        self._register("ba-1", "ba-2")
        run(["agent", "deactivate", "ba-2"], self.repo / "BA", agent=None)
        bad = run(["msg", "send", "--to", "ba-2", "--body", "x"], self.repo, agent="ba-1")
        self.assertEqual(bad.returncode, 1)
        self.assertIn("不是 active", bad.stderr)

    def test_agent_exit_unbinds(self):
        env = {"WT_SESSION": "term-exit"}
        run(["agent", "bind", "ba-1"], self.repo, agent=None, extra_env=env)
        out = run(["agent", "exit"], self.repo, agent=None, extra_env=env)
        self.assertEqual(out.returncode, 0, out.stderr)
        again = run(["agent", "whoami"], self.repo, agent=None, extra_env=env)
        self.assertEqual(again.returncode, 2)

    def test_agent_exit_refuses_with_claims(self):
        run(["queue", "add", "REQ-001"], self.repo, agent="ba-1")
        run(["claim", "next"], self.repo, agent="ba-1")
        out = run(["agent", "exit"], self.repo, agent="ba-1")
        self.assertEqual(out.returncode, 3)
        self.assertIn("认领", out.stderr)

    def test_terminal_binding_resolves(self):
        env = {"WT_SESSION": "term-test-1"}
        run(["agent", "bind", "ba-1"], self.repo, agent=None, extra_env=env)
        out = run(["agent", "whoami"], self.repo, agent=None, extra_env=env)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn("ba-1", out.stdout)
        self.assertIn("terminal", out.stdout)

    def test_terminal_binding_blocks_rename(self):
        env = {"WT_SESSION": "term-test-2"}
        run(["agent", "bind", "ba-1"], self.repo, agent=None, extra_env=env)
        bad = run(["agent", "whoami", "--agent", "ba-2"], self.repo, agent=None, extra_env=env)
        self.assertEqual(bad.returncode, 1)
        self.assertIn("已经绑定", bad.stderr)

    def test_terminal_isolated(self):
        run(["agent", "bind", "ba-1"], self.repo, agent=None, extra_env={"WT_SESSION": "term-A"})
        other = run(["agent", "whoami"], self.repo, agent=None, extra_env={"WT_SESSION": "term-B"})
        self.assertEqual(other.returncode, 2)

    def test_no_bind_allows_explicit(self):
        env = {"WT_SESSION": "term-shared"}
        run(["agent", "bind", "ba-1"], self.repo, agent=None, extra_env=env)
        out = run(["agent", "whoami", "--agent", "ba-2", "--no-bind"], self.repo, agent=None, extra_env=env)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn("ba-2", out.stdout)

    def test_agent_flag_without_env(self):
        out = run(["agent", "whoami", "--agent", "ba-x"], self.repo, agent=None)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn("ba-x", out.stdout)

    # ---- 消息 ----
    def _make_pair(self):
        remote = self.tmp / "remote.git"
        git(["init", "-q", "--bare", str(remote)], self.tmp)
        git(["remote", "add", "origin", str(remote)], self.repo)
        git(["push", "-q", "origin", "--all"], self.repo)
        a, b = self.tmp / "A", self.tmp / "B"
        git(["clone", "-q", str(remote), str(a)], self.tmp)
        git(["clone", "-q", str(remote), str(b)], self.tmp)
        return a, b

    def test_msg_addressing(self):
        a, b = self._make_pair()
        sent = run(["msg", "send", "--to", "pcB", "--type", "fyi", "--body", "hi"], a, agent="pcA")
        self.assertEqual(sent.returncode, 0, sent.stderr)
        inbox_b = run(["msg", "inbox"], b, agent="pcB")
        self.assertIn("→ me", inbox_b.stdout)
        inbox_a = run(["msg", "inbox"], a, agent="pcA")
        self.assertNotIn("fyi", inbox_a.stdout)
        all_a = run(["msg", "list", "--all"], a, agent="pcA")
        self.assertIn("pcB", all_a.stdout)

    def test_msg_cursor(self):
        a, b = self._make_pair()
        run(["msg", "send", "--to", "pcB", "--body", "one"], a, agent="pcA")
        first = run(["msg", "inbox"], b, agent="pcB")
        self.assertIn("→ me", first.stdout)
        second = run(["msg", "inbox"], b, agent="pcB")
        self.assertIn("无消息", second.stdout)

    def test_msg_wait_immediate(self):
        run(["msg", "send", "--to", "ba-1", "--body", "ping"], self.repo, agent="ba-1")
        out = run(["msg", "wait", "--timeout", "3", "--json"], self.repo, agent="ba-1")
        self.assertEqual(out.returncode, 0, out.stderr)
        data = json.loads(out.stdout)
        self.assertTrue(data["found"])
        self.assertEqual(data["messages"][0]["body"], "ping")

    def test_msg_wait_timeout(self):
        out = run(["msg", "wait", "--timeout", "2", "--interval", "1"], self.repo, agent="ba-1")
        self.assertEqual(out.returncode, 3)
        self.assertIn("WAIT_TIMEOUT", out.stdout)

    def test_msg_wait_default_matches_all_types(self):
        """不传 --type 时不能只匹配 fyi：question 也要能等到。"""
        a, b = self._make_pair()
        run(["msg", "send", "--to", "pcB", "--type", "question", "--body", "ping"],
            a, agent="pcA")
        out = run(["msg", "wait", "--timeout", "3", "--json"], b, agent="pcB")
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        self.assertEqual(json.loads(out.stdout)["messages"][0]["type"], "question")

    def test_msg_watch_once(self):
        a, b = self._make_pair()
        run(["msg", "send", "--to", "pcB", "--type", "question", "--body", "ping"],
            a, agent="pcA")
        out = run(["msg", "watch", "--once", "--json"], b, agent="pcB")
        self.assertEqual(out.returncode, 0, out.stderr)
        data = json.loads(out.stdout)
        self.assertEqual(data["count"], 1)
        # 已通知过：再次扫描不应重复输出
        again = run(["msg", "watch", "--once", "--json"], b, agent="pcB")
        self.assertEqual(again.returncode, 3)

    def test_msg_watch_only_my_inbox(self):
        """同机多 agent 各听各的：发给别人的消息不叫醒自己。"""
        a, b = self._make_pair()
        run(["msg", "send", "--to", "pcA", "--body", "for-a"], a, agent="pcA")
        out = run(["msg", "watch", "--once", "--json"], b, agent="pcB")
        self.assertEqual(out.returncode, 3, out.stdout)

    def test_msg_watch_resident_baseline_keeps_backlog(self):
        """常驻首启不弹积压，但积压仍算未通知，`--once` 能补出来。"""
        a, b = self._make_pair()
        run(["msg", "send", "--to", "pcB", "--type", "question", "--body", "backlog"],
            a, agent="pcA")
        resident = run(["msg", "watch", "--interval", "1", "--watch-timeout", "2", "--json"],
                       b, agent="pcB")
        self.assertEqual(resident.returncode, 0, resident.stderr)
        self.assertEqual(resident.stdout.strip(), "")
        backlog = run(["msg", "watch", "--once", "--json"], b, agent="pcB")
        self.assertEqual(backlog.returncode, 0, backlog.stderr)
        self.assertIn("backlog", backlog.stdout)

    def test_msg_watch_once_concurrent_no_duplicate(self):
        """同一 agent 并发 `--once`，同一条消息只能被一路投递。"""
        a, b = self._make_pair()
        run(["msg", "send", "--to", "pcB", "--type", "question", "--body", "once-only"],
            a, agent="pcA")
        env = {k: v for k, v in os.environ.items()
               if k not in ("AW_AGENT_ID", "AW_SESSION_ID", "AW_AGENT_TOKEN")}
        env["AW_AGENT_ID"] = "pcB"
        env["AW_SESSION_ID"] = "sess-pcB"
        procs = [subprocess.Popen(
            [sys.executable, str(AW), "msg", "watch", "--once", "--json"],
            cwd=str(b), stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
            encoding="utf-8", errors="replace", env=env,
        ) for _ in range(2)]
        outs = [p.communicate()[0] for p in procs]
        codes = sorted(p.returncode for p in procs)
        self.assertEqual(codes, [0, 3], outs)
        self.assertEqual(sum("once-only" in o for o in outs), 1)

    def test_msg_ack(self):
        a, b = self._make_pair()
        run(["msg", "send", "--to", "pcB", "--type", "contract-change",
             "--contract", "api", "--version", "2", "--body", "v2"], a, agent="pcA")
        full = run(["msg", "inbox", "--full"], b, agent="pcB").stdout
        mid = full.split("id=")[1].split()[0]
        ack = run(["msg", "ack", mid, "--ok"], b, agent="pcB")
        self.assertEqual(ack.returncode, 0, ack.stderr)
        inbox_a = run(["msg", "inbox"], a, agent="pcA")
        self.assertIn("contract-ack", inbox_a.stdout)

    def test_msg_ack_and_reply_preserve_original_ref(self):
        a, b = self._make_pair()
        sent = run(["msg", "send", "--to", "pcB", "--type", "contract-change",
                    "--contract", "api", "--version", "2", "--thread", "thr-1",
                    "--subject", "Review\r\nnext", "--ref", "BA/contracts/example.md",
                    "--body", "v2"], a, agent="pcA")
        self.assertEqual(sent.returncode, 0, sent.stderr)
        mid = re.search(r"SENT(?:_LOCAL)? ([0-9a-f]+)", sent.stdout).group(1)
        src = json.loads(run(["msg", "show", mid], a, agent="pcA").stdout)
        self.assertEqual(src["ref"], "BA/contracts/example.md")
        ack = run(["msg", "ack", mid, "--ok", "--note", "OK\nReviewed"], b, agent="pcB")
        self.assertEqual(ack.returncode, 0, ack.stdout + ack.stderr)
        ack_id = re.search(r"ACK ([0-9a-f]+) ->", ack.stdout).group(1)
        ack_show = json.loads(run(["msg", "show", ack_id], a, agent="pcA").stdout)
        self.assertEqual(ack_show["ref"], src["ref"])
        self.assertEqual(ack_show["thread"], "thr-1")
        self.assertEqual(ack_show["re"], mid)
        self.assertEqual(ack_show["subject"], "ack " + mid)
        self.assertEqual(ack_show["body"], "OK\nReviewed")

        question = run(["msg", "send", "--to", "pcB", "--type", "question",
                        "--subject", "Q\r\nnext", "--ref", "BA/demands/x/notes.md",
                        "--thread", "thr-2", "--body", "q"], a, agent="pcA")
        self.assertEqual(question.returncode, 0, question.stderr)
        qid = re.search(r"SENT(?:_LOCAL)? ([0-9a-f]+)", question.stdout).group(1)
        qsrc = json.loads(run(["msg", "show", qid], a, agent="pcA").stdout)
        reply = run(["msg", "reply", qid, "--body", "r"], b, agent="pcB")
        self.assertEqual(reply.returncode, 0, reply.stdout + reply.stderr)
        reply_id = re.search(r"REPLIED ([0-9a-f]+) ->", reply.stdout).group(1)
        reply_show = json.loads(run(["msg", "show", reply_id], a, agent="pcA").stdout)
        self.assertEqual(reply_show["ref"], qsrc["ref"])
        self.assertEqual(reply_show["thread"], "thr-2")
        self.assertEqual(reply_show["re"], qid)
        self.assertEqual(reply_show["subject"], "re: Q next")

    def test_inbox_json(self):
        run(["msg", "send", "--to", "all", "--body", "x"], self.repo, agent="ba-1")
        out = run(["msg", "inbox", "--json", "--no-advance"], self.repo, agent="ba-1")
        data = json.loads(out.stdout)
        self.assertEqual(data["count"], 1)
        self.assertEqual(data["messages"][0]["body"], "x")
        again = run(["msg", "inbox", "--json"], self.repo, agent="ba-1")
        self.assertEqual(json.loads(again.stdout)["count"], 1)
        empty = run(["msg", "inbox", "--json"], self.repo, agent="ba-1")
        self.assertEqual(json.loads(empty.stdout)["count"], 0)

    def test_unread_gate_blocks_claim(self):
        run(["queue", "add", "REQ-001"], self.repo, agent="ba-1")
        run(["msg", "send", "--to", "ba-1", "--body", "look"], self.repo, agent="ba-1")
        blocked = run(["claim", "next"], self.repo, agent="ba-1")
        self.assertEqual(blocked.returncode, 4, blocked.stdout)
        self.assertIn("UNREAD_MESSAGES", blocked.stdout)
        run(["msg", "inbox"], self.repo, agent="ba-1")
        ok = run(["claim", "next"], self.repo, agent="ba-1")
        self.assertIn("CLAIMED", ok.stdout)

    def _inject(self, text, name="injected.md"):
        outbox = self.repo / ".aw" / "outbox"
        outbox.mkdir(parents=True, exist_ok=True)
        (outbox / name).write_text(text, encoding="utf-8")
        run(["msg", "flush"], self.repo, agent="ba-1")

    def test_inbox_out_of_order_not_lost(self):
        run(["msg", "send", "--to", "ba-1", "--body", "first"], self.repo, agent="ba-1")
        run(["msg", "inbox"], self.repo, agent="ba-1")
        text = "\n".join([
            "[msg] fyi clock-skew -> ba-1", "", "---", "id: deadbeef",
            "from: ba-2", "to: [ba-1]", "at: 2026-10-20T00:00:00Z", "type: fyi",
            "---", "older but later",
        ])
        self._inject(text)
        out = run(["msg", "inbox", "--full"], self.repo, agent="ba-1")
        self.assertIn("deadbeef", out.stdout)

    def test_inbox_limit_shows_oldest_first(self):
        for body in ("m1", "m2", "m3"):
            run(["msg", "send", "--to", "ba-1", "--body", body], self.repo, agent="ba-1")
        first = run(["msg", "inbox", "--limit", "2", "--full"], self.repo, agent="ba-1")
        self.assertIn("m1", first.stdout)
        self.assertIn("m2", first.stdout)
        self.assertNotIn("m3", first.stdout)
        second = run(["msg", "inbox", "--limit", "2", "--full"], self.repo, agent="ba-1")
        self.assertIn("m3", second.stdout)

    def test_inbox_filters_preserve_read_history(self):
        def inbox(*options):
            out = run(["msg", "inbox", "--json", *options], self.repo, agent="ba-1")
            self.assertEqual(out.returncode, 0, out.stderr)
            return [m["body"] for m in json.loads(out.stdout)["messages"]]

        self._inject("\n".join([
            "[msg] fyi old -> ba-1", "", "---", "id: abc12345",
            "from: planner", "to: [ba-1]", "at: 2020-01-01T00:00:00Z", "type: fyi",
            "---", "old",
        ]))
        for sender, body in (("ba-2", "read"), ("planner", "target"),
                             ("planner", "later"), ("ba-2", "other")):
            out = run(["msg", "send", "--to", "ba-1", "--body", body], self.repo, agent=sender)
            self.assertEqual(out.returncode, 0, out.stderr)
        self.assertEqual(inbox("--limit", "2"), ["old", "read"])
        self.assertEqual(inbox("--sender", "planner", "--since", "2021-01-01T00:00:00Z",
                               "--limit", "1"), ["target"])
        self.assertEqual(inbox(), ["later", "other"])

    def test_wait_consume_preserves_local_read_history(self):
        self._set_transport({"transport": {"mode": "local"}})
        run(["msg", "send", "--to", "ba-1", "--body", "local"], self.repo, agent="ba-2")
        first = run(["msg", "inbox", "--json"], self.repo, agent="ba-1")
        self.assertEqual(json.loads(first.stdout)["messages"][0]["body"], "local")
        self._set_transport({"transport": {"mode": "bus"}})
        run(["msg", "send", "--to", "ba-1", "--body", "target"], self.repo, agent="planner")
        found = run(["msg", "wait", "--sender", "planner", "--consume", "--timeout", "1",
                     "--json"], self.repo, agent="ba-1")
        self.assertEqual(json.loads(found.stdout)["messages"][0]["body"], "target")
        remaining = run(["msg", "inbox", "--json"], self.repo, agent="ba-1")
        self.assertEqual(json.loads(remaining.stdout)["messages"], [])

    def test_read_state_is_per_agent(self):
        run(["msg", "send", "--to", "all", "--body", "broadcast"], self.repo, agent="ba-1")
        run(["msg", "inbox"], self.repo, agent="ba-1")
        other = run(["msg", "inbox", "--full"], self.repo, agent="ba-2")
        self.assertIn("broadcast", other.stdout)

    def test_msg_ref_must_be_relative(self):
        bad = run(["msg", "send", "--to", "all", "--body", "x",
                   "--ref", "C:\\proj\\BA\\a.md"], self.repo, agent="ba-1")
        self.assertEqual(bad.returncode, 1)
        self.assertIn("绝对路径", bad.stderr)

    def test_msg_ref_normalizes_repo_root(self):
        run(["msg", "send", "--to", "all", "--body", "x",
             "--ref", "<repo-root>/BA/contracts/a.md"], self.repo, agent="ba-1")
        out = run(["msg", "list", "--all", "--json"], self.repo, agent="ba-1")
        self.assertIn('"ref": "BA/contracts/a.md"', out.stdout)

    def _with_remote(self):
        bare = self.tmp / "origin.git"
        git(["init", "--bare", "-q", str(bare)], self.repo)
        git(["remote", "add", "origin", str(bare)], self.repo)
        git(["push", "-q", "origin", "--all"], self.repo)
        return bare

    def test_watch_wakes_only_new(self):
        run(["msg", "send", "--to", "ba-2", "--type", "fyi", "--body", "old"],
            self.repo, agent="ba-1")
        seed = run(["watch", "--once", "--json"], self.repo, agent=None)
        self.assertEqual(seed.returncode, 0, seed.stderr)
        self.assertEqual(seed.stdout.strip(), "")
        run(["msg", "send", "--to", "ba-2", "--type", "question", "--body", "new"],
            self.repo, agent="ba-1")
        woke = run(["watch", "--once", "--json"], self.repo, agent=None)
        self.assertIn('"agent": "ba-2"', woke.stdout)
        self.assertIn('"type": "question"', woke.stdout)

    def test_watch_status_and_wake_dir(self):
        before = run(["watch", "--status", "--json"], self.repo, agent=None)
        self.assertEqual(before.returncode, 3)
        self.assertEqual(json.loads(before.stdout)["status"], "UNKNOWN")

        run(["watch", "--once"], self.repo, agent=None)
        sent = run(["msg", "send", "--to", "ba-2", "--type", "question",
                    "--body", "wake me"], self.repo, agent="ba-1")
        mid = re.search(r"SENT(?:_LOCAL)? ([0-9a-f]+)", sent.stdout).group(1)

        out = run(["watch", "--once", "--wake-dir", ".aw/wake"], self.repo, agent=None)
        self.assertEqual(out.returncode, 0, out.stderr)
        path = self.repo / ".aw" / "wake" / "ba-2.json"
        self.assertTrue(path.exists())
        data = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(data["messages"][-1]["id"], mid)

        after = run(["watch", "--status", "--json"], self.repo, agent=None)
        self.assertEqual(after.returncode, 3)
        self.assertEqual(json.loads(after.stdout)["status"], "STOPPED")

    def test_watch_ensure_and_stop(self):
        try:
            out = run(["watch", "--ensure", "--interval", "1", "--json"],
                      self.repo, agent=None)
            self.assertEqual(out.returncode, 0, out.stderr)
            self.assertIn("STARTED", out.stdout)
            st = json.loads(run(["watch", "--status", "--json"],
                                self.repo, agent=None).stdout)
            self.assertEqual(st["status"], "RUNNING")
            again = run(["watch", "--ensure", "--interval", "1"], self.repo, agent=None)
            self.assertIn("WATCH_RUNNING", again.stdout)
        finally:
            run(["watch", "--stop"], self.repo, agent=None)

    def test_next_req_sees_remote_demand(self):
        bare = self._with_remote()
        other = self.tmp / "other"
        git(["clone", "-q", str(bare), str(other)], self.repo)
        git(["checkout", "-q", "demand"], other)
        (other / "demands" / "REQ-007-x").mkdir(parents=True)
        (other / "demands" / "REQ-007-x" / "demand.md").write_text("# x", encoding="utf-8")
        git(["add", "."], other)
        git(["-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", "REQ-007"], other)
        git(["push", "-q", "origin", "demand"], other)
        out = run(["next-req"], self.repo, agent="ba-1")
        self.assertEqual(out.stdout.strip(), "REQ-008", out.stderr)

    def test_next_req_reserve_remote(self):
        self._with_remote()
        first = run(["next-req", "--reserve"], self.repo, agent="ba-1")
        self.assertEqual(first.returncode, 0, first.stderr)
        self.assertEqual(first.stdout.strip(), "REQ-001")
        reg = git(["show", "origin/demand:dispatch/req-registry.md"], self.repo).stdout
        self.assertIn("REQ-001 | _reserved_", reg)
        second = run(["next-req", "--reserve"], self.repo, agent="ba-1")
        self.assertEqual(second.stdout.strip(), "REQ-002", second.stderr)

    def test_claim_blocked_by_pending_reply(self):
        run(["msg", "send", "--to", "ba-2", "--type", "question",
             "--body", "行不行"], self.repo, agent="ba-1")
        run(["queue", "add", "REQ-001"], self.repo, agent="ba-1")
        blocked = run(["claim", "next"], self.repo, agent="ba-2")
        self.assertEqual(blocked.returncode, 4)
        self.assertIn("PENDING_REPLIES", blocked.stdout)
        run(["msg", "inbox"], self.repo, agent="ba-2")
        ok = run(["claim", "next", "--ignore-pending"], self.repo, agent="ba-2")
        self.assertEqual(ok.returncode, 0, ok.stderr)
        self.assertIn("CLAIMED", ok.stdout)

    def test_exit_blocked_by_pending_reply(self):
        run(["msg", "send", "--to", "ba-2", "--type", "question",
             "--body", "行不行"], self.repo, agent="ba-1")
        blocked = run(["agent", "exit"], self.repo, agent="ba-2")
        self.assertEqual(blocked.returncode, 3)
        self.assertIn("未回复", blocked.stderr)
        forced = run(["agent", "exit", "--force"], self.repo, agent="ba-2")
        self.assertEqual(forced.returncode, 0, forced.stderr)

    def test_msg_expect_pending_reply(self):
        sent = run(["msg", "send", "--to", "ba-2", "--type", "question",
                    "--body", "这样拆行不行？"], self.repo, agent="ba-1")
        mid = re.search(r"SENT(?:_LOCAL)? ([0-9a-f]+)", sent.stdout).group(1)
        show = json.loads(run(["msg", "show", mid], self.repo, agent="ba-1").stdout)
        self.assertEqual(show["expect"], "reply")
        pend = json.loads(run(["msg", "pending", "--json"], self.repo, agent="ba-2").stdout)
        self.assertEqual(pend["count"], 1)
        reply = run(["msg", "reply", mid, "--body", "可以，按这个拆"], self.repo, agent="ba-2")
        self.assertEqual(reply.returncode, 0, reply.stderr)
        pend2 = json.loads(run(["msg", "pending", "--json"], self.repo, agent="ba-2").stdout)
        self.assertEqual(pend2["count"], 0)

    def test_msg_fyi_expects_none(self):
        sent = run(["msg", "send", "--to", "ba-2", "--type", "fyi",
                    "--body", "知会一下"], self.repo, agent="ba-1")
        mid = re.search(r"SENT(?:_LOCAL)? ([0-9a-f]+)", sent.stdout).group(1)
        show = json.loads(run(["msg", "show", mid], self.repo, agent="ba-1").stdout)
        self.assertEqual(show["expect"], "none")

    def test_msg_doctor_and_lint_bad(self):
        run(["msg", "send", "--to", "ba-2", "--type", "fyi", "--body", "ok"],
            self.repo, agent="ba-1")
        tip = git(["rev-parse", "bus"], self.repo).stdout.strip()
        bad = ("id: deadbeef\nfrom: x\nto: [y]\nat: 2026-10-29T00:00:00Z\n"
               "type: status\n---\nbody")
        sha = git(["commit-tree", "4b825dc642cb6eb9a060e54bf8d69288fbee4904",
                   "-p", tip, "-m", bad], self.repo).stdout.strip()
        git(["update-ref", "refs/heads/bus", sha], self.repo)
        doctor = run(["msg", "doctor"], self.repo, agent=None)
        self.assertEqual(doctor.returncode, 1)
        self.assertIn("invalid", doctor.stdout)
        lint = run(["msg", "lint", "--rev", sha], self.repo, agent=None)
        self.assertEqual(lint.returncode, 1)
        self.assertIn("INVALID", lint.stdout)

    def test_msg_flush_idempotent(self):
        run(["msg", "send", "--to", "ba-2", "--type", "fyi", "--body", "x"],
            self.repo, agent="ba-1")
        text = git(["log", "-1", "bus", "--format=%B"], self.repo).stdout
        outbox = self.repo / ".aw" / "outbox"
        outbox.mkdir(parents=True, exist_ok=True)
        (outbox / "dup.md").write_text(text, encoding="utf-8")
        out = run(["msg", "flush"], self.repo, agent="ba-1")
        self.assertEqual(out.returncode, 0, out.stderr)
        count = git(["rev-list", "--count", "bus"], self.repo).stdout.strip()
        self.assertEqual(count, "1")
        self.assertEqual(list(outbox.glob("*.md")), [])

    def test_msg_flush_cleans_landed_keeps_pending(self):
        run(["msg", "send", "--to", "ba-2", "--type", "fyi", "--body", "already"],
            self.repo, agent="ba-1")
        landed_text = git(["log", "-1", "bus", "--format=%B"], self.repo).stdout
        outbox = self.repo / ".aw" / "outbox"
        outbox.mkdir(parents=True, exist_ok=True)
        (outbox / "a-stale.md").write_text(landed_text, encoding="utf-8")
        pending_text = "\n".join([
            "[msg] fyi pending -> ba-2", "", "---", "id: cafebabe",
            "from: ba-2", "to: [ba-2]", "at: 2026-10-21T00:00:00Z", "type: fyi",
            "---", "pending body",
        ])
        (outbox / "b-pending.md").write_text(pending_text, encoding="utf-8")
        out = run(["msg", "flush"], self.repo, agent="ba-1")
        self.assertEqual(out.returncode, 0, out.stderr)
        count = git(["rev-list", "--count", "bus"], self.repo).stdout.strip()
        self.assertEqual(count, "2")
        self.assertEqual(list(outbox.glob("*.md")), [])
        listed = run(["msg", "list", "--all", "--full"], self.repo, agent="ba-1")
        self.assertIn("already", listed.stdout)
        self.assertIn("pending body", listed.stdout)
        self.assertEqual(listed.stdout.count("already"), 1)

    def test_bus_cache_cursor_reused_without_rebuild(self):
        run(["msg", "send", "--to", "ba-2", "--type", "fyi", "--body", "cache"],
            self.repo, agent="ba-1")
        listed = run(["msg", "list", "--all", "--full"], self.repo, agent="ba-1")
        self.assertEqual(listed.returncode, 0, listed.stderr)
        cache = self.repo / ".aw" / "bus-cache" / "messages.ndjson"
        self.assertTrue(cache.exists())
        cache.write_text(cache.read_text(encoding="utf-8") + "BROKEN_SENTINEL\n",
                         encoding="utf-8")
        again = run(["msg", "list", "--all", "--full"], self.repo, agent="ba-1")
        self.assertEqual(again.returncode, 0, again.stderr)
        self.assertIn("cache", again.stdout)
        self.assertIn("BROKEN_SENTINEL", cache.read_text(encoding="utf-8"))

    def test_hook_install(self):
        out = run(["hook", "install"], self.repo, agent=None)
        self.assertEqual(out.returncode, 0, out.stderr)
        status = run(["hook", "status"], self.repo, agent=None)
        self.assertEqual(status.returncode, 0, status.stdout + status.stderr)
        rel = git(["rev-parse", "--git-path", "hooks/pre-push"], self.repo).stdout.strip()
        hook = Path(rel)
        if not hook.is_absolute():
            hook = self.repo / hook
        self.assertTrue(hook.exists())

    def test_msg_pending_groups_and_override(self):
        run(["msg", "send", "--to", "ba-2", "--type", "fyi", "--expect", "ack",
             "--body", "请确认"], self.repo, agent="ba-1")
        run(["msg", "send", "--to", "ba-2", "--type", "question",
             "--body", "怎么拆"], self.repo, agent="ba-1")
        data = json.loads(run(["msg", "pending", "--json"], self.repo, agent="ba-2").stdout)
        self.assertEqual(data["count"], 2)
        self.assertEqual(data["groups"]["reply"], 1)
        self.assertEqual(data["groups"]["ack"], 1)
        fyi = next(m for m in data["messages"] if m["type"] == "fyi")
        self.assertTrue(fyi["override"])
        self.assertEqual(fyi["expect_default"], "none")

    def test_msg_subject_multiline_normalized_and_thread_preserved(self):
        sent = run(["msg", "send", "--to", "ba-2", "--type", "question",
                    "--subject", "第一行标题\r\n第二行标题", "--body", "第一行\n第二行"],
                   self.repo, agent="ba-1")
        self.assertEqual(sent.returncode, 0, sent.stderr)
        mid = re.search(r"SENT(?:_LOCAL)? ([0-9a-f]+)", sent.stdout).group(1)
        show = json.loads(run(["msg", "show", mid], self.repo, agent="ba-1").stdout)
        self.assertEqual(show["subject"], "第一行标题 第二行标题")
        self.assertEqual(show["body"], "第一行\n第二行")
        raw = git(["log", "-1", "bus", "--format=%B"], self.repo).stdout
        self.assertTrue(raw.startswith("[msg] question 第一行标题 第二行标题 -> ba-2"), raw[:120])
        self.assertIn("subject: 第一行标题 第二行标题", raw)
        doctor = run(["msg", "doctor"], self.repo, agent=None)
        self.assertEqual(doctor.returncode, 0, doctor.stdout + doctor.stderr)
        reply = run(["msg", "reply", mid, "--body", "收到"], self.repo, agent="ba-2")
        self.assertEqual(reply.returncode, 0, reply.stderr)
        reply_id = re.search(r"REPLIED ([0-9a-f]+) ->", reply.stdout).group(1)
        reply_show = json.loads(run(["msg", "show", reply_id], self.repo, agent="ba-2").stdout)
        self.assertEqual(reply_show["thread"], mid)
        self.assertEqual(reply_show["subject"], "re: 第一行标题 第二行标题")
        self.assertNotIn("\n", reply_show["subject"])

    def test_msg_legacy_multiline_subject_recovered_without_rewrite(self):
        run(["msg", "send", "--to", "ba-2", "--type", "fyi", "--body", "ok"],
            self.repo, agent="ba-1")
        tip = git(["rev-parse", "bus"], self.repo).stdout.strip()
        legacy = (
            "[msg] question 旧标题第一行\n"
            "（警告：1 条 bus 消息无法解析） -> ba-2\n\n"
            "---\nid: deadbeef\nfrom: ba-1\nto: [ba-2]\n"
            "at: 2026-12-28T10:00:00Z\ntype: question\nexpect: reply\n---\n"
            "历史正文\n第二行"
        )
        sha = git(["commit-tree", "4b825dc642cb6eb9a060e54bf8d69288fbee4904",
                   "-p", tip, "-m", legacy], self.repo).stdout.strip()
        git(["update-ref", "refs/heads/bus", sha], self.repo)
        listed = run(["msg", "list", "--all", "--json"], self.repo, agent="ba-1")
        self.assertEqual(listed.returncode, 0, listed.stderr)
        payload = json.loads(listed.stdout)
        message = next(m for m in payload["messages"] if m.get("id") == "deadbeef")
        self.assertEqual(message["body"], "历史正文\n第二行")
        self.assertIn("旧标题第一行", message["subject"])
        self.assertNotIn("\n", message["subject"])
        shown = run(["msg", "show", "deadbeef"], self.repo, agent="ba-1")
        self.assertEqual(shown.returncode, 0, shown.stderr)
        self.assertEqual(json.loads(shown.stdout)["body"], "历史正文\n第二行")
        doctor = run(["msg", "doctor"], self.repo, agent=None)
        self.assertEqual(doctor.returncode, 0, doctor.stdout + doctor.stderr)
        reply = run(["msg", "reply", "deadbeef", "--body", "已读并回复"],
                    self.repo, agent="ba-2")
        self.assertEqual(reply.returncode, 0, reply.stderr)
        reply_id = re.search(r"REPLIED ([0-9a-f]+) ->", reply.stdout).group(1)
        reply_show = json.loads(run(["msg", "show", reply_id], self.repo, agent="ba-2").stdout)
        self.assertEqual(reply_show["thread"], "deadbeef")
        self.assertEqual(reply_show["body"], "已读并回复")
        self.assertNotIn("\n", reply_show["subject"])
        self.assertIn("re: ", reply_show["subject"])

    def test_msg_json_stdout_clean_when_bus_warning_present(self):
        run(["msg", "send", "--to", "ba-2", "--type", "fyi", "--body", "ok"],
            self.repo, agent="ba-1")
        tip = git(["rev-parse", "bus"], self.repo).stdout.strip()
        bad = ("id: deadbeef\nfrom: x\nto: [y]\nat: 2026-10-29T00:00:00Z\n"
               "type: status\n---\nbody")
        sha = git(["commit-tree", "4b825dc642cb6eb9a060e54bf8d69288fbee4904",
                   "-p", tip, "-m", bad], self.repo).stdout.strip()
        git(["update-ref", "refs/heads/bus", sha], self.repo)
        out = run(["msg", "list", "--all", "--json"], self.repo, agent="ba-1")
        self.assertEqual(out.returncode, 0, out.stderr)
        data = json.loads(out.stdout)
        self.assertIn("messages", data)
        self.assertIn("无法解析", out.stderr)
        self.assertNotIn("无法解析", out.stdout)

    def test_mcp_lease_grant_requires_structured_success(self):
        self._team_with_remote()
        run(["queue", "add", "REQ-001"], self.repo, agent="ba-1")
        requested = run(["lease", "request", "REQ-001"], self.repo, agent="ba-1")
        self.assertEqual(requested.returncode, 0, requested.stderr)
        proc = self._mcp(agent="planner-1")
        try:
            bad = self._mcp_tool(proc, "lease_grant", {"req": "REQ-999"})
            self.assertTrue(bad["result"]["isError"])
            payload = json.loads(bad["result"]["content"][0]["text"])
            self.assertFalse(payload["ok"])
            self.assertEqual(payload["exit_code"], 3)
            self.assertNotIn("LEASED", payload["stdout"])
            good = self._mcp_tool(proc, "lease_grant", {"req": "REQ-001"}, rid=11)
            self.assertFalse(good["result"]["isError"])
            payload = json.loads(good["result"]["content"][0]["text"])
            self.assertTrue(payload["ok"])
            self.assertEqual(payload["exit_code"], 0)
            self.assertRegex(payload["stdout"],
                             r"^LEASED L-\d{4}-[0-9a-f]{6} REQ-001 -> ba-1 ")
        finally:
            self._stop_mcp(proc)

    def test_msg_send_downgrade_warning(self):
        out = run(["msg", "send", "--to", "ba-2", "--type", "handoff",
                   "--expect", "ack", "--body", "交接"], self.repo, agent="ba-1")
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn("降级", out.stderr)

    def test_msg_body_too_large_hint(self):
        bad = run(["msg", "send", "--to", "all", "--body", "x" * 2001], self.repo, agent="ba-1")
        self.assertEqual(bad.returncode, 1)
        self.assertIn("2001", bad.stderr)
        self.assertIn("BA/demands", bad.stderr)

    def test_msg_body_ignores_fenced_paths(self):
        body = "看日志：\n\n```text\nC:\\Users\\me\\a.txt\n```\n\n是啥问题？"
        out = run(["msg", "send", "--to", "all", "--body", body], self.repo, agent="ba-1")
        self.assertEqual(out.returncode, 0, out.stderr)

    def test_msg_body_rejects_abs_path(self):
        bad = run(["msg", "send", "--to", "all",
                   "--body", "见 C:\\Users\\me\\proj\\a.md"], self.repo, agent="ba-1")
        self.assertEqual(bad.returncode, 1)
        self.assertIn("绝对路径", bad.stderr)

    def test_manifest_demand_dir_is_relative(self):
        run(["queue", "add", "REQ-001"], self.repo, agent="ba-1")
        run(["claim", "next"], self.repo, agent="ba-1")
        manifest = json.loads((self.repo / "feature-REQ-001" / "feature-meta" / "manifest.json")
                              .read_text(encoding="utf-8"))
        self.assertTrue(manifest["demand_dir"].startswith("BA/demands/"), manifest["demand_dir"])
        self.assertNotIn(":", manifest["demand_dir"])

    def test_bus_has_no_files(self):
        a, _ = self._make_pair()
        run(["msg", "send", "--to", "all", "--body", "x"], a, agent="pcA")
        tree = git(["ls-tree", "-r", "--name-only", "origin/bus"], a).stdout.strip()
        self.assertEqual(tree, "")

    def test_msg_offline_queue(self):
        a, _ = self._make_pair()
        git(["remote", "set-url", "origin", (self.tmp / "missing.git").as_uri()], a)
        out = run(["msg", "send", "--to", "all", "--body", "offline"], a, agent="pcA")
        self.assertEqual(out.returncode, 3)
        self.assertIn("QUEUED", out.stdout)
        git(["remote", "set-url", "origin", str(self.tmp / "remote.git")], a)
        flush = run(["msg", "flush"], a, agent="pcA")
        self.assertEqual(flush.returncode, 0, flush.stderr)

    # ---- 契约 ----
    def _contract(self, version="2", consumers="[pcB]"):
        base = self.repo / "BA" / "contracts" / "api"
        base.mkdir(parents=True, exist_ok=True)
        (base / "v1.md").write_text("# api v1\n- owner: pcA\n- consumers: %s\n" % consumers, encoding="utf-8")
        (base / ("v%s.md" % version)).write_text(
            "# api v%s\n- owner: pcA\n- consumers: %s\n- status: ratified\n" % (version, consumers),
            encoding="utf-8")
        (base / "CURRENT").write_text("v%s" % version, encoding="utf-8")

    def _feature(self, name="feature-REQ-001", agent="pcB", pins=None):
        git(["worktree", "add", name, "-b", "feature/%s" % name.replace("feature-", ""), "develop"], self.repo)
        d = self.repo / name / "feature-meta"
        d.mkdir(parents=True, exist_ok=True)
        payload = {"req": name.replace("feature-", ""), "agent_id": agent}
        if pins is not None:
            payload["contracts"] = pins
        (d / "manifest.json").write_text(__import__("json").dumps(payload), encoding="utf-8")

    def test_contract_pin_behind(self):
        self._contract("2")
        self._feature(pins={"api": 1})
        out = run(["contract", "check", "--no-fetch"], self.repo)
        self.assertEqual(out.returncode, 1)
        self.assertIn("pin v1 < current v2", out.stdout)

    def test_contract_clean(self):
        self._contract("2")
        self._feature(pins={"api": 2})
        out = run(["contract", "check", "--no-fetch"], self.repo)
        self.assertEqual(out.returncode, 0, out.stdout)

    def test_contract_missing_pin(self):
        self._contract("2")
        self._feature(pins={})
        out = run(["contract", "check", "--no-fetch"], self.repo)
        self.assertEqual(out.returncode, 1)
        self.assertIn("未在 manifest 里 pin", out.stdout)

    def test_contract_missing_version_file(self):
        self._contract("2")
        (self.repo / "BA" / "contracts" / "api" / "v2.md").unlink()
        out = run(["contract", "check", "--no-fetch"], self.repo)
        self.assertEqual(out.returncode, 1)
        self.assertIn("不存在", out.stdout)


    # ---- 消息通道：本地 inbox / transport / presence ----
    def _set_transport(self, data):
        path = self.repo / ".aw" / "config.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")

    def _bus_count(self):
        out = git(["rev-list", "--count", "bus"], self.repo)
        return out.stdout.strip() if out.returncode == 0 else "0"

    def test_transport_status_defaults(self):
        out = run(["transport", "status", "--json"], self.repo, agent=None)
        self.assertEqual(out.returncode, 0, out.stderr)
        data = json.loads(out.stdout)
        self.assertEqual(data["mode"], "auto")
        self.assertTrue(data["bus_enabled"])
        self.assertFalse(data["mqtt_configured"])
        self.assertTrue(data["paho"])
        self.assertTrue(data["project_id"].startswith("p-"))

    def test_transport_set_and_disable(self):
        out = run(["transport", "set", "--mqtt-host", "127.0.0.1",
                   "--mqtt-port", "1883", "--no-mqtt-tls"], self.repo, agent=None)
        self.assertEqual(out.returncode, 0, out.stderr)
        cfg = json.loads((self.repo / ".aw" / "config.json").read_text(encoding="utf-8"))
        self.assertEqual(cfg["mqtt"]["host"], "127.0.0.1")
        self.assertEqual(cfg["mqtt"]["port"], 1883)
        self.assertFalse(cfg["mqtt"]["tls"])
        self.assertTrue(cfg["mqtt"]["enabled"])
        status = json.loads(run(["transport", "status", "--json"],
                                self.repo, agent=None).stdout)
        self.assertTrue(status["mqtt_configured"])
        run(["transport", "set", "--mqtt-disable"], self.repo, agent=None)
        status = json.loads(run(["transport", "status", "--json"],
                                self.repo, agent=None).stdout)
        self.assertFalse(status["mqtt_configured"])

    def test_local_mode_does_not_write_bus(self):
        self._set_transport({"transport": {"mode": "local"}})
        before = self._bus_count()
        sent = run(["msg", "send", "--to", "ba-test", "--body", "local-only"],
                   self.repo, agent="ba-test")
        self.assertEqual(sent.returncode, 0, sent.stderr)
        self.assertIn("SENT_LOCAL", sent.stdout)
        self.assertEqual(self._bus_count(), before)
        inbox = json.loads(run(["msg", "inbox", "--json"], self.repo,
                               agent="ba-test").stdout)
        self.assertEqual(inbox["count"], 1)
        self.assertEqual(inbox["messages"][0]["body"], "local-only")
        self.assertEqual(list((self.repo / ".aw" / "outbox").glob("*.md")), [])

    def test_local_inbox_watch_once(self):
        folder = self.repo / ".aw" / "inbox" / "ba-test"
        folder.mkdir(parents=True, exist_ok=True)
        msg = {
            "id": "abc12345", "from": "ba-2", "to": ["ba-test"],
            "at": "2026-11-17T00:00:00Z", "type": "question",
            "expect": "reply", "body": "only-local", "subject": "local",
        }
        (folder / "abc12345.json").write_text(json.dumps(msg), encoding="utf-8")
        out = run(["msg", "watch", "--once", "--json"], self.repo, agent="ba-test")
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn("only-local", out.stdout)
        inbox = json.loads(run(["msg", "inbox", "--json"], self.repo,
                               agent="ba-test").stdout)
        self.assertEqual(inbox["count"], 1)
        self.assertEqual(inbox["messages"][0]["id"], "abc12345")
        again = run(["msg", "watch", "--once", "--json"], self.repo, agent="ba-test")
        self.assertEqual(again.returncode, 3)

    def test_auto_falls_back_to_bus_when_mqtt_down(self):
        self._set_transport({
            "transport": {"mode": "auto"},
            "mqtt": {"enabled": True, "host": "127.0.0.1", "port": 1, "tls": False},
        })
        sent = run(["msg", "send", "--to", "ba-test", "--body", "fallback"],
                   self.repo, agent="ba-test")
        self.assertEqual(sent.returncode, 0, sent.stdout + sent.stderr)
        self.assertIn("降级", sent.stderr)
        self.assertEqual(self._bus_count(), "1")
        state = json.loads((self.repo / ".aw" / "transport-state.json").read_text(encoding="utf-8"))
        self.assertGreater(state["mqtt_down_until"], 0)

    def test_mqtt_failure_keeps_bus_audit(self):
        self._set_transport({
            "transport": {"mode": "mqtt"},
            "mqtt": {"enabled": True, "host": "127.0.0.1", "port": 1, "tls": False},
        })
        out = run(["msg", "send", "--to", "ba-test", "--body", "mqtt-fail"],
                  self.repo, agent="ba-test")
        self.assertEqual(out.returncode, 1)
        self.assertIn("bus 状态", out.stderr)
        self.assertEqual(self._bus_count(), "1")
        inbox = json.loads(run(["msg", "inbox", "--json"], self.repo,
                               agent="ba-test").stdout)
        self.assertEqual(inbox["count"], 1)

    def test_agent_handoff_and_resume(self):
        sent = run(["msg", "send", "--to", "ba-test", "--type", "question",
                    "--body", "handoff-test"], self.repo, agent="ba-2")
        self.assertEqual(sent.returncode, 0, sent.stderr)
        watched = run(["msg", "watch", "--once", "--json"], self.repo, agent="ba-test")
        self.assertEqual(watched.returncode, 0, watched.stderr)
        old = run(["agent", "handoff", "--note", "shift end",
                   "--next-step", "answer the question", "--json"],
                  self.repo, agent="ba-test")
        self.assertEqual(old.returncode, 0, old.stderr)
        data = json.loads(old.stdout)
        self.assertEqual(data["agent_id"], "ba-test")
        self.assertEqual(data["current_req"], "")
        self.assertGreaterEqual(len(data["unresolved"]), 1)
        self.assertTrue((self.repo / ".aw" / "handoff" / "ba-test.json").exists())
        sess = json.loads((self.repo / ".aw" / "sessions" / "ba-test.json")
                          .read_text(encoding="utf-8"))
        self.assertEqual(sess.get("status"), "offline")
        self.assertFalse((self.repo / ".aw" / "msg-notified" / "ba-test.json").exists())
        self.assertFalse((self.repo / ".aw" / "msg-notified" / "ba-test.json").exists())

        new = run(["agent", "resume", "--json"], self.repo, agent="ba-test",
                  extra_env={"AW_SESSION_ID": "sess-ba-test-new"})
        self.assertEqual(new.returncode, 0, new.stderr)
        resumed = json.loads(new.stdout)
        self.assertEqual(resumed["resumed_session_id"], "sess-ba-test-new")
        self.assertTrue(resumed["unresolved"])
        inbox = json.loads(run(["msg", "inbox", "--json"], self.repo,
                               agent="ba-test").stdout)
        self.assertEqual(inbox["count"], 1)
        self.assertEqual(inbox["messages"][0]["body"], "handoff-test")

    def test_agent_resume_without_handoff(self):
        out = run(["agent", "resume", "--json"], self.repo, agent="ba-test")
        self.assertEqual(out.returncode, 3)
        self.assertIn("NO_HANDOFF", out.stdout)

    def test_handoff_keeps_claim(self):
        self.assertEqual(run(["queue", "add", "REQ-001"], self.repo,
                             agent="ba-test").returncode, 0)
        claimed = run(["claim", "next"], self.repo, agent="ba-test")
        self.assertEqual(claimed.returncode, 0, claimed.stderr)
        out = run(["agent", "handoff", "--json"], self.repo, agent="ba-test")
        self.assertEqual(out.returncode, 0, out.stderr)
        data = json.loads(out.stdout)
        self.assertEqual(data["current_req"], "REQ-001")
        claims = run(["claim", "list"], self.repo, agent="ba-test")
        self.assertIn("REQ-001", claims.stdout)

    def test_presence_local_session(self):
        run(["agent", "whoami"], self.repo, agent="ba-test")
        out = run(["agent", "presence", "--json"], self.repo, agent="ba-test")
        self.assertEqual(out.returncode, 0, out.stderr)
        rows = json.loads(out.stdout)["agents"]
        self.assertEqual([r["agent"] for r in rows], ["ba-test"])
        self.assertEqual(rows[0]["status"], "online")
        self.assertEqual(rows[0]["source"], "local")
        cache = self.repo / ".aw" / "presence"
        cache.mkdir(parents=True, exist_ok=True)
        (cache / "ba-remote.json").write_text(json.dumps({
            "agent": "ba-remote", "role": "ba", "status": "online",
            "host": "other-pc", "pid": 1, "ts": "2099-01-01T00:00:00Z", "ttl_s": 90,
        }), encoding="utf-8")
        merged = json.loads(run(["agent", "presence", "--json"], self.repo,
                                agent="ba-test").stdout)["agents"]
        self.assertEqual([r["agent"] for r in merged], ["ba-remote", "ba-test"])
        remote = next(r for r in merged if r["agent"] == "ba-remote")
        self.assertEqual(remote["source"], "mqtt")
        self.assertEqual(remote["status"], "online")

    # ---- 子进程超时 ----
    @staticmethod
    def _pid_alive(pid):
        if os.name == "nt":
            import ctypes
            handle = ctypes.windll.kernel32.OpenProcess(0x1000, False, int(pid))
            if not handle:
                return False
            try:
                code = ctypes.c_ulong()
                ok = ctypes.windll.kernel32.GetExitCodeProcess(handle, ctypes.byref(code))
                return bool(ok) and code.value == 259
            finally:
                ctypes.windll.kernel32.CloseHandle(handle)
        try:
            os.kill(int(pid), 0)
            return True
        except OSError:
            return False

    def test_git_timeout_kills_pipe_holding_descendants(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location(
            "aw_core_timeout", AW.parent / "aw_core.py")
        core = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(core)
        pidfile = self.tmp / "descendant.pid"
        child = (
            "import subprocess, sys, time\n"
            "child = subprocess.Popen([sys.executable, '-c', "
            "'import time; time.sleep(60)'])\n"
            "open(sys.argv[1], 'w').write(str(child.pid))\n"
            "time.sleep(60)\n"
        )
        started = time.monotonic()
        with self.assertRaises(subprocess.TimeoutExpired):
            core.run_process([sys.executable, "-c", child, str(pidfile)],
                             timeout=1.5, text=True)
        elapsed = time.monotonic() - started
        self.assertLess(elapsed, 10, "超时后仍在等管道 EOF")
        pid = int(pidfile.read_text(encoding="utf-8").strip())
        for _ in range(50):
            if not self._pid_alive(pid):
                break
            time.sleep(0.1)
        alive = self._pid_alive(pid)
        if alive:
            try:
                os.kill(pid, 9)
            except OSError:
                pass
        self.assertFalse(alive, "超时只杀了直接子进程，孙进程仍在")

    # ---- 升级检查 ----
    def test_upgrade_clean(self):
        out = run(["upgrade"], self.repo)
        self.assertEqual(out.returncode, 0, out.stdout)

    def test_upgrade_detects_missing(self):
        (self.repo / "BA" / "dispatch" / "rules.md").unlink()
        (self.repo / "workspaces").mkdir()
        out = run(["upgrade"], self.repo)
        self.assertEqual(out.returncode, 1)
        self.assertIn("workspaces/", out.stdout)


if __name__ == "__main__":
    unittest.main(verbosity=2)
