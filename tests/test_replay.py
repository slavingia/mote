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
from mote.agent import SUMMARY, UPDATE, Agent  # noqa: E402
from fake import FakeProvider, call, reply, text  # noqa: E402
from mote import tools  # noqa: E402

home.init()
home.track()
perms.init()
CFG = home.config()


class Replay(unittest.TestCase):
    def setUp(self):
        self.cwd = os.path.realpath(tempfile.mkdtemp())
        (perms.DIR / "replay.rules").write_text("default deny\nallow read **\nallow edit **\nallow bash *\n")
        (perms.DIR / "strict.rules").write_text("default deny\nallow read **\ndeny bash rm *\nask bash touch *\n")
        (perms.DIR / "pending.txt").unlink(missing_ok=True)

    def agent(self, script, role="replay", resume=None, cfg=CFG):
        self.fake = FakeProvider(script)
        a = Agent(cfg, resume=resume, interactive=False, role=role, provider=self.fake)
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

    def test_a_turn_on_a_later_day_tells_the_model_the_date(self):
        from datetime import date
        a = self.agent([reply(text("one"))])
        self.turn(a, "first")
        self.assertEqual(json.loads(a.path.read_text().splitlines()[0])["day"], date.today().isoformat())
        a.day = "2001-01-01"  # the session started on an earlier day
        for prompt in ("second", "third"):
            self.fake.script = [reply(text("ok"))]
            self.turn(a, prompt)
        said = [m["content"] for m in self.fake.requests[2]["messages"] if m["role"] == "user"]
        self.assertEqual(said, ["first", f"(The date is now {date.today().isoformat()}.)\n\nsecond", "third"])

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

    def test_time_is_split_between_the_model_and_the_tools(self):
        a = self.agent([reply(call("bash", {"cmd": "sleep 0.6"})), reply(text("done"))])
        self.turn(a, "wait")
        self.assertGreaterEqual(a.secs["tools"], 0.6)
        self.assertLess(a.secs["model"], 0.5)
        self.assertEqual(a.timing(), "model 0s · tools 1s")
        self.assertEqual(a.secs, {})  # each report starts a new count
        self.assertIn("secs", json.loads(a.path.with_suffix(".usage").read_text().splitlines()[0]))

    def test_json_prompt_can_carry_pictures(self):
        from mote import cli
        a = self.agent([reply(text("a cat"))])
        cli.stream(a, ['{"type": "prompt", "text": "what is this?", "images": ["data:image/png;base64,iVBORw0KGgo="]}\n',
                       '{"type": "prompt", "images": [5]}\n'], lambda event: None)
        self.assertEqual(self.fake.requests[0]["messages"][0]["content"], [
            {"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": "iVBORw0KGgo="}},
            {"type": "text", "text": "what is this?"}])

    def test_json_stream_gives_a_client_every_event_and_never_waits(self):
        from mote import cli
        a = self.agent([reply(text("on it"), call("bash", {"cmd": "touch never.txt"})), reply(text("blocked")),
                        reply(text("two"))], role="strict")
        events = []
        lines = ['{"type": "prompt", "text": "make a file"}\n', "not json\n", '{"type": "stop"}\n',
                 '{"type": "prompt", "text": "again"}\n']
        cli.stream(a, lines, events.append)
        self.addCleanup((home.HOME / "problems" / "approve-bash-touch.md").unlink, missing_ok=True)
        kinds = [e["type"] for e in events]
        self.assertEqual(kinds[0], "session")
        self.assertEqual(events[0]["id"], a.path.stem)
        self.assertEqual(kinds.count("turn_end"), 2)
        first = events[:kinds.index("turn_end") + 1]
        self.assertIn({"type": "text", "text": "on it"}, first)
        self.assertIn({"type": "tool", "name": "bash", "summary": tools.summary("bash", {"cmd": "touch never.txt"})}, first)
        result = next(e for e in first if e["type"] == "tool_result")
        self.assertTrue(result["error"])  # needs approval: refused at once, and written down
        self.assertIn("approve-bash-touch.md", first[-1]["problems"])
        self.assertTrue(first[-1]["ok"])
        self.assertIn({"type": "error", "message": "expected a JSON line with type prompt or stop"}, events)
        self.assertEqual(events[-1]["usage"]["in"], 30)
        self.assertFalse(Path(self.cwd, "never.txt").exists())

    def test_json_stream_stop_ends_the_turn_and_the_next_prompt_runs(self):
        from mote import cli
        a = self.agent([reply(call("bash", {"cmd": "sleep 20"})), reply(text("steered"))])
        events = []

        def lines():
            yield '{"type": "prompt", "text": "wait"}\n'
            time.sleep(0.5)
            yield '{"type": "stop"}\n'
            time.sleep(0.3)
            yield '{"type": "prompt", "text": "do this instead"}\n'
        started = time.monotonic()
        cli.stream(a, lines(), events.append)
        self.assertLess(time.monotonic() - started, 5)
        ends = [e for e in events if e["type"] == "turn_end"]
        self.assertEqual([e["ok"] for e in ends], [False, True])
        self.assertIn({"type": "text", "text": "steered"}, events)
        self.assertEqual(self.fake.requests[1]["messages"][-1], {"role": "user", "content": "do this instead"})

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
        self.assertIn("approve-bash-touch.md", r["content"])
        problem = home.HOME / "problems" / "approve-bash-touch.md"
        self.addCleanup(problem.unlink, missing_ok=True)
        self.assertEqual(problem.read_text().splitlines()[0], "# Needs approval: bash touch *")
        self.assertIn("    touch never.txt\n", problem.read_text())
        self.assertIn("- approve-bash-touch.md: Needs approval: bash touch *", home.system_prompt(CFG, "/tmp", []))
        # The user adds the rule; the next time the action passes, the problem is gone.
        with (perms.DIR / "strict.rules").open("a") as f:
            f.write(problem.read_text().splitlines()[-1].strip() + "\n")
        self.fake.script = [reply(call("bash", {"cmd": "touch never.txt"})), reply(text("ok"))]
        self.turn(a, "again")
        self.assertTrue(Path(self.cwd, "never.txt").exists())
        self.assertFalse(problem.exists())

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

    def test_parallel_false_runs_the_calls_of_one_reply_in_order(self):
        calls = [call("bash", {"cmd": "sleep 0.3; touch order.txt"}), call("bash", {"cmd": "ls order.txt"})]
        a = self.agent([reply(*calls), reply(text("done"))], cfg={**CFG, "parallel": False})
        self.turn(a, "go")
        self.assertEqual(self.fake.requests[1]["messages"][-1]["content"][1]["content"], "order.txt")
        Path(self.cwd, "order.txt").unlink()
        a = self.agent([reply(*calls), reply(text("done"))])  # the default: both start at once, so the file is not there yet
        self.turn(a, "go")
        self.assertTrue(self.fake.requests[1]["messages"][-1]["content"][1]["is_error"])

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


    # Own compaction. Context is in + read + write of the latest request; the threshold here is 1,000 tokens.
    OWN = {**CFG, "compaction": "own", "compact_at": 1000, "keep_recent": 1500}
    BIG = "x" * 4000  # about 1,000 tokens by the chars/4 estimate

    def assert_pairs_intact(self, messages):
        for i, m in enumerate(messages):
            if m["role"] == "user" and isinstance(m["content"], list):
                ids = {b["id"] for b in messages[i - 1]["content"] if b.get("type") == "tool_use"} if i else set()
                for b in m["content"]:
                    if b.get("type") == "tool_result":
                        self.assertIn(b["tool_use_id"], ids, "a tool_result lost its tool_use")

    def three_turns(self):
        """Turns of about 1,000 tokens each; the third starts at the threshold, so it compacts first."""
        a = self.agent([reply(text("one"), usage=(999, 5, 0, 0)), reply(text("two"), usage=(1000, 5, 0, 0)),
                        reply(text("SUMMARY-1"), usage=(10, 5, 990, 0)), reply(text("three"))], cfg=self.OWN)
        for prompt in ("first " + self.BIG, "second " + self.BIG, "third " + self.BIG):
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                a.turn(prompt)
        return a

    def test_own_compaction_fires_at_the_threshold_and_not_below(self):
        a = self.three_turns()
        sent = self.fake.requests
        self.assertEqual(len(sent), 4)  # one, two, the summary request, three
        self.assertEqual(sent[1]["messages"][0]["content"], "first " + self.BIG)  # 999: not compacted
        ask = sent[2]["messages"]
        self.assertEqual(ask[:-1], sent[1]["messages"] + [{"role": "assistant", "content": [text("two")]},
                                                          {"role": "user", "content": "third " + self.BIG}])
        self.assertIn("## Goal", ask[-1]["content"])
        self.assertNotIn(UPDATE, ask[-1]["content"])
        self.assertEqual(sent[2]["tools"], sent[1]["tools"])  # same prefix: the summary request reads the cache
        self.assertEqual(sent[3]["messages"], [{"role": "user", "content": SUMMARY.format(path=a.path) + "SUMMARY-1"},
                                               {"role": "user", "content": "third " + self.BIG}])
        self.assertEqual(a.total["read"], 990)  # the summary request is counted
        self.assertEqual(len(a.path.with_suffix(".usage").read_text().splitlines()), 4)

    def test_second_compaction_updates_the_summary(self):
        a = self.three_turns()
        self.fake.script = [reply(text("SUMMARY-2")), reply(text("four"))]
        a.context = 1000
        self.turn(a, "fourth " + self.BIG)
        ask = self.fake.requests[4]["messages"]
        self.assertEqual(ask[0]["content"], SUMMARY.format(path=a.path) + "SUMMARY-1")
        self.assertIn(UPDATE, ask[-1]["content"])
        self.assertEqual(self.fake.requests[5]["messages"], [{"role": "user", "content": SUMMARY.format(path=a.path) + "SUMMARY-2"},
                                                             {"role": "user", "content": "fourth " + self.BIG}])

    def test_compaction_never_splits_a_tool_exchange(self):
        # The budget ends inside the exchange: the last call and result fit, the first call does not.
        script = [reply(call("bash", {"cmd": "true #" + "a" * 2000})),
                  reply(call("bash", {"cmd": "true #" + "b" * 2000}), usage=(1000, 5, 0, 0)),
                  reply(text("SUMMARY")), reply(text("done"))]
        a = self.agent(script, cfg={**self.OWN, "keep_recent": 700})
        self.turn(a, "go")
        before, after = self.fake.requests[2]["messages"][:-1], self.fake.requests[3]["messages"]
        self.assertEqual(len(before), 5)
        self.assertEqual(after, [{"role": "user", "content": SUMMARY.format(path=a.path) + "SUMMARY"}])  # keep less, never break a pair
        for request in self.fake.requests:
            self.assert_pairs_intact(request["messages"])

    def test_compaction_keeps_a_whole_exchange_that_fits(self):
        script = [reply(call("bash", {"cmd": "true"})), reply(call("bash", {"cmd": "true"}), usage=(1000, 5, 0, 0)),
                  reply(text("SUMMARY")), reply(text("done"))]
        a = self.agent([reply(text("hi"))], cfg={**self.OWN, "keep_recent": 500})
        self.turn(a, "old " + self.BIG)
        self.fake.script = script
        self.turn(a, "go")
        after = self.fake.requests[4]["messages"]
        self.assertEqual(after[0]["content"], SUMMARY.format(path=a.path) + "SUMMARY")
        self.assertEqual(after[1], {"role": "user", "content": "go"})
        self.assertEqual(len(after), 6)
        self.assert_pairs_intact(after)

    def test_a_summary_reply_that_calls_a_tool_is_not_run(self):
        a = self.agent([reply(text("one"), usage=(1000, 5, 0, 0))], cfg=self.OWN)
        self.turn(a, "first")
        history = list(a.messages)
        self.fake.script = [reply(text("let me look"), call("bash", {"cmd": "touch summary-ran.txt"})),
                            reply(text("two"))]
        self.turn(a, "second")
        self.assertFalse(Path(self.cwd, "summary-ran.txt").exists())
        self.assertEqual(self.fake.requests[2]["messages"], history + [{"role": "user", "content": "second"}])
        self.assertNotIn("compacted", a.path.read_text())

    def test_a_cut_off_or_refused_summary_is_not_kept(self):
        for stop in ("max_tokens", "refusal"):
            a = self.agent([reply(text("one"), usage=(1000, 5, 0, 0))], cfg=self.OWN)
            self.turn(a, "first")
            history = list(a.messages)
            self.fake.script = [reply(text("## Goal\nhalf a summ"), stop=stop), reply(text("two"))]
            self.turn(a, "second")
            self.assertEqual(self.fake.requests[2]["messages"], history + [{"role": "user", "content": "second"}])
            self.assertNotIn("compacted", a.path.read_text())

    def test_a_skipped_compaction_waits_for_the_context_to_grow(self):
        a = self.agent([reply(text("one"), usage=(1000, 5, 0, 0))], cfg=self.OWN)
        self.turn(a, "first")
        # Unfixed, the second and third step each ask for a summary again, and the script runs out.
        self.fake.script = [reply(text("cut"), stop="max_tokens"),
                            reply(call("bash", {"cmd": "true"}), usage=(1000, 5, 0, 0)),  # same size: no new attempt
                            reply(call("bash", {"cmd": "true"}), usage=(1099, 5, 0, 0)),  # under a tenth more: none
                            reply(call("bash", {"cmd": "true"}), usage=(1100, 5, 0, 0)),  # grown: try again
                            reply(text("SUMMARY")), reply(text("done"))]
        self.turn(a, "second")
        self.assertEqual(a.path.read_text().count('"compacted"'), 1)
        self.assertEqual(self.fake.requests[-1]["messages"][0]["content"], SUMMARY.format(path=a.path) + "SUMMARY")

    def test_a_tail_over_the_threshold_is_not_compacted_on_every_step(self):
        # keep_recent is larger than compact_at, so the context stays over the threshold after a compaction.
        a = self.agent([reply(text("one"), usage=(1000, 5, 0, 0))], cfg=self.OWN)
        self.turn(a, "first")
        self.fake.script = [reply(text("SUMMARY")), reply(call("bash", {"cmd": "true"}), usage=(1000, 5, 0, 0)),
                            reply(call("bash", {"cmd": "true"}), usage=(1000, 5, 0, 0)), reply(text("done"))]
        self.turn(a, "second")
        asked = [r for r in self.fake.requests if str(r["messages"][-1]["content"]).startswith("Do not call any tool now")]
        self.assertEqual(len(asked), 1)

    def test_resume_of_a_compacted_session_gives_the_same_view(self):
        a = self.three_turns()
        lines = [json.loads(line) for line in a.path.read_text().splitlines()]
        self.assertEqual(lines[-2], {"compacted": "SUMMARY-1", "keep": 1})  # appended, nothing rewritten
        self.assertEqual(len(lines), 1 + 5 + 1 + 1)  # header, five messages, marker, last reply
        b = self.agent([reply(text("back"))], resume=a.path, cfg=self.OWN)
        self.assertEqual((b.messages, b.summary), (a.messages, "SUMMARY-1"))
        self.turn(b, "continue")
        sent = self.fake.requests[0]["messages"]
        self.assertEqual(sent[:3], a.messages)
        self.assertTrue(all(set(m) == {"role", "content"} for m in sent))  # a marker is never sent as a message

    def test_context_is_the_final_pass_and_usage_the_billed_sum(self):
        # A request in which the API compacted: billed 5,000 tokens, but the model read 300 on the final pass.
        a = self.agent([reply(text("one"), usage=(1000, 50, 3000, 1000), context=300)], cfg=self.OWN)
        spent = self.turn(a, "first")
        self.assertEqual(a.context, 300)
        self.assertEqual(dict(spent), {"in": 1000, "out": 50, "read": 3000, "write": 1000})
        self.assertEqual(a.total, spent)
        usage = [json.loads(line) for line in a.path.with_suffix(".usage").read_text().splitlines()]
        self.assertEqual(usage, [{"in": 1000, "out": 50, "read": 3000, "write": 1000, "secs": 0.0}])
        self.assertTrue(a.report(spent).endswith("context 300"))
        self.fake.script = [reply(text("two"))]  # 300 is below the threshold: no own compaction
        self.turn(a, "second")
        self.assertEqual(len(self.fake.requests), 2)
        self.assertEqual(a.context, 10)  # a reply without context falls back to in + read + write

    def test_api_compaction_mode_never_compacts_in_the_loop(self):
        a = self.agent([reply(text("one"), usage=(5000, 5, 0, 0))], cfg={**self.OWN, "compaction": "api"})
        self.turn(a, "first " + self.BIG)
        self.fake.script = [reply(text("two"))]
        self.turn(a, "second")
        self.assertEqual(len(self.fake.requests), 2)
        self.assertEqual(self.fake.requests[1]["messages"][0]["content"], "first " + self.BIG)
        self.assertIsNone(a.summary)


if __name__ == "__main__":
    unittest.main()
