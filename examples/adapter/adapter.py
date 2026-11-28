"""What an app writes to use mote: a process, JSON lines in, events out.

This is the whole adapter — 121 lines of code, and it is the same source for a Python app, a Go app
and a TypeScript app, because it only ever speaks the documented protocol (README, "For a client"):
spawn `mote --json` with `MOTE_HOME` set, write one `{"type": "prompt", ...}` line, read events until a
`state` patch says `idle`, and hand back the text plus what the turn cost.

Nothing here imports `mote`. That is the point: an app depends on the protocol, not on internals, so a
smaller or rewritten mote does not break it, and every app's own code stays out of mote's 2,700 lines.

    from adapter import Mote

    with Mote(home="/srv/upstate/home") as agent:
        turn = agent.say("which five stays should I send this month?")
        print(turn.text, turn.usage)

Run it by hand to see one turn end to end:

    ANTHROPIC_API_KEY=... python3 examples/adapter/adapter.py /tmp/one-home "what is in your calendar?"
"""
import json
import os
import subprocess
import sys
import time


class MoteError(RuntimeError):
    """mote could not start, died mid-turn, or answered something that is not the protocol."""


class Turn:
    """One prompt, finished: the reply, why it stopped, and what it cost."""

    def __init__(self, session, text, stop, usage, context, notes):
        self.session, self.text, self.stop = session, text, stop
        self.usage, self.context, self.notes = usage, context, notes

    def __repr__(self):
        return f"Turn(session={self.session}, stop={self.stop}, usage={self.usage})"


class Mote:
    def __init__(self, home, mote=None, session=None, env=None, timeout=900):
        self.home = os.path.expanduser(home)
        self.mote = mote or os.environ.get("MOTE_BIN", "mote")
        self.session = session
        self.timeout = timeout
        self.env = dict(os.environ, MOTE_HOME=self.home, **(env or {}))
        self.proc = None

    def __enter__(self):
        return self.start()

    def __exit__(self, *exc):
        self.close()
        return False

    def start(self):
        # mote makes the home itself on first run (a soul, a config, an empty calendar), so there is
        # nothing to create here — an app only has to bring a writable directory.
        argv = [self.mote, "--json"] + (["--session", self.session] if self.session else [])
        self.proc = subprocess.Popen(argv, cwd=self.home, env=self.env, stdin=subprocess.PIPE,
                                     stdout=subprocess.PIPE, text=True, bufsize=1)
        assert self.proc.stdin and self.proc.stdout  # PIPE above; the assert is for a reader
        self._read()  # {"type": "session", ...}: the id to continue later
        return self

    def _send(self, event):
        if not self.proc or self.proc.poll() is not None:
            raise MoteError("mote is not running")
        assert self.proc.stdin
        self.proc.stdin.write(json.dumps(event) + "\n")
        self.proc.stdin.flush()

    def _read(self):
        assert self.proc and self.proc.stdout
        line = self.proc.stdout.readline()
        if not line:
            raise MoteError(f"mote exited (rc={self.proc.poll()}) without an event")
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            raise MoteError(f"not an event: {line.strip()[:200]!r}")
        if event.get("type") == "session":
            self.session = event.get("id", self.session)
        return event

    def say(self, prompt, images=(), on_text=None):
        """One turn. Returns when the agent says it is idle again."""
        if isinstance(prompt, str):
            prompt = {"type": "prompt", "text": prompt}
        if images:
            prompt["images"] = list(images)
        self._send(prompt)

        pieces, notes, stop, usage, context = [], [], None, {}, {}
        deadline = time.monotonic() + self.timeout
        while True:
            if time.monotonic() > deadline:
                self.stop()
                raise MoteError(f"no idle state within {self.timeout}s")
            event = self._read()
            kind = event.get("type")
            if kind == "text":
                pieces.append(event.get("text", ""))
                if on_text:
                    on_text(event.get("text", ""))
            elif kind == "note":
                notes.append(event.get("text", ""))
            elif kind == "error":
                raise MoteError(event.get("message", "mote reported an error"))
            elif kind == "state":
                patch = event.get("patch") or {}
                if patch.get("state") == "idle":
                    stop, usage, context = patch.get("stop"), patch.get("usage") or {}, patch.get("context") or {}
                    return Turn(self.session, "".join(pieces), stop, usage, context, notes)

    def stop(self):
        """Ask the running turn to stop; it also wakes a tool that is waiting."""
        try:
            self._send({"type": "stop"})
        except MoteError:
            pass

    def close(self):
        if not self.proc:
            return
        try:
            if self.proc.stdin:
                self.proc.stdin.close()
        except (ValueError, BrokenPipeError):
            pass
        try:
            self.proc.wait(timeout=30)
        except subprocess.TimeoutExpired:
            self.proc.kill()
        finally:
            if self.proc.stdout:
                self.proc.stdout.close()


if __name__ == "__main__":
    home = sys.argv[1] if len(sys.argv) > 1 else "~/.mote"
    prompt = " ".join(sys.argv[2:]) or "what is in your calendar?"
    with Mote(home) as agent:
        turn = agent.say(prompt, on_text=lambda piece: print(piece, end="", flush=True))
    print(f"\n\nsession {turn.session}  stop={turn.stop}  usage={turn.usage}")
