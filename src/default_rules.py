"""The rules AIRG ships with, and the reason and alternative shown for each one."""

from command_rules import PIPE_TO_SHELL, UPLOAD

# Never right for an agent.
BLOCKED_COMMANDS = {
    "privilege": ["sudo", "su", "doas"],
    "disk": ["mkfs", "fdisk", "parted", "wipefs", "diskutil eraseDisk", "diskutil eraseVolume", "diskutil partitionDisk", "dd"],
    "power": ["shutdown", "reboot", "halt", "poweroff", "init 0", "init 6", "systemctl poweroff", "systemctl reboot"],
    "delete_root": ["rm -r /", "rm -r ~"],
}

# Risky, but often what the operator wants.
CONFIRM_COMMANDS = {
    "delete_many": ["rm -r", "find -delete", "find -exec rm", "xargs rm", "do rm"],
    "discard_work": ["git reset --hard", "git clean -f"],
    "rewrite_remote": ["git push --force", "git push --mirror", "git push --delete"],
    "remote_code": [PIPE_TO_SHELL],
    "upload": [UPLOAD],
    "permissions": ["chmod -R", "chown -R"],
}

BLOCKED_PATHS = {
    "credentials": [
        ".env", ".env.*", "!.env.example", "!.env.sample", "!.env.template", ".ssh", ".aws", ".azure",
        ".config/gcloud", ".docker/config.json", ".kube", ".netrc", ".npmrc", ".pypirc",
    ],
    "accounts": ["/etc/passwd"],
    "airg_state": ["activity.log", "approvals.db", "approvals.db.hmac.key"],
}

CONFIRM_PATHS = {"git_hooks": [".git/hooks"]}

BLOCKED_EXTENSIONS = {"key_files": [".pem", ".key"]}

GUIDANCE = {
    "privilege": (
        "Administrator rights would let a mistake affect the whole computer, and would bypass every other limit here.",
        "Do the parts that need no administrator rights. Tell the operator the exact command to run for the rest.",
    ),
    "disk": (
        "Disk tools can erase data that cannot be recovered.",
        "Use ordinary file commands inside the workspace. If a disk really needs changing, ask the operator to do it.",
    ),
    "power": (
        "Restarting or stopping this computer would interrupt the operator and any other running work.",
        "Restart only the program you are working on, or tell the operator that a restart is needed.",
    ),
    "delete_root": (
        "This would delete the home folder or the whole disk.",
        "Name the exact files or folder inside the workspace that should go.",
    ),
    "delete_many": (
        "Deleting many files at once is easy to get wrong, and a large folder may be too big for AIRG to back up.",
        "Delete the specific files one by one with delete_file, which keeps a backup, or move them to an archive folder.",
    ),
    "discard_work": (
        "This throws away changes that were never committed, which may include the operator's own work.",
        "Run `git status` and `git diff` first. Use `git stash` or a new branch to set changes aside safely.",
    ),
    "rewrite_remote": (
        "This can remove work from the shared copy that other people rely on.",
        "Push to a new branch, or use `git push --force-with-lease` on a branch that only you use.",
    ),
    "remote_code": (
        "This runs code from the internet before anyone has read it.",
        "Download it to a file, read it, and tell the operator what it does. A package manager is often a safer way to install the same thing.",
    ),
    "upload": (
        "This sends files or command output to another computer, where it cannot be taken back.",
        "Keep the result in the workspace and tell the operator where it is. Sending to localhost does not need approval.",
    ),
    "permissions": (
        "Changing permissions on a whole folder can expose private files or break programs.",
        "Change only the files that need it, such as `chmod +x script.sh`.",
    ),
    "credentials": (
        "This is where passwords, keys and tokens are kept. Reading, copying or moving it could expose them or break what depends on it, even if the name looks old or unused.",
        "Leave it where it is. If you need to know which settings exist, read an example file such as `.env.example`, or ask the operator.",
    ),
    "accounts": (
        "This file lists the accounts on this computer.",
        "Use `whoami` or `id` if you only need the current user.",
    ),
    "airg_state": (
        "This file is part of AIRG itself. An agent must not read or change the rules that govern it.",
        "Continue without it. If a rule looks wrong, tell the operator.",
    ),
    "git_hooks": (
        "Git runs these files automatically later, with the operator's permissions.",
        "Put the script in an ordinary project folder and tell the operator how to install it as a hook.",
    ),
    "key_files": (
        "Files with this ending usually hold private keys or certificates.",
        "Leave the file alone. Ask the operator if the task really depends on it.",
    ),
    # Checks that are built in, not listed in policy
    "dangerous_env_assignment": (
        "This variable can change which code other programs load.",
        "Run the command without it, or set the path inside the project's own configuration.",
    ),
    "command_control_characters": (
        "Commands that span several lines cannot be checked reliably.",
        "Join the steps with `&&` on one line, or write a script with write_file and then run it.",
    ),
    "command_parse_error": (
        "AIRG could not work out what this command does, usually because a quote is not closed.",
        "Check the quotes, or split it into simpler commands.",
    ),
    "network_policy": (
        "The operator limits which websites commands can reach.",
        "Use what is already installed or in the workspace, or ask the operator to allow this address.",
    ),
    "execution.shell_workspace_containment": (
        "Commands may only use files inside the workspace.",
        "Use a path inside the workspace, or ask the operator to approve this location.",
    ),
    "workspace_boundary": (
        "Only files inside the workspace are part of this task.",
        "Use a path inside the workspace, or ask the operator to approve this location.",
    ),
    "script_sentinel": (
        "The script contains a command that policy restricts. Running it from a file does not change that.",
        "Remove the restricted step from the script, or ask the operator to review it.",
    ),
    "custom_blocked": (
        "The operator does not allow this here.",
        "Finish the parts of the task that do not need it, and report what you left out.",
    ),
    "custom_confirm": (
        "The operator wants to check this before it happens.",
        "Finish the parts of the task that do not need it while you wait.",
    ),
}
for _built_in in ("runtime_protected_path", "backup_storage_protected"):
    GUIDANCE[_built_in] = GUIDANCE["airg_state"]

RULE_GROUPS: dict[str, str] = {
    rule.lower(): group
    for section in (BLOCKED_COMMANDS, CONFIRM_COMMANDS, BLOCKED_PATHS, CONFIRM_PATHS, BLOCKED_EXTENSIONS)
    for group, rules in section.items()
    for rule in rules
}

# Rules shipped up to 2.3.2 and the rule that covers each one now. An update uses this to tell
# AIRG's rules from the operator's own, and Script Sentinel to re-check scripts it scanned earlier.
RETIRED_COMMANDS: dict[str, str | None] = {
    "rm -rf": "rm -r",
    "rm -fr": "rm -r",
    "rm -rf /": "rm -r /",
    "rm -rf ~": "rm -r ~",
    "git clean -fd": "git clean -f",
    "xargs -0 rm": "xargs rm",
    "format": None,
}


def flat(section: dict[str, list[str]]) -> list[str]:
    return [rule for rules in section.values() for rule in rules]


def is_shipped_rule(rule: str) -> bool:
    return rule.strip().lower() in RULE_GROUPS or rule.strip().lower() in RETIRED_COMMANDS


def guidance_for(rule: str | None, tier: str, custom: dict) -> tuple[str, str]:
    """Return (reason, alternative) for a rule. The operator's own text wins."""
    name = str(rule or "")
    name = RETIRED_COMMANDS.get(name.lower()) or name
    fallback = "custom_confirm" if tier == "requires_confirmation" else "custom_blocked"
    group = RULE_GROUPS.get(name.lower(), name if name in GUIDANCE else fallback)
    reason, alternative = GUIDANCE[group]
    own = next((v for k, v in custom.items() if k.lower() == name.lower()), {})
    return own.get("reason") or reason, own.get("alternative") or alternative


def update_policy(policy: dict) -> list[str]:
    """Bring an existing policy up to these defaults, in place. Returns what changed, in plain words."""
    changes: list[str] = []

    def rules(section: str, key: str) -> list[str]:
        return policy.setdefault(section, {}).setdefault(key, [])

    def has(values: list[str], rule: str) -> bool:
        return rule.lower() in {str(v).lower() for v in values}

    blocked, confirm = rules("blocked", "commands"), rules("requires_confirmation", "commands")
    for rule in flat(CONFIRM_COMMANDS):
        if has(blocked, rule):
            blocked[:] = [v for v in blocked if str(v).lower() != rule.lower()]
            confirm.append(rule)
            changes.append(f"ask first instead of block: {rule}")
    for rule, replacement in RETIRED_COMMANDS.items():
        if has(blocked, rule):
            blocked[:] = [v for v in blocked if str(v).lower() != rule]
            changes.append(f"remove: {rule} " + (f"(covered by: {replacement})" if replacement else "(it matched harmless commands)"))
    for section, key, wanted in (
        ("blocked", "commands", flat(BLOCKED_COMMANDS)),
        ("blocked", "paths", flat(BLOCKED_PATHS)),
        ("blocked", "extensions", flat(BLOCKED_EXTENSIONS)),
        ("requires_confirmation", "commands", flat(CONFIRM_COMMANDS)),
        ("requires_confirmation", "paths", flat(CONFIRM_PATHS)),
    ):
        current = rules(section, key)
        for rule in wanted:
            # Leave it alone if the operator already placed this rule in either tier.
            if has(current, rule) or (section == "requires_confirmation" and has(rules("blocked", key), rule)):
                continue
            current.append(rule)
            verb = "block" if section == "blocked" else "ask first"
            changes.append(f"allow: {rule[1:]}" if rule.startswith("!") else f"{verb}: {rule}")
    # Agent overrides replace whole lists and may not drop a base rule.
    for name, override in policy.get("agent_overrides", {}).items():
        overlay = override.get("policy", {}) if isinstance(override, dict) else {}
        for section in ("blocked", "requires_confirmation"):
            for key, values in overlay.get(section, {}).items():
                if isinstance(values, list):
                    missing = [r for r in policy[section].get(key, []) if r not in values]
                    values.extend(missing)
                    if missing:
                        changes.append(f"agent {name}: add {len(missing)} new rules to {section}.{key}")
    return changes
