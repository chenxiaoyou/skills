#!/usr/bin/env python3
"""Estimate standard-rate model usage from a normalized benchmark metrics JSON."""
import argparse
import json
from pathlib import Path

RATES = Path(__file__).resolve().parent.parent / "references" / "rates.json"
FIELDS = ("uncached_input", "cache_read", "output")


def model_key(name, models):
    if not isinstance(name, str):
        return None
    if name in models:
        return name
    text = name.lower()
    if text in {"composer-2.5[]", "composer-2.5[fast=false]"}:
        return "composer-2.5"
    for effort in ("low", "medium", "high", "xhigh"):
        if text in {f"grok-4.7-{effort}", f"grok-4.7[effort={effort},fast=false]"}:
            return "grok-4.7"
    if "fast" in text or "500k" in text or "long context" in text:
        return None
    if text.startswith("grok 4.7"):
        return "grok-4.7"
    if text == "composer 2.5":
        return "composer-2.5"
    return None


def unavailable(reason):
    return {"estimate": None, "reason": reason}


def estimate(run, models):
    sessions = run.get("sessions")
    workers = run.get("workers", run.get("agents"))
    if sessions:
        if type(workers) is int and len(sessions) != workers + 1:
            return unavailable("Session count does not match reported worker count.")
        identities = [s.get("id") or s.get("session_id") for s in sessions]
        known = [identity for identity in identities if identity]
        if len(known) != len(set(known)):
            return unavailable("Duplicate session usage.")
    if not sessions:
        # Mixed-model CLI final usage is not enough to price the entire run.
        if workers != 0 or run.get("task_launches", 0):
            return unavailable("Complete per-model usage not available.")
        sessions = [dict(run.get("totals", {}), model=run.get("model"))]
    subtotals = []
    for record in sessions:
        speed = record.get("speed", run.get("speed"))
        if speed is not None and str(speed).lower() != "standard":
            return unavailable("Unsupported non-standard speed.")
        key = model_key(record.get("model"), models)
        if not key:
            return unavailable("Unknown model or unsupported speed/context variant.")
        rate = models[key]
        values = [record.get(field) for field in FIELDS]
        if any(type(n) is not int or n < 0 for n in values):
            return unavailable("Missing or invalid uncached input, cache read or output.")
        if rate["unit"] == "cursor_usd_list" and record.get("cache_write", 0):
            return unavailable("Unpriced cache writes.")
        amount = sum(v * rate[field] for field, v in zip(FIELDS, values)) / 1_000_000
        subtotals.append((rate["unit"], amount))
    units = {unit for unit, _ in subtotals}
    if len(units) != 1:
        return unavailable("Incompatible billing units or empty usage.")
    return {"estimate": round(sum(v for _, v in subtotals), 6), "unit": units.pop()}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("metrics", type=Path, help="JSON map of run names to sessions or single-agent totals")
    args = parser.parse_args()
    rates = json.loads(RATES.read_text())
    runs = json.loads(args.metrics.read_text())
    result = {"as_of": rates["as_of"], "speed_assumption": rates["speed_assumption"],
              "note": "Standard list-rate estimate, not actual billing or quota.",
              "runs": {name: estimate(run, rates["models"]) for name, run in runs.items()}}
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
