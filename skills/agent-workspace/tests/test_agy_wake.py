#!/usr/bin/env python3
"""Regression test entry for the Antigravity CLI (agy) aw-wake plugin and compat hooks."""

from __future__ import annotations

import importlib.util
import os
import sys
import types
import unittest
from pathlib import Path
from unittest import mock

SKILL = Path(__file__).resolve().parent.parent
SCRIPTS = SKILL / "scripts"
AGY_TESTS = SKILL / "agents" / "agy" / "aw-wake" / "tests" / "test_aw_wake.py"

if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

import aw_core  # noqa: E402
import aw_single  # noqa: E402
import aw_workspace  # noqa: E402


def _load_aw_wake_test_class():
    spec = importlib.util.spec_from_file_location("aw_agy_test_aw_wake", AGY_TESTS)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"failed to load {AGY_TESTS}")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod.AwWakeTest


AwWakeTest = _load_aw_wake_test_class()


class AgyCompatTest(unittest.TestCase):
    def test_subagent_session_detects_antigravity_child(self) -> None:
        with mock.patch.dict(os.environ, {}, clear=True):
            self.assertFalse(aw_core.subagent_session())
        with mock.patch.dict(
            os.environ,
            {
                "ANTIGRAVITY_ROOT_CONVERSATION_ID": "root-1",
                "ANTIGRAVITY_CONVERSATION_ID": "root-1",
            },
            clear=True,
        ):
            self.assertFalse(aw_core.subagent_session())
        with mock.patch.dict(
            os.environ,
            {
                "ANTIGRAVITY_ROOT_CONVERSATION_ID": "root-1",
                "ANTIGRAVITY_CONVERSATION_ID": "sub-2",
            },
            clear=True,
        ):
            self.assertTrue(aw_core.subagent_session())

    def test_workspace_session_env_includes_antigravity(self) -> None:
        self.assertIn(
            ("ANTIGRAVITY_CONVERSATION_ID", "ANTIGRAVITY_CONVERSATION_ID"),
            aw_workspace.SESSION_ENV,
        )

    def test_single_identity_resolves_antigravity_session(self) -> None:
        args = types.SimpleNamespace(agent="alice-ba-1")
        with mock.patch.dict(
            os.environ,
            {"ANTIGRAVITY_CONVERSATION_ID": "conv-abc-123"},
            clear=True,
        ):
            ident = aw_single._identity(args)
        self.assertEqual(ident["agent_id"], "alice-ba-1")
        self.assertEqual(ident["session_id"], "conv-abc-123")
        self.assertEqual(ident["session_source"], "ANTIGRAVITY_CONVERSATION_ID")


if __name__ == "__main__":
    unittest.main()
