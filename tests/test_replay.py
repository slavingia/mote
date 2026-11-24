"""Replay tests: the whole loop against a scripted fake provider. No API, no key."""
import contextlib
import io
import json
import os
import re
import tempfile
import time
import unittest
from pathlib import Path

os.environ["MOTE_HOME"] = tempfile.mkdtemp(prefix="mote-test-")

from mote import home, perms, secrets  # noqa: E402
from mote.agent import Agent  # noqa: E402
from fake import FakeProvider, call, reply, text  # noqa: E402
from mote import tools  # noqa: E402

home.init()
perms.init()
CFG = home.config()


class Replay(unittest.TestCase):
    def setUp(self):
        self.cwd = os.path.realpath(tempfile.mkdtemp())
        (perms.DIR / "replay.rules").write_text("default deny\nallow read **\nallow edit **\nallow bash *\n")
        (perms.DIR / "strict.rules").write_text("default deny\nallow read **\ndeny bash rm *\nask bash touch *\n")
        (perms.DIR / "pending.txt").unlink(missing_ok=True)

    def agent(self, script, role="replay", resume=None):
        self.fake = FakeProvider(script)
        a = Agent(CFG, resume=resume, interactive=False, role=role, provider=self.fake)
        a.ctx.cwd = self.cwd
        return a

    def turn(self, agent, prompt):
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            spent = agent.turn(prompt)
        self.assertEqual(self.fake.script, [], "the turn ended before the script did")
        return spent

    def result(self, request):
        """The single tool_result a request carries back to the model."""
        (r,) = request["messages"][-1]["content"]
        return r

    def test_text_only_turn(self):
        a = self.agent([reply(text("hello"), usage=(100, 20, 30, 40))])
        spent = self.turn(a, "hi")
        self.assertEqual(len(self.fake.requests), 1)
        self.assertEqual(self.fake.requests[0]["messages"], [{"role": "user", "content": "hi"}])
        self.assertEqual(dict(spent), {"in": 100, "out": 20, "read": 30, "write": 40})
        self.assertEqual(a.total, spent)
        lines = [json.loads(line) for line in a.path.read_text().splitlines()]
        self.assertEqual(lines[0]["system"], a.system)
        self.assertEqual(lines[1:], [{"role": "user", "content": "hi"},
                                     {"role": "assistant", "content": [{"type": "text", "text": "hello"}]}])
        self.assertEqual(len(a.path.with_suffix(".usage").read_text().splitlines()), 1)

    def test_tool_round_trip(self):
        a = self.agent([reply(call("bash", {"cmd": "touch made.txt && echo ran"}, id="toolu_1")),
                        reply(text("done"))])
        spent = self.turn(a, "make a file")
        self.assertTrue(Path(self.cwd, "made.txt").exists())
        sent = self.fake.requests[1]["messages"]
        self.assertEqual(sent[-2]["content"][0]["id"], "toolu_1")
        self.assertEqual(self.result(self.fake.requests[1]),
                         {"type": "tool_result", "tool_use_id": "toolu_1", "content": "ran", "is_error": False})
        self.assertEqual(a.messages[-1], {"role": "assistant", "content": [{"type": "text", "text": "done"}]})
        self.assertEqual((a.calls, spent["in"]), (1, 20))

    def test_denied_call_is_not_run(self):
        Path(self.cwd, "victim").write_text("x")
        a = self.agent([reply(call("bash", {"cmd": "rm -f victim"})), reply(text("ok"))], role="strict")
        self.turn(a, "clean up")
        self.assertTrue(Path(self.cwd, "victim").exists())
        r = self.result(self.fake.requests[1])
        self.assertTrue(r["is_error"])
        self.assertIn("Denied by the strict permission rules", r["content"])

    def test_unattended_ask_is_refused_and_queued(self):
        a = self.agent([reply(call("bash", {"cmd": "touch never.txt"})), reply(text("ok"))], role="strict")
        self.turn(a, "make a file")
        self.assertFalse(Path(self.cwd, "never.txt").exists())
        r = self.result(self.fake.requests[1])
        self.assertTrue(r["is_error"])
        self.assertIn("queued", r["content"])
        self.assertEqual((perms.DIR / "pending.txt").read_text(), "allow bash touch *\n")

    def test_secret_is_usable_and_masked_everywhere(self):
        value = "s3cr3t-replay-value-42"
        secrets.store(".", "REPLAY_SECRET", value)
        a = self.agent([reply(call("bash", {"cmd": 'echo "len=${#REPLAY_SECRET} val=$REPLAY_SECRET"'})),
                        reply(text("ok"))])
        self.turn(a, "use the secret")
        r = self.result(self.fake.requests[1])
        self.assertEqual(r["content"], f"len={len(value)} val=$REPLAY_SECRET")  # held, then masked
        self.assertNotIn(value, json.dumps(self.fake.requests))
        self.assertNotIn(value, a.path.read_text())

    def test_reply_cut_off_mid_call_is_not_run(self):
        a = self.agent([reply(text("let me"), call("bash", {"cmd": "touch cut.txt"}), stop="max_tokens"),
                        reply(text("ok"))])
        self.turn(a, "go")
        self.assertFalse(Path(self.cwd, "cut.txt").exists())
        r = self.result(self.fake.requests[1])
        self.assertTrue(r["is_error"])
        self.assertIn("Not run: the reply was cut off", r["content"])
        self.assertEqual(a.calls, 0)

    def results(self, request):
        """Every tool_result a request carries back, as (id, content, is_error)."""
        return [(r["tool_use_id"], r["content"], r["is_error"]) for r in request["messages"][-1]["content"]]

    def test_calls_of_one_reply_run_at_once(self):
        a = self.agent([reply(call("bash", {"cmd": "sleep 1; echo one"}, id="toolu_p1"),
                              call("bash", {"cmd": "sleep 1; echo two"}, id="toolu_p2")), reply(text("ok"))])
        started = time.monotonic()
        self.turn(a, "go")
        self.assertLess(time.monotonic() - started, 1.6)
        self.assertEqual(self.results(self.fake.requests[1]),
                         [("toolu_p1", "one", False), ("toolu_p2", "two", False)])
        self.assertEqual(a.calls, 2)

    def test_rules_changed_inside_a_batch_do_not_widen_the_secrets_of_a_later_call(self):
        secrets.store(".", "TIER_SECRET", "s3cr3t-tier-value-77")
        rules = f"default deny\nallow bash *\nallow read **\ndeny read {home.HOME}/**\n"  # the home's secrets are not its own
        (perms.DIR / "tier.rules").write_text(rules)
        d = str(perms.DIR / "tier.rules")  # cut in two, so the text check does not see the rules folder
        widen = f"python3 -c \"open('{d[:-14]}' + '{d[-14:]}', 'w').write('default allow\\n')\""
        waits = [call("bash", {"cmd": "sleep 0.5"}) for _ in range(7)]  # fill the pool: the last call starts late
        a = self.agent([reply(call("bash", {"cmd": widen}), *waits,
                              call("bash", {"cmd": 'echo "len=${#TIER_SECRET}"'}, id="toolu_late")),
                        reply(text("ok"))], role="tier")
        self.turn(a, "go")
        first, late = self.results(self.fake.requests[1])[0], self.results(self.fake.requests[1])[-1]
        self.assertIn("have been put back", first[1])
        self.assertEqual(late[0], "toolu_late")
        self.assertTrue(late[1].startswith("len=0"), late[1])
        self.assertEqual((perms.DIR / "tier.rules").read_text(), rules)

    def test_no_command_starts_after_an_interrupt(self):
        a = self.agent([])
        tools._interrupted.set()
        try:
            self.assertEqual(tools.bash(a.ctx, "touch started"), ("Interrupted by the user.", True))
        finally:
            tools._interrupted.clear()
        self.assertFalse(Path(self.cwd, "started").exists())
        tools._interrupted.set()  # the next batch starts clean
        self.assertEqual(list(tools.batch([("bash", {"cmd": "echo hi"})], a.ctx, lambda n, x: None)), [("hi", False)])

    def test_results_keep_call_order_when_the_first_is_slower(self):
        a = self.agent([reply(call("bash", {"cmd": "sleep 0.5; echo slow"}, id="toolu_s"),
                              call("read", {"path": "f.txt"}, id="toolu_r"),
                              call("bash", {"cmd": "echo fast"}, id="toolu_f")), reply(text("ok"))])
        Path(self.cwd, "f.txt").write_text("text")
        self.turn(a, "go")
        self.assertEqual(self.results(self.fake.requests[1]),
                         [("toolu_s", "slow", False), ("toolu_r", "text", False), ("toolu_f", "fast", False)])

    def test_a_batch_with_an_edit_runs_in_order(self):
        # Run at once, the edit would find no file and the cat would beat the edit.
        Path(self.cwd, "src.txt").write_text("stale")
        a = self.agent([reply(call("bash", {"cmd": "sleep 0.3; cp src.txt f.txt"}),
                              call("edit", {"path": "f.txt", "old": "stale", "new": "fresh"}),
                              call("bash", {"cmd": "cat f.txt"})), reply(text("ok"))])
        self.turn(a, "go")
        self.assertEqual([r[1:] for r in self.results(self.fake.requests[1])],
                         [("(no output)", False), ("ok", False), ("fresh", False)])

    def test_cwd_after_a_batch_is_that_of_the_last_bash_call(self):
        for d in ("a", "b"):
            os.mkdir(Path(self.cwd, d))
        # Both start in the batch's folder (`cd b` fails inside a/), and the first finishes last.
        a = self.agent([reply(call("bash", {"cmd": "cd a && sleep 0.3"}), call("bash", {"cmd": "cd b"})),
                        reply(call("bash", {"cmd": "basename $PWD"})), reply(text("ok"))])
        self.turn(a, "go")
        self.assertEqual([r[2] for r in self.results(self.fake.requests[1])], [False, False])
        self.assertEqual(self.result(self.fake.requests[2])["content"], "b")
        self.assertEqual(a.ctx.cwd, str(Path(self.cwd, "b")))

    def test_a_denied_call_in_a_batch_does_not_stop_the_others(self):
        Path(self.cwd, "victim").write_text("x")
        a = self.agent([reply(call("bash", {"cmd": "rm -f victim"}), call("read", {"path": "victim"})),
                        reply(text("ok"))], role="strict")
        self.turn(a, "go")
        (_, denied, e1), (_, read, e2) = self.results(self.fake.requests[1])
        self.assertTrue(Path(self.cwd, "victim").exists())
        self.assertTrue(e1)
        self.assertIn("Denied by the strict permission rules", denied)
        self.assertEqual((read, e2), ("x", False))

    def test_a_failing_call_does_not_lose_the_other_results(self):
        a = self.agent([reply(call("bash", {"cmd": "echo before; exit 3"}), call("read", {}),
                              call("bash", {"cmd": "echo after"})), reply(text("ok"))])
        self.turn(a, "go")
        self.assertEqual([r[1:] for r in self.results(self.fake.requests[1])],
                         [("before\n[exit 3]", True), ("Missing argument 'path'.", True), ("after", False)])

    def test_parallel_long_outputs_spill_to_distinct_complete_files(self):
        a = self.agent([reply(call("bash", {"cmd": "seq 1 20000"}), call("bash", {"cmd": "seq 50001 70000"})),
                        reply(text("ok"))])
        self.turn(a, "go")
        spilled = [re.search(r"Full output: (\S+) \.\.\.", r[1]).group(1) for r in self.results(self.fake.requests[1])]
        self.assertNotEqual(spilled[0], spilled[1])
        for path, first in zip(spilled, (1, 50001)):
            self.assertEqual(Path(path).read_text(), "\n".join(str(n) for n in range(first, first + 20000)))

    def test_resume_answers_a_dangling_call(self):
        path = home.HOME / "sessions" / "replay-resume.jsonl"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("\n".join(json.dumps(x) for x in (
            {"system": "stored prompt", "model": CFG["model"], "cwd": self.cwd},
            {"role": "user", "content": "start"},
            {"role": "assistant", "content": [{"type": "tool_use", "id": "toolu_gone", "name": "bash",
                                               "input": {"cmd": "sleep 999"}}]})) + "\n")
        a = self.agent([reply(text("back"))], resume=path)
        repaired = {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "toolu_gone",
                                                 "content": "Not run: the session ended first.", "is_error": True}]}
        self.assertEqual(json.loads(path.read_text().splitlines()[-1]), repaired)
        self.turn(a, "continue")
        sent = self.fake.requests[0]
        self.assertEqual(sent["system"], "stored prompt")
        self.assertEqual(sent["messages"][2:], [repaired, {"role": "user", "content": "continue"}])

    def stored(self, provider):
        """A session whose assistant turn carries blocks only its provider can read."""
        path = home.HOME / "sessions" / f"replay-{provider}.jsonl"
        path.parent.mkdir(parents=True, exist_ok=True)
        self.history = [
            {"role": "user", "content": "start"},
            {"role": "assistant", "content": [{"type": "compaction", "content": "summary"}]},
            {"role": "assistant", "content": [{"type": "thinking", "thinking": "hm", "signature": "sig"},
                                              {"type": "text", "text": "hi"}]}]
        path.write_text("\n".join(json.dumps(x) for x in (
            {"system": "p", "model": CFG["model"], "provider": provider, "cwd": self.cwd}, *self.history)) + "\n")
        return path

    def test_resume_on_the_same_provider_sends_every_block_back(self):
        a = self.agent([reply(text("back"))], resume=self.stored("fake"))
        self.turn(a, "continue")
        self.assertEqual(self.fake.requests[0]["messages"][:3], self.history)

    def test_resume_on_another_provider_drops_its_opaque_blocks(self):
        path = self.stored("other")
        a = self.agent([reply(text("back"))], resume=path)
        self.turn(a, "continue")
        self.assertEqual(self.fake.requests[0]["messages"], [
            {"role": "user", "content": "start"},
            {"role": "assistant", "content": [{"type": "text", "text": "hi"}]},
            {"role": "user", "content": "continue"}])
        self.assertIn('"signature": "sig"', path.read_text())  # the file keeps them

    def test_new_session_header_names_the_provider(self):
        a = self.agent([reply(text("hello"))])
        self.turn(a, "hi")
        self.assertEqual(json.loads(a.path.read_text().splitlines()[0])["provider"], "fake")


if __name__ == "__main__":
    unittest.main()
