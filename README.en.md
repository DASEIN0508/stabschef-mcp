<div align="center">

<img src="assets/stabschef-banner.svg" alt="Stabschef — Plan. Approve. Delegate." width="100%">

**Plan work before spending your AI quota.**

[简体中文](README.md) · [Roadmap](ROADMAP.md) · [Changelog](CHANGELOG.md) · [Collaboration and feedback](#collaboration-and-feedback)

`v0.3.8` · Public Beta · Python 3.10+ · MIT

</div>

Stabschef (Chief of Staff) is a local MCP server and Skill for AI-agent orchestration. It helps users clarify goals, inspect a step-by-step consumption estimate, approve a plan, delegate work, and inspect evidence of completion. It is not a standalone chatbot, API reseller, or model.

**This is a pre-release.** Support varies with the host and CLI version. The current build has offline test evidence; historical Beta 3 and Beta 7 have real Windows OpenCode workflow logs. This is not proof of savings or production reliability.

## Workflow

<img src="assets/workflow.svg" alt="A-side planning, economy or heavy, with Codex or Claude Code as heavy workers" width="100%">

1. Clarify requirements and let the user choose an execution mode.
2. Restate the goal; for Heavy mode ask whether task acceptance is wanted.
3. Present the plan, per-step model and token forecast, plus available rate-limit information; show bilingual dispatch text for Heavy.
4. Proceed only after the user approves the reviewed plan.
5. Return receipts, actual available usage and results; optional acceptance reports gaps rather than automatically redoing work.

**Economy:** classify tasks into Vernunft, Anschauung, Tat, Technik and Dasein. All five appear in the report, including empty tiers. These are routing categories, not mandatory sequential calls. Native model selection depends on the host's supported routes and permissions; otherwise the current agent executes transparently.

**Heavy:** A-side planning on WorkBuddy, DeepSeek Harness (DSH) or OpenCode; B-side execution only on Codex or Claude Code via the user's native CLI. For Chinese-first workflows, show original Chinese, optimized Chinese, optimization notes, English dispatch and Chinese back-translation before approval. Literal checks cannot prove semantic equivalence. Retain the original receipt and report back in Chinese. The default CLI fallback timeout is six hours, not the expected duration or a cost cap. No automatic retry.

**Task acceptance:** optional reporting against requirements and evidence. The user decides whether to revise. The independent multi-stage audit workflow is not enabled.

## Try it

Download the matching complete installation ZIP from [Releases](https://github.com/DASEIN0508/stabschef-mcp/releases). On Windows, extract it, run `01-Install.cmd`, select your A-side host and project, and run `02-Verify.cmd`. Then authorize and enable the local MCP in the host, verify a real `stabschef_status` call, and try planning without dispatch. See the [installation guide (Chinese)](先读我.md) and [host connection guide (Chinese)](03-连接器开启说明.md).

From source in a Python environment:

```bash
python -m pip install .
python -m unittest discover -s tests -q
python demo_full.py
```

The complete workflow entry point is `stabschef-full-mcp`; the legacy entry point remains available. Keep old plans as archives and replan after upgrading.

## What has been verified?

- 81 automated tests passed on Linux.
- A real DSH 0.3.0-rc.4 client discovered and called the local MCP with a simulated local model service. This was not a paid inference run.
- WorkBuddy configuration migration and OpenCode V2 configuration generation were tested offline for the current release candidate. Historical Beta 3 Economy and Beta 7 Heavy completed real Windows OpenCode workflows, with recorded outputs; the current release candidate needs regression testing.
- Beta 7 recorded a real Codex CLI background execution and acceptance report (exit 0; 560 seconds). The current release candidate CLI protocol tests use simulated CLIs. Actual provider/account billing, Claude Code execution and model switching still require validation. The Beta 7 cumulative token receipt significantly exceeded the planned range; most input was cached, and billed usage is unknown.

Estimates are ranges, not hard budget limits. Subscription percentages require authoritative snapshots and enough comparable local observations; missing measurements remain unknown. No cloud telemetry is uploaded automatically. Credentials stay with local configuration/native tools. Host permissions remain authoritative.

[Development status and roadmap (Chinese)](ROADMAP.md) · [OpenCode field notes (Chinese, redacted)](docs/OpenCode-实机验证记录.md) · [Full verification notes (Chinese)](本次验证.md)

## Collaboration and feedback

Developers, researchers, and AI agent users are welcome to help improve Stabschef. Share ideas, user feedback, bug reports, code contributions, or collaboration proposals through [GitHub Issues](https://github.com/DASEIN0508/stabschef-mcp/issues) or [Pull Requests](https://github.com/DASEIN0508/stabschef-mcp/pulls).

Please file a minimal redacted reproduction in [Issues](https://github.com/DASEIN0508/stabschef-mcp/issues). Do not share secrets, session tokens or private source code.

[MIT](LICENSE) · [Third-party notices](THIRD_PARTY_NOTICES.md)
