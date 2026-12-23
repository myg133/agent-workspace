import os
import socket
import sys
import tempfile
import unittest
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "agents" / "codex"))
import aw_wake


class CodexWakeTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.agent = "ba-1"
        self.thread = str(uuid.uuid4())
        self.args = self.root, self.agent, self.thread
        self.sessions = self.root / ".aw" / "sessions"
        self.state = self.root / ".aw" / "codex-wake" / "ba-1.json"
        self.legacy = self.sessions / "ba-1.json"
        self.mapping = self.sessions / "ba-1.map.json"
        self.record = {
            "agent_id": self.agent,
            "session_id": self.thread,
            "session_authoritative": True,
            "host": socket.gethostname(),
        }
        aw_wake.aw_core.write_json(self.legacy, self.record)

    def wake(self, messages, agent="ba-1"):
        aw_wake.aw_core.write_json(
            self.root / ".aw" / "wake" / "ba-1.json",
            {"agent": agent, "messages": messages},
        )

    def test_legacy_and_single_routes(self):
        aw_wake.validate(*self.args)
        aw_wake.aw_core.write_json(self.mapping, dict(self.record, map_version=2))
        self.record.pop("session_authoritative")
        aw_wake.aw_core.write_json(self.legacy, self.record)
        aw_wake.validate(*self.args)
        self.record["session_id"] = str(uuid.uuid4())
        aw_wake.aw_core.write_json(self.legacy, self.record)
        with self.assertRaisesRegex(ValueError, "disagree"):
            aw_wake.validate(*self.args)

    def test_no_fallback_on_conflict(self):
        for update in (
            {"agent_id": "ba-2"},
            {"session_id": str(uuid.uuid4())},
            {"host": "other.invalid"},
            {"session_authoritative": False},
            {"map_version": 1},
        ):
            data = dict(self.record, map_version=2)
            data.update(update)
            aw_wake.aw_core.write_json(self.mapping, data)
            with self.assertRaises(ValueError):
                aw_wake.validate(*self.args)

    def test_shared_or_foreign_session(self):
        other = self.sessions / "ba-2.json"
        aw_wake.aw_core.write_json(other, dict(self.record, agent_id="ba-2"))
        with self.assertRaisesRegex(ValueError, "shared"):
            aw_wake.validate(*self.args)
        other.unlink()
        index = aw_wake.aw_core.session_index_path(self.root, self.thread)
        aw_wake.aw_core.write_json(index, {"agent_id": "ba-2"})
        with self.assertRaisesRegex(ValueError, "reverse"):
            aw_wake.validate(*self.args)

    def test_subagent_disabled_and_invalid_id(self):
        for key in ("AW_SUBAGENT", "AW_WAKE_DISABLE", "AW_NO_MSG"):
            old = os.environ.get(key)
            try:
                os.environ[key] = "1"
                with self.assertRaisesRegex(ValueError, "disabled"):
                    aw_wake.validate(*self.args)
            finally:
                if old is None:
                    del os.environ[key]
                else:
                    os.environ[key] = old
        with self.assertRaisesRegex(ValueError, "invalid"):
            aw_wake.validate(self.root, "../ba-1", self.thread)

    def test_filter_and_first_start(self):
        self.wake(
            [
                {"id": "a"},
                {"id": "a"},
                {"id": "b", "agent": "ba-2"},
                {"id": "c", "from": "ba-1"},
                {"id": "d", "agent": "ba-1"},
            ]
        )
        self.assertEqual(aw_wake.tick(*self.args, "unused"), "idle")
        self.assertEqual(aw_wake.read(self.state)["seen"], ["a", "d"])
        self.assertEqual(aw_wake.tick(*self.args, "unused"), "idle")
        self.wake([], agent="ba-2")
        with self.assertRaisesRegex(ValueError, "envelope"):
            aw_wake.tick(*self.args, "unused")

    def test_retry_survives_overwritten_file(self):
        self.wake([{"id": "a"}])
        with self.assertRaises(RuntimeError):
            aw_wake.tick(*self.args, sys.executable, include_existing=True)
        self.wake([{"id": "b"}])
        with self.assertRaises(RuntimeError):
            aw_wake.tick(*self.args, sys.executable)
        self.assertEqual(aw_wake.read(self.state), {"seen": [], "pending": ["a", "b"]})

    def test_explicit_thread_required_and_pinned(self):
        for thread in ("", "latest", str(uuid.uuid4())):
            with self.subTest(thread=thread), self.assertRaises(ValueError):
                aw_wake.validate(self.root, self.agent, thread)
        self.assertFalse(self.state.exists())

    def test_handoff_stops_pending_delivery(self):
        self.wake([{"id": "a"}])
        with self.assertRaises(RuntimeError):
            aw_wake.tick(*self.args, sys.executable, include_existing=True)
        previous = self.state.read_bytes()
        aw_wake.aw_core.write_json(
            self.legacy, dict(self.record, session_id=str(uuid.uuid4()))
        )
        with self.assertRaisesRegex(ValueError, "session mismatch"):
            aw_wake.tick(*self.args, sys.executable)
        self.assertEqual(previous, self.state.read_bytes())

    def test_invalid_state_does_not_reset_history(self):
        self.wake([{"id": "a"}])
        aw_wake.aw_core.write_json(self.state, {"seen": "corrupt"})
        with self.assertRaisesRegex(ValueError, "invalid wake state"):
            aw_wake.tick(*self.args, sys.executable)
        self.assertEqual(aw_wake.read(self.state), {"seen": "corrupt"})

    def test_lock_is_exclusive(self):
        path = self.state.with_suffix(".lock")
        with (
            aw_wake.aw_core.FileLock(path, timeout=0),
            self.assertRaises(TimeoutError),
            aw_wake.aw_core.FileLock(path, timeout=0),
        ):
            self.fail("second consumer took the lock")
