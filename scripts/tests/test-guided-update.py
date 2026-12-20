#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Exercise release switching without contacting Docker or a real library."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import update

OLD = {"revision": "a" * 40, "images": {"frontend": "sha256:" + "1" * 64}}
NEW = {"revision": "b" * 40, "images": {"frontend": "sha256:" + "2" * 64}}


class UpdateTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.addCleanup(os.chdir, Path.cwd())
        os.chdir(temp.name)
        self.state = Path(temp.name) / "release.json"
        self.state.write_text(json.dumps({"active": OLD}))
        state = patch.object(update, "RELEASE", self.state)
        state.start()
        self.addCleanup(state.stop)
        self.running = OLD
        self.operations = []

    def activate(self, project, release):
        self.running = release
        self.operations.append(release["revision"])

    def test_failed_health_check_restores_prior_app(self):
        def health():
            if self.running == NEW:
                raise ValueError("New release unhealthy")
        with patch.object(update, "activate", self.activate), patch.object(update, "check_ready", health):
            with self.assertRaises(SystemExit):
                update.switch("test", {"active": OLD}, NEW)
        self.assertEqual(self.running, OLD)
        self.assertEqual(json.loads(self.state.read_text()), {"active": OLD})

    def test_interruption_keeps_durable_recovery_point(self):
        with patch.object(update, "activate", side_effect=OSError("Docker unavailable")):
            with self.assertRaises(SystemExit):
                update.switch("test", {"active": OLD}, NEW)
        saved = json.loads(self.state.read_text())
        self.assertEqual(saved["pending"], NEW)
        with patch.object(update, "activate", self.activate), patch.object(update, "check_ready", lambda: None):
            update.recover("test", saved)
        self.assertEqual(self.operations, [OLD["revision"]])
        self.assertNotIn("pending", json.loads(self.state.read_text()))

    def test_success_then_rollback(self):
        with patch.object(update, "activate", self.activate), patch.object(update, "check_ready", lambda: None):
            update.switch("test", {"active": OLD}, NEW)
            saved = json.loads(self.state.read_text())
            self.assertEqual(saved, {"active": NEW, "previous": OLD})
            update.switch("test", saved, saved["previous"])
        self.assertEqual(self.running, OLD)
        self.assertEqual(json.loads(self.state.read_text())["previous"], NEW)

    def test_reject_schema_and_infrastructure_changes(self):
        def git(*args):
            return subprocess.check_output(["git", *args], text=True).strip()
        git("init", "-q")
        def commit(path):
            Path(path).parent.mkdir(parents=True, exist_ok=True)
            Path(path).write_text(path)
            git("add", path)
            git("-c", "user.name=Test", "-c", "user.email=test@example.org", "commit", "-qm", path)
            return git("rev-parse", "HEAD")
        base = commit("frontend/src/old.ts")
        app = commit("frontend/src/new.ts")
        self.assertEqual(update.validate_target(base, app), app)
        for path in ("backend/app/models/user.py", "backend/alembic/versions/change.py",
                     "docker-compose.dist.yml", "backend/scripts/init_db.py", "install.py"):
            changed = commit(path)
            with self.assertRaises(SystemExit, msg=path):
                update.validate_target(app, changed)
            app = changed


if __name__ == "__main__":
    unittest.main()
