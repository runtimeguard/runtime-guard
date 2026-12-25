"""Read a shell command the way a shell would, without running it.

This is a careful approximation, not a full shell. Text it cannot follow, such
as code passed to an interpreter, is reported as `opaque` so callers can check
it more strictly.
"""

import functools
import glob
import os
import re
from collections.abc import Callable
from dataclasses import dataclass, field

_OPERATOR_RE = re.compile(r"&>>|&>|>>|>\||>&|<<<|<<-?|<&|<>|<|>|&&|\|\||\|&|;;|[;|&()\n]")
_ASSIGNMENT_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*\+?=")

SHELLS = {"bash", "sh", "zsh", "dash", "ksh", "fish"}
# Programs that run other text as code when given these flags.
_CODE_FLAGS = {
    "python": "c", "perl": "eE", "ruby": "e", "node": "ep", "deno": "", "bun": "e", "php": "r", "lua": "e", "osascript": "e",
}
_AWKS = {"awk", "gawk", "mawk", "nawk"}
# Programs whose arguments are only text to show, search or store.
_TEXT_PROGRAMS = {
    "echo", "printf", "grep", "egrep", "fgrep", "rg", "ag", "git", "gh", "glab", "jq", "logger", "test", "[", "[[",
    "export", "local", "declare", "typeset", "readonly", "read", "curl", "wget", "man", "which", "type", "say", "notify-send",
}
# Programs that take a whole command as their last arguments.
_REMOTE_RUNNERS = {"ssh", "docker", "podman", "kubectl", "nerdctl", "su", "screen", "tmux", "script", "parallel", "flock", "trap"}

_MAX_REMOTE_ARGS = 60
_MAX_TEXTS = 200

# Wrappers run the command that follows. The set lists their options that take a separate value.
_WRAPPERS: dict[str, set[str]] = {
    **{name: set() for name in (
        "command", "builtin", "exec", "nohup", "setsid", "eval", "time", "busybox", "toybox", "caffeinate", "stdbuf",
        "if", "then", "elif", "else", "while", "until", "do", "!", "{",
    )},
    "nice": {"-n", "--adjustment"},
    "ionice": {"-c", "-n", "-p"},
    "timeout": {"-k", "-s", "--kill-after", "--signal"},
    "sudo": {"-u", "-g", "-h", "-p", "-C", "-T", "-r", "-t", "-U", "-D"},
    "doas": {"-u", "-C"},
    "env": {"-u", "--unset", "-C", "--chdir"},
    "xargs": {"-n", "-I", "-P", "-L", "-s", "-d", "-E", "-a", "-J", "-R", "-S"},
}


class Word(str):
    """A shell word. `pattern` keeps quoted wildcards escaped. `dynamic` means the shell would expand it."""

    pattern: str
    dynamic: bool


def tokenize(command: str) -> list[tuple[str, Word | str]]:
    tokens: list[tuple[str, Word | str]] = []
    text: list[str] = []
    pattern: list[str] = []
    started = dynamic = False
    quote = ""
    i = 0

    def finish() -> None:
        nonlocal started, dynamic
        if started:
            word = Word("".join(text))
            word.pattern, word.dynamic = "".join(pattern), dynamic
            tokens.append(("word", word))
        text.clear()
        pattern.clear()
        started = dynamic = False

    def add(ch: str, literal: bool) -> None:
        nonlocal started
        started = True
        text.append(ch)
        pattern.append(glob.escape(ch) if literal else ch)

    while i < len(command):
        ch = command[i]
        if quote:
            if ch == quote:
                quote = ""
            elif quote == '"' and ch == "\\" and command[i + 1 : i + 2] in {'"', "\\", "$", "`"}:
                i += 1
                add(command[i], True)
            else:
                dynamic = dynamic or (quote == '"' and ch in "$`")
                add(ch, True)
        elif ch in "'\"":
            quote, started = ch, True
        elif ch == "\\" and i + 1 < len(command):
            i += 1
            add(command[i], True)
        elif match := _OPERATOR_RE.match(command, i):
            # In `2>file` the digit names a stream, it is not a word.
            if match[0][0] in "<>" and text and "".join(text).isdigit():
                text.clear()
                pattern.clear()
                started = False
            finish()
            tokens.append(("operator", match[0]))
            i = match.end()
            continue
        elif ch.isspace():
            finish()
        else:
            dynamic = dynamic or ch in "$`"
            add(ch, False)
        i += 1
    finish()
    return tokens


@dataclass
class Simple:
    """One program with its arguments. `views` adds the commands it wraps, such as `rm` in `env X=1 rm`."""

    words: list[Word]
    writes: list[Word] = field(default_factory=list)
    reads: list[Word] = field(default_factory=list)
    here_string: bool = False
    substituted: bool = False  # Its output becomes part of another command

    @functools.cached_property
    def views(self) -> list[list[Word]]:
        return command_views(self.words)


@dataclass
class Reading:
    pipelines: list[list[Simple]] = field(default_factory=list)
    opaque: list[str] = field(default_factory=list)
    texts: list[str] = field(default_factory=list)

    def simples(self) -> list[Simple]:
        return [simple for pipeline in self.pipelines for simple in pipeline]


def expand_braces(word: str) -> list[str]:
    """`.{env,x}` becomes `.env` and `.x`, as in bash. Very long lists are cut short."""
    done: list[str] = []
    waiting = [str(word)]
    while waiting and len(done) + len(waiting) < 200:
        text = waiting.pop()
        found = re.search(r"\{([^{}]*,[^{}]*)\}", text)
        if found:
            waiting.extend(text[: found.start()] + part + text[found.end() :] for part in found.group(1).split(","))
        else:
            done.append(text)
    return done + waiting


def program(words: list[Word]) -> str:
    return os.path.basename(words[0]).lower() if words else ""


def _interpreter(name: str) -> str:
    return "python" if re.fullmatch(r"python[\d.]*", name) else name


def is_interpreter(name: str) -> bool:
    return name in SHELLS or _interpreter(name) in _CODE_FLAGS


def runs_its_input(words: list[Word]) -> bool:
    """True for `| bash` or `| sh -s -- -y`, but not `| bash script.sh` or `| python3 -m json.tool`."""
    if not is_interpreter(program(words)):
        return False
    return "-s" in words[1:] or all(a.startswith("-") for a in words[1:])


def _after_wrapper(words: list[Word]) -> list[Word] | None:
    """The command a wrapper runs, or None if the first word is not a wrapper."""
    if not words:
        return None
    if _ASSIGNMENT_RE.match(words[0]):
        return words[1:]
    name = program(words)
    if name not in _WRAPPERS:
        return None
    index = 1
    while name not in {"!", "{"} and index < len(words) and words[index].startswith("-"):
        index += 2 if words[index] in _WRAPPERS[name] else 1
    return words[index + 1 :] if name == "timeout" else words[index:]


def strip_wrappers(words: list[Word]) -> list[Word]:
    while (inner := _after_wrapper(words)) is not None:
        words = inner
    return words


def command_views(words: list[Word]) -> list[list[Word]]:
    """The command itself, then every command it wraps. Each one is the tail end of `words`."""
    starts: list[int] = []
    waiting = [0] if words else []
    while waiting:
        start = waiting.pop(0)
        if start in starts:
            continue
        starts.append(start)
        current = words[start:]
        name = program(current)
        if name == "find":
            waiting.extend(start + i + 1 for i, w in enumerate(current[:-1]) if w in {"-exec", "-execdir", "-ok", "-okdir"})
        elif name in _REMOTE_RUNNERS:
            # `docker exec name rm ...`: the command can start at any argument.
            waiting.extend(start + i for i in range(1, min(len(current), _MAX_REMOTE_ARGS)) if not current[i].startswith("-"))
        inner = _after_wrapper(current)
        if inner:
            waiting.append(len(words) - len(inner))
    return [words[start:] for start in starts]


def _parse(command: str) -> list[list[Simple]]:
    pipelines: list[list[Simple]] = []
    pipeline: list[Simple] = []
    simple = Simple([])
    redirect = ""

    for kind, value in [*tokenize(command), ("operator", ";")]:
        if kind == "word":
            if redirect:
                if redirect == "<<<":
                    simple.here_string = True
                elif redirect[0] == "<" and redirect != "<>":
                    simple.reads.append(value)
                elif not (redirect == ">&" and (value.isdigit() or value == "-")):
                    simple.writes.append(value)
                redirect = ""
            else:
                simple.words.append(value)
            continue
        if value[0] in "<>" or value.startswith("&>"):
            redirect = str(value)
            continue
        redirect = ""
        if simple.words or simple.writes or simple.reads:
            pipeline.append(simple)
            simple = Simple([])
        if value not in {"|", "|&", "(", ")"} and pipeline:
            pipelines.append(pipeline)
            pipeline = []
    return pipelines


def _has_flag(word: str, letters: str) -> bool:
    return word.startswith("-") and not word.startswith("--") and any(ch in word[1:] for ch in letters)


def _inner_text(words: list[Word]) -> tuple[list[str], list[str]]:
    """Return (shell commands, other code) held in a command's arguments."""
    name, args = program(words), words[1:]
    commands: list[str] = []
    code: list[str] = []
    kind = _interpreter(name)
    if name in SHELLS:
        for index, arg in enumerate(args[:-1]):
            if _has_flag(arg, "c") or arg == "--command":
                commands.append(next((a for a in args[index + 1 :] if not a.startswith("-")), ""))
                break
        return commands, code
    if kind in _CODE_FLAGS:
        flags = _CODE_FLAGS[kind]
        for index, arg in enumerate(args[:-1]):
            if _has_flag(arg, flags) or arg in {"--eval", "--print", "eval"}:
                code.append(args[index + 1])
        code.extend(a.split("=", 1)[1] for a in args if a.startswith(("--eval=", "--print=")))
        return commands, code
    if name in _AWKS:
        return commands, list(args)
    if name == "git":
        # `git -c alias.x='!command'` runs the command.
        code.extend(args[i + 1] for i, a in enumerate(args[:-1]) if a in {"-c", "--config-env"})
        return commands, code
    if name == "eval":
        return [" ".join(args)], code
    if name == "env":
        commands.extend(args[i + 1] for i, a in enumerate(args[:-1]) if a in {"-S", "--split-string"})
    if name in _TEXT_PROGRAMS:
        return commands, code
    for arg in args:
        text = arg.split("=", 1)[1] if name == "alias" and "=" in arg else arg
        if any(ch.isspace() for ch in text):
            commands.append(text)
    return commands, code


def _fill_variables(text: str) -> str:
    """Replace `$NAME` where the same command sets it to plain text, as in `X=rm; $X -rf b`."""
    for name, value in re.findall(r"(?:^|[\s;&(])([A-Za-z_]\w*)=[\"']?([\w./ -]*?)[\"']?(?=[;&\s)]|$)", text):
        text = re.sub(rf"\$(?:{name}\b|\{{{name}\}})", lambda _: value, text)
    return text


def read_command(command: str, substitutions: Callable[[str], list[str]]) -> Reading:
    """Read a command and everything it visibly runs. `substitutions` lists the text inside $(...) and similar."""
    reading = Reading()
    waiting = [(command, False)]
    while waiting:
        text, substituted = waiting.pop(0)
        if not text.strip() or text in reading.texts and not substituted:
            continue
        if len(reading.texts) >= _MAX_TEXTS:
            reading.opaque.append(command)  # Too deeply nested to follow
            break
        reading.texts.append(text)
        waiting.extend((inner, True) for inner in substitutions(text) if inner != text)
        pipelines = _parse(text)
        reading.pipelines.extend(pipelines)
        for pipeline in pipelines:
            for position, simple in enumerate(pipeline):
                simple.substituted = substituted
                if len(simple.words) > _MAX_REMOTE_ARGS and any(program(v) in _REMOTE_RUNNERS for v in simple.views):
                    reading.opaque.append(text)
                for words in simple.views:
                    commands, code = _inner_text(words)
                    waiting.extend((inner, False) for inner in commands)
                    reading.opaque.extend(code)
                    fed_by_pipe = position > 0 and runs_its_input(words)
                    # The text being run is somewhere in this command, or cannot be known.
                    if fed_by_pipe or (simple.here_string and is_interpreter(program(words))) or words[0].dynamic:
                        reading.opaque.append(text)
                    if words[0].dynamic and (resolved := _fill_variables(text)) != text:
                        waiting.append((resolved, substituted))
    reading.opaque = list(dict.fromkeys(reading.opaque))
    return reading
