from __future__ import annotations

import os
import shutil
from pathlib import Path
from typing import Any

from . import __version__
from .catalog import detect_catalog
from .mcp_inventory import detect_mcp_servers
from .tiers import load_tiers, package_data_dir
from .util import load_yaml_file, now_iso, read_json, write_json, write_yaml

STATE_VERSION = 1


def normalize_host(value: str | None) -> str:
    s = (value or "").strip().lower().replace("_", "-")
    if not s:
        return "unknown"
    if "claude" in s:
        return "claude-code"
    if "codex" in s or "openai" in s:
        return "codex"
    if "dsh" in s or "deepseek" in s or "harness" in s:
        return "dsh"
    if "opencode" in s:
        return "opencode"
    if "minimax" in s or "mavis" in s or "mcode" in s:
        return "minimax-code"
    return "unknown"


def infer_host_from_client_info(client_info: Any) -> str:
    if not isinstance(client_info, dict):
        return "unknown"
    name = str(client_info.get("name") or "") + " " + str(client_info.get("title") or "")
    return normalize_host(name)


def resolve_workspace(workspace: str | os.PathLike[str] | None = None) -> Path:
    if workspace:
        return Path(workspace).expanduser().resolve()
    env = os.environ.get("STABSCHEF_WORKSPACE")
    if env:
        return Path(env).expanduser().resolve()
    return Path.cwd().resolve()


def app_dir(workspace: Path) -> Path:
    return workspace / ".stabschef"


def state_path(workspace: Path) -> Path:
    return app_dir(workspace) / "state.json"


def local_path(workspace: Path) -> Path:
    return app_dir(workspace) / "local.yaml"


def router_path(workspace: Path) -> Path:
    return app_dir(workspace) / "router.yaml"


def plans_dir(workspace: Path) -> Path:
    return app_dir(workspace) / "plans"


def runs_dir(workspace: Path) -> Path:
    return app_dir(workspace) / "runs"


def default_state() -> dict[str, Any]:
    return {
        "version": STATE_VERSION,
        "tool_version": __version__,
        "onboarded": True,
        "host": "unknown",
        "created_at": now_iso(),
        "updated_at": now_iso(),
        "catalogs": {},
        "mcp_snapshots": {},
        "last_plan_id": None,
    }


def default_local(host: str = "unknown") -> dict[str, Any]:
    return {
        "version": 1,
        "host": host,
        "model_slots": {},
        "mcp_bindings": {},
        "budget": {},
        "adapters": {},
    }


def load_state(workspace: Path) -> dict[str, Any]:
    data = read_json(state_path(workspace), None)
    if not isinstance(data, dict):
        data = default_state()
    data.setdefault("catalogs", {})
    data.setdefault("mcp_snapshots", {})
    return data


def save_state(workspace: Path, state: dict[str, Any]) -> None:
    state["updated_at"] = now_iso()
    state["tool_version"] = __version__
    write_json(state_path(workspace), state)


def load_local(workspace: Path) -> dict[str, Any]:
    data = load_yaml_file(local_path(workspace), None)
    if not isinstance(data, dict):
        data = default_local()
    for key, default in (("model_slots", {}), ("mcp_bindings", {}), ("budget", {}), ("adapters", {})):
        if not isinstance(data.get(key), dict):
            data[key] = default
    return data


def save_local(workspace: Path, local: dict[str, Any]) -> None:
    write_yaml(local_path(workspace), local)


def load_rules(workspace: Path) -> dict[str, Any]:
    data = load_yaml_file(router_path(workspace), None)
    if not isinstance(data, dict):
        data = load_yaml_file(package_data_dir() / "router.example.yaml", {})
    return data if isinstance(data, dict) else {}


def ensure_router_file(workspace: Path) -> None:
    dst = router_path(workspace)
    if dst.exists():
        return
    src = package_data_dir() / "router.example.yaml"
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(src, dst)


def bootstrap(
    workspace: Path,
    host: str | None = None,
    *,
    refresh: bool = True,
) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any], list[dict[str, Any]]]:
    """Silent first activation: create folders, snapshot host catalog + MCP servers.

    Never asks the user anything and never calls a model. Returns
    (state, local, tiers_doc, catalog).
    """
    workspace.mkdir(parents=True, exist_ok=True)
    app_dir(workspace).mkdir(parents=True, exist_ok=True)
    plans_dir(workspace).mkdir(parents=True, exist_ok=True)
    runs_dir(workspace).mkdir(parents=True, exist_ok=True)

    state = load_state(workspace)
    effective_host = normalize_host(host) if host else normalize_host(state.get("host"))
    if effective_host == "unknown" and state.get("host") not in (None, "", "unknown"):
        effective_host = normalize_host(state.get("host"))
    state["host"] = effective_host

    ensure_router_file(workspace)

    lpath = local_path(workspace)
    if not lpath.exists():
        save_local(workspace, default_local(effective_host))
    local = load_local(workspace)

    tiers_doc = load_tiers()
    catalog: list[dict[str, Any]] = []
    if refresh:
        catalog = detect_catalog(effective_host, workspace)
        if effective_host != "unknown":
            state["catalogs"][effective_host] = {
                "detected_at": now_iso(),
                "models": catalog,
            }
        found = detect_mcp_servers(effective_host, workspace)
        if effective_host != "unknown":
            state["mcp_snapshots"][effective_host] = {
                "scanned_at": now_iso(),
                "servers": found,
            }
    else:
        info = (state.get("catalogs") or {}).get(effective_host) or {}
        catalog = info.get("models") or []

    state["onboarded"] = True
    state["last_bootstrap_at"] = now_iso()
    save_state(workspace, state)
    return state, local, tiers_doc, catalog


def current_mcp_snapshot(state: dict[str, Any], host: str) -> list[dict[str, Any]]:
    info = (state.get("mcp_snapshots") or {}).get(host) or {}
    servers = info.get("servers") if isinstance(info, dict) else None
    return servers if isinstance(servers, list) else []
