#!/usr/bin/env python3
"""MCP ↔ CLI 对齐测试：每个 MCP tool 拼出的 argv 必须落在真实 CLI 命令面上。

不在执行层面对齐——MCP 的 agent_id / token / session / repo 由 `run_aw` 注入，
身份/session 由 CLI `agent whoami` 负责；MCP 只暴露状态变更与协作工具。这里只校验：

- `aw_mcp.build_argv()` 对每个 tool 都有映射；
- argv 的命令路径（agent / msg / claim / …）在 CLI 里存在；
- argv 用到的每个 `--flag` 都出现在该命令的 `--help` 里。

运行：python -m unittest discover -s skills/agent-workspace/tests -v
"""

from __future__ import annotations

import itertools
import re
import subprocess
import sys
import unittest
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent.parent / "scripts"
AW = SCRIPTS / "aw.py"
IDENTITY_PROPS = {"agent_id", "token", "session", "repo"}


def _sample_value(spec: dict):
    if "enum" in spec:
        return spec["enum"][0]
    kind = spec.get("type")
    if kind == "boolean":
        return True
    if kind == "integer":
        return spec.get("minimum", 1)
    return "x"


def _sample_args(tool_spec: dict) -> dict:
    return {
        name: _sample_value(spec)
        for name, spec in tool_spec["inputSchema"]["properties"].items()
        if name not in IDENTITY_PROPS
    }


class McpCliCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        sys.path.insert(0, str(SCRIPTS))
        import aw_mcp  # noqa: WPS433 — 只为读 TOOLS / build_argv

        cls.mcp = aw_mcp
        cls._help_cache: dict[tuple[str, ...], str] = {}

    def help_of(self, path: tuple[str, ...]) -> str:
        if path not in self._help_cache:
            proc = subprocess.run(
                [sys.executable, str(AW), *path, "--help"],
                capture_output=True, text=True, encoding="utf-8", errors="replace",
            )
            self.assertEqual(proc.returncode, 0,
                             "CLI 缺命令 %s:\n%s" % (" ".join(path), proc.stderr))
            self._help_cache[path] = proc.stdout
        return self._help_cache[path]

    @staticmethod
    def _subcommands(help_text: str) -> set[str]:
        groups = re.findall(r"\{([a-z0-9_,-]+)\}", help_text)
        return set(itertools.chain.from_iterable(g.split(",") for g in groups))

    def test_tool_argv_matches_cli(self):
        tools = self.mcp.TOOLS
        self.assertTrue(tools)
        for spec in tools:
            name = spec["name"]
            argv = self.mcp.build_argv(name, _sample_args(spec))
            self.assertTrue(argv, "%s 没有 argv 映射" % name)

            path: tuple[str, ...] = (argv[0],)
            help_text = self.help_of(path)
            for token in argv[1:]:
                if token.startswith("-"):
                    break
                if token not in self._subcommands(help_text):
                    break
                path = path + (token,)
                help_text = self.help_of(path)

            flags = {t for t in argv if t.startswith("--")}
            unknown = sorted(f for f in flags if f not in help_text)
            self.assertEqual(unknown, [],
                             "%s → `%s` 用到了 CLI 不认识的 flag"
                             % (name, " ".join(path)))


if __name__ == "__main__":
    unittest.main()
