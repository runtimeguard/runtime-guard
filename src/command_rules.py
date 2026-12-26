"""Match command rules from policy against what a command really runs."""

import functools
import re
from urllib.parse import urlparse

from shell_reader import SHELLS, Reading, Simple, Word, is_interpreter, program, runs_its_input, strip_wrappers, tokenize

PIPE_TO_SHELL = "@pipe-to-shell"
UPLOAD = "@upload"

# How Script Sentinel finds the named rules inside script files.
NAMED_RULE_TEXT = {
    PIPE_TO_SHELL: r"\b(?:curl|wget)\b[^\n;]{0,500}\|\s*(?:\w+=\S+\s+|sudo\s+){0,20}(?:ba|z|da|k)?sh\b|\b(?:ba|z)?sh\s+<\(\s*(?:curl|wget)\b",
    UPLOAD: r"\bcurl\b[^\n;|]{0,500}\s(?:-T|--upload-file|-F|--form)\b|\bcurl\b[^\n;|]{0,500}\s(?:-d|--data\S*)[ =]?['\"]?@|\bwget\b[^\n;|]{0,500}--(?:post|body)-file",
}

_LONG_FORMS = {"r": "--recursive", "f": "--force"}
_GIT_VALUE_OPTIONS = {"-C", "-c", "--git-dir", "--work-tree", "--namespace", "--exec-path", "--config-env"}
_DOWNLOADERS = {"curl", "wget", "http", "https", "fetch", "aria2c"}
_LOCAL_HOSTS = {"localhost", "0.0.0.0", "::1", "host.docker.internal"}


def _letters(args: list[Word]) -> set[str]:
    return {ch for a in args if a.startswith("-") and not a.startswith("--") for ch in a[1:]}


def _flag_present(flag: str, args: list[Word], letters: set[str]) -> bool:
    lowered = [a.lower() for a in args]
    if flag in args or (flag.islower() and flag in lowered):
        return True
    if flag.startswith("--"):
        name = flag.lower()
        # Many tools accept a shortened option, such as `--har` for `--hard`.
        if any(a.split("=", 1)[0] == name or (len(a) >= 5 and name.startswith(a)) for a in lowered):
            return True
        return any(long == name and letter in letters for letter, long in _LONG_FORMS.items())
    if len(flag) > 4:  # A word such as `-delete`, not a set of letters
        return False
    for letter in flag[1:]:
        # Older policies were saved in lower case, so a lower-case letter matches both.
        found = letter in letters or (letter.islower() and letter.upper() in letters)
        if not found and not _long_present(_LONG_FORMS.get(letter.lower()), lowered):
            return False
    return True


def _long_present(name: str | None, args: list[str]) -> bool:
    return bool(name) and any(a == name or (len(a) >= 5 and a.startswith("--") and name.startswith(a)) for a in args)


def _plain(arg: str) -> str:
    """Write the different spellings of the home and root folders in one way."""
    text = str(arg).replace("${HOME}", "$HOME")
    if text == "$HOME" or text.startswith("$HOME/"):
        text = "~" + text[5:]
    if text in {"/*", "~/*"}:
        text = text[:-2] or "/"
    return (text.rstrip("/") or "/") if text.startswith(("/", "~")) else text


def _git_args(args: list[Word]) -> list[Word]:
    index = 0
    while index < len(args) and args[index].startswith("-"):
        index += 2 if args[index] in _GIT_VALUE_OPTIONS else 1
    return args[index:]


def _words_match(rule: list[str], words: list[Word]) -> bool:
    name, args = program(words), words[1:]
    first = rule[0].lower()
    if name != first and not (first == "mkfs" and name.startswith("mkfs.")):
        return False
    if name == "git":
        args = _git_args(args)
        if len(rule) > 1 and (not args or args[0].lower() != rule[1].lower()):
            return False
        # `git push origin +main` forces that branch, and `:main` deletes it.
        wanted = [r.lower() for r in rule[1:]]
        if wanted == ["push", "--force"] and any(a.startswith("+") for a in args[1:]):
            return True
        if wanted == ["push", "--delete"] and any(a == "-d" or (a.startswith(":") and len(a) > 1) for a in args[1:]):
            return True
    options_end = args.index("--") if "--" in args else len(args)
    options, letters = args[:options_end], _letters(args[:options_end])
    if not all(_flag_present(r, options, letters) for r in rule[1:] if r.startswith("-")):
        return False
    remaining = iter(_plain(a).lower() for a in args)
    return all(any(_plain(r).lower() == a for a in remaining) for r in rule[1:] if not r.startswith("-"))


@functools.lru_cache(maxsize=512)
def text_regex(pattern: str) -> re.Pattern[str]:
    """Find a rule in a script or other code, allowing for other options and flag order."""
    pieces = str(pattern).split()
    if not pieces:
        return re.compile(r"$^")
    if pieces[0] in NAMED_RULE_TEXT:
        return re.compile(NAMED_RULE_TEXT[pieces[0]], re.IGNORECASE)
    # Stay on one line, unless a list or a trailing backslash continues it. The limits keep odd files quick to scan.
    separator = r"(?:[ \t'\",)]|(?<=,)\s|\\\n)++"
    text = re.escape(pieces[0]) + (r"(?:\.\w+)?" if pieces[0].lower() == "mkfs" else "")
    for piece in pieces[1:]:
        if re.fullmatch(r"-[A-Za-z]{1,4}", piece):
            letters = "".join(rf"(?=\w*{ch if ch.islower() else f'(?-i:{ch})'})" for ch in piece[1:])
            long = {"r": "|--recursive", "f": "|--force"}.get(piece[1:].lower(), "")
            text += rf"{separator}(?:[^\n;|&]{{0,300}}?{separator})?(?:-{letters}\w+{long})"
        elif piece.startswith("-"):
            text += rf"{separator}(?:[^\n;|&]{{0,300}}?{separator})?{re.escape(piece)}"
        else:
            text += rf"{separator}(?:-[^\s'\",]+{separator}(?:\d+{separator})?){{0,20}}{re.escape(piece)}"
    return re.compile(rf"(?<![A-Za-z0-9_\-]){text}(?![A-Za-z0-9_\-/]|\.\w)", re.IGNORECASE)


def _broad_match(rule: str, command: str) -> bool:
    """How rules were matched up to 2.3.2: the words anywhere in the command, in order."""
    lowered, wanted = command.lower(), rule.lower().split()
    if len(wanted) == 1:
        return bool(re.search(rf"\b{re.escape(wanted[0])}\b", lowered)) or wanted[0] in {w.lower() for _, w in tokenize(command)}
    words = iter(str(w).lower() for _, w in tokenize(command))
    return " ".join(wanted) in lowered or all(any(w == word for word in words) for w in wanted)


def _runs_download(pipeline: list[Simple]) -> bool:
    downloaded = False
    for simple in pipeline:
        for words in simple.views:
            name = program(words)
            if downloaded and runs_its_input(words):
                return True
            # `bash -c "$(curl ...)"`, `source <(curl ...)`
            if name in SHELLS | {"eval", "source", "."} or is_interpreter(name):
                text = " ".join([*words[1:], *simple.reads])
                if re.search(r"(?:\$\(|`)\s*(?:curl|wget)\b", text):
                    return True
        downloaded = downloaded or any(program(w) in _DOWNLOADERS for w in simple.views)
    return False


def _is_remote(target: str) -> bool:
    return bool(re.match(r"^(?:[\w.-]+@)?[\w.-]+:(?!\\)", target)) or target.startswith("rsync://")


def _only_local(args: list[Word]) -> bool:
    hosts = []
    for index, arg in enumerate(args):
        follows_option = index > 0 and args[index - 1].startswith("-")
        if arg.startswith("-") or (follows_option and "://" not in arg):
            continue  # Probably an option's value, such as a file name
        try:
            hosts.append(urlparse(arg if "://" in arg else f"//{arg}").hostname or "")
        except ValueError:
            return False
    return bool(hosts) and all(h in _LOCAL_HOSTS or h.startswith("127.") for h in hosts)


def _uploads(simple: Simple, *, has_input: bool = False) -> bool:
    for words in simple.views:
        name, args = program(words), words[1:]
        if name in {"scp", "rsync", "sftp"}:
            names = [a for a in args if not a.startswith("-")]
            if len(names) >= 2 and _is_remote(names[-1]) and not _is_remote(names[0]):
                return True
        if name in {"nc", "ncat", "netcat"} and (simple.reads or has_input) and not _only_local(args[:1]):
            return True
        if name not in {"curl", "wget"} or _only_local(args):
            continue
        for index, arg in enumerate(args):
            option, _, attached = arg.partition("=")
            value = attached or (args[index + 1] if index + 1 < len(args) else "")
            if option in {"--upload-file", "--post-file", "--body-file"} or re.match(r"^-[a-zA-Z]*T$|^-T", arg):
                return True
            if (option == "--form" or re.match(r"^-[a-zA-Z]*F$", option)) and re.search(r"=[@<]", arg if attached else value):
                return True
            if re.match(r"^-[a-zA-Z]*d$|^--(?:data(?:-binary|-raw|-urlencode|-ascii)?|json)$", option):
                word = arg if attached else (args[index + 1] if index + 1 < len(args) else None)
                sends_output = word is not None and re.search(r"\$\(|`|\$$", word)
                if (value.startswith("@") and option != "--data-raw") or sends_output:
                    return True
            elif re.match(r"^-d@", arg):
                return True
    return False


def rule_matches(rule: str, reading: Reading, *, broad: bool = False) -> bool:
    """`broad` also matches the rule's words anywhere, for rules an operator wrote themselves."""
    words = str(rule).split()
    if not words:
        return False
    if broad and any(_broad_match(rule, text) for text in reading.texts):
        return True
    if words[0] == PIPE_TO_SHELL:
        return any(_runs_download(p) for p in reading.pipelines) or _substituted_download(reading)
    if words[0] == UPLOAD:
        return any(_uploads(s, has_input=i > 0) for p in reading.pipelines for i, s in enumerate(p))
    if any(_words_match(words, view) for s in reading.simples() for view in s.views if view):
        return True
    return any(text_regex(rule).search(text) for text in reading.opaque)


def _substituted_download(reading: Reading) -> bool:
    """`bash <(curl ...)`: the shell and the download are read as separate commands."""
    runs_shell = any(program(v) in SHELLS | {"source", "."} for s in reading.simples() for v in s.views)
    return runs_shell and any(re.search(r"(?:sh|source|\.)\s[^|;&]*<\(\s*(?:curl|wget)\b", t) for t in reading.texts)


def file_arguments(simple: Simple) -> list[Word]:
    """Words that could name files, leaving out text that is only shown or stored."""
    found: list[Word] = [*simple.writes, *simple.reads]
    name = program(strip_wrappers(simple.words))
    if name in {"echo", "printf"} and not simple.substituted:
        return found
    return found + [w for w in simple.words if not (name in {"git", "gh"} and any(ch.isspace() for ch in w))]
