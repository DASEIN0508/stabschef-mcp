from __future__ import annotations

from typing import Any

from .tiers import TIER_IDS

# Lightweight deterministic keyword router ("规则为主"). It never calls a model.
# An unmatched task goes to rules.default_tier; a cheap LLM classifier can be
# added later as an optional fallback, but it must only output a category, never
# a model name.


def route_tier(title: str, detail: str, rules: dict[str, Any]) -> dict[str, Any]:
    text = f"{title}\n{detail}".lower()
    best: tuple[int, int, dict[str, Any], list[str]] | None = None
    for idx, rule in enumerate(rules.get("rules") or []):
        if not isinstance(rule, dict):
            continue
        tier = str(rule.get("tier") or "")
        if tier not in TIER_IDS:
            continue
        matched = [str(k) for k in (rule.get("when") or []) if str(k).lower() in text]
        score = sum(text.count(str(k).lower()) for k in matched)
        if score <= 0:
            continue
        cand = (score, -idx, rule, matched)
        if best is None or (cand[0], cand[1]) > (best[0], best[1]):
            best = cand
    if best is None:
        default_tier = str(rules.get("default_tier") or "tat")
        if default_tier not in TIER_IDS:
            default_tier = "tat"
        return {
            "tier": default_tier,
            "rule_id": "default",
            "matched": [],
            "why": f"没有命中任何规则，落到默认档 {default_tier}",
        }
    score, _, rule, matched = best
    return {
        "tier": rule["tier"],
        "rule_id": rule.get("id") or "rule",
        "matched": matched,
        "why": f"命中规则 {rule.get('id') or 'rule'}：{', '.join(matched)}",
    }
