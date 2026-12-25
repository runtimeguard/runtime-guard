# Feature Specification: Sandboxed Command Execution

**Feature Branch**: `001-sandbox-executor`

**Created**: 2026-12-25

**Status**: Draft

**Baseline**: AIRG v2.3.1

**Input**: "Run every command AIRG allows inside an OS-enforced sandbox, so that policy still holds after the command starts. Stop passing AIRG secrets to commands. When the sandbox blocks something, tell the agent why and what to do instead."

## Problem

AIRG checks the text of a command, then runs it with the user's full permissions. Whatever the command does after that point is not governed. A script with an innocent name and no recognised pattern can change files outside the workspace, even with `shell_workspace_containment` set to `enforce`. It can also read or change AIRG's own state.

`docs/ARCHITECTURE.md` section 6 already documents these checks as heuristic. This feature adds an enforcement layer that does not depend on recognising the command.

## Decisions

Agreed on 2026-12-25:

- **Workspace `.env` files**: running programs can read them by default. A strict option blocks them. (FR-012)
- **No approved domains**: sandboxed commands get no network. A package registry preset can be switched on in one step. (FR-016)
- **Upgrades**: the sandbox is `off` with a visible warning. New installs use `enforce`. (FR-022)

## Release Plan

- **Release A**: Stories 1, 2 and 5. Network access is a simple choice: `deny` (the default) or `allow`. AIRG's control interface is blocked either way.
- **Release B**: Stories 3 and 4. Adds explanations and per-domain network rules, which carry the most technical risk.

Release A covers every requirement except FR-015, FR-017, FR-018, FR-019, the per-domain part of FR-016 and the block detection part of FR-020.

## User Scenarios & Testing

### User Story 1 - Allowed commands stay inside the workspace (Priority: P1)

An operator lets an agent run scripts, builds and tests. Whatever those programs do, they can only change files in the workspace and in extra locations the operator has approved.

**Why this priority**: This is the core gap. On its own it is a useful release.

**Independent Test**: Have the agent write and run a script that deletes a file outside the workspace. The file survives, and the same script can still edit files inside the workspace.

**Acceptance Scenarios**:

1. **Given** the sandbox is enforced, **When** an allowed script tries to delete, change or create a file outside the workspace, **Then** the operation fails and the file system outside is unchanged.
2. **Given** the sandbox is enforced, **When** an allowed script creates and edits ordinary files inside the workspace (not those protected by FR-010), **Then** it succeeds with the same output as without the sandbox.
3. **Given** a path in `allowed.paths_whitelist`, **When** a command writes there, **Then** it succeeds.
4. **Given** a symlink inside the workspace that points outside it, **When** a command writes through the link, **Then** the outside target is unchanged.
5. **Given** a command that starts child processes, **When** any of them breaks a rule, **Then** the same limits apply to them.

---

### User Story 2 - Commands cannot reach AIRG's own controls (Priority: P1)

A command cannot read AIRG's keys, change its policy, edit its logs, damage its backups or approve its own requests.

**Why this priority**: If a governed process can change the governor, no other rule is dependable.

**Independent Test**: Run a script that tries to read, write or list each protected item and to contact the local control interface. Every attempt fails.

**Acceptance Scenarios**:

1. **Given** the sandbox is enforced, **When** a command tries to read or change the policy, approval store, signing key, control interface token, activity log, reports or backups, **Then** it fails.
2. **Given** a pending approval, **When** a command tries to contact the local control interface, **Then** no connection is made and the approval stays pending.
3. **Given** an approval signing secret supplied through the environment, **When** a command lists its environment, **Then** the secret is not there. This applies **with the sandbox on or off**. (Fixed ahead of this feature in 2.3.2.)

---

### User Story 3 - Blocks come with a reason and a next step (Priority: P2)

When the sandbox stops something, the agent learns that it was policy, why the rule exists and what it can do instead.

**Why this priority**: A raw "Read-only file system" error looks like a fault to work around. Explaining the block is what sets AIRG apart from a plain sandbox.

**Independent Test**: Trigger one filesystem block and one network block that make the command fail. Both responses name the boundary, the reason and an alternative.

**Acceptance Scenarios**:

1. **Given** a command that fails because of a blocked write, **When** AIRG replies, **Then** the reply contains the original error with protected paths removed, the boundary that applied, its purpose and at least one permitted alternative.
2. **Given** a command that fails for an ordinary reason, such as a syntax error, **When** AIRG replies, **Then** it does not blame the sandbox.
3. **Given** AIRG suspects the sandbox but cannot confirm it, **When** it replies, **Then** it says "may have been blocked".

---

### User Story 4 - Network access follows policy (Priority: P2)

A command can reach only the network destinations that policy allows, whichever program makes the connection.

**Why this priority**: Today only recognised commands such as `curl` are checked. A script that opens its own connection is not.

**Independent Test**: With one approved domain, run a script that contacts it and one other domain. Only the first succeeds.

**Acceptance Scenarios**:

1. **Given** no approved domains and sandbox networking set to deny, **When** any program opens an outbound connection, **Then** it fails.
2. **Given** an approved domain, **When** a package manager downloads from it, **Then** it succeeds.
3. **Given** an approved domain, **When** a script contacts an address that is not approved, by name or by IP, **Then** it fails.

---

### User Story 5 - Operators can see whether they are protected (Priority: P3)

An operator can tell whether the sandbox is working on this machine, and fix it if not.

**Why this priority**: A sandbox that has silently stopped working is worse than none.

**Independent Test**: Run `airg-doctor` on a machine where the sandbox works and on one where it cannot. Each result is correct, and the second explains the fix.

**Acceptance Scenarios**:

1. **Given** a supported machine, **When** the operator runs `airg-doctor`, **Then** it performs a real blocked write and reports the result, rather than only checking that a component is installed.
2. **Given** enforcement is on but the sandbox cannot start, **When** the agent runs a command, **Then** the command does not run and the reply says how to fix it.

### Edge Cases

- A command ignores the error from a blocked operation and exits successfully. The operation is still blocked, but AIRG may not know it happened.
- A command writes a file that a trusted program runs later, such as a git hook or an agent configuration file inside the workspace.
- A background process outlives the command or its timeout.
- The workspace is the home directory, or contains AIRG's state directory.
- An extra writable path contains AIRG's state directory.
- Toolchains live in the home directory, such as version managers and user-installed packages.
- AIRG is already running inside a container, or the OS restricts the features the sandbox needs.
- Policy changes while a command is running.
- Two agents with different workspaces run commands at the same time.
- A command asks a program outside the sandbox to act for it, such as Docker, `launchd`, `tmux` or `ssh-agent`.
- A command creates a new git repository, or clones one, inside the workspace.
- The workspace contains AIRG's own source code or installation.
- A test suite starts a local server or uses a local database.

## Requirements

### Functional Requirements

**Enforcement**

- **FR-001**: AIRG MUST run every command that passes policy checks inside the sandbox when enforcement is on, including commands a human has approved.
- **FR-002**: Human approval MUST NOT remove or widen the sandbox. Wider access requires a policy change.
- **FR-003**: Limits MUST apply to all descendants of the command and MUST be enforced by the operating system, not by inspecting text.
- **FR-003a**: Commands MUST NOT be able to ask programs outside the sandbox to act for them. Access to local service sockets and OS launch services MUST be denied unless policy lists them. Docker access MUST carry a warning, because it can bypass the sandbox.
- **FR-004**: Existing checks (tiers, network, containment, Script Sentinel) MUST still run first. The sandbox is an additional layer.
- **FR-005**: If enforcement is on and the sandbox cannot start, AIRG MUST refuse the command. It MUST NOT fall back to running it unprotected.
- **FR-006**: When a command ends or times out, all its remaining processes MUST be stopped. Where the OS cannot guarantee this for a process that deliberately detaches (macOS), that process MUST stay inside the sandbox limits and the gap MUST be documented.

**Files**

- **FR-007**: Commands MUST be able to write only to the workspace, `allowed.paths_whitelist` and a private temporary directory removed afterwards.
- **FR-008**: The user's home directory MUST be unreadable by default, except for the workspace, whitelisted paths and read-only toolchain paths listed in policy.
- **FR-009**: AIRG's policy, approval store, signing key, control interface token, agent configurations, logs, reports and backups MUST be unreadable and unwritable, even if they sit inside an allowed path. Protection MUST cover files created later, such as database side files. AIRG's own program files MUST be unwritable.
- **FR-010**: Commands MUST NOT write to workspace files that trusted programs later execute or load: existing git hooks, git settings that can run programs, and agent or MCP configuration. The list MUST be configurable. Ordinary git work (`commit`, `branch`, `fetch`) MUST still work.
- **FR-010a**: AIRG's file tools MUST require human approval to write files on the FR-010 list, so an agent cannot use them to get around the sandbox.
- **FR-010b**: Git operations that need protected files (`git init`, `git clone`, `git remote add`) MAY fail in Release A. The reply or documentation MUST tell the operator to run them outside AIRG.
- **FR-011**: AIRG MUST refuse to start enforcement when the workspace is the home directory or the file system root, and MUST say why.
- **FR-012**: Paths and extensions in `blocked` MUST be unreadable outside the workspace, except for system files that programs need to run, such as public CA certificates and the system user list. Inside the workspace, running programs MUST be able to read them by default, and a strict policy option MUST block them. Documentation MUST say that by default a script can read and print a workspace `.env`.

**Environment and network**

- **FR-013**: Commands MUST receive only an explicit list of environment variables. AIRG secrets and internal state paths MUST NOT be included. This MUST apply whether or not the sandbox is on. (Delivered in 2.3.2.)
- **FR-014**: Commands MUST NOT be able to reach AIRG's control interface.
- **FR-014a**: Commands MUST be able to use local servers they start themselves. Reaching other local services, such as a database, MUST require a policy entry. AIRG's control interface MUST stay blocked in every case.
- **FR-015**: Outbound connections MUST follow the approved and blocked domains in policy, whichever program makes them. Blocked domains take priority. With the sandbox enforced, a domain that is not approved MUST be refused, whatever `block_unknown_domains` says. Programs that cannot be checked by domain MUST be refused, not let through.
- **FR-016**: When policy lists no approved domains, sandboxed commands MUST have no network access. A preset covering common package registries MUST be available in one step and MUST NOT be on by default. An explicit `allow` setting MUST be available for operators who want unrestricted network access.

**Explanations and audit**

- **FR-017**: When a command fails and the sandbox is the confirmed or likely cause, the reply MUST include the original error, the boundary, the reason for it and a permitted alternative.
- **FR-018**: Replies MUST separate confirmed blocks from suspected ones. Protected paths MUST be removed from the original error and replaced with a general label, such as "AIRG protected file". Protected contents MUST NOT be revealed.
- **FR-019**: Reasons and alternatives MUST be editable in policy, with sensible defaults, and MUST be possible to switch off for controlled experiments.
- **FR-020**: Each command MUST produce a log entry after it finishes, linked to the existing entry written before it starts. It MUST record the result, whether the command was sandboxed, which policy applied and any detected block, marked confirmed or suspected.
- **FR-020a**: Replies for failed commands MUST include both normal output and error output. Today normal output is dropped when there is error output, which would hide many block messages.

**Operation**

- **FR-021**: Policy MUST support sandbox modes `off` and `enforce`, including per-agent overrides. An override MUST NOT be weaker than the base policy. This includes adding writable paths, approved domains, local services or readable paths that the base policy does not allow.
- **FR-022**: On upgrade from v2.x, the sandbox MUST be `off`, with a warning in `airg-doctor` and the web GUI that says how to turn it on. New installs MUST use `enforce`.
- **FR-023**: `airg-doctor` MUST test the sandbox with real blocked operations and report the result with steps to fix any failure.
- **FR-024**: The web GUI MUST show whether commands are currently sandboxed.

### Key Entities

- **Sandbox policy**: the mode, writable paths, readable toolchain paths, protected files, network rules and explanation text that apply to one agent.
- **Block event**: one stopped operation, with its boundary, confidence (confirmed or suspected), command and agent.
- **Explanation**: the reason and alternatives linked to a boundary.

## Success Criteria

### Measurable Outcomes

- **SC-001**: An escape test suite covering at least 20 attempts, in at least three scripting languages, succeeds zero times on each supported platform. It covers outside writes, state access, self-approval, symlinks, child processes, network and outside helper programs.
- **SC-002**: The existing AIRG test suite passes with the sandbox on.
- **SC-003**: Three representative projects (Python, Node and one compiled language) build and pass their tests under enforcement, with no more than one policy change each.
- **SC-004**: The sandbox adds under 200 ms to the median time of a trivial command.
- **SC-005**: At least 90% of test cases where a sandbox block makes the command fail return an explanation, and no more than 5% of ordinary failures are wrongly attributed to it.
- **SC-006**: A new user on a supported platform reaches a passing `airg-doctor` result in under 10 minutes.

## Out of Scope

- **The agent's own native tools.** They still bypass AIRG unless the client restricts them. Sandboxing the whole agent is a later feature.
- **Running AIRG as a separate OS user or service**, and authenticated HTTP transport. That is the next feature.
- **Windows.** Commands currently run through `/bin/bash`, and Windows needs its own specification.
- **Kernel exploits** and deliberately hostile software. AIRG remains a guardrail, not a malware containment platform.
- **Damage inside the workspace.** The sandbox permits it by design. Automatic backups depend on recognising the command, so changes made by a script may have no backup. This needs its own specification.
- **AIRG's file tools**, which do not run through the command path and keep their own checks. FR-010a is the one exception.

## Assumptions

- macOS and Linux are both required in the first release, matching the platforms AIRG supports today.
- The sandbox works without administrator rights after installation, although some Linux distributions may need a one-time system change.
- An existing, maintained sandbox component is used in preference to writing a new one.
- AIRG's file tools remain the way to edit protected workspace configuration, with human approval (FR-010a).
- The environment and self-approval fixes ship in 2.3.2, ahead of this feature.
- v2.3.1 stays frozen until the ChatGPT 5.6 Terra rerun is complete. This work ships in a later version, so results from the two versions are not pooled.

## Notes for Planning

These are inputs for `/speckit.plan`, not requirements.

- **Integration point**: `run_shell_command` in `src/executor.py` is the only path that runs agent commands.
- **Leading candidate**: Anthropic `sandbox-runtime` (Apache 2.0; Seatbelt on macOS, bubblewrap on Linux). It is a beta research preview with an evolving configuration format, so pin the version and keep it behind an interface. It is an npm package, which adds a dependency to a Python project. Compare it with calling the OS tools directly.
- **Its defaults differ from this spec**: reads are allowed everywhere unless denied, so FR-008 and FR-009 need explicit rules.
- **Block detection differs by platform**: macOS exposes sandbox violations in the system log. Bubblewrap has no built-in reporting, so Linux may only support "suspected" blocks at first. This is the main risk to User Story 3 and needs a prototype early.
- **Ubuntu 24.04** restricts unprivileged user namespaces by default, which affects bubblewrap. Prefer a targeted AppArmor profile to switching the restriction off system-wide.
- **Home directory**: commands already run with `HOME` set to the workspace, so many user-level caches and credentials are already out of their normal path.
- **Early evidence**: a prototype using bubblewrap on Linux blocked an outside delete and hid AIRG state while normal workspace writes worked. It ran as root with a handful of commands.
- **macOS check (2026-12-25)**: a minimal `sandbox-exec` profile blocked an outside delete, a write through a symlink and a write from a Python child process, while a workspace write worked. Median time for a trivial command rose from 2.1 ms to 8.6 ms. Network rules, state protection and `sandbox-runtime` itself were not tested.
- **Prototype first**: stopping detached processes on macOS (FR-006), blocking outside helpers (FR-003a), and protecting git settings without breaking normal git use (FR-010).
