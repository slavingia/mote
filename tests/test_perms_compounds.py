"""Shell grammar must not hide a denied program. Offline; nothing here runs a command."""
import os
import tempfile
import unittest

os.environ["MOTE_HOME"] = tempfile.mkdtemp(prefix="mote-test-")

from mote import home, perms  # noqa: E402

home.init()
home.track()
perms.init()

DENIED = [
    "if true; then sudo ls; fi", "if false; then :; elif true; then sudo ls; fi",
    "if false; then :; else sudo ls; fi", "while true; do sudo ls; done", "until false; do sudo ls; done",
    "for x in a b; do sudo ls; done", "case $x in a) sudo ls;; esac", "! sudo ls", "(sudo ls)", "( sudo ls )",
    "{ sudo ls; }", "function f { sudo ls; }", "f() { sudo ls; }; f", "coproc sudo ls",
    "time sudo ls", "time -p sudo ls", "env -i sudo ls", "env -i FOO=1 sudo ls", "nice sudo ls",
    "nice -n 5 sudo ls", "timeout 5 sudo ls", "timeout -s 9 5s sudo ls", "nohup sudo ls &", "stdbuf -oL sudo ls",
    "caffeinate -i sudo ls", "echo x | xargs sudo ls", "echo x | xargs -n 1 sudo ls", "xargs -I {} sudo ls {}",
    "find . -exec sudo ls {} \\;", "find . -name x -execdir sudo ls {} +",
    'eval "sudo ls"', "eval sudo ls", 'bash -c "sudo ls"', "sh -c 'ls; sudo ls'", "bash -lc 'sudo ls'",
    'zsh -c "if true; then sudo ls; fi"', 's"u"do ls', "\\sudo ls", "'sudo' ls", '"sudo" ls',
    "ls $(sudo ls)", 'ls "$(sudo ls)"', "ls `sudo ls`", 'echo "`sudo ls`"', "cat <<< \"$(sudo ls)\"",
    "ls\nsudo ls", "if true\nthen\n  sudo ls\nfi",
    # substitutions the scan can't pair up: a nested paren, a paren in quotes
    "echo $(echo $((1+1)); sudo ls)", 'echo $(: ")"; sudo ls)', "echo $( (sudo ls) )", "$(f() { sudo ls; }; f)",
    # a string inside a substitution: its text is read as written, not blanked
    "echo $(bash -c 'sudo ls')", "`sh -c 'sudo ls'`", "$(eval 'sudo ls')",
    # an assignment with a space in quotes, an option of a wrapper that takes a value, grammar after a wrapper
    'FOO="a b" sudo ls', "FOO='a b' BAR=1 sudo ls", "timeout -s KILL 5 sudo ls", "env -u FOO sudo ls",
    "exec -a x sudo ls", "xargs -I X sudo ls", "time { sudo ls; }", "time ! sudo ls",
    # a line continuation and $'...' quoting
    "su\\\ndo ls", "$'sudo' ls", "ls $'\\'' ; sudo ls; echo ''",
]
ALLOWED = [  # ordinary compounds of allowed programs keep passing unattended
    "if test -f x; then cat x; fi", "if [ -f x ]; then cat x; fi", "(cd /tmp && ls)", "{ ls; cat x; }",
    "while test -f x; do ls; done", "! test -f x", "ls 2>&1 | grep -c x", 'grep -rn "a\\|(b)" src',
    "echo '(sudo ls)'", "git status && ls -la", "xargs -n 1 grep sudo",
]


class DenyInCompounds(unittest.TestCase):
    def setUp(self):
        (perms.DIR / "c.rules").write_text(
            "default ask\nallow read **\nallow bash ls*\nallow bash cat *\nallow bash cd *\nallow bash grep *\n"
            "allow bash test *\nallow bash [ *\nallow bash echo *\nallow bash git status*\nallow bash bash *\nallow bash eval *\n"
            "allow bash find *\nallow bash xargs *\nallow bash timeout *\ndeny bash sudo*\n")
        (perms.DIR / "pending.txt").unlink(missing_ok=True)
        self.alone = perms.Perms("c", interactive=False)
        self.yolo = perms.Perms("c", interactive=False, yolo=True)

    def ok(self, p, cmd):
        return p.check("bash", {"cmd": cmd}, "/tmp")[0]

    def test_denied_program_is_denied_in_every_form(self):
        for cmd in DENIED:
            with self.subTest(cmd=cmd):
                self.assertFalse(self.ok(self.alone, cmd))
                self.assertFalse(self.ok(self.yolo, cmd))
                self.assertIn("Denied", self.yolo.check("bash", {"cmd": cmd}, "/tmp")[1])

    def test_ordinary_compounds_stay_allowed(self):
        for cmd in ALLOWED:
            with self.subTest(cmd=cmd):
                self.assertTrue(self.ok(self.alone, cmd))

    def test_nesting_past_the_depth_limit_is_refused_not_passed(self):
        for deep in ("eval " * 12 + "sudo ls", "eval " * 12 + "ls"):  # unfixed, the inner command was never read
            for p in (self.alone, self.yolo):
                ok, why = p.check("bash", {"cmd": deep}, "/tmp")
                self.assertFalse(ok)
                self.assertIn("too deep", why)
        self.assertTrue(self.ok(self.alone, "eval eval ls"))

    def test_grammar_words_alone_need_no_approval(self):
        self.assertEqual(perms.split("if test -f x; then cat x; fi"), ["test -f x", "cat x"])
        self.assertEqual(perms.split("{ ls; }"), ["ls"])
        # A loop or case header stays a part: its words may name a path the read rules guard.
        self.assertEqual(perms.split("for f in ~/.ssh/*; do cat $f; done"), ["for f in ~/.ssh/*", "cat $f"])

    def test_ask_rule_holds_in_a_role_that_allows_by_default(self):
        (perms.DIR / "d.rules").write_text("default allow\nask bash rm*\n")
        d = perms.Perms("d", interactive=False)
        for cmd in ("if true; then rm -rf x; fi", "(rm -rf x)", "timeout 5 rm -rf x", "r\\m -rf x", "eval rm x"):
            with self.subTest(cmd=cmd):
                self.assertFalse(self.ok(d, cmd))
        self.assertTrue(self.ok(d, "if true; then ls; fi"))

    def test_wildcard_cannot_vouch_for_a_program_in_a_variable(self):
        (perms.DIR / "e.rules").write_text("default ask\nallow read **\nallow bash *\ndeny bash sudo*\n")
        e = perms.Perms("e", interactive=False)
        self.assertFalse(self.ok(e, "x=sudo; $x ls"))
        self.assertFalse(self.ok(e, '"${x}" ls'))
        self.assertTrue(self.ok(e, "ls $HOME"))

    def test_quoted_exact_rule_still_matches(self):
        (perms.DIR / "f.rules").write_text("default ask\nallow bash python3 -c 'print(1)'\n")
        self.assertTrue(self.ok(perms.Perms("f", interactive=False), "python3 -c 'print(1)'"))


if __name__ == "__main__":
    unittest.main()
