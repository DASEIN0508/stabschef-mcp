from __future__ import annotations

import json
import os
import re
from pathlib import Path

from .base import CommandSpec

HOST = "dsh"
LABEL = "DeepSeek Harness (external CLI)"

DEFAULT_PERMISSION_MODE = {
    "vernunft": "read-only",
    "anschauung": "read-only",
    "tat": "workspace-write",
    "technik": "workspace-write",
    "dasein": "danger-full-access",
}
_KEY_RE = re.compile(r'"(?:sessionId|session_id|runId|run_id)"\s*:\s*"([^"]+)"')


def _write_overlay_patch(path: Path, *, provider: str, model: str | None, effort: str | None) -> None:
    """Per-task `--patch` overlay for DSH headless.

    - credentials.disabled=false: headless profile disables the local credential
      plugin by default; re-enabling lets it use the key DSH Desktop already stored.
    - agent-default-model: per-task provider / model / reasoningEffort.
    """
    lines = ["- id: credentials", "  disabled: false", "- id: agent-default-model", "  config:", f"    provider: {json.dumps(provider)}"]
    if model:
        lines.append(f"    model: {json.dumps(str(model))}")
    if effort:
        lines.append(f"    reasoningEffort: {json.dumps(str(effort))}")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def build_command(*, tier_id, resolved, task, workspace, prompt_file, output_file, run_id, prompt, local, tier_mcps=None, run_dir=None) -> CommandSpec:
    cfg = ((local.get("adapters") or {}).get("dsh") or {})
    cmd0 = cfg.get("command") or os.environ.get("STABSCHEF_DSH_CMD") or "dsh"
    model = resolved.get("model")
    effort = resolved.get("effort")
    mode_map = cfg.get("permission_mode") if isinstance(cfg.get("permission_mode"), dict) else {}
    mode = str(mode_map.get(tier_id) or DEFAULT_PERMISSION_MODE.get(tier_id, "read-only"))
    provider = str(cfg.get("provider") or "deepseek-official")
    notes: list[str] = []
    if model or effort:
        base = Path(run_dir) if run_dir else Path(prompt_file).parent
        patch_path = base / "patches" / f"{task.get('id', 'task')}.yml"
        _write_overlay_patch(patch_path, provider=provider, model=str(model) if model else None, effort=str(effort) if effort else None)
        argv = [str(cmd0), "--profile", "headless", "--patch", str(patch_path), "--json", "--permission-mode", mode]
        notes.append(f"DSH external CLI via --patch overlay: provider={provider}, model={model}, reasoningEffort={effort}")
    else:
        argv = [str(cmd0), "headless", "--json", "--permission-mode", mode]
    for item in cfg.get("extra_args") or []:
        argv.append(str(item).replace("{model}", str(model or "")).replace("{effort}", str(effort or "")))
    argv.append("-")
    return CommandSpec(argv=argv, stdin=prompt, env={"STABSCHEF_TIER": tier_id, "STABSCHEF_RUN_ID": run_id}, notes=notes)


def parse_session_id(stdout: str) -> str | None:
    for line in (stdout or "").splitlines():
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            obj = json.loads(line)
        except Exception:
            continue
        if isinstance(obj, dict):
            for k in ("sessionId", "session_id", "runId", "run_id"):
                v = obj.get(k)
                if isinstance(v, str) and v.strip():
                    return v.strip()
    m = _KEY_RE.search(stdout or "")
    return m.group(1) if m else None
