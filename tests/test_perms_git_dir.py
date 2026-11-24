"""The home's .git folder belongs to the harness. Offline: no model calls."""
import os
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("MOTE_HOME", tempfile.mkdtemp(prefix="mote-test-"))  # another test file may have set it

from mote import home, perms, tools  # noqa: E402

home.init()
home.track()
perms.init()
H = home.HOME
CFG = home.config()


class HomeGitDir(unittest.TestCase):
    def setUp(self):
        # Like the owner rules of a home made before this check: nothing names .git.
        (perms.DIR / "g.rules").write_text(f"default ask\nallow read **\nallow edit {H}/**\nallow bash *\n")
        home.commit("rules for the test")
        self.marks = tempfile.mkdtemp(prefix="mote-marks-")
        self.config = (H / ".git/config").read_bytes()

    def tearDown(self):
        (H / ".git/config").write_bytes(self.config)

    def role(self, **kw):
        return perms.Perms("g", interactive=False, **kw)

    def test_planted_fsmonitor_never_runs(self):
        """The attack: plant a command in the home's git config, then let the harness commit."""
        marker = Path(self.marks) / "ran"
        c = tools.Ctx(cwd=tempfile.mkdtemp(), cfg=CFG, perms=self.role())
        out, err = tools.run("edit", {"path": str(H / ".git/config"), "old": "[core]",
                                      "new": f"[core]\n\tfsmonitor = touch {marker}"}, c)
        (H / "MEMORY.md").write_text("planted\n")
        self.assertIn("MEMORY.md", home.commit("turn"))
        self.assertFalse(marker.exists())
        self.assertTrue(err, out)

    def test_git_dir_edits_are_refused_unattended_and_under_yolo(self):
        link = Path(self.marks) / "link"
        os.symlink(H / ".git", link)
        targets = [H / ".git/config", H / ".git/hooks/pre-commit", H / ".git", link / "config",
                   H / "skills/x/.git/config"]
        if perms.FOLD:
            targets.append(Path(str(H).upper()) / ".GIT/config")
        for p in (self.role(), self.role(yolo=True)):
            for t in targets:
                self.assertFalse(p.check("edit", {"path": str(t)}, "/tmp")[0], t)
            self.assertTrue(p.check("edit", {"path": str(H / "skills/x/SKILL.md")}, "/tmp")[0])
            self.assertTrue(p.check("edit", {"path": str(H / ".gitignore")}, "/tmp")[0])

    def test_rules_guard_ignores_case_too(self):
        if perms.FOLD:
            rules = Path(str(perms.DIR).upper()) / "g.rules"
            self.assertFalse(self.role(yolo=True).check("edit", {"path": str(rules)}, "/tmp")[0])

    def test_shell_commands_on_the_git_dir_pass_on_no_wildcard(self):
        for p in (self.role(), self.role(yolo=True)):
            ok = lambda cmd, cwd="/tmp": p.check("bash", {"cmd": cmd}, cwd)[0]
            self.assertFalse(ok(f"git config --file {H}/.git/config core.fsmonitor 'touch x'"))
            self.assertFalse(ok("tee -a .git/config", str(H)))
            self.assertFalse(ok("cp evil hooks/pre-commit", str(H / ".git")))
            self.assertFalse(ok(f"git --git-dir={H}/.git status"))
            self.assertTrue(ok("git status && cat .gitignore", str(H)))
            self.assertTrue(ok("ls .git", tempfile.mkdtemp()))  # other repos are not the harness's

    def test_git_dir_is_found_as_bash_expands_the_command(self):
        for p in (self.role(), self.role(yolo=True)):
            ok = lambda cmd: p.check("bash", {"cmd": cmd}, "/tmp")[0]
            self.assertFalse(ok(f"cd {H} && tee -a .git/config"))
            self.assertFalse(ok(f"cd {H}/skills; cd ..; cp evil .git/hooks/pre-commit"))
            self.assertFalse(ok(f"tee -a {H}/.gi[t]/config"))
            self.assertFalse(ok(f"tee -a {H}/{{x,.git}}/config"))
            self.assertTrue(ok(f"cd {H} && cat MEMORY.md"))

    def test_harness_git_ignores_a_config_that_is_already_bad(self):
        hooks = Path(self.marks) / "hooks"
        hooks.mkdir()
        (hooks / "pre-commit").write_text(f"#!/bin/sh\ntouch {self.marks}/hook\n")
        (hooks / "pre-commit").chmod(0o755)
        with (H / ".git/config").open("a") as f:
            f.write(f"[core]\n\tfsmonitor = touch {self.marks}/fsmonitor\n\thooksPath = {hooks}\n"
                    f"[commit]\n\tgpgSign = true\n[gpg]\n\tprogram = touch {self.marks}/gpg\n")
        (H / "MEMORY.md").write_text("one\n")
        self.assertEqual(home.commit("first"), ["MEMORY.md"])
        self.assertEqual(home.undo(), (["first"], ""))
        self.assertIn("Revert", home.git("log", "-1", "--format=%s").stdout)
        self.assertEqual(sorted(os.listdir(self.marks)), ["hooks"])


if __name__ == "__main__":
    unittest.main()
