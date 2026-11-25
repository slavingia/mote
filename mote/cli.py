"""mote            chat
mote "do this"  run one prompt and exit (stdin is appended if piped)
mote -c         continue the last session
mote --json     for a client: prompts in and events out, as JSON lines (see README)

mote calendar        past and next events of the calendar (files in calendar/)
mote calendar run     run the events that are due, then exit; cron or a client calls this each minute
mote serve [[host:]port]   answer Claude and OpenAI API requests with the agent (needs MOTE_KEY)

mote state                   the state of the last session, as JSON: what the agent does now, its plan
mote state plan <text>       (for the agent) keep a plan for this session; `display <json>` sets what a client shows,
                             and `diff <json>` changes only the keys it names

mote git        put the home under git: from then on every turn is one commit
mote log [n]    what the agent changed about itself (needs `mote git`)
mote diff [rev] show one of those changes (default: the latest)
mote undo [n]   revert the last n changes
mote mcp [server [tool [json-args]]]   list or call connectors without spending tokens
mote recall <words>          the sections of memory, skills and problems that best match
mote fetch <url>             a web page as plain text
mote see <url> [file.png]    a web page as a picture, made by the Chrome on this machine
mote listen <file|url>       the words in a sound or a video, by the whisper.cpp on this machine
mote watch <file|url> [n]    a video as n pictures (default 8) and the words of its sound, by ffmpeg
mote secret                  list which folders hold which secrets (names only)
mote secret <folder> <NAME>  store one; you are prompted, so it never passes through the model
mote home       print the home directory
"""
import argparse
import getpass
import json
import os
import queue
import select
import signal
import sys
import threading

from . import home, mcp, providers, secrets, state
from .recall import recall

LEARN = ("Before moving on, look back over the work above. If you worked out a procedure you would want next "
         "time, hit a dead end worth avoiding, or were corrected, create or fix the skill that covers it, and "
         "put any durable fact about me or my setup in BODY.md. Replace text instead of appending. "
         "The bar is high: keep only what would change how you act in a different session, and most turns "
         "leave nothing. Reply with one line saying what you changed, or `nothing to keep`.")


def undo_report(n):
    undone, problem = home.undo(n)
    lines = [f"undid: {subject}" for subject in undone] + ([problem] if problem else [])
    return "\n".join(lines)


def is_media(word):
    return word.startswith(("http://", "https://")) or os.path.isfile(word)


def is_command(argv):
    """`mote undo` is a command; `mote undo the last change` is a prompt."""
    n, number = len(argv) - 1, len(argv) == 2 and argv[1].isdigit()
    return {"home": n == 0, "log": n == 0 or number, "undo": n == 0 or number, "diff": n <= 1,
            "secret": n in (0, 2), "mcp": True, "recall": n >= 1, "fetch": n == 1, "see": n in (1, 2), "git": n == 0, "state": n == 0 or argv[1] in (*state.OWN, "diff"),
            "listen": n == 1 and is_media(argv[1]), "watch": n in (1, 2) and is_media(argv[1]) and (n == 1 or argv[2].isdigit()),
            "calendar": n == 0 or argv[1:] == ["run"],
            "serve": n == 0 or n == 1 and argv[1].rpartition(":")[2].isdigit()}.get(argv[0], False)


def manage(cmd, rest):
    if cmd == "home":
        print(home.HOME)
    elif cmd == "recall":
        print(recall(" ".join(rest)))
    elif cmd == "fetch":
        from .fetch import fetch
        try:
            print(fetch(rest[0]))
        except Exception as e:  # no network, a bad address, an HTTP error
            print(f"could not fetch {rest[0]}: {e}", file=sys.stderr)
            return 1
    elif cmd in ("see", "listen", "watch"):
        from . import senses
        spill, whisper = home.HOME / "spill", home.config()["whisper"]
        try:
            print(senses.see(rest[0], rest[1] if len(rest) > 1 else spill / f"see-{os.getpid()}.png") if cmd == "see"
                  else senses.listen(rest[0], whisper, spill) if cmd == "listen"
                  else senses.watch(rest[0], whisper, spill, *rest[1:]))
        except Exception as e:  # no program for it, no network, a file that is not what it says
            print(f"could not {cmd} {rest[0]}: {e}", file=sys.stderr)
            return 1
    elif cmd == "state":
        if os.environ.get("MOTE_SESSION") and not rest:  # for the agent, in its shell: the state of its own session
            print(json.dumps(state.read(os.environ["MOTE_SESSION"]), indent=2))
            return 0
        if not rest:  # for a person: the newest state there is
            newest = max((home.HOME / "sessions").glob("*.state.json"), key=lambda p: p.stat().st_mtime, default=None)
            print(json.dumps(json.loads(newest.read_text()), indent=2) if newest else "{}")
            return 0
        session, value = os.environ.get("MOTE_SESSION"), " ".join(rest[1:])
        if not session:
            print("mote state plan|display|diff works in a shell command of the agent, where MOTE_SESSION names its session", file=sys.stderr)
            return 1
        if rest[0] in ("display", "diff"):
            try:
                value = json.loads(value)
            except ValueError:
                pass  # plain text is a display too
        if rest[0] == "diff":  # only what is different in the display: the patch of state.merge
            if not isinstance(value, dict):
                print("mote state diff takes a JSON object: a key replaces its value, null removes it, the rest stays", file=sys.stderr)
                return 1
            state.change(session, {"display": value})
            print("display changed")
            return 0
        state.change(session, {rest[0]: value or None}, replace=rest[:1])  # a new display has no key of the old one
        print(f"{rest[0]} {'set' if value else 'cleared'}")
    elif cmd == "calendar":
        from . import calendar
        if not rest:
            print(calendar.listing())
            return 0
        try:
            return calendar.run_due()
        finally:
            mcp.close_all()
    elif cmd == "serve":
        from .serve import serve
        try:
            serve(*rest)
        finally:
            mcp.close_all()
    elif cmd == "git":
        print(f"{home.HOME} is now under git: every turn is one commit" if home.track() else f"{home.HOME} is already under git")
    elif cmd in ("log", "diff", "undo") and not home.tracked():
        print(home.OFF, file=sys.stderr)
        return 1
    elif cmd == "secret":
        if len(rest) == 2:
            path = secrets.store(rest[0], rest[1], getpass.getpass(f"{rest[1]}: "))
            print(f"saved in {path}")
        else:
            for f in sorted(secrets.files()):
                print(f"{f.relative_to(home.HOME)}: {', '.join(secrets.parse(f)) or '(empty)'}")
    elif cmd == "log":
        print(home.git("log", f"-{rest[0] if rest else 15}", "--format=%h %ad %s", "--date=short", "--stat").stdout, end="")
    elif cmd == "diff":
        print(home.git("show", rest[0] if rest else "HEAD").stdout, end="")
    elif cmd == "undo":
        report = undo_report(int(rest[0]) if rest else 1)
        print(report)
        return 0 if report.startswith("undid") and "could not" not in report else 1
    elif cmd == "mcp":
        name, tool = (rest + [None, None])[:2]
        args = json.loads(rest[2]) if len(rest) > 2 else ({} if tool else None)
        text, err = mcp.use(name, tool, args)
        print(text)
        mcp.close_all()
        return 1 if err else 0
    return 0


def run_turn(agent, text, images=()):
    try:
        used = agent.turn(text, images=images)
        after = agent.cfg["learn_after"]
        if after and agent.calls >= after:  # self-improvement, only after real work
            agent.note("  reflecting")
            used.update(agent.turn(LEARN, label="reflection"))
        agent.note(f"  {agent.report(used)} · {agent.timing()}")
        return 0
    except (KeyboardInterrupt, EOFError):
        agent.note("\n  interrupted")
    except providers.AuthError as e:
        agent.note(f"  not signed in to the model provider: {e.message}")
    except providers.RateLimited:
        agent.note("  rate limited after retries; wait a moment and send again")
    except providers.StatusError as e:
        agent.note(f"  API error {e.status}: {e.message}")
    except providers.Unreachable as e:
        agent.note(f"  could not reach the model provider: {e.message}")
    return 1


def stream(agent, lines=None, out=None):
    """--json: one chat for a client. Each line on stdin is {"type": "prompt", "text": ...}, {"type": "stop"} or
    {"type": "state", "patch": {"client": ...}} (what the client sets in the state);
    each line on stdout is one event. Nothing ever waits for an answer, and the end of each turn names the open problems."""
    out = out or (lambda event: print(json.dumps(event), flush=True))
    prompts, busy = queue.Queue(), threading.Event()

    def read():
        for line in lines or sys.stdin:
            try:
                m = json.loads(line)
                kind = m.get("type")
                pictures = [providers.image(url) for url in m.get("images") or []] if kind == "prompt" else []
            except (ValueError, AttributeError, TypeError):
                kind = None
            if kind == "prompt":
                prompts.put((str(m.get("text", "")), pictures))
            elif kind == "stop":
                if busy.is_set():
                    os.kill(os.getpid(), signal.SIGINT)  # a real Ctrl-C: it also wakes a wait on a shell command
            elif kind == "state" and isinstance(m.get("patch"), dict) and set(m["patch"]) == {"client"}:
                state.change(agent.path, m["patch"])  # the client's own part; the model is told with the next prompt
            elif line.strip():
                out({"type": "error", "message": "expected a JSON line with type prompt, stop or state"})
        prompts.put(None)

    agent.sink = out
    out({"type": "session", "id": agent.path.stem, "model": agent.cfg["model"]})
    threading.Thread(target=read, daemon=True).start()
    while True:
        try:
            prompt = prompts.get()
            if prompt is None:
                break
            busy.set()
            ok = run_turn(agent, *prompt) == 0
        except KeyboardInterrupt:  # a stop that came just as the turn ended
            ok = False
        finally:
            busy.clear()
        out({"type": "turn_end", "ok": ok, "usage": dict(agent.total), "context": agent.context,
             "problems": sorted(p.name for p in (home.HOME / "problems").glob("*.md"))})


def repl(agent):
    try:
        import readline  # noqa: F401  (line editing and history)
    except ImportError:
        pass
    agent.note(f"mote · {agent.cfg['model']} · {agent.cfg['effort']} · /new /undo /cost /exit")
    while True:
        try:
            text = input("\n› ").strip()
        except (EOFError, KeyboardInterrupt):
            break
        if not text:
            continue
        if text in ("/exit", "/quit"):
            break
        if text == "/new":
            agent = type(agent)(agent.cfg)
        elif text == "/undo":
            agent.note("  " + undo_report(1))
        elif text == "/cost":
            agent.note(f"  session: {agent.report(agent.total)}")
        else:
            run_turn(agent, text)
    if agent.total:
        agent.note(f"session: {agent.report(agent.total)}")


def main():
    argv = sys.argv[1:]
    created = home.init()
    home.ignore_secrets()
    if argv and is_command(argv):
        sys.exit(manage(argv[0], argv[1:]))

    p = argparse.ArgumentParser(prog="mote", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("prompt", nargs="*")
    p.add_argument("-c", "--continue", dest="cont", action="store_true", help="continue the last session")
    p.add_argument("-m", "--model")
    p.add_argument("-e", "--effort")
    p.add_argument("--json", action="store_true", help="talk to a client: JSON lines in on stdin, events out on stdout")
    p.add_argument("--session", help="with --json: continue the session with this id")
    p.add_argument("--from", dest="seed", metavar="SESSION", help="start a new session from the plan of this one")
    a = p.parse_args(argv)

    seed = state.read(home.HOME / "sessions" / f"{a.seed}.jsonl").get("plan", "") if a.seed else ""
    if a.seed and not seed:
        sys.exit(f"mote: session {a.seed} has no plan to start from")
    from .agent import Agent  # the commands above never need the loop
    try:
        cfg = {**home.choose(home.config(), a.model), **({"effort": a.effort} if a.effort else {})}
    except LookupError as e:
        sys.exit(f"mote: {e.args[0]}")
    home.sweep_spill()
    if created:
        print(f"Created {home.HOME}. Edit SOUL.md and config.json there.", file=sys.stderr)

    if a.json:
        resume = home.HOME / "sessions" / f"{a.session}.jsonl" if a.session else None
        if resume and not resume.exists():
            sys.exit(f"no session {a.session}")
        agent = Agent(cfg, resume=resume, seed=seed)
        try:
            stream(agent)
        finally:
            mcp.close_all()
        return

    prompt = " ".join(a.prompt)
    # Piped input is appended. With a prompt already given, don't wait on a stdin that has
    # nothing to say (cron and other launchers often leave one open forever).
    if not sys.stdin.isatty() and (not prompt or select.select([sys.stdin], [], [], 0.3)[0]):
        prompt = (prompt + "\n\n" + sys.stdin.read()).strip()
    interactive = sys.stdin.isatty() and not prompt
    agent = Agent(cfg, resume=home.last_session() if a.cont else None, seed=seed)
    try:
        if interactive:
            repl(agent)
        elif prompt:
            sys.exit(run_turn(agent, prompt))
        else:
            p.print_help()
    finally:
        mcp.close_all()


if __name__ == "__main__":
    main()
