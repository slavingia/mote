"""Permissions as plain files: one rules file per role in <home>/permissions/.

    default ask                 # what happens when no rule matches
    allow read **
    ask   read ~/.ssh/**
    allow bash git status*
    deny  bash sudo*
    allow edit ~/code/app/*
    allow mcp  servant.read_*

Each line is `allow|ask|deny  tool  pattern`. The LAST matching line wins, so put
broad rules first and exceptions after.

- read, edit: the pattern is matched against the absolute path. `*` stays inside one
  folder, `**` crosses folders.
- bash: matched against each command the line runs (split on && || ; | & ( ) {, and also
  inside $(...), backticks, eval, sh -c and find -exec). A path named
  in a command must also pass the read rules, so `cat ~/.ssh/id_rsa` asks even if
  `cat *` is allowed.
- mcp: matched against `server.tool`. Listing a server's tools is `server.` and
  listing servers is `.`.

Answering "always" or "never" at a prompt appends a line to the role's file.
When nobody is there to ask, the action is refused and the rule that would
allow it is written to permissions/pending.txt; approve by moving the line.
"""
import fnmatch
import os
import re
import shlex
import sys
from pathlib import Path

from .home import HOME, commit

DIR = HOME / "permissions"
RANK = {"allow": 0, "ask": 1, "deny": 2}
FOLD = sys.platform in ("darwin", "win32")  # filesystems that ignore case
GIT = re.compile(r"(^|/)\.git(/|$)", re.I if FOLD else 0)

OWNER = f"""# Rules for the owner role. Last matching line wins. See `mote rules`.
# For read and edit, * stays inside one folder and ** crosses folders.
default ask

allow read **
ask   read ~/.ssh/**
ask   read ~/.aws/**
ask   read ~/.config/gcloud/**
ask   read **.env

allow edit {HOME}/**
# Files in the home that run as code, hold secrets, or decide what stays out of git:
ask   edit {HOME}/connectors/**
ask   edit {HOME}/mcp.json
ask   edit {HOME}/.gitignore
ask   edit **.env

allow bash cd *
allow bash pwd
allow bash ls
allow bash ls *
allow bash wc *
allow bash head *
allow bash tail *
allow bash grep *
allow bash rg *
allow bash which *
allow bash git status*
allow bash git diff*
allow bash git log*
allow bash mote recall *
deny  bash sudo*
"""



def split(cmd):
    """Cut a command line into the commands it runs, at && || ; | & ( ) { and newlines, leaving quoted
    text and $(...) alone (the | in grep "a\\|b" is not a pipe) and not mistaking 2>&1 or &> for a
    separator. Grammar words go, so `if x; then sudo ls; fi` is the parts `x` and `sudo ls`."""
    parts, cur, quote, sub, i = [], "", "", 0, 0
    while i < len(cmd):
        c = cmd[i]
        if quote:
            if c == "\\" and quote == '"' and i + 1 < len(cmd):
                cur, i = cur + cmd[i:i + 2], i + 2
                continue
            quote = "" if c == quote else quote
        elif c == "\\" and i + 1 < len(cmd):
            cur, i = cur + cmd[i:i + 2], i + 2
            continue
        elif c in "'\"":
            quote = c
        elif sub or (c == "(" and cur[-1:] in ("$", "<", ">")):  # a substitution: commands() looks inside
            sub += (c == "(") - (c == ")")
        elif cmd[i:i + 2] in ("&&", "||"):
            parts, cur, i = parts + [cur], "", i + 2
            continue
        elif (c in ";|\n()" or (c == "&" and cmd[i - 1:i] not in (">", "&") and cmd[i + 1:i + 2] != ">")
              or (c == "{" and cmd[i + 1:i + 2] in ("", " ", "\t", "\n")
                  and re.fullmatch(r"\s*((function|coproc)\s+\S+\s+)?", cur))):
            parts, cur, i = parts + [cur], "", i + 1
            continue
        cur, i = cur + c, i + 1
    return [p for p in (GRAMMAR.sub("", p).strip() for p in parts + [cur]) if p]


GRAMMAR = re.compile(r"^(\s*(if|then|else|elif|fi|do|done|while|until|esac|coproc|!|\{|\})(?=\s|$))+")
SUBST = re.compile(r"[$<>]\(([^()]*)\)|`([^`]*)`")
SHELLS = {"bash", "sh", "zsh", "dash", "ksh"}


def mask(cmd):
    """The command with single-quoted text blanked: nothing in it runs."""
    out, quote, esc = "", "", False
    for c in cmd:
        if esc:
            esc = False
        elif c == "\\" and quote != "'":
            esc = True
        elif c in "'\"" and quote in ("", c):
            quote, out = ("" if quote else c), out + c
            continue
        out += "_" if quote == "'" else c
    return out


def inner(part):
    """Command text a part runs as a string: eval, sh -c, find -exec."""
    try:
        words = shlex.split(normalize(part))
    except ValueError:
        return []
    if words[:1] == ["eval"]:
        return [" ".join(words[1:])]
    if words[:1] and words[0] in SHELLS:
        return [words[i + 1] for i in range(1, len(words) - 1) if re.fullmatch(r"-\w*c\w*", words[i])][:1]
    out = []
    for i, w in enumerate(words):
        if w in ("-exec", "-execdir", "-ok", "-okdir"):
            rest = words[i + 1:]
            out.append(" ".join(rest[:next((j for j, x in enumerate(rest) if x in (";", "+")), len(rest))]))
    return out


def commands(cmd, depth=0):
    """Every command a line runs, as far as text can tell, including inside $(...), `...` and strings."""
    parts, rest = split(cmd), mask(cmd)
    if depth > 8:
        return parts
    while m := SUBST.search(rest):  # innermost first, so nesting unfolds
        parts += commands(m.group(1) if m.group(1) is not None else m.group(2), depth + 1)
        rest = rest[:m.start()] + "_" + rest[m.end():]
    for p in list(parts):
        for text in inner(p):
            parts += commands(text, depth + 1)
    return list(dict.fromkeys(parts))

META = re.compile(r"\$\(|`|<\(|>")  # substitution or redirection: a wildcard rule can't vouch for these
HARMLESS = re.compile(r"\d*>&\d+|\d*>>?\s*/dev/null|&>\s*/dev/null")  # 2>&1 and friends write no file
RUNNERS = {"python", "python3", "node", "npx", "uv", "uvx", "bash", "sh", "zsh", "ruby", "perl", "env", "xargs"}
WRAPPERS = {"command", "exec", "env", "nohup", "time", "builtin", "nice", "timeout", "xargs", "stdbuf",
            "caffeinate", "setsid", "ionice"}
# Options that make an otherwise read-only program run a command or write a file.
# Neither program accepts an abbreviation of these (checked: rg 15, git 2.54).
OPTIONS = {"rg": re.compile(r"--(pre|hostname-bin)(=|$)"),
           "git": re.compile(r"--(output|ext-diff|textconv)(=|$)")}


def init():
    DIR.mkdir(parents=True, exist_ok=True)
    if not (DIR / "owner.rules").exists():
        (DIR / "owner.rules").write_text(OWNER)
        commit("default permission rules")  # its own commit, so undoing a later change can't remove it


def snapshot():
    return {p.name: p.read_bytes() for p in DIR.glob("*.rules")}


def restore(snap):
    for p in DIR.glob("*.rules"):
        if p.name not in snap:
            p.unlink()
    for name, data in snap.items():
        (DIR / name).write_bytes(data)


def path_pattern(pattern):
    """Glob to regex for paths: `**` crosses folders, `*` and `?` do not."""
    # Paths are checked after symlinks are resolved, so resolve the fixed part of the pattern too.
    if pattern.startswith("/"):
        cut = min((pattern.find(c) for c in "*?" if c in pattern), default=len(pattern))
        slash = pattern.rfind("/", 0, cut)
        pattern = os.path.realpath(pattern[:slash] or "/").rstrip("/") + pattern[slash:]
    out, i = "", 0
    while i < len(pattern):
        if pattern.startswith("**", i):
            out, i = out + ".*", i + 2
        elif pattern[i] == "*":
            out, i = out + "[^/]*", i + 1
        elif pattern[i] == "?":
            out, i = out + "[^/]", i + 1
        else:
            out, i = out + re.escape(pattern[i]), i + 1
    return re.compile(out + r"\Z", re.I if FOLD else 0)


def normalize(segment):
    """`FOO=1 command /usr/bin/sudo ls` and `timeout -s 9 5 sudo ls` are still sudo."""
    words, wrapped = segment.split(), False
    while words and (re.fullmatch(r"\w+=\S*", words[0]) or words[0] in WRAPPERS
                     or wrapped and re.fullmatch(r"-\S*|[\d.]+[smhd]?|\{\}", words[0])):
        wrapped = words.pop(0) in WRAPPERS or wrapped
    if words:
        words[0] = os.path.basename(words[0])
    return " ".join(words)


def unquote(segment):
    """`s"u"do` and `\\sudo` are sudo."""
    try:
        return normalize(" ".join(shlex.split(segment)))
    except ValueError:
        return normalize(segment)


def words(segment):
    """The words bash would see, quotes removed. A character bash could still expand
    ($, {, *, ?, [ outside single quotes) becomes \\0, since its result is unknown here."""
    out, cur, quote, i = [], None, "", 0
    while i < len(segment):
        c = segment[i]
        if not quote and c.isspace():
            out, cur = out + [cur] if cur is not None else out, None
        elif not quote and c in "'\"":
            quote, cur = c, cur or ""
        elif quote and c == quote:
            quote = ""
        elif c == "\\" and quote != "'" and i + 1 < len(segment):
            cur, i = (cur or "") + segment[i + 1], i + 1
        else:
            cur = (cur or "") + ("\0" if quote != "'" and c in ("$" if quote else "${*?[") else c)
        i += 1
    return out + [cur] if cur is not None else out


def runs(segment):
    """Does this part carry an option that runs a command or writes a file, or a word
    that could expand into one (`{--pre,x}`, `$'--pre'`, `*` next to a file named --pre)?"""
    ws = words(normalize(segment))
    opts = OPTIONS.get(ws[0] if ws else "")
    return bool(opts) and any(opts.match(w) or w.startswith("\0") or (w.startswith("-") and "\0" in w)
                              for w in ws[1:])


def stretched(pattern, target):
    """`ls*` names ls, not lsappinfo, and `git diff*` not git difftool: a wildcard
    glued to a name does not cover a longer name."""
    head = re.split(r"[*?\[]", pattern)[0]
    if not head or head[-1].isspace() or "/" in head.split()[-1]:
        return False
    n = len(head.split())
    tw = target.split()
    return len(tw) >= n and tw[n - 1] != head.split()[-1]


def resolve(path, cwd):
    return str((Path(cwd) / Path(path).expanduser()).resolve())


def inside(path, folder):
    """Is path the folder or under it? Ignores case where the filesystem does."""
    path, folder = (str(path).lower(), str(folder).lower()) if FOLD else (str(path), str(folder))
    return path == folder or path.startswith(folder + "/")


def in_home_git(path):
    """A .git folder in the home: git runs the commands its config and hooks name."""
    return inside(path, HOME) and bool(GIT.search(str(path)[len(str(HOME)):]))


class Perms:
    def __init__(self, role="owner", interactive=True, yolo=False):
        self.role, self.interactive, self.yolo = role, interactive, yolo
        self.file = DIR / f"{role}.rules"
        self.rules_edit_approved = False

    def rules(self):
        """Re-read on every check, so edits to the file apply immediately."""
        default, rules = "deny", []  # a role with no file can do nothing
        try:
            lines = self.file.read_text().splitlines()
        except FileNotFoundError:
            lines = []
        for line in lines:
            parts = line.split("#")[0].split(None, 2)
            if len(parts) == 2 and parts[0] == "default" and parts[1] in RANK:
                default = parts[1]
            elif len(parts) == 3 and parts[0] in RANK:
                pattern = parts[2].strip()
                if pattern.startswith("~"):
                    pattern = str(Path.home()) + pattern[1:]
                rules.append((parts[0], parts[1], pattern))
        return default, rules

    def _match(self, tool, target):
        default, rules = self.rules()
        verdict, rule = default, None  # rule: None = no rule matched, the role's default applies
        for action, rule_tool, pattern in rules:
            if rule_tool != tool:
                continue
            hit = (path_pattern(pattern).match(target) if tool in ("read", "edit")
                   else fnmatch.fnmatchcase(target, pattern))
            if hit:
                verdict, rule = action, pattern
        return verdict, rule

    def _bash(self, target):
        verdict, rule = self._match("bash", target)
        # Allowed by a wildcard rule (not by name, and not by a role whose default is allow): the
        # wildcard can't vouch for a substitution, a write to a file, an option that runs a
        # command, a longer program name, or a program named by a variable.
        if verdict == "allow" and rule not in (None, target) and (
                META.search(HARMLESS.sub("", target)) or runs(target) or stretched(rule, target)
                or unquote(target)[:1] == "$"):
            return "ask"
        return verdict

    def decide(self, tool, target, cwd=None):
        if tool != "bash":
            return self._match(tool, target)[0]
        verdict = self._bash(target)
        stricter = [self._bash(normalize(target))] if normalize(target) != target else []
        unquoted, hit = self._match("bash", unquote(target))
        if hit is not None:  # only a rule counts here: the default must not undo an exact quoted rule
            stricter.append(unquoted)
        for word in target.split():  # a path in a command answers to the read rules as well
            word = word.strip("'\"")
            if word.startswith(("~", "/")) or "/" in word or word.endswith(".env"):
                stricter.append(self._match("read", resolve(word, cwd or os.getcwd()))[0])
        return max([verdict, *stricter], key=RANK.get)

    def targets(self, tool, args, cwd):
        if tool == "bash":
            return commands(str(args.get("cmd", "")))
        if tool in ("read", "edit"):
            return [resolve(str(args.get("path", "")), cwd)]
        if tool == "mcp":
            return [f"{args.get('server') or ''}.{args.get('tool') or ''}"]
        return []

    def guarded(self, tool, target, cwd):
        """Is this an attempt to change the rules themselves?"""
        if tool == "edit":
            return inside(target, DIR)
        if tool == "bash":
            text = target.replace("~", str(Path.home()))
            here = Path(cwd)
            return str(DIR) in text or ((here == HOME or HOME in here.parents) and "permissions" in text) or here == DIR
        return False

    def git_dir(self, tool, target, cwd):
        """Does this touch a .git folder in the home?"""
        if tool == "edit":
            return in_home_git(target)
        if tool == "bash":
            words = [w.strip("'\"") for w in re.split(r"[\s=]+", target) if w.strip("'\"")]
            return in_home_git(os.path.realpath(cwd)) or any(in_home_git(resolve(w, cwd)) for w in words)
        return False

    def check(self, tool, args, cwd):
        """Returns (allowed, message for the model when not allowed)."""
        self.rules_edit_approved = False
        targets = self.targets(tool, args, cwd)
        if tool != "bash" and any(c in t for t in targets for c in "\n\r"):
            return False, "Names and paths can't contain line breaks."
        verdicts = {t: self.decide(tool, t, cwd) for t in targets}
        guarded = [t for t in targets if self.guarded(tool, t, cwd)]
        git_dir = [t for t in targets if self.git_dir(tool, t, cwd)]
        if tool == "edit" and git_dir:  # whatever the rules file says: an old home has no line for it
            return False, "The home's .git folder belongs to the harness and can't be edited."
        for t in guarded + git_dir:  # the agent may not quietly rewrite its own permissions or git config
            verdicts[t] = max(verdicts[t], "ask", key=RANK.get)
        worst = max(verdicts.values(), key=RANK.get, default="allow")
        if worst == "deny":
            return False, f"Denied by the {self.role} permission rules. Don't try another route; tell the user what you need."
        if worst == "allow" or (self.yolo and not guarded and not git_dir):
            return True, ""
        if not self.interactive and guarded:
            return False, "Changing the permission rules is the user's job. Tell them which rule you need."
        if not self.interactive and git_dir:
            return False, "Commands on the home's .git folder need the user, and nobody is here. Tell them what you need."
        asking = [t for t, v in verdicts.items() if v == "ask"]
        proposals = list(dict.fromkeys(f"{tool} {suggest(tool, t)}" for t in asking))
        if not self.interactive:
            pending = DIR / "pending.txt"
            queued = pending.read_text().splitlines() if pending.exists() else []
            with pending.open("a") as f:
                f.writelines(f"allow {p}\n" for p in proposals if f"allow {p}" not in queued)
            return False, ("This needs the user's approval and nobody is here to give it. The request is "
                           "queued for them. Don't try another route; finish what you can and say what is waiting.")
        shown = str(args.get("cmd") or args.get("path") or targets[0])
        print(f"\n  \033[1m{tool}\033[0m {shown}", flush=True)
        menu = "[y] once  [n] no" if guarded or git_dir else f"[y] once  [a] always ({'; '.join(proposals)})  [n] no  [d] never"
        try:
            answer = input(f"  {menu} › ").strip().lower()[:1]
        except EOFError:
            answer = "n"
        if answer in ("a", "d") and not (guarded or git_dir):
            have = self.file.read_text().splitlines() if self.file.exists() else []
            lines = [f"{'allow' if answer == 'a' else 'deny'} {p}" for p in proposals]
            with self.file.open("a") as f:
                f.writelines(line + "\n" for line in lines if line not in have)
        if answer in ("y", "a"):
            self.rules_edit_approved = bool(guarded)
            return True, ""
        return False, "The user declined this. Don't try another route; ask them how to proceed."


def suggest(tool, target):
    """The pattern an 'always' answer saves: wide enough to be useful, narrow enough to read."""
    if tool == "bash":
        words = target.split()
        keep = 2 if len(words) > 1 and re.fullmatch(r"[a-z][\w:-]*", words[1]) else 1
        prefix = " ".join(words[:keep])
        # "python3 *" would allow anything, and a wildcard never covers a redirect, a substitution
        # or an option that runs a command.
        if prefix == target or META.search(target) or runs(target) or (keep == 1 and words[0] in RUNNERS):
            return target
        return prefix + " *"
    if tool in ("edit", "read"):
        home = str(Path.home())
        folder = os.path.dirname(target)
        return (("~" + folder[len(home):]) if folder.startswith(home) else folder) + "/*"
    return target
