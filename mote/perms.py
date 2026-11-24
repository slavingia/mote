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
When nobody is there to ask, nothing waits: the action is refused and written down
as a problem, <home>/problems/approve-*.md, with the rule that would allow it.
"""
import fnmatch
import glob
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
allow bash wc
allow bash wc *
allow bash head
allow bash head *
allow bash tail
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
            if c == "\\" and quote != "'" and i + 1 < len(cmd):
                cur, i = cur + cmd[i:i + 2], i + 2
                continue
            quote = "" if c == quote.replace("$", "'") else quote
        elif c == "\\" and i + 1 < len(cmd):
            cur, i = cur + cmd[i:i + 2], i + 2
            continue
        elif c in "'\"":
            quote = "$" if c == "'" and cur[-1:] == "$" else c  # in $'...' a backslash escapes, as in "..."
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
SHELLS = {"bash", "sh", "zsh", "dash", "ksh"}


def substitutions(cmd):
    """The text inside each outermost $(...), <(...), >(...) and `...` that bash would run. Parens are
    paired as bash pairs them: one inside quotes, or of a nested ( ), does not close the substitution."""
    out, quote, i = [], "", 0
    while i < len(cmd):
        c = cmd[i]
        if c == "\\" and quote != "'":
            i += 1
        elif quote == "'" or c == "'" and not quote:
            quote = "" if quote else "'"
        elif c == '"':
            quote = "" if quote else '"'
        elif c == "`" or (cmd[i + 1:i + 2] == "(" and (c == "$" or c in "<>" and not quote)):
            start = i = i + (1 if c == "`" else 2)
            depth, inner_quote = 1, ""
            while i < len(cmd) and depth:
                d = cmd[i]
                if d == "\\" and inner_quote != "'":
                    i += 1
                elif inner_quote:
                    inner_quote = "" if d == inner_quote else inner_quote
                elif c == "`":
                    depth -= d == "`"
                elif d in "'\"":
                    inner_quote = d
                else:
                    depth += (d == "(") - (d == ")")
                i += 1
            out.append(cmd[start:i - 1] if not depth else cmd[start:])
            continue
        i += 1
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
    if depth > 8:
        return [TOO_DEEP]
    parts = split(cmd)
    for body in substitutions(cmd):
        parts += commands(body, depth + 1)
    for p in list(parts):
        for text in inner(p):
            parts += commands(text, depth + 1)
    return list(dict.fromkeys(parts))

TOO_DEEP = "\0nested too deep"  # in place of commands nested deeper than the check follows: never run unread
META = re.compile(r"\$\(|`|<\(|>")  # substitution or redirection: a wildcard rule can't vouch for these
HARMLESS = re.compile(r"\d*>&\d+|\d*>>?\s*/dev/null|&>\s*/dev/null")  # 2>&1 and friends write no file
RUNNERS = {"python", "python3", "node", "npx", "uv", "uvx", "bash", "sh", "zsh", "ruby", "perl", "env", "xargs"}
WRAPPERS = {"command", "exec", "env", "nohup", "time", "builtin", "nice", "timeout", "xargs", "stdbuf",
            "caffeinate", "setsid", "ionice"}
# Options that make an otherwise read-only program run a command or write a file.
# Neither program accepts an abbreviation of these (checked: rg 15, git 2.54).
OPTIONS = {"rg": re.compile(r"--(pre|hostname-bin)(=|$)"),
           "git": re.compile(r"--(output|ext-diff|textconv)(=|$)")}


def approval(proposal):
    """The problem file for an action that needs an approval nobody was there to give."""
    return HOME / "problems" / f"approve-{re.sub(r'[^a-z0-9]+', '-', proposal.lower()).strip('-')[:60]}.md"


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


ASSIGN = re.compile(r"""^\s*(\w+=("(\\.|[^"\\])*"|'[^']*'|\\.|[^\s"'\\])*\s+)+""")  # FOO="a b" BAR=1 before a command


def normalize(segment, values=False):
    """`FOO=1 command /usr/bin/sudo ls` and `timeout -s 9 5 sudo ls` are still sudo. With `values`, the word
    after a wrapper's option is taken as that option's value, so `timeout -s KILL 5 sudo ls` is sudo too."""
    words, wrapped, option = ASSIGN.sub("", segment).split(), False, False
    while words and (re.fullmatch(r"\w+=\S*", words[0]) or words[0] in WRAPPERS or option
                     or wrapped and re.fullmatch(r"-\S*|[\d.]+[smhd]?|\{\}|[{!]", words[0])):
        word = words.pop(0)
        option = values and wrapped and word.startswith("-")
        wrapped = word in WRAPPERS or wrapped
    if words:
        words[0] = os.path.basename(words[0])
    return " ".join(words)


def unquote(segment, values=False):
    """`s"u"do`, `\\sudo` and `$'sudo'` are sudo."""
    segment = re.sub(r"\$(?=['\"])", "", segment)
    try:
        return normalize(" ".join(shlex.split(segment)), values)
    except ValueError:
        return normalize(segment, values)


def masked_words(segment):
    """The words bash would see, quotes removed. A character bash could still expand
    ($, {, *, ?, [ outside single quotes) becomes \\0, since its result is unknown here.
    Unlike words(), which keeps them for expand(), this is for matching options by their text."""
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
    ws = masked_words(normalize(segment))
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
    # os.path.expanduser leaves `~nobody` as it is; Path.expanduser raises on it.
    return str((Path(cwd) / os.path.expanduser(path)).resolve())


def inside(path, folder):
    """Is path the folder or under it? Ignores case where the filesystem does."""
    path, folder = (str(path).lower(), str(folder).lower()) if FOLD else (str(path), str(folder))
    return path == folder or path.startswith(folder + "/")


def in_home_git(path):
    """A .git folder in the home: git runs the commands its config and hooks name."""
    return inside(path, HOME) and bool(GIT.search(str(path)[len(str(HOME)):]))


def words(part):
    """The words bash makes of `part`. A quoted or escaped character is written `\\c`; a `$` in double
    quotes stays live. None when a quote is left open or for $'...'."""
    out, cur, quote, i = [], "", "", 0
    while i < len(part):
        c, nxt = part[i], part[i + 1:i + 2]
        if c == "\\" and (not quote or (quote == '"' and nxt in '$`"\\\n')):
            cur, i = cur + ("" if nxt == "\n" else "\\" + nxt), i + 1
        elif c == "$" and quote != "'" and nxt == "{" and "}" in part[i:]:
            cur, i = cur + part[i:part.index("}", i) + 1], part.index("}", i)
        elif quote == "'" or (quote == '"' and c not in '"$'):
            quote, cur = ("" if c == quote else quote), cur + ("" if c == quote else c if c.isalnum() or c == "_" else "\\" + c)
        elif c == "$" and not quote and nxt in ("'", '"'):  # a $ at the end is just a $
            return None
        elif c in "'\"":
            quote = "" if quote else c
        elif c in " \t\n<>()|;&" and not quote:
            out, cur = out + [cur] * bool(cur), ""
        else:
            cur += c
        i += 1
    return None if quote else out + [cur] * bool(cur)


def braces(w):
    """a{b,c}d -> abd acd."""
    depth, commas, i = 0, [], 0
    while i < len(w):
        if w[i] == "\\":
            i += 1
        elif w[i] == "{" and w[i - 1:i] != "$":
            depth, start, commas = depth + 1, (start if depth else i), (commas if depth else [])
        elif w[i] == "}" and depth:
            depth -= 1
            if depth == 0 and commas:
                cuts = [start, *commas, i]
                return [x for a, b in zip(cuts, cuts[1:]) for x in braces(w[:start] + w[a + 1:b] + w[i + 1:])]
        elif w[i] == "," and depth == 1:
            commas.append(i)
        i += 1
    return [w]


def expand(w, cwd, env):
    """What bash passes for one word after braces: ~, $VAR, ${VAR} and globs. None when it can't be known."""
    head, pat, lit, magic, i = w.split("/")[0], "", "", False, 0
    if head.startswith("~") and "\\" not in head:
        lit = env.get("HOME") if head == "~" else cwd if head == "~+" else None if head == "~-" else os.path.expanduser(head)
        if lit is None:
            return None
        pat, i = glob.escape(lit), len(head)
    while i < len(w):
        m = re.match(r"\$(?:\{(\w+)\}|(\w+)|[?$#]|\{#\w+\})", w[i:])  # ${#X} is a length: a number
        if m:
            name = m.group(1) or m.group(2)
            val = "0" if not name else cwd if name == "PWD" and "PWD" in env else env.get(name)
            if val is None:
                return None
            pat, lit, i = pat + glob.escape(val), lit + val, i + m.end()
            continue
        if w.startswith("${", i) or re.match(r"\$[@*!-]", w[i:]):
            return None  # ${x:-y} and the like; $@, $* and $! are often empty, which makes a new path
        c = w[i + 1:i + 2] if w[i] == "\\" else w[i]
        magic |= w[i] in "*?["
        pat, lit, i = pat + (c if w[i] in "*?[" else glob.escape(c)), lit + c, i + 1 + (w[i] == "\\")
    if magic and cwd is None and not os.path.isabs(pat):
        return None
    return (magic and glob.glob(pat, root_dir=cwd)) or [lit]  # a glob that matches nothing is passed as it is


def shell_env(cmd):
    """The variables bash will see. One the command names bare (HOME=x, read HOME) may change, so is unknown."""
    from . import secrets  # a secret's name is known and its value is no path: `curl -H "Bearer $TOKEN"` must not ask
    # The harness's own keys never reach the shell, and $_ is set by the shell from the command before.
    env = {**{n: "_" for f in secrets.files() for n in secrets.parse(f)},
           **{k: v for k, v in os.environ.items() if k not in ("OLDPWD", "_")}, **{k: "" for k in secrets.PROVIDER},
           "PWD": "", "CDPATH": os.environ.get("CDPATH", "")}
    return {k: v for k, v in env.items() if not re.search(rf"(?<![$\w{{#]){re.escape(k)}\b", cmd)}


def paths(part, cwds, env):
    """(path, named) for every path `part` can name once bash expands it, against each folder the shell
    may be in, and whether some word could not be worked out."""
    ws, out = words(part), []
    unknown = ws is None
    ws = ["".join("\\" + c for c in w.strip("'\"")) for w in part.split()] if unknown else ws
    cmd = next((i for i, w in enumerate(ws) if not re.fullmatch(r"\w+=.*", w) and w not in WRAPPERS), None)
    if cmd is not None and "/" not in ws[cmd]:
        ws.pop(cmd)  # found on PATH, not read
    for w in ws + ["."]:  # "." is the folder itself, which `ls` reads
        if w.count("{") > 6 or re.search(r"(?<!\\)\{[^{}]*\.\.", w):
            unknown = True
            continue
        for b, cwd in [(b, cwd) for b in braces(w) for cwd in cwds]:
            got = expand(b, cwd, env)
            unknown |= got is None
            for v in {x for r in got or [] for x in (r, r.partition("=")[2], r[2:] if re.match(r"-\w.", r) else "")} - {""}:
                if cwd or os.path.isabs(os.path.expanduser(v)):  # an option's value is a path too: --file=x, -fx
                    out.append((resolve(v, cwd or "/"), v.startswith("~") or "/" in v or v.endswith(".env")))
                else:
                    unknown = True
    return out, unknown


REDIRECT = re.compile(r"(\d*(>>?|<)&?|&>>?)\s*[^\s<>&]+")


def moved(part, cwds, env):
    """The folders the shell may be in after `part`. A cd adds one and keeps the old, since behind
    | or ( ) or a failed && it does not apply."""
    ws = words(REDIRECT.sub(" ", part)) or []  # `cd proj >/dev/null` goes to proj
    while ws and (re.fullmatch(r"\w+=.*", ws[0]) or ws[0] in WRAPPERS):
        ws.pop(0)
    if not ws or re.sub(r"\\(.)", r"\1", ws[0]) not in ("cd", "pushd", "popd"):
        return cwds
    to = ([w for w in ws[1:] if not re.fullmatch(r"-[LPe@]+", w)] or ["~"])[-1]
    new = []
    for cwd in cwds:
        got = None if ws[0] == "popd" or to == "-" or (env.get("CDPATH") != "" and not re.match(r"\.{0,2}(/|$)", to)) \
            else expand(braces(to)[0], cwd, env)
        new.append(resolve(got[0], cwd or "/") if got and len(got) == 1 and (cwd or os.path.isabs(got[0])) else None)
    return list(dict.fromkeys(cwds + new))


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

    def _bash(self, target, unknown=False):
        verdict, rule = self._match("bash", target)
        # Allowed by a wildcard rule (not by name, and not by a role whose default is allow): the
        # wildcard can't vouch for a substitution, a write to a file, an option that runs a
        # command, a longer program name, a program named by a variable, or a path it can't work out.
        if verdict == "allow" and rule not in (None, target) and (unknown or
                META.search(HARMLESS.sub("", target)) or runs(target) or stretched(rule, target)
                or unquote(target)[:1] == "$"):
            return "ask"
        return verdict

    def decide(self, tool, target, cwd=None, env=None):
        """For bash, `cwd` may be a list: every folder the shell may be in when this part runs."""
        if tool != "bash":
            return self._match(tool, target)[0]
        found, unknown = paths(target, cwd if isinstance(cwd, list) else [cwd or os.getcwd()],
                               shell_env(target) if env is None else env)
        verdict = self._bash(target, unknown)
        stricter = [self._bash(normalize(target), unknown)] if normalize(target) != target else []
        unquoted, hit = self._match("bash", unquote(target))
        if hit is not None:  # only a rule counts here: the default must not undo an exact quoted rule
            stricter.append(unquoted)
        # A word after a wrapper's option may be its value or the program. Read as a value it can only deny.
        for form in (normalize(target, True), unquote(target, True)):
            v, hit = self._match("bash", form)
            stricter += ["deny"] * (v == "deny" and hit is not None)
        # A path in a command answers to the read rules as well, and a folder to the rules for its contents.
        # A bare word (`status`) may not be a path at all, so only a rule that names it counts, not the default.
        for path, named in found:
            for p in (path, path.rstrip("/") + "/"):
                v, hit = self._match("read", p)
                stricter += [v] if hit is not None or (named and p == path) else []
        return max([verdict, *stricter], key=RANK.get)

    def targets(self, tool, args, cwd):
        if tool == "bash":
            return commands(str(args.get("cmd", "")).replace("\\\n", ""))  # bash joins a line that ends in a backslash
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

    def git_dir(self, tool, target, cwd, cwds=None, env=None):
        """Does this touch a .git folder in the home? For bash, `cwds` are the folders an earlier cd may have left."""
        if tool == "edit":
            return in_home_git(target)
        if tool == "bash":
            words = [w.strip("'\"") for w in re.split(r"[\s=]+", target) if w.strip("'\"")]
            found = paths(target, cwds or [cwd], shell_env(target) if env is None else env)[0]
            return (in_home_git(os.path.realpath(cwd)) or any(in_home_git(resolve(w, cwd)) for w in words)
                    or any(in_home_git(p) for p, _ in found))  # as bash expands it: cd, ~, $HOME, globs
        return False

    def check(self, tool, args, cwd):
        """Returns (allowed, message for the model when not allowed)."""
        self.rules_edit_approved = False
        targets = self.targets(tool, args, cwd)
        if TOO_DEEP in targets:
            return False, "This command nests commands too deep to check, so it was not run. Write it flat."
        if tool != "bash" and any(c in t for t in targets for c in "\n\r"):
            return False, "Names and paths can't contain line breaks."
        verdicts, at, cwds, env = {}, {}, [cwd], shell_env(str(args.get("cmd", ""))) if tool == "bash" else None
        for t in targets:  # a cd in one part changes what a relative path in the next one means
            verdicts[t] = max(verdicts.get(t, "allow"), self.decide(tool, t, cwds, env), key=RANK.get)
            at[t] = at.get(t, []) + cwds
            cwds = moved(t, cwds, env) if tool == "bash" else cwds
        guarded = [t for t in targets if self.guarded(tool, t, cwd)]
        git_dir = [t for t in targets if self.git_dir(tool, t, cwd, at[t], env)]
        if tool == "edit" and git_dir:  # whatever the rules file says: an old home has no line for it
            return False, "The home's .git folder belongs to the harness and can't be edited."
        for t in guarded + git_dir:  # the agent may not quietly rewrite its own permissions or git config
            verdicts[t] = max(verdicts[t], "ask", key=RANK.get)
        worst = max(verdicts.values(), key=RANK.get, default="allow")
        if worst == "deny":
            return False, f"Denied by the {self.role} permission rules. Don't try another route; tell the user what you need."
        if worst == "allow" or (self.yolo and not guarded and not git_dir):
            if worst == "allow":  # a rule covers it now, so the problem that asked for one is solved
                for t in targets:
                    approval(f"{tool} {suggest(tool, t)}").unlink(missing_ok=True)
            return True, ""
        if not self.interactive and guarded:
            return False, "Changing the permission rules is the user's job. Tell them which rule you need."
        if not self.interactive and git_dir:
            return False, "Commands on the home's .git folder need the user, and nobody is here. Tell them what you need."
        asking = [t for t, v in verdicts.items() if v == "ask"]
        proposals = list(dict.fromkeys(f"{tool} {suggest(tool, t)}" for t in asking))
        shown = str(args.get("cmd") or args.get("path") or targets[0])
        if not self.interactive:  # no question that blocks: a problem the user can solve later
            for p in proposals:
                if not approval(p).exists():
                    approval(p).parent.mkdir(parents=True, exist_ok=True)
                    approval(p).write_text(
                        f"# Needs approval: {p}\n\nRefused, because nobody was there to ask:\n\n"
                        + "".join(f"    {line}\n" for line in shown.splitlines())
                        + f"\nTo allow it, add this line to {self.file}:\n\n    allow {p}\n")
            names = ", ".join(approval(p).name for p in proposals)
            return False, (f"This needs the user's approval and nobody is here to give it. It is written down "
                           f"in {HOME}/problems as {names}. Don't try another route; finish what you can and "
                           "name the problem in your answer.")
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
