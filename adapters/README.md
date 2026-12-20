# Native host adapters

The main conversation dispatches tasks. The Python [order builders](../stabschef/adapters) only prepare arguments. Validate them against the active session before use. The [external runner](../external/README.md) has different permissions and a separate process.

| Host ID | Project evidence on 2026-12-19 | Limits |
|---|---|---|
| `minimax-code` | MiniMax Code 3.1.27 completed a two-step run. See the [run record](../CHANGELOG.md). | Invoke `task` at the top level. Use exact model keys. Check the project directory. |
| `opencode` | Native `subagent` arguments and reference input sizes were observed. | Full MCP dispatch and reporting still need a live test. |
| `codex` | Status and a separate native model switch worked in CLI 0.174.0-alpha.17. | Inherited history is the default. Verify any fork_turns override. Check field combinations on your build. |
| `dsh` | A headless test returned a result on the parent's permitted route. | No integrated MCP client path or cross-model switch was verified. |
| `claude-code` | Order builder only. CLI 2.1.332 was logged out during the attempted test. | A matching agent definition is needed. The builder omits effort. |

## MiniMax Code

Follow the [project setup](../README.md). Catalog discovery reads `~/.minimax/config.yaml` and MCP discovery reads `~/.minimax/mcp.json`, with `MINIMAX_DATA_DIR` as a directory override. The first two tiers map to `explore` and the others to `worker`. The mapping is configurable. The adapter requests `run_in_background=false`. Store text results from `explore` or `verifier` in `summary`. Missing usage or model confirmation must stay unknown.

## OpenCode V2

Merge the following into the project configuration. Use the installed executable's absolute path if needed. For the [V2 schema](https://opencode.ai/docs/mcp-servers/) the local server sits under `mcp.servers`.

```json
{
  "mcp": {
    "servers": {
      "stabschef": {
        "type": "local",
        "command": ["stabschef-mcp"],
        "environment": {"STABSCHEF_HOST": "opencode"}
      }
    }
  }
}
```

Review [each template](opencode/agents/) before copying it into `.opencode/agents/`. The current files use `mode: all`. Restrict them to subagents when appropriate. The first two tiers use text results. Tat permits shell commands. Technik starts with broad access and denies two example MCP prefixes. Dasein allows all actions in the template. None of these files is generated from your MCP bindings. Apply explicit [host permissions](https://opencode.ai/docs/permissions/) and check effective tools, including nested delegation. Wait for the child report before recording the result.

## Codex

Merge this block into the active Codex configuration, commonly `~/.codex/config.toml`. Verify the effective workspace in the session.

```toml
[mcp_servers.stabschef]
command = "stabschef-mcp"
env = { STABSCHEF_HOST = "codex" }
startup_timeout_sec = 60
```

Install the Skill under `.agents/skills/stabschef/SKILL.md` in the project or `~/.agents/skills/stabschef/SKILL.md` for current [Codex skill discovery](https://developers.openai.com/codex/skills/). Check version-specific paths on older builds. This build looks for `models.json` and `config.toml` under `CODEX_HOME` or `~/.codex`.

The order uses `message`. The tested alpha lost task text with `fork_turns="none"`. Its separate feature-flag observation is historical. Check [current agent settings](https://developers.openai.com/codex/subagents/) and the active tool schema. Stop if overrides and history policy cannot both be honored.

## Claude Code

Merge into a project `.mcp.json` file.

```json
{
  "mcpServers": {
    "stabschef": {
      "command": "stabschef-mcp",
      "args": [],
      "env": {"STABSCHEF_HOST": "claude-code"}
    }
  }
}
```

Define the selected tier IDs as [subagents](https://code.claude.com/docs/en/sub-agents) in `.claude/agents/`. Verify tools, model eligibility and effort on the signed-in account. The alias list in this package is static. A planned effort value alone cannot confirm the effective setting.

## DeepSeek Harness

`STABSCHEF_HOST=dsh` selects the order builder in an existing MCP client or service integration. It does not install a client in DSH. Verify model selection, the permitted provider and model, and result notifications. Supply a catalog or explicit model names. Use `.stabschef/mcp_servers.yaml` for a manual inventory when needed.
