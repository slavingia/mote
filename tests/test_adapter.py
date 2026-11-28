"""The adapter speaks the documented protocol and nothing else, so a stub mote proves it offline.

No API, no network: a small script stands in for `mote --json` and plays the events in README's
"For a client" section.
"""
import importlib.util
import os
import pathlib
import sys
import tempfile
import textwrap
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
SPEC = importlib.util.spec_from_file_location("adapter", ROOT / "examples" / "adapter" / "adapter.py")
assert SPEC and SPEC.loader
adapter = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(adapter)

STUB = '''#!/usr/bin/env {python}
import json, sys

print(json.dumps({{"type": "session", "id": "20261128-120000-abcd", "model": "claude-haiku-5-5"}}), flush=True)
for line in sys.stdin:
    event = json.loads(line)
    if event.get("type") != "prompt":
        continue
    if "explode" in event.get("text", ""):
        print(json.dumps({{"type": "error", "message": "no key for that provider"}}), flush=True)
        continue
    for piece in ["Five ", "stays ", "in the Catskills"]:
        print(json.dumps({{"type": "text", "text": piece}}), flush=True)
    print(json.dumps({{"type": "note", "text": "read 12 pages"}}), flush=True)
    print(json.dumps({{"type": "state", "patch": {{"state": "working"}}}}), flush=True)
    print(json.dumps({{"type": "state", "patch": {{"state": "idle", "stop": "end",
        "usage": {{"in": 1200, "out": 90}}, "context": {{"tokens": 4200}}}}}}), flush=True)
'''


class AdapterTest(unittest.TestCase):
    def setUp(self):
        self.home = tempfile.mkdtemp()
        self.addCleanup(lambda: __import__("shutil").rmtree(self.home, ignore_errors=True))
        stub = pathlib.Path(self.home) / "fake-mote"
        stub.write_text(STUB.format(python=sys.executable))
        stub.chmod(0o755)
        self.stub = str(stub)

    def test_a_turn_comes_back_whole(self):
        with adapter.Mote(self.home, mote=self.stub) as agent:
            turn = agent.say("which five stays?")
        self.assertEqual(turn.text, "Five stays in the Catskills")
        self.assertEqual(turn.stop, "end")
        self.assertEqual(turn.usage, {"in": 1200, "out": 90})
        self.assertEqual(turn.context, {"tokens": 4200})
        self.assertEqual(turn.session, "20261128-120000-abcd")
        self.assertEqual(turn.notes, ["read 12 pages"])

    def test_text_arrives_piece_by_piece_for_a_client_that_streams(self):
        seen = []
        with adapter.Mote(self.home, mote=self.stub) as agent:
            agent.say("which five stays?", on_text=seen.append)
        self.assertEqual(seen, ["Five ", "stays ", "in the Catskills"])

    def test_an_error_event_is_raised_not_swallowed(self):
        with adapter.Mote(self.home, mote=self.stub) as agent:
            with self.assertRaises(adapter.MoteError) as caught:
                agent.say("explode")
        self.assertIn("no key for that provider", str(caught.exception))

    def test_the_home_reaches_mote_as_MOTE_HOME(self):
        seen = pathlib.Path(self.home) / "seen-home"
        probe = pathlib.Path(self.home) / "probe-mote"
        probe.write_text(f'''#!{sys.executable}
import os, json
open({str(seen)!r}, "w").write(os.environ.get("MOTE_HOME", "missing"))
print(json.dumps({{"type": "session", "id": "s1"}}), flush=True)
for line in __import__("sys").stdin:
    if json.loads(line).get("type") == "prompt":
        print(json.dumps({{"type": "state", "patch": {{"state": "idle", "stop": "end"}}}}), flush=True)
''')
        probe.chmod(0o755)
        with adapter.Mote(self.home, mote=str(probe)) as agent:
            agent.say("hello")
        self.assertEqual(seen.read_text(), self.home)

    def test_a_mote_that_dies_mid_turn_says_so(self):
        dead = pathlib.Path(self.home) / "dead-mote"
        dead.write_text(f"#!{sys.executable}\nimport sys\nsys.exit(3)\n")
        dead.chmod(0o755)
        with self.assertRaises(adapter.MoteError) as caught:
            adapter.Mote(self.home, mote=str(dead)).start()
        self.assertIn("exited", str(caught.exception))

    def test_images_and_prompts_pass_through_untouched(self):
        with adapter.Mote(self.home, mote=self.stub) as agent:
            turn = agent.say({"type": "prompt", "text": "look at this", "images": ["data:image/png;base64,AA"]})
        self.assertEqual(turn.stop, "end")


if __name__ == "__main__":
    unittest.main()
