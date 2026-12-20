from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from .tiers import EFFORT_ORDER, normalize_variants
from .util import load_yaml_file, truncate

_CHEAP_WORDS = ("flash", "haiku", "mini", "lite", "fast", "small", "nano", "cheap", "free", "sol")
_FLAGSHIP_WORDS = ("pro", "opus", "max", "ultra", "sonnet", "heavy", "large", "astra")


def _normalize_entry(entry: dict[str, Any], source: str) -> dict[str, Any] | None:
    if not isinstance(entry, dict):
        return None
    mid = entry.get("id") or entry.get("model") or entry.get("slug")
    if not mid:
        return None
    out: dict[str, Any] = {k: entry[k] for k in ("price_in","price_out") if k in entry}
    out["id"] = str(mid)
    out["name"] = str(entry.get("name") or entry.get("display_name") or mid)
    out["variants"] = normalize_variants(entry.get("variants"))
    out["source"] = source
    return out


def _load_custom_catalog(path: Path) -> list[dict[str, Any]] | None:
    try:
        raw = path.read_text(encoding="utf-8-sig")
    except FileNotFoundError:
        return None
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        data = load_yaml_file(path, [])
    if isinstance(data, dict):
        data = data.get("models") or data.get("catalog") or []
    if not isinstance(data, list):
        return None
    out = []
    for e in data:
        norm = _normalize_entry(e, f"custom:{path.name}") if isinstance(e, dict) else None
        if norm:
            out.append(norm)
    return out


def detect_codex_catalog() -> list[dict[str, Any]]:
    home = Path(os.environ.get("CODEX_HOME") or (Path.home() / ".codex")).expanduser()
    p = home / "models.json"
    try:
        data = json.loads(p.read_text(encoding="utf-8-sig"))
    except (FileNotFoundError, json.JSONDecodeError, OSError):
        return []
    models = data.get("models") if isinstance(data, dict) else data
    if not isinstance(models, list):
        return []
    out: list[dict[str, Any]] = []
    for m in models:
        if not isinstance(m, dict) or not m.get("slug"):
            continue
        levels = m.get("supported_reasoning_levels") or []
        variants: list[str] = []
        for lv in levels:
            if isinstance(lv, dict) and lv.get("effort"):
                variants.append(str(lv["effort"]))
            elif isinstance(lv, str):
                variants.append(lv)
        out.append(
            {
                "id": str(m["slug"]),
                "name": str(m.get("display_name") or m["slug"]),
                "variants": normalize_variants(variants),
                "default_reasoning_level": m.get("default_reasoning_level"),
                "visibility": m.get("visibility"),
                "source": f"codex:{p}",
            }
        )
    return out


def detect_claude_code_catalog() -> list[dict[str, Any]]:
    # Claude Code accepts model aliases (e.g. opus / sonnet / haiku) and an
    # --effort level from low..max (see `claude --help`). Actual entitlement
    # depends on the signed-in account, so the plan preview always asks the
    # user to confirm these suggestions.
    efforts = ["low", "medium", "high", "xhigh", "max"]
    return [
        {"id": "haiku", "name": "Claude Haiku (alias)", "variants": efforts.copy(), "source": "claude-code aliases"},
        {"id": "sonnet", "name": "Claude Sonnet (alias)", "variants": efforts.copy(), "source": "claude-code aliases"},
        {"id": "opus", "name": "Claude Opus (alias)", "variants": efforts.copy(), "source": "claude-code aliases"},
    ]


def detect_minimax_code_catalog() -> list[dict[str, Any]]:
    """Read the model catalog from MiniMax Code's local config (~/.minimax/config.yaml).

    Model keys are exact source-qualified ids: "<provider>/<model>" (e.g.
    minimax/DeepSeek-Flash), matching what its native `task` tool expects.
    Effort options come from each model's thinking.effortOptions (minus "default").
    """
    base = Path(os.environ.get("MINIMAX_DATA_DIR") or (Path.home() / ".minimax")).expanduser()
    data = load_yaml_file(base / "config.yaml", None)
    if not isinstance(data, dict):
        return []
    providers = data.get("provider") or {}
    if not isinstance(providers, dict):
        return []
    out: list[dict[str, Any]] = []
    for prov_id, pv in providers.items():
        models = pv.get("models") if isinstance(pv, dict) else None
        if not isinstance(models, dict):
            continue
        for mid, mv in models.items():
            if not isinstance(mv, dict):
                continue
            thinking = mv.get("thinking") if isinstance(mv.get("thinking"), dict) else {}
            opts = thinking.get("effortOptions") if isinstance(thinking, dict) else None
            variants: list[str] = []
            if isinstance(opts, list):
                # "default" is not an effort tier; drop it so highest/middle map to real levels.
                variants = [str(x).strip().lower() for x in opts if str(x).strip().lower() not in ("default", "")]
            out.append(
                {
                    "id": f"{prov_id}/{mid}",
                    "name": str(mv.get("name") or mid),
                    "variants": variants,
                    "source": f"minimax-code:{base / 'config.yaml'}",
                }
            )
    return out


def detect_catalog(host: str | None, workspace: Path | None = None) -> list[dict[str, Any]]:
    """Return machine-readable model catalog for the current host.

    Detection order:
      1. $STABSCHEF_CATALOG_FILE (JSON/YAML list) — explicit override
      2. <workspace>/.stabschef/catalog.json — project-level override
      3. host native detection (Codex models.json, Claude Code aliases,
         MiniMax Code ~/.minimax/config.yaml)
    Hosts without a detectable catalog return [] and the plan preview asks the
    user to name the two model slots manually.
    """
    env_file = os.environ.get("STABSCHEF_CATALOG_FILE")
    if env_file:
        got = _load_custom_catalog(Path(env_file).expanduser())
        if got is not None:
            return got
    if workspace is not None:
        got = _load_custom_catalog(Path(workspace) / ".stabschef" / "catalog.json")
        if got is not None:
            return got
    h = (host or "").lower()
    if h == "codex":
        return detect_codex_catalog()
    if h == "claude-code":
        return detect_claude_code_catalog()
    if h == "minimax-code":
        return detect_minimax_code_catalog()
    # dsh / opencode / unknown: no portable local catalog file is assumed.
    return []


def find_catalog_entry(catalog: list[dict[str, Any]] | None, model_id: Any) -> dict[str, Any] | None:
    if not model_id:
        return None
    want = str(model_id).strip().lower()
    items = [m for m in (catalog or []) if isinstance(m, dict)]
    for m in items:
        if str(m.get("id", "")).strip().lower() == want:
            return m
    for m in items:
        eid = str(m.get("id", "")).strip().lower()
        if eid.endswith("/" + want) or want.endswith("/" + eid):
            return m
    if "/" in want:
        tail = want.rsplit("/", 1)[-1]
        for m in items:
            if str(m.get("id", "")).strip().lower() == tail:
                return m
    return None


def _blended_price(m: dict[str, Any]) -> float | None:
    pin, pout = m.get("price_in"), m.get("price_out")
    if isinstance(pin, (int, float)) and isinstance(pout, (int, float)):
        return float(pin) * 0.7 + float(pout) * 0.3
    return None


def suggest_slots(catalog: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """Suggest two model slots (economy / flagship) from a detected catalog.

    Suggestions are never written to local.yaml until the user approves the
    first plan ("accept recommendations").
    """
    items = [m for m in (catalog or []) if isinstance(m, dict) and m.get("id")]
    if not items:
        return {}

    def text(m: dict[str, Any]) -> str:
        return f"{m.get('id', '')} {m.get('name', '')}".lower()

    priced = [m for m in items if _blended_price(m) is not None]
    economy: dict[str, Any] | None = None
    flagship: dict[str, Any] | None = None
    econ_reason = ""
    flag_reason = ""

    if len(priced) >= 2:
        economy = min(priced, key=lambda m: _blended_price(m) or 0)
        rest = [m for m in priced if m is not economy] or [economy]
        flagship = max(rest, key=lambda m: _blended_price(m) or 0)
        econ_reason = "当前目录里综合单价最低"
        flag_reason = "当前目录里综合单价最高（建议核对是否你要的强模型）"
    else:
        cheap = [m for m in items if any(w in text(m) for w in _CHEAP_WORDS)]
        economy = cheap[0] if cheap else items[0]
        strong = [
            m
            for m in items
            if m is not economy and any(w in text(m) for w in _FLAGSHIP_WORDS)
        ]
        if not strong:
            strong = [m for m in items if m is not economy]
        flagship = strong[0] if strong else economy
        econ_reason = "名字/定位偏经济档，建议你核对" if cheap else "目录第一项（无价格信息），建议你核对"
        flag_reason = "名字/定位偏旗舰档，建议你核对" if strong else "目录里只有一个模型，两槽暂用同一个"

    def pack(m: dict[str, Any], reason: str) -> dict[str, Any]:
        return {
            "model": m["id"],
            "name": m.get("name") or m["id"],
            "variants": list(m.get("variants") or []),
            "reason": reason,
            "price_in": m.get("price_in"),
            "price_out": m.get("price_out"),
        }

    return {"economy": pack(economy, econ_reason), "flagship": pack(flagship, flag_reason)}


def format_catalog_line(m: dict[str, Any]) -> str:
    price = ""
    if isinstance(m.get("price_in"), (int, float)) and isinstance(m.get("price_out"), (int, float)):
        price = f" · 标价 {m['price_in']}/{m['price_out']}"
    variants = "/".join(m.get("variants") or []) or "无强度档"
    return f"{m.get('id')}{price} · 强度档 {variants}"


def summarize_catalog(catalog: list[dict[str, Any]], limit: int = 12) -> str:
    lines = []
    for m in (catalog or [])[:limit]:
        lines.append("- " + truncate(format_catalog_line(m), 200))
    if len(catalog or []) > limit:
        lines.append(f"- …共 {len(catalog)} 个模型")
    return "\n".join(lines)
