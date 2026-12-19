from __future__ import annotations

from pathlib import Path
from typing import Any

from .util import load_yaml_file

TIER_IDS = ["vernunft", "anschauung", "tat", "technik", "dasein"]

# Ascending reasoning-effort ladder shared across hosts. Unknown/vendor labels are kept
# after the known ladder so a model with an unusual single variant still works.
EFFORT_ORDER = ["minimal", "low", "medium", "high", "xhigh", "max"]


def package_data_dir() -> Path:
    return Path(__file__).resolve().parent / "data"


def load_tiers(path: Path | None = None) -> dict[str, Any]:
    p = path or (package_data_dir() / "tiers.yaml")
    data = load_yaml_file(p)
    if not isinstance(data, dict) or not isinstance(data.get("tiers"), dict):
        raise ValueError(f"无法读取档位定义: {p}")
    tiers = data["tiers"]
    missing = [t for t in TIER_IDS if t not in tiers]
    if missing:
        raise ValueError(f"tiers.yaml 缺少档位: {', '.join(missing)}")
    for tid in TIER_IDS:
        tiers[tid].setdefault("order", TIER_IDS.index(tid) + 1)
        tiers[tid]["tools"] = tiers[tid].get("tools", [])
    return data


def ordered_tiers(tiers_doc: dict[str, Any]) -> list[tuple[str, dict[str, Any]]]:
    tiers = tiers_doc["tiers"]
    return sorted(tiers.items(), key=lambda kv: (kv[1].get("order", 99), kv[0]))


def normalize_variants(variants: Any) -> list[str]:
    items: list[str] = []
    if isinstance(variants, str):
        items = [variants]
    elif isinstance(variants, (list, tuple)):
        for v in variants:
            if isinstance(v, dict):
                v = v.get("id") or v.get("effort") or v.get("name")
            if v is not None:
                items.append(str(v).strip().lower())
    seen: set[str] = set()
    clean: list[str] = []
    for v in items:
        if not v or v in ("none", "default", "off") or v in seen:
            continue
        seen.add(v)
        clean.append(v)
    known = [v for v in EFFORT_ORDER if v in clean]
    unknown = [v for v in clean if v not in EFFORT_ORDER]
    return known + unknown


def pick_effort(variants: Any, policy: str | None) -> str | None:
    """Resolve a *relative* effort policy against a model's available variants.

    highest -> the strongest available variant
    middle  -> the middle variant (lower-middle if even count, the only one if count == 1)
    lowest  -> the weakest available variant
    anything else -> returned verbatim (lets a user pin an explicit variant)
    """
    if policy is None:
        return None
    key = str(policy).strip().lower()
    if key in ("highest", "max", "top", "full"):
        norm = normalize_variants(variants)
        return norm[-1] if norm else None
    if key in ("middle", "medium", "balanced"):
        norm = normalize_variants(variants)
        if not norm:
            return None
        return norm[(len(norm) - 1) // 2]
    if key in ("lowest", "min"):
        norm = normalize_variants(variants)
        return norm[0] if norm else None
    return key


def resolve_tier(
    tier_id: str,
    tiers_doc: dict[str, Any],
    model_slots: dict[str, Any] | None,
    catalog: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Resolve a logical tier into concrete model / effort for this workspace."""
    tiers = tiers_doc["tiers"]
    if tier_id not in tiers:
        raise ValueError(f"未知档位: {tier_id}")
    tier = tiers[tier_id]
    slot_name = tier.get("model_slot", "economy")
    slot = (model_slots or {}).get(slot_name) or {}
    if isinstance(slot, str):
        slot = {"model": slot}
    model_id = slot.get("model") if isinstance(slot, dict) else None

    warnings: list[str] = []
    variants = normalize_variants(slot.get("variants")) if isinstance(slot, dict) else []
    catalog_entry = None
    if not variants and catalog:
        want = str(model_id or "").lower()
        for entry in catalog:
            if str(entry.get("id", "")).lower() == want:
                catalog_entry = entry
                break
            if want and str(entry.get("id", "")).lower().endswith("/" + want):
                catalog_entry = entry
        if catalog_entry is None and model_id:
            for entry in catalog:
                eid = str(entry.get("id", ""))
                if model_id == eid.split("/")[-1]:
                    catalog_entry = entry
                    break
        if catalog_entry:
            variants = normalize_variants(catalog_entry.get("variants"))

    effort_policy = tier.get("effort", "highest")
    effort = pick_effort(variants, effort_policy)
    if model_id and not variants:
        warnings.append(
            f"模型 {model_id} 没有可用的强度档信息，{tier_id} 档的强度「{effort_policy}」无法换算，将使用模型默认强度。"
        )
    if not model_id:
        warnings.append(f"档位 {tier_id} 的模型槽位「{slot_name}」还没选定模型。")

    return {
        "tier": tier_id,
        "title": tier.get("title", tier_id),
        "slot": slot_name,
        "model": model_id,
        "effort_policy": effort_policy,
        "effort": effort,
        "variants": variants,
        "resolved": bool(model_id),
        "tools": tier.get("tools", []),
        "mcp": tier.get("mcp", "none"),
        "baseline_tokens": int(tier.get("baseline_tokens") or 0),
        "warnings": warnings,
    }
