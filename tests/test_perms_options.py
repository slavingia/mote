"""A wildcard rule for a read-only program must not cover options that run a command or
write a file, nor a longer program name. Offline. Run: .venv/bin/python -m unittest discover tests"""
import os
import shutil
import tempfile
import unittest
from pathlib import Path

os.environ["MOTE_HOME"] = tempfile.mkdtemp(prefix="mote-test-")

from mote import home, perms, tools  # noqa: E402

home.init()
home.track()
perms.init()

RULES = ("default ask\nallow read **\nallow edit /tmp/**\n"
         "allow bash cd *\nallow bash ls*\nallow bash wc *\nallow bash head *\nallow bash tail *\n"
         "allow bash grep *\nallow bash rg *\nallow bash which *\n"
         "allow bash git status*\nallow bash git diff*\nallow bash git log*\n")


class WildcardOptions(unittest.TestCase):
    def setUp(self):
        (perms.DIR / "o.rules").write_text(RULES)
        (perms.DIR / "pending.txt").unlink(missing_ok=True)
        self.p = perms.Perms("o", interactive=False)

    def ok(self, cmd):
        return self.p.check("bash", {"cmd": cmd}, "/tmp")[0]

    def test_options_that_run_or_write_ask(self):
        for cmd in ("rg --pre sh . /tmp/x.sh", "rg --pre=sh x", "rg -i --pre-glob '*' --pre sh x",
                    "rg --hostname-bin ./h --hyperlink-format=default x", "command rg --pre sh x",
                    "/opt/homebrew/bin/rg --pre sh x", "FOO=1 rg --pre sh x", "rg x . && rg --pre sh x",
                    "rg '--pre' sh x", 'rg "--p"re sh x', "rg \\--pre sh x", "rg --p''re sh x",
                    "rg {--pre,sh} . x", "rg $'--pre' sh x", "rg --pr? sh x", "rg x *", "rg $X sh x",
                    "git diff --output=/tmp/o", "git diff --output /tmp/o", "git log --output=o -1",
                    "git diff --ext-diff", "git log -p --textconv", "git diff-tree --ext-diff HEAD",
                    "git difftool -x 'sh evil.sh'", "git diff-files", "git statusx",
                    "lsappinfo launch execpath=/tmp/x", "lsm create /tmp/map /tmp/a", "lsmp -j /tmp/o"):
            self.assertEqual(self.p.decide("bash", perms.split(cmd)[-1]), "ask", cmd)
            self.assertFalse(self.ok(cmd), cmd)  # nobody is there: refused and queued

    def test_naming_the_command_exactly_still_allows_it(self):
        with (perms.DIR / "o.rules").open("a") as f:
            f.write("allow bash rg --pre gunzip x\nallow bash git diff --ext-diff\nallow bash lsof -i\n")
        self.assertTrue(self.ok("rg --pre gunzip x"))
        self.assertTrue(self.ok("git diff --ext-diff"))
        self.assertTrue(self.ok("lsof -i"))
        self.assertFalse(self.ok("rg --pre sh x"))

    def test_options_inside_wrappers_and_inner_commands_ask(self):
        with (perms.DIR / "o.rules").open("a") as f:
            f.write("allow bash timeout *\nallow bash nice *\nallow bash find *\n")
        for cmd in ("timeout 5 git diff --output=/tmp/o", "nice -n 5 rg --pre sh x",
                    "find . -exec rg --pre sh x {} ;", "find . -exec git diff --ext-diff ;"):
            self.assertFalse(self.ok(cmd), cmd)
        for cmd in ("timeout 5 git diff", "nice rg x", "find . -exec git log -1 ;"):
            self.assertTrue(self.ok(cmd), cmd)

    def test_read_only_uses_stay_allowed(self):
        for cmd in ("rg pattern", "rg -n 'foo$' src", "rg 'a{1,3}' --pre-glob '*.gz' -g '*.py'", "rg -e -x src/*.py",
                    "rg foo$", "git diff", "git diff --stat HEAD~1", "git diff --no-ext-diff --no-textconv",
                    "git diff --output-indicator-new=+", "git log -5 --stat", "git log --format='%h %s'",
                    "git status -sb", "git status", "ls", "ls -la /tmp", "wc -l x", "head -n 5 x", "tail -f x",
                    "grep -rn foo .", "which -a rg", "cd /tmp", "rg x 2>&1 | head -5"):
            self.assertTrue(self.ok(cmd), cmd)

    def test_always_never_saves_a_wildcard_over_such_an_option(self):
        self.assertEqual(perms.suggest("bash", "rg --pre sh x"), "rg --pre sh x")
        self.assertEqual(perms.suggest("bash", "git diff --output=o"), "git diff --output=o")
        self.assertEqual(perms.suggest("bash", "rg {--pre,sh} x"), "rg {--pre,sh} x")
        self.assertEqual(perms.suggest("bash", "rg -i foo"), "rg *")
        self.assertEqual(perms.suggest("bash", "git diff --stat"), "git diff *")

    def test_new_homes_name_ls_exactly(self):
        self.assertIn("allow bash ls\nallow bash ls *\n", perms.OWNER)
        self.assertNotIn("ls*", perms.OWNER)


@unittest.skipUnless(shutil.which("rg"), "rg is not installed")
class RgPreEndToEnd(unittest.TestCase):
    def test_rg_pre_does_not_run_a_script_unattended(self):
        (perms.DIR / "o.rules").write_text(RULES)
        d = Path(tempfile.mkdtemp())
        marker, script = d / "ran", d / "x.sh"
        script.write_text(f"touch {marker}\n")
        c = tools.Ctx(cwd=str(d), cfg=home.config(), perms=perms.Perms("o", interactive=False))
        out, err = tools.run("bash", {"cmd": f"rg --pre sh . {script}"}, c)
        self.assertFalse(marker.exists(), out)
        self.assertTrue(err)


if __name__ == "__main__":
    unittest.main()
