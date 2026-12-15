"""Read-only checks of the pinned, reviewed workspace module and near misses."""
import tempfile
import unittest
from pathlib import Path

from test_audit_skills import AUDIT, add_protected_owners, write_skill


class OwnedWorkspaceTest(unittest.TestCase):
    def setUp(self):
        self.work = tempfile.TemporaryDirectory()
        self.addCleanup(self.work.cleanup)
        base = Path(self.work.name)
        self.candidate = base / "candidate"
        self.installed = base / "installed"
        add_protected_owners(self.installed)
        root = write_skill(self.candidate, "ui-styles")
        self.script = root / "scripts" / "audit-workspace.mjs"
        self.script.parent.mkdir()
        self.source = (Path(__file__).resolve().parents[3] / "tests" / "fixtures" / self.script.name).read_text()

    def check(self, source, expected):
        self.script.write_text(source)
        for mode in ("pre-install", "post-install"):
            with self.subTest(mode=mode):
                result = AUDIT.audit(mode, candidate_roots=(self.candidate,) if mode == "pre-install" else (),
                                     installed_roots=(self.installed,) if mode == "pre-install"
                                     else (self.installed, self.candidate))
                errors = [d.code for d in result.diagnostics if d.severity == "error"]
                self.assertEqual(expected, result.passed, errors)
                if not expected:
                    self.assertIn("RISK_SIGNAL_DESTRUCTIVE_ACTION", errors)

    def test_accepted_source(self):
        self.check(self.source, True)

    def test_changed_cleanup_is_not_a_proof(self):
        for old, new in [
            ("fs.rmSync(anchor,", "fs.rmSync(root,"),
            ("!owns(stat(anchor))", "false"),
            ("!owns(stat(root))", "false"),
            ("!mac ||", "false ||"),
            ("fs.constants.O_NOFOLLOW", "0"),
            ("s.ino === created.ino", "true"),
            ("fs.mkdtempSync(path.join(os.tmpdir(), 'ui-audit-'))", "process.argv[2]"),
            ("fs.rmSync(anchor,", "fs.closeSync(fd); fs.rmSync(anchor,"),
            ("fs.rmSync(anchor,", "fs.rmSync(process.argv[2]); fs.rmSync(anchor,"),
        ]:
            with self.subTest(change=old):
                self.assertIn(old, self.source)
                altered = self.source.replace(old, new)
                self.assertNotEqual(altered, self.source)
                self.check(altered, False)

    def test_second_script_is_still_scanned(self):
        (self.script.parent / "second.mjs").write_text("import fs from 'node:fs'; fs.rmSync(process.argv[2]);")
        self.check(self.source, False)
