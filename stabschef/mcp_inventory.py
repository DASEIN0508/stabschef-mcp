from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any

from .catalog import _load_custom_catalog  # noqa: F401  (kept for symmetry / potential reuse)
from .util import load_jsonc, load_toml, load_yaml_file, read_json

BINDABLE_TIERS = ["anschauung", "tat", "technik", "dasein"]
UNUSED = "unused"

_READONLY_WORDS = (
    "search",
    "doc",
    "docs",
    "context",
    "knowledge",
    "read",
    "fetch",
    "weather",
    "time",
    "memory",
    "wiki",
)
_ACTION_WORDS = (
    "desktop",
    "screen",
    "window",
    "mouse",
    "keyboard",
    "click",
    "shell",
    "bash",
    "exec",
    "video",
    "motion",
    "image",
    "render",
    "browser",
    "gmail",
    "mail",
    "calendar",
    "slack",
    "stripe",
    "notion",
    "google",
    "openmotion",
    "windows",
)


def _add(out: list[dict[str, Any]], seen: set[str], name: str, source: str, description: str = "") -> None:
    name = str(name or "").strip()
    if not name or name in seen:
        return
    # Never ask the user to classify Stabschef's own MCP server as a task MCP.
    if name.lower() in ("stabschef", "stabschef-mcp"):
        return
    seen.add(name)
    out.append({"name": name, "source": source, "description": description or ""})


def _opencode_servers(path: Path, source: str) -> list[tuple[str, str]]:
    try:
        data = load_jsonc(path)
    except Exception:
        return []
    if not isinstance(data, dict):
        return []
    mcp = data.get("mcp")
    servers: Any = mcp
    if isinstance(mcp, dict) and isinstance(mcp.get("servers"), dict):
        servers = mcp.get("servers")
    if not isinstance(servers, dict):
        return []
    out: list[tuple[str, str]] = []
    for name, cfg in servers.items():
        if isinstance(cfg, dict) and any(k in cfg for k in ("type", "command", "url", "serverUrl")):
            desc = str(cfg.get("description") or "")
            out.append((str(name), desc))
    return out


def _scan_opencode(workspace: Path) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    candidates: list[tuple[Path, str]] = []
    home_cfg = Path(os.environ.get("XDG_CONFIG_HOME") or (Path.home() / ".config")) / "opencode"
    for fn in ("opencode.jsonc", "opencode.json"):
        candidates.append((home_cfg / fn, "opencode global"))
    for fn in ("opencode.jsonc", "opencode.json", ".opencode/opencode.jsonc", ".opencode/opencode.json"):
        candidates.append((workspace / fn, "opencode project"))
    for p, src in candidates:
        if p.exists():
            for name, desc in _opencode_servers(p, src):
                _add(out, seen, name, src, desc)
    return out


def _scan_codex(workspace: Path) -> list[dict[str, Any]]:
    home = Path(os.environ.get("CODEX_HOME") or (Path.home() / ".codex")).expanduser()
    p = home / "config.toml"
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    if not p.exists():
        return out
    try:
        data = load_toml(p)
        servers = data.get("mcp_servers")
        if isinstance(servers, dict):
            for name, cfg in servers.items():
                if isinstance(cfg, dict) and cfg.get("enabled") is False:
                    continue
                _add(out, seen, str(name), "codex config.toml")
            return out
    except Exception:
        pass
    try:
        text = p.read_text(encoding="utf-8-sig", errors="replace")
    except OSError:
        return out
    for m in re.finditer(r"^\s*\[mcp_servers\.([^\]\.]+)(?:\.[^\]]+)?\]", text, re.M):
        _add(out, seen, m.group(1), "codex config.toml")
    return out


def _scan_claude_code(workspace: Path) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    candidates: list[tuple[Path, str]] = [
        (workspace / ".mcp.json", "claude-code project .mcp.json"),
        (Path.home() / ".claude.json", "claude-code ~/.claude.json"),
    ]
    for p, src in candidates:
        if not p.exists():
            continue
        try:
            data = read_json(p, {})
        except Exception:
            continue
        servers = data.get("mcpServers") if isinstance(data, dict) else None
        if isinstance(servers, dict):
            for name in servers:
                _add(out, seen, str(name), src)
    return out


def _scan_minimax(workspace: Path) -> list[dict[str, Any]]:
    """Read MiniMax Code's profile MCP config (~/.minimax/mcp.json)."""
    base = Path(os.environ.get("MINIMAX_DATA_DIR") or (Path.home() / ".minimax")).expanduser()
    p = base / "mcp.json"
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    try:
        data = read_json(p, {})
    except Exception:
        return out
    servers = data.get("mcpServers") if isinstance(data, dict) else None
    if isinstance(servers, dict):
        for name, cfg in servers.items():
            if isinstance(cfg,dict) and cfg.get("enabled") is False:
                continue
            desc = str(cfg.get("description") or "") if isinstance(cfg, dict) else ""
            _add(out, seen, str(name), "minimax-code ~/.minimax/mcp.json", desc)
    return out


def _scan_extra(workspace: Path) -> list[dict[str, Any]]:
    """Optional manual list: <workspace>/.stabschef/mcp_servers.yaml.

    Format:
      - name: some-mcp
        description: optional
    or simply a list of names.
    """
    p = workspace / ".stabschef" / "mcp_servers.yaml"
    try:
        data = load_yaml_file(p, None)
    except Exception:
        return []
    if data is None:
        return []
    if isinstance(data, dict):
        data = data.get("servers") or data.get("mcp_servers") or []
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    if isinstance(data, list):
        for item in data:
            if isinstance(item, str):
                _add(out, seen, item, "manual .stabschef/mcp_servers.yaml")
            elif isinstance(item, dict) and item.get("name"):
                _add(out, seen, item["name"], "manual .stabschef/mcp_servers.yaml", str(item.get("description") or ""))
    return out


def detect_mcp_servers(host: str | None, workspace: Path) -> list[dict[str, Any]]:
    """Best-effort discovery of MCP servers already configured on this machine.

    This snapshot suggests scope. The host controls actual tool access.
    """
    merged: list[dict[str, Any]] = []
    seen: set[str] = set()
    h = (host or "").lower()

    def absorb(items: list[dict[str, Any]]) -> None:
        for it in items:
            before = len(merged)
            _add(merged, seen, it["name"], it["source"], it.get("description", ""))
            if len(merged) == before + 1:
                merged[-1]["configured"] = True

    if h == "opencode":
        absorb(_scan_opencode(workspace))
    elif h == "codex":
        absorb(_scan_codex(workspace))
    elif h == "claude-code":
        absorb(_scan_claude_code(workspace))
    elif h == "minimax-code":
        absorb(_scan_minimax(workspace))
    # Manual extras always apply; useful for hosts whose config we cannot read
    # portably (e.g. DSH profiles) and for tests.
    absorb(_scan_extra(workspace))
    return merged


def suggest_mcp_tier(name: str, description: str = "") -> dict[str, str]:
    text = f"{name} {description}".lower()
    read_hit = any(w in text for w in _READONLY_WORDS)
    action_hit = any(w in text for w in _ACTION_WORDS)
    if read_hit and not action_hit:
        return {
            "tier": "anschauung",
            "reason": "名字看起来是只读查询类，建议放只读档 Anschauung（会让该档固定开销上涨，可改）。",
        }
    if not action_hit:
        return {"tier":"unused","reason":"用途不明，核对用途后再分配。"}
    return {
        "tier": "dasein",
        "reason": "偏操作类，仅建议在 Dasein 按需使用，权限由宿主决定。",
    }


def validate_binding(value: str) -> str:
    v = str(value or "").strip().lower()
    if v in ("unused", "none", "off", "不用", "关闭"):
        return UNUSED
    if v in BINDABLE_TIERS:
        return v
    raise ValueError(
        f"不能把 MCP 绑定到「{value}」。可选项: {', '.join(BINDABLE_TIERS)}, {UNUSED}（Vernunft 是零工具档，不能挂 MCP）"
    )
