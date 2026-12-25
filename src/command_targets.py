"""Work out which files a shell command deletes, moves or overwrites.

Used only to decide what to back up, never to decide whether a command may run.
Targets hidden in scripts or variables cannot be seen here.
"""

import glob
import os
import pathlib
import re

from policy_engine import shell_command_contexts

_OPERATOR_RE = re.compile(r"&>>|&>|>>|>\||>&|<<<|<<-?|<&|<>|<|>|&&|\|\||;;|[;|&()\n]")
_WRITE_OPERATORS = {">", ">|", "&>", ">&"}
_WRAPPERS = {
    "command", "builtin", "exec", "nohup", "time", "nice", "sudo", "env", "xargs",
    "if", "then", "elif", "else", "while", "until", "do", "!", "{",
}
_ASSIGNMENT_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=")
_MAX_GLOB_MATCHES = 1000


class _Word(str):
    """A shell word. `pattern` keeps quoted wildcards escaped. `dynamic` means the shell would expand it."""

    pattern: str
    dynamic: bool


def _tokenize(command: str) -> list[tuple[str, _Word | str]]:
    tokens: list[tuple[str, _Word | str]] = []
    text: list[str] = []
    pattern: list[str] = []
    started = dynamic = False
    quote = ""
    i = 0

    def finish() -> None:
        nonlocal started, dynamic
        if started:
            word = _Word("".join(text))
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


def _paths(word: _Word, cwd: pathlib.Path | None, home: pathlib.Path) -> list[pathlib.Path]:
    if word.dynamic or not word:
        return []
    pattern = word.pattern
    if pattern == "~" or pattern.startswith("~/"):
        pattern = glob.escape(str(home)) + pattern[1:]
    if not os.path.isabs(pattern):
        if cwd is None:
            return []
        pattern = os.path.join(glob.escape(str(cwd)), pattern)
    # iglob also handles plain names, and returns only paths that exist.
    matches = []
    for match in glob.iglob(pattern):
        matches.append(pathlib.Path(os.path.normpath(match)))
        if len(matches) >= _MAX_GLOB_MATCHES:
            break
    return matches


def _split_options(args: list[_Word]) -> tuple[list[_Word], list[_Word]]:
    options: list[_Word] = []
    names: list[_Word] = []
    for index, arg in enumerate(args):
        if arg == "--":
            return options, names + args[index + 1 :]
        (options if arg.startswith("-") and arg != "-" else names).append(arg)
    return options, names


def _rm_targets(args: list[_Word], expand) -> list[pathlib.Path]:
    options, names = _split_options(args)
    recursive = any(
        o in {"--recursive", "--dir"} or (not o.startswith("--") and set(o[1:]) & set("rRd")) for o in options
    )
    found = [p for name in names for p in expand(name)]
    # Removing a link leaves the file it points to alone.
    return [p for p in found if not p.is_symlink() and (recursive or not p.is_dir())]


def _mv_targets(args: list[_Word], expand) -> list[pathlib.Path]:
    destination: _Word | None = None
    rest: list[_Word] = []
    index = 0
    while index < len(args):
        if args[index] in {"-t", "--target-directory"} and index + 1 < len(args):
            destination = args[index + 1]
            index += 1
        else:
            rest.append(args[index])
        index += 1
    _options, names = _split_options(rest)
    if destination is None:
        if len(names) < 2:
            return []
        destination = names.pop()
    sources = [p for name in names for p in expand(name) if not p.is_symlink()]
    overwritten: list[pathlib.Path] = []
    for target in expand(destination):
        if target.is_dir():
            overwritten.extend(target / s.name for s in sources if (target / s.name).is_file())
        else:
            overwritten.append(target)
    return sources + overwritten


def _command_targets(words: list[_Word], expand) -> list[pathlib.Path]:
    if not words:
        return []
    name, args = os.path.basename(words[0]), words[1:]
    if name == "git" and args and args[0] in {"rm", "mv"}:
        name, args = str(args[0]), args[1:]
    if name == "rm":
        return _rm_targets(args, expand)
    if name == "mv":
        return _mv_targets(args, expand)
    if name == "find":
        runs = [os.path.basename(args[i + 1]) for i, a in enumerate(args[:-1]) if a in {"-exec", "-execdir", "-ok"}]
        if "-delete" in args or {"rm", "mv"} & set(runs):
            starts = []
            for arg in args:
                if arg.startswith("-") or arg in {"(", "!"}:
                    break
                starts.append(arg)
            return [p for start in starts for p in expand(start)]
    return []


def _strip_wrappers(words: list[_Word]) -> list[_Word]:
    index = 0
    while index < len(words):
        word = words[index]
        if word in _WRAPPERS:
            index += 1
            while word not in {"!", "{"} and index < len(words) and words[index].startswith("-"):
                index += 1
        elif _ASSIGNMENT_RE.match(word):
            index += 1
        else:
            break
    return words[index:]


def modification_targets(command: str, workspace: str) -> list[str]:
    """Existing files and folders the command would delete, move or overwrite."""
    root = pathlib.Path(workspace).resolve()
    found: dict[str, None] = {}

    for context in shell_command_contexts(command):
        cwd: pathlib.Path | None = root
        saved: list[pathlib.Path | None] = []
        words: list[_Word] = []
        redirect = ""

        def expand(word: _Word) -> list[pathlib.Path]:
            return _paths(word, cwd, root)  # Commands run with HOME set to the workspace.

        def finish(operator: str) -> None:
            nonlocal cwd
            simple = _strip_wrappers(words)
            for path in _command_targets(simple, expand):
                found[str(path)] = None
            if simple and simple[0] in {"cd", "pushd"}:
                names = [w for w in simple[1:] if not w.startswith("-")]
                matches = expand(names[0]) if names else [root]
                known = not any(name.dynamic for name in names)
                if matches:
                    cwd = matches[0]
                elif not known or operator == "&&":
                    # `cd $UNKNOWN`, or a folder that does not exist yet: relative names cannot be resolved.
                    cwd = None
                # Otherwise `cd` fails and the shell carries on where it was.
            words.clear()

        for kind, value in [*_tokenize(context), ("operator", ";")]:
            if kind == "word":
                if redirect:
                    is_stream = redirect == ">&" and (value.isdigit() or value == "-")
                    if redirect in _WRITE_OPERATORS and not is_stream:
                        for path in expand(value):
                            if path.is_file():  # Not /dev/null
                                found[str(path)] = None
                    redirect = ""
                else:
                    words.append(value)
            elif value[0] in "<>" or value.startswith("&>"):
                redirect = str(value)
            else:
                redirect = ""
                finish(str(value))
                if value == "(":
                    saved.append(cwd)
                elif value == ")" and saved:
                    cwd = saved.pop()
    return list(found)
