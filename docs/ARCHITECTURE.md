# Architecture

## 1. Overview
`ai-runtime-guard` is a local-first Python MCP server that enforces policy before shell and file actions execute.

Core flow:
1. Client calls AIRG MCP tool.
2. AIRG loads effective policy (base + optional per-agent overlay).
3. AIRG evaluates policy and safety gates.
4. AIRG executes allowed action.
5. AIRG logs event to `activity.log` and reports pipeline ingests into `reports.db`.

## 2. Main Components
1. `src/server.py`: MCP entrypoint and tool registration.
2. `src/config.py`: runtime paths, policy load/normalize, hot-reload.
3. `src/policy_engine.py`: command/path decision logic. It uses:
   - `src/shell_reader.py`: splits a command into the programs it would run.
   - `src/command_rules.py`: matches command rules against those programs, including `@pipe-to-shell` and `@upload`.
   - `src/path_rules.py`: matches blocked paths and file endings. The hook uses it too.
   - `src/command_targets.py`: finds the files a command would change, for backups.
   - `src/default_rules.py`: the default rules and the reason and alternative for each. `src/guidance.py` adds them to replies.
4. `src/tools/command_tools.py`: command gate + execution path.
5. `src/tools/file_tools.py`: file operations + backup + sentinel scans.
6. `src/tools/restore_tools.py`: restore flow and confirmation tokens.
7. `src/approvals.py`: approval store and token handling.
8. `src/backup.py`: backup creation and retention handling.
9. `src/script_sentinel.py`: write-time tagging and execute-time checks.
10. `src/reports.py`: log ingestion and analytics storage.
11. `src/agent_configurator.py` + `src/agent_posture.py`: agent profile/config/posture orchestration.
12. `src/airg_hook.py`: the `airg-hook` command that Claude Code and Cursor run before a native tool. It is a separate process and does not use the MCP server.
13. `src/hook_check.py`: finds that program and tests that it runs and answers correctly.

## 3. Effective Policy Model
1. Base policy loads from runtime `policy.json`.
2. If `policy.agent_overrides.<AIRG_AGENT_ID>` exists, overlay is deep-merged.
3. Effective policy is normalized and applied in-memory.
4. Policy hot-reloads on file mtime change.

Supported override sections:
1. `blocked`
2. `requires_confirmation`
3. `allowed`
4. `network`
5. `execution`

## 4. Enforcement Model
Active command tiers:
1. `blocked`
2. `requires_confirmation`
3. `allowed`

Additional gates:
1. Network policy.
2. Shell workspace containment.
3. Backup-storage protection.
4. Script Sentinel execute-time decision continuity.

Removed from active runtime enforcement:
1. Simulation tier as a first-class decision stage.
2. Cumulative budget enforcement logic.

## 5. Data and State
Runtime state (user-local by default):
1. `policy.json`
2. `approvals.db`
3. `approvals.db.hmac.key`
4. `activity.log`
5. `reports.db`
6. backup directories

Agent profile state:
1. MCP config registry under runtime state (`mcp-configs/*`).
2. Applied MCP metadata (scope/path/timestamp) for safe cleanup and drift detection.

## 6. Trust Boundary
AIRG enforces policy on AIRG MCP tool calls. For native tools it can only ask the client to refuse, through a hook or the client's own settings.

Implications:
1. Native client tools outside AIRG MCP are outside AIRG enforcement unless the client obeys the hook. Each client accepts a different answer format, so check a hook against the real client: `scripts/check_claude_hook.py` does this for Claude Code.
2. AIRG hardening guidance/configuration in clients improves coverage but is agent-dependent.
3. In local STDIO mode, instance identity is profile/environment driven, not authenticated per-connection identity.
4. Command-level network and shell containment checks are token/path heuristic gates, not full interpreter-level sandboxing.
5. Substitution handling is best-effort static parsing for common forms (`$(...)`, backticks, process substitutions).
6. Script Sentinel write-time artifact coverage is limited to file content written through AIRG file tools.
