# AI Runtime Guard Manual

This manual documents current runtime behavior for v2.3.4.

## 1. Runtime Surface
AIRG MCP tools:
1. `server_info`
2. `execute_command`
3. `read_file`
4. `write_file`
5. `edit_file`
6. `delete_file`
7. `list_directory`
8. `restore_backup`

Policy is enforced before side effects. Events are written to `activity.log` and ingested into `reports.db`.

## 2. Active Policy Tiers
Tier precedence for command policy:
1. `blocked`
2. `requires_confirmation`
3. `allowed`

Notes:
1. Legacy `requires_simulation` is no longer an active runtime tier.
2. Global cumulative budget enforcement is removed from active runtime logic.

## 3. Command Enforcement Flow (`execute_command`)
Order of checks:
1. Reject unsafe control characters (newline/carriage-return/NUL) in command payload.
2. Protect backup storage paths from direct shell targeting.
3. Apply network policy (`off` | `monitor` | `enforce`).
4. Apply shell workspace containment policy (`off` | `monitor` | `enforce`).
5. Evaluate command tier policy (`blocked` / `requires_confirmation` / `allowed`).
6. Apply Script Sentinel execute-time checks.
7. If allowed, optionally back up destructive targets and execute command.
8. Log decision and execution telemetry.

Substitution coverage:
1. Policy tokenization recursively inspects common substitution contexts before execution: `$(...)`, `` `...` ``, `<(...)`, `>(...)`, including nested forms.
2. Commands discovered in those inner contexts are evaluated by the same network and command-tier gates as top-level commands.
3. This remains best-effort static analysis of shell text, not a full shell interpreter.

Default command rules:
1. `blocked`: `sudo`, `su`, `doas`, disk tools (`mkfs`, `dd`, `fdisk` and similar), shutdown and restart commands, and deleting the home folder or the whole disk.
2. `requires_confirmation`: recursive or bulk deletes (`rm -r`, `find -delete`), `git reset --hard`, `git clean -f`, force pushes, deleting remote branches, `@pipe-to-shell`, `@upload`, and `chmod -R` or `chown -R`.
3. Everything else is `allowed`, subject to the path, network and Script Sentinel checks.

How rules match:
1. A rule matches the command that runs, not words in its text. `rm -r` matches `rm -rf x`, `rm --recursive x` and `env A=1 rm -r x`, but not `echo "rm -r"`.
2. Rules that are not part of the AIRG defaults also match their words anywhere in the command.
3. `@pipe-to-shell` matches running a download directly. `@upload` matches sending files or output to another computer. Localhost is not included.

Guidance:
1. A blocked or ask-first reply gives a reason and an alternative.
2. Add your own text in `policy.json`: `"guidance": {"rules": {"npm publish": {"reason": "...", "alternative": "..."}}}`.
3. Set `guidance.explain_blocks` to `false` to turn this off.

Updating an existing policy:
1. `airg policy-update` lists what would change. Nothing is saved.
2. `airg policy-update --apply` saves it. Your own rules are kept, and Revert in the GUI undoes it.

Retry behavior:
1. Blocked non-confirmation decisions use server-side retry tracking.
2. Confirmation-tier decisions do not consume that retry bucket.

## 4. Script Sentinel
Purpose: preserve policy intent across indirect execution patterns.

Model:
1. Flag at write time (`write_file` and `edit_file`): scan content against blocked and approval-gated policy patterns.
2. Check at execute time (`execute_command`): detect script invocation targets and enforce decision continuity.

Modes:
1. `match_original`: keeps original pattern tier (`blocked` or `requires_confirmation`).
2. `block`: any hit blocks execution.
3. `requires_confirmation`: any hit requires approval.

Scan modes:
1. `exec_context` (default): executable-context signatures only.
2. `exec_context_plus_mentions`: includes mention-only signatures for audit visibility.

Boundary:
1. Coverage is limited to content written through AIRG file-edit/write tools.
2. This feature targets policy-enforcement evasion patterns, not malicious intent classification.

## 5. File and Path Enforcement
1. Path checks apply to all file tools and enforce workspace boundary plus blocked paths/extensions.
2. `allowed.paths_whitelist` can extend permitted roots.
3. `allowed.max_directory_depth` applies to directory listing depth controls.
4. The default blocked path set includes AIRG runtime state plus common credential stores such as `.ssh`, `.aws`, `.azure`, `.config/gcloud`, `.docker/config.json`, `.kube`, `.netrc`, `.npmrc`, and `.pypirc`.
   Environment files (`.env` and `.env.*`) and files ending in `.pem` or `.key` are blocked too. Example files such as `.env.example` are allowed.
5. An entry can be a name (`.ssh`), a wildcard (`.env.*`), part of a path (`.docker/config.json`), a full path, or an exception (`!.env.example`).
6. File tools cannot change files listed in `requires_confirmation.paths` (default `.git/hooks`), because they cannot ask for approval. Commands that touch them ask first.
7. File tools always stay inside the workspace. Shell commands do so only when `execution.shell_workspace_containment.mode` is `enforce`. The default is `off`.

## 6. Approvals
1. `requires_confirmation` commands return tokenized block responses.
2. Approval is out-of-band through GUI/API.
3. Approved command grants are session + command scoped.
4. Approval state is persisted in `approvals.db` with HMAC-backed safeguards.

## 7. Backup and Restore
1. Backups are created automatically before destructive or overwrite operations when enabled.
2. Backup retention and version count are policy controlled.
   - For shell commands, AIRG backs up only the files and folders that `rm`, `mv`, `find -delete` or `>` would change. It cannot see changes made inside scripts.
   - One command can back up at most `audit.backup_max_mb` (default 200). Anything larger is left out, the command still runs, and a `backup_skipped` log entry gives the reason.
3. Restore supports dry-run token workflow and optional apply confirmation TTL.
4. Backup storage can be protected from direct agent tools by policy.

## 8. Reports and Audit
1. `activity.log` is the canonical event stream.
2. `reports.db` is an indexed analytics store built from `activity.log`.
3. Reports retention and DB-size pruning are configurable.
4. Hook events (for supported clients) are written into the same `activity.log` stream.

## 9. Agent Profiles and Posture
`Settings -> Agents` provides:
1. Agent profiles and MCP config generation/apply/remove.
2. Security posture signals by agent type.
3. Enforcement controls (agent-dependent): MCP presence, hooks/rules guidance, native tool restrictions, sandbox posture.

Identity model:
1. Per-agent policy overlays resolve by `AIRG_AGENT_ID`.
2. In STDIO deployments, practical separation is usually the tuple (`AIRG_AGENT_ID`, workspace profile).

## 10. Claude Code Hardening (GUI)
Use this flow in `Settings -> Agents` for Claude Code profiles:
1. Configure MCP first with `Apply MCP Config`.
2. Open `Security Posture`, choose the `Config scope` (`Project` is the default) and the controls, and apply them.
3. Restart Claude Code.

Control groups:
1. `STANDARD`: MCP configuration only. Claude's own tools still work and are not checked.
2. `STRICT`: a hook refuses `Bash`, `Write`, `Edit` and `MultiEdit` and points Claude to the AIRG tools. The same tools are also denied in Claude Code's own permissions, so there are two locks.
3. `MAXIMUM`: Claude Code's sandbox is on, and commands cannot leave it.
4. `OPTIONAL`: the `Read/Glob/Grep hook` checks those tools against `blocked.paths` and `blocked.extensions`. It is off by default. Turn it on if the workspace holds secrets.

Limits of the optional hook:
1. It checks the file, folder or pattern Claude asks for, not the results. A `Grep` over a whole folder can still show lines from a protected file inside it.
2. It only checks. Unlike the `STRICT` tools, `Read`, `Glob` and `Grep` have no second lock.

Versions before 2.3.4:
1. AIRG could write the hook into settings as plain `airg-hook`. If Claude Code could not find that name, the hook never ran, although the GUI showed it as active.
2. Before 2.3.3, Claude Code also ignored refusals from the AIRG hook and ran the tool, while `activity.log` recorded `blocked`. This was confirmed on Claude Code 2.1.358. Older Claude Code versions were not tested.
3. In both cases, `Bash`, `Write`, `Edit` and `MultiEdit` were still stopped where the permission rules from `STRICT` were in place. The optional hook had no effect.
4. For versions before 2.3.3, do not rely on `airg-hook` entries in `activity.log` that say `blocked`.

Checking the hook:
1. `Hook active` in the GUI means AIRG ran the hook and got an answer the client accepts. If it shows `Set, but not working`, read the reason and press `Apply`.
2. `airg-doctor` runs the same check for every agent profile.
3. After an upgrade, run `airg-doctor`. Press `Apply` again for any profile it names, for example if AIRG is now installed in a different place.
4. From a source checkout, `python scripts/check_claude_hook.py --hook /full/path/to/airg-hook` tests your installed hook against the real Claude Code. It makes one small Claude call and uses a temporary folder with fake data.

## 11. Cursor Hardening (GUI)
Use this flow in `Settings -> Agents` for Cursor profiles:
1. Select a Cursor profile and ensure MCP is configured first with `Apply MCP Config`.
2. Open `Security Posture` and choose `Config scope`:
3. `Project` writes to `<workspace>/.cursor/*.json`.
4. `Global` writes to `~/.cursor/*.json`.

Control groups:
1. `STANDARD`: MCP-only posture (configured via `Apply MCP Config`).
2. `STRICT`: hook enforcement in `hooks.json` (`preToolUse`, `beforeShellExecution`, `beforeMCPExecution`; optional `beforeReadFile`) plus optional fail-closed behavior.
3. `MAXIMUM`: sandbox hardening in `sandbox.json` (`type`, `disableTmpWrite`, network defaults/sync, cache and path options).
4. `OPTIONAL`: `permissions.json` controls (MCP allowlist and terminal allowlist lock) and `.cursorignore` sync.

Scope applicability:
1. `permissions.json` is global-only in Cursor; AIRG applies those options only when scope is `Global`.
2. `.cursorignore` is project-level; AIRG writes `<workspace>/.cursorignore` regardless of selected scope.

Verification:
1. Re-open `Security Posture` and check signals for `hook_enforcement_active`, `hook_fail_closed_active`, and `sandbox_hardened`.
2. Optional signals are `permissions_airg_allowlist_configured`, `permissions_terminal_allowlist_locked`, `optional_read_hooks_active`, and `cursorignore_synced`.

## 12. Codex Hardening (GUI)
Use this flow in `Settings -> Agents` for Codex profiles:
1. Select a Codex profile and configure MCP first with `Apply MCP Config`.
2. Choose `Global` or `Project` scope in the profile.
3. For `Project` scope, trust the workspace in `~/.codex/config.toml` so Codex loads the project `.codex/` layer.

Scope targets:
1. `Global` writes:
   - `~/.codex/config.toml`
   - `~/.codex/AGENTS.md`
   - `~/.codex/rules/airg.rules`
2. `Project` writes:
   - `<workspace>/.codex/config.toml`
   - `<workspace>/.codex/AGENTS.md`
   - `<workspace>/.codex/rules/airg.rules`
3. AIRG writes Codex tool approval entries (`[mcp_servers.ai-runtime-guard.tools.*]`) only in project-scoped `<workspace>/.codex/config.toml`.

Control groups:
1. `STANDARD`: MCP configuration only.
2. `STRICT`: guidance block in `AGENTS.md` plus policy mirror in `rules/airg.rules`.
3. `MAXIMUM`: `sandbox_mode`, `approval_policy`, and `sandbox_workspace_write` settings in `config.toml`.

Notes:
1. AIRG uses a dedicated `airg.rules` file and does not manage `default.rules`.
2. Codex may continue to write user-approved allowlist entries into `~/.codex/rules/default.rules`; this is separate from AIRG-managed policy mirror state.
3. Project `.codex` trust lives in user `~/.codex/config.toml`, but AIRG does not write Codex tool approval entries to that user-layer file.

## 13. Known Boundaries
1. AIRG enforces only AIRG MCP tool calls.
2. Native client tools outside MCP can bypass AIRG unless separately restricted in the client.
3. Client capabilities differ; some hardening controls are unavailable on some agents.

Failure modes and practical limitations:
1. Hook policy is client-dependent; some native tools may remain allowed or unmapped by hook policy depending on client/hardening profile.
2. Command substitution and shell parsing are best-effort static analysis, not full shell interpretation.
3. Network enforcement depends on marker/domain extraction from command text and tokenized URL forms.
4. Shell workspace containment is heuristic path-token analysis and can run in `off` or `monitor` mode.
5. Rules match programs AIRG knows. A file name or command built while a command runs, a wildcard that matches a protected file without naming it (`find . -name "*.old"`), or an upload through a tool such as `aws` or `gh` is not recognised.
6. Script Sentinel write-time coverage applies only to content written via AIRG `write_file` / `edit_file`.
7. Mention-only sentinel matches are audit-visible but non-enforcing.
8. In STDIO deployments, practical identity separation is profile/environment based, not authenticated per-instance identity.

## 14. Hardening Checklist (Recommended Baseline)
1. Route all file/shell operations through AIRG MCP tools and disable risky native tools where the client supports it. In Claude Code, also turn on the optional `Read/Glob/Grep hook`.
2. Enable and verify hook enforcement (`preToolUse`, `beforeShellExecution`, `beforeMCPExecution`; optional `beforeReadFile`) in clients that support hooks.
3. Set `network.enforcement_mode` to `enforce`; use `allowed_domains` and set `block_unknown_domains=true` for default-deny egress control.
4. Set `execution.shell_workspace_containment.mode` to `enforce` and keep `exempt_commands` minimal.
5. Keep `script_sentinel.enabled=true`; use `mode=match_original` or stricter (`block`) based on risk tolerance.
6. Keep backup protections enabled (`backup_access.block_agent_tools=true`, restore via `restore_backup` flow only).
7. Use distinct `AIRG_AGENT_ID` values per agent profile/workspace and avoid shared identities for high-sensitivity workflows.
8. Periodically validate posture and bypass resistance using `tests/test_airg_hook.py`, `tests/test_attacker_suite.py`, and substitution tests.

## 15. Telemetry
1. AIRG supports optional anonymous telemetry with one aggregate payload per UTC day when enabled.
2. Setup/update flow prompts for telemetry opt-in with default Yes.
3. You can change telemetry preference at any time in GUI: `Policy -> Advanced -> Anonymous telemetry` (`Enable/Disable` + `See Payload`).
4. Backend telemetry scheduler runs hourly and starts generator/uploader workers in parallel.
5. Policy telemetry runtime fields:
   - `telemetry.last_payload_generated_date`
   - `telemetry.last_payload_uploaded_at`
   - `telemetry.last_sent_date` (compatibility field, updates on upload success)
6. Endpoint configuration source of truth is policy (`telemetry.endpoint`), which can be set to a custom endpoint.
7. Full schema and examples: [`docs/telemetry.md`](telemetry.md).
