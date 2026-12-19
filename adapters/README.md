# Adapters — native same-agent dispatch orders

Stabschef does **not** launch external CLIs. Each adapter turns a dispatch task into a native
subagent order that the main agent executes inside its own host runtime.

| Adapter | Host native tool | Status |
|---|---|---|
| `opencode` | `subagent` (`agent`, `description`, `model` = `provider/model#effort`, `prompt`) | Schema verified against an actual OpenCode subagent call; five-tier agent permission files in `adapters/opencode/agents/` measured live |
| `codex` | `spawn_agent` (`message`, `fork_turns: "all"`, `model`, `reasoning_effort`) | **Live-verified** (codex-cli 0.174.0-alpha.17): default `spawn_agent` accepts `model`/`reasoning_effort`; parent `deepseek-flash#low` spawned child `deepseek-v4-pro#low`, child answered OK. Quirk: `fork_turns:"none"` did not deliver the task text to the child (child rollout had only the environment message → greeted); `fork_turns:"all"` works but inherits parent history (higher fixed cost). Do NOT enable `features.multi_agent_v2` — in `codex exec` it made the root ignore the prompt. MCP registration live-verified (`stabschef_status`). |
| `minimax_code` | `task` (`description`, `prompt`, `agent_name`, `model` = `provider/model`, `effort`, `run_in_background: false`) | Order builder implemented from the installed MiniMax Code 3.1.27 `LocalTaskSchema`; catalog from `~/.minimax/config.yaml`. **MCP + native `task` dispatch live-verified end-to-end**: `plan_c8452e874c2a` / run `run_20261219T163706_76aeba` — T1 `explore` read-only returned text → `record_task_result` unlocked T2; T2 `worker` wrote and read back `outputs/T2.md`; plan `executed`, run `succeeded`. Constraints observed: `task` must be called top-level (inside `run_code` → `guest_error`); `task` results omit token usage and `model_verdict`/`file_change`. MCP server cwd is the user home (`%USERPROFILE%`); set `STABSCHEF_WORKSPACE` in `~/.minimax/mcp.json` env to target a project |
| `claude_code` | `Agent` (legacy `Task`) with `subagent_type`, `description`, `model`, `prompt` | Order builder implemented; **not live-tested**: Claude Code CLI 2.1.332 is installed but not logged in (`claude -p` returned `Not logged in · Please run /login`, 0 tokens); per-subagent effort unconfirmed |
| `dsh` | `subagent` (`description`, `prompt`, optional `provider`, `model`, `reasoning_effort`) | **Live-verified (same allowed route)**: with headless `--patch` enabling `modelSelection`/`modelDiscovery`, `subagent(provider="deepseek-official", model="deepseek-flash", reasoning_effort="low", …)` ran and returned OK. Fields follow `@deepseek-ai/dsh-tool-subagent`. A fresh session only allows the parent's current route; switching to a different model needs the route allowed by session policy (not live-tested). Desktop/Web presets enable model selection for spawn; headless does not by default. No MCP client entry found in the installed DSH build |

## OpenCode agents

Copy `adapters/opencode/agents/*.md` into `<workspace>/.opencode/agents/` or the global agents directory.

- `vernunft.md`: deny all tools → 0 tools (~160 fixed tokens)
- `anschauung.md`: allow `read` `glob` `grep` (~1,143 fixed tokens)
- `tat.md`: allow `read` `glob` `grep` `edit` `write` `shell` (2,090 fixed tokens)
- `technik.md`: allow all, deny MCP prefixes → edit the two deny names to match your installed MCP servers (7,815 fixed tokens in the reference setup)
- `dasein.md`: allow all (32,582 fixed tokens with the reference double-MCP setup)

## Codex notes (live-verified)

- Default `spawn_agent` in `codex-cli 0.174.0-alpha.17` accepts `model` and `reasoning_effort` — no feature flag needed.
- Quirk: `fork_turns = "none"` did not deliver the task text to the child in this alpha build (child received only the environment message); `fork_turns = "all"` works but inherits parent history.
- Do not set `[features.multi_agent_v2] enabled = true` for `codex exec`: in live tests it made the root ignore the input prompt.
