# Changelog

## 0.2.0 · 2026-12-20 · release candidate

- Review per-step budgets, model allocation and three strategy summaries before execution. Export inert HTML previews and run a simulated offline demo.
- Track main tasks, deterministic file measurements and native orders together. Validate result files and keep reported totals separate from projections.
- Prevent duplicate issuance, prevent stale approvals and separate native runs from external commands. Support optional terminal confirmation.
- Breaking changes include fresh plan IDs, re-review on changed assignments, mandatory main-task reports, text results for read-only roles, and compact MCP responses. Keep old plans as archives and replan.
- Run the local tests and simulated stdio benchmark. Live host support remains version-dependent.


## 0.1.0 · 2026-12-19 · Preview

Initial public preview of a local MCP service, a workflow Skill and five native order builders.

### Included

- Six tools for status, planning, revision, approval, native run preparation and result recording.
- Five routing presets, two model slots, deterministic keyword rules and advisory token estimates.
- Best-effort model and MCP configuration discovery. Selections are stored locally. Hosts enforce their own tool permissions.
- Local JSON ledgers and HTML reports. A separate experimental runner can start external CLIs.
- 24 repository tests including in-process protocol checks, order construction and a dry run of the external runner.

### Project verification record · Windows · 2026-12-19

- **MiniMax Code 3.1.27**. After restart the six tools were available. The first run exposed a read-only role mismatch. After a prompt change, plan `plan_c8452e874c2a` and run `run_20261219T163706_76aeba` completed. An explore child returned text. Recording it unlocked the worker, which wrote and read back `outputs/T2.md`. The plan ended as `executed`, the run as `succeeded`, with an HTML report. The tested host required top-level `task`, did not supply usage, model verdict or file-change fields, and launched the MCP server from the home directory.
- **Codex CLI 0.174.0-alpha.17**. The MCP status call and a separate native child request from `deepseek-flash#low` to `deepseek-v4-pro#low` succeeded. The tested build inherited history with `fork_turns="all"` and lost the task message with `"none"`. An experiment with `features.multi_agent_v2` affected prompt delivery in that build.
- **OpenCode 2.6.4**. Order parameters and tier input references were observed. A MiniMax model returned OK in OpenCode. A complete Stabschef integration in OpenCode remains unverified.
- **DeepSeek Harness**. A headless test with model selection enabled returned OK on the allowed parent route. Switching to another route and the integrated MCP workflow remain unverified.
- **Claude Code CLI 2.1.332**. Login was unavailable. The native integration remains unverified.
- **External CLI**. Earlier independent smoke tests returned OK with Codex and DSH. See [external mode](external/README.md) for scope and permissions.

For current behavior, including the distinction between requested settings and reported usage, see the [architecture notes](docs/architecture.md).
