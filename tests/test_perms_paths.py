"""Paths in shell commands answer to the read rules the way bash will see them. No model calls."""
import os
import tempfile
import unittest
from pathlib import Path

os.environ["MOTE_HOME"] = tempfile.mkdtemp(prefix="mote-test-")

from mote import home, perms, tools  # noqa: E402

home.init()
home.track()
perms.init()
CFG = home.config()

T = os.path.realpath(tempfile.mkdtemp())
for d in ("secret/sub", "work"):
    os.makedirs(f"{T}/{d}")
Path(T, "secret/key").write_text("TOPSECRET\n")
Path(T, "work/notes.txt").write_text("foo bar\n")
Path(T, "work/a.py").write_text("")
os.symlink(f"{T}/secret", f"{T}/link")

RULES = (f"default ask\nallow read **\nask read {T}/secret/**\n"
         + "".join(f"allow bash {r}\n" for r in ("cd *", "ls*", "head *", "grep *", "wc *", "cat *", "echo *",
                                                   "git log*", "pwd")))

LEAKS = [
    # 1. a cd that makes a bare word name a protected file
    f"cd {T}/secret && head key", "cd ~/secret && head key", "cd ~/secret", "ls ~/secret", f"ls {T}/secret",
    "cd ~/secret; head key", "cd ~/secret\nhead key", f"cd {T} && cd secret && head key",
    f"cd {T}/link && head key", "cd ~/secret || head key", "cd ~/secret | head key",
    # 2. variables
    "grep -r KEY $HOME/secret/key", "grep -r KEY ${HOME}/secret/key", "head $MOTE_T/secret/key",
    'head "$HOME"/secret/key', "head $PWD/../secret/key", "H=~/secret; head $H/key",
    f"HOME={T}/secret && cd && head key", "head $NOT_SET_ANYWHERE/key", "head ${HOME:-x}/secret/key",
    "head $'\\x7e'/secret/key",
    # 3. globs and braces
    "head ~/s*t/key", "head ~/secre?/key", "head ~/[s]ecret/key", "head ~/{secret,work}/key", "head ~/s*/*",
    "head ~/se{c,x}ret/key", "head ~/secret/{k..k}ey",
    # siblings: option values, redirection, quoting, .., assignments
    "grep --file=~/secret/key x", f"grep -f{T}/secret/key x", "head <~/secret/key", f"head<{T}/secret/key",
    'head ~/secr"e"t/key', "head ~/secr'e't/key", "head ~/secr\\et/key", "head ~/work/../secret/key",
    "head ../secret/key", f"head {T}/link/key", f"X={T}/secret/key head notes.txt", "head ~/sec\\\nret/key",
    "cd; cd secret && head key", "cd ~/secret/sub && head ../key", "cd ~/s*t && head key", f"cd {T}/work; cd - && head key",
    # parameters that are empty in bash, or that the shell gets with another value than the harness has
    "head ~/secret$@/key", "head ~/secret$*/key", "head ~/secret$!/key", "ls secret; head ~/$_/key",
    "head ~/secret$ANTHROPIC_API_KEY/key",
]

ORDINARY = [
    'grep -r "foo.*bar" .', "git log --format=%H", "ls *.py", "ls *.none", "head -n 5 notes.txt", "echo $PATH",
    "ls -la", "cd .. && ls", 'grep -rn "a\\|b" . | head -5', "git log --oneline HEAD~3..HEAD", "wc -l *.txt",
    "ls nothing 2>/dev/null", "cat notes.txt | grep foo", "head ~/work/notes.txt", "grep -E '^(a|b)$' notes.txt",
    "cd ~ && ls", "echo {a,b}", "git log --since='2 weeks ago' --pretty=format:'%h %s'",
    "grep foo $HOME/work/notes.txt", "cd ../work && head notes.txt", "grep -c x *.txt", "pwd", "echo $HOME",
]


class PathsInCommands(unittest.TestCase):
    def setUp(self):
        (perms.DIR / "paths.rules").write_text(RULES)
        self.env = {k: os.environ.get(k) for k in ("HOME", "MOTE_T", "_", "ANTHROPIC_API_KEY")}
        os.environ.update({"HOME": T, "MOTE_T": T, "_": "work", "ANTHROPIC_API_KEY": "x"})
        self.p = perms.Perms("paths", interactive=False)

    def tearDown(self):
        for k, v in self.env.items():
            os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v)

    def ctx(self, cwd=None):
        return tools.Ctx(cwd=cwd or f"{T}/work", cfg=CFG, perms=self.p)

    def test_protected_paths_ask_however_the_command_names_them(self):
        for cmd in LEAKS:
            with self.subTest(cmd):
                self.assertFalse(self.p.check("bash", {"cmd": cmd}, f"{T}/work")[0])
        self.assertEqual(self.p.decide("bash", "cd ~/secret", f"{T}/work"), "ask")
        self.assertEqual(self.p.decide("bash", "head ~/s*t/key", f"{T}/work"), "ask")

    def test_a_redirect_on_a_cd_does_not_hide_where_it_goes(self):
        (perms.DIR / "one.rules").write_text(RULES + f"ask read {T}/work/a.py\n")  # the folder is open, one file is not
        one = perms.Perms("one", interactive=False)
        for cmd in ("cd work >/dev/null; head a.*", "cd >/dev/null work; head a.*", "cd work 2>&1 && head a.*",
                    "cd work &>/dev/null; head a.*"):
            with self.subTest(cmd):
                self.assertFalse(one.check("bash", {"cmd": cmd}, T)[0])
        self.assertTrue(one.check("bash", {"cmd": "cd work >/dev/null; head notes.*"}, T)[0])

    def test_a_tilde_with_no_such_user_does_not_crash_the_check(self):
        # Found by benchmarks/commands.py in real commands: text after a ~ in a heredoc or a perl script.
        for cmd in ("echo ~nosuchuser_zz/x", "head ~nosuchuser_zz", "perl -e 's/a/~nosuchuser_zz/'"):
            with self.subTest(cmd):
                self.p.check("bash", {"cmd": cmd}, f"{T}/work")
        self.assertTrue(self.p.check("read", {"path": "~nosuchuser_zz/notes"}, T)[0])
        self.assertTrue(tools.run("read", {"path": "~nosuchuser_zz/notes"}, self.ctx())[1])  # no such file, and no crash

    def test_default_rules_allow_a_pipe_into_bare_head_tail_and_wc(self):
        # Found by benchmarks/commands.py: `| head` was the one safe form that asked in 2,160 real commands.
        owner = perms.Perms("owner", interactive=False)
        for cmd in ("git log --oneline | head", "ls -la | tail", "grep -rn foo . | wc"):
            with self.subTest(cmd):
                self.assertTrue(owner.check("bash", {"cmd": cmd}, f"{T}/work")[0])

    def test_ordinary_commands_keep_their_verdict(self):
        for cmd in ORDINARY:
            with self.subTest(cmd):
                self.assertTrue(self.p.check("bash", {"cmd": cmd}, f"{T}/work")[0])

    def test_bare_words_do_not_answer_to_a_read_default(self):
        (perms.DIR / "narrow.rules").write_text(f"default deny\nallow bash *\nallow read {T}/work/**\n")
        narrow = perms.Perms("narrow", interactive=False)
        for cmd in ("git status", "echo hi", "ls"):
            self.assertTrue(narrow.check("bash", {"cmd": cmd}, T)[0], cmd)
        self.assertFalse(narrow.check("bash", {"cmd": "cat /etc/hosts"}, T)[0])

    def test_cd_then_bare_word_in_two_calls(self):
        c = self.ctx(f"{T}/secret")  # however the shell got there, a bare word there is a protected path
        for cmd in ("head key", "ls", "grep -r TOP ."):
            out, err = tools.run("bash", {"cmd": cmd}, c)
            self.assertTrue(err, cmd)
            self.assertNotIn("TOPSECRET", out)
        c = self.ctx()
        self.assertTrue(tools.run("bash", {"cmd": "cd ~/secret"}, c)[1])
        self.assertEqual(c.cwd, f"{T}/work")
        out, err = tools.run("bash", {"cmd": "head key"}, c)
        self.assertNotIn("TOPSECRET", out)

    def test_a_secret_name_is_a_known_variable(self):
        from mote import secrets
        secrets.store(".", "PATHS_TOKEN", "s3cretvalue")
        self.assertTrue(self.p.check("bash", {"cmd": 'echo "Bearer $PATHS_TOKEN"'}, f"{T}/work")[0])
        self.assertFalse(self.p.check("bash", {"cmd": 'echo "Bearer $PATHS_NOT_A_SECRET"'}, f"{T}/work")[0])

    def test_end_to_end_cd_and_bare_word_is_refused(self):
        out, err = tools.run("bash", {"cmd": f"cd {T}/secret && head key"}, self.ctx())
        self.assertTrue(err)
        self.assertNotIn("TOPSECRET", out)
        self.assertEqual(tools.run("bash", {"cmd": "head notes.txt"}, self.ctx()), ("foo bar", False))


if __name__ == "__main__":
    unittest.main()
