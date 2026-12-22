#!/usr/bin/env python3
"""Record anonymous orchestration outcomes and summarize comparable local runs."""
import argparse
import json
import math
import re
import sys
import tempfile
from collections import Counter, defaultdict
from datetime import date
from pathlib import Path
from statistics import median
from uuid import UUID, uuid4

PLATFORMS = {"codex", "cursor"}
TASK_TYPES = {"small_fix", "routine_development", "mechanical_refactor", "complex_debug",
              "architecture", "multi_module", "docs_data", "other"}
OBJECTIVES = {"Economy", "Balanced", "Performance", "Quality"}
EFFORTS = {"none", "minimal", "low", "medium", "high", "xhigh", "max", "ultra", "persistent"}
MODELS = {"gpt-6.3-astra", "gpt-6.2-astra", "gpt-6.2-sol", "gpt-6.1-terra",
          "gpt-6.1-sol", "gpt-6-astra", "gpt-6-sol", "gpt-6-luna", "gpt-5.6-luna",
          "opencode-go/deepseek-v4.1-flash", "grok-4.7", "composer-2.5"}


def choice(value, allowed, field):
    if value not in allowed:
        raise ValueError(f"Invalid {field}")
    return value


def number(value, field):
    if value is None:
        return None
    if type(value) not in (int, float) or not math.isfinite(value) or value < 0:
        raise ValueError(f"Invalid {field}")
    return value


def profile(data):
    if not isinstance(data, dict):
        raise ValueError("Expected a JSON object")
    return {
        "platform": choice(data.get("platform"), PLATFORMS, "platform"),
        "task_type": choice(data.get("task_type"), TASK_TYPES, "task_type"),
        "complexity": choice(data.get("complexity"), {"low", "medium", "high"}, "complexity"),
        "main_model": choice(data.get("main_model"), MODELS, "main_model"),
        "main_effort": choice(data.get("main_effort"), EFFORTS, "main_effort"),
    }


SHAPE_FIELDS = {
    "coupling": {"low", "medium", "high"},
    "workload": {"small", "medium", "large"},
    "contract_clarity": {"clear", "partial", "unclear"},
}
ROUTE_SOURCES = {"auto", "forced", "unknown"}
FAILURE_REASONS = {"none", "implementation", "decision", "provider", "unavailable",
                   "environment", "permissions", "input", "unknown"}


def shape(data):
    return {key: choice(data[key], allowed, key) for key, allowed in SHAPE_FIELDS.items()
            if data.get(key) is not None}


def normalize(data):
    record = {**profile(data), **shape(data)}
    workers = []
    for worker in data.get("workers", []):
        count = worker.get("count")
        if type(count) is not int or count <= 0:
            raise ValueError("Invalid worker count")
        workers.append({"model": choice(worker.get("model"), MODELS, "worker model"),
                        "effort": choice(worker.get("effort"), EFFORTS, "worker effort"),
                        "count": count})
    billing = []
    for cost in data.get("billing", []):
        unit = cost.get("unit")
        if not isinstance(unit, str) or not re.fullmatch(r"[a-z0-9_]{1,40}", unit):
            raise ValueError("Invalid billing unit")
        amount = number(cost.get("amount"), "billing amount")
        if amount is None:
            raise ValueError("Omit unknown billing amounts")
        billing.append({"unit": unit, "amount": amount,
                        "kind": choice(cost.get("kind"), {"actual", "estimate"}, "billing kind")})
    rework_count = number(data.get("rework_count"), "rework_count")
    if rework_count is not None and type(rework_count) is not int:
        raise ValueError("Invalid rework_count")
    if len({(cost["unit"], cost["kind"]) for cost in billing}) != len(billing):
        raise ValueError("Duplicate billing unit and kind")
    record.update({
        "objective": choice(data.get("objective"), OBJECTIVES, "objective"),
        "route": choice(data.get("route"), {"direct", "single", "parallel", "expert_execute"}, "route"),
        "workers": sorted(workers, key=lambda item: (item["model"], item["effort"])),
        "worker_models_status": choice(data.get("worker_models_status", "confirmed"),
                                       {"confirmed", "requested"}, "worker model evidence"),
        "duration_seconds": number(data.get("duration_seconds"), "duration_seconds"),
        "quality": choice(data.get("quality"), {"passed", "failed", "partial", "unknown"}, "quality"),
        "rework_count": rework_count,
        "billing": billing,
    })
    record["route_source"] = choice(data.get("route_source", "unknown"), ROUTE_SOURCES, "route_source")
    record["fallback_reason"] = choice(data.get("fallback_reason", "unknown"), FAILURE_REASONS, "fallback_reason")
    for key in ("first_dispatch_seconds", "integration_seconds", "main_implementation_share"):
        value = number(data.get(key), key)
        if value is not None:
            if key == "main_implementation_share" and value > 1:
                raise ValueError("Invalid main_implementation_share")
            record[key] = value
    observations = []
    for item in data.get("observations", []):
        observation = {
            "model": choice(item.get("model"), MODELS, "observation model"),
            "effort": choice(item.get("effort"), EFFORTS, "observation effort"),
            "task_type": choice(item.get("task_type"), TASK_TYPES, "observation task_type"),
            "quality": choice(item.get("quality"), {"passed", "failed", "partial", "unknown"}, "observation quality"),
            "failure_reason": choice(item.get("failure_reason", "unknown"), FAILURE_REASONS, "observation failure_reason"),
        }
        for key in ("duration_seconds", "rework_count", "tool_successes", "tool_failures", "escalations"):
            value = number(item.get(key), key)
            if value is not None:
                if key != "duration_seconds" and type(value) is not int:
                    raise ValueError(f"Invalid {key}")
                observation[key] = value
        first_pass = item.get("first_pass")
        if first_pass is not None:
            if type(first_pass) is not bool:
                raise ValueError("Invalid first_pass")
            observation["first_pass"] = first_pass
        observations.append(observation)
    record["observations"] = observations
    return record


def save(workspace, data):
    record = normalize(data)
    record_id = str(UUID(data["record_id"])) if data.get("record_id") else str(uuid4())
    folder = workspace / date.today().isoformat() / f"{record['platform']}-native-orchestrator-history"
    folder.mkdir(parents=True, exist_ok=True)
    destination = folder / f"{record_id}.json"
    # Store one record per file and publish it atomically. The same ID is safe to retry.
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=folder, delete=False) as temp:
        temporary = Path(temp.name)
        json.dump(record, temp, ensure_ascii=False, indent=2)
        temp.write("\n")
    try:
        temporary.replace(destination)
    finally:
        temporary.unlink(missing_ok=True)
    return {"record_id": record_id, "file": str(destination)}


def match_tier(record, selection, requested_shape):
    if record["platform"] != selection["platform"]:
        return None
    if any(record.get(key) is not None and record[key] != value
           for key, value in requested_shape.items()):
        return None
    same_task = record["task_type"] == selection["task_type"]
    same_difficulty = record["complexity"] == selection["complexity"]
    if same_task and same_difficulty and record["main_model"] == selection["main_model"]:
        return 1 if record["main_effort"] == selection["main_effort"] else 2
    shared_structure = (len(requested_shape) >= 2 and
                        all(record.get(k) == v for k, v in requested_shape.items()))
    if same_difficulty and (same_task or shared_structure):
        return 3
    return None


def summarize(workspace, data):
    selection, requested_shape = profile(data), shape(data)
    pattern = f"????-??-??/{selection['platform']}-native-orchestrator-history/*.json"
    files = sorted(workspace.glob(pattern), key=lambda path: path.stat().st_mtime, reverse=True)[:100]
    groups, observations = defaultdict(list), defaultdict(list)
    for path in files:
        try:
            record = normalize(json.loads(path.read_text(encoding="utf-8")))
        except (OSError, ValueError, TypeError, KeyError, AttributeError):
            continue
        if record["platform"] == selection["platform"]:
            for item in record["observations"]:
                observations[(item["model"], item["effort"], item["task_type"])].append(item)
        tier = match_tier(record, selection, requested_shape)
        if tier is None:
            continue
        workers = tuple((w["model"], w["effort"], w["count"]) for w in record["workers"])
        groups[(tier, record["task_type"], record["main_model"], record["main_effort"],
                record["route"], workers, record["worker_models_status"],
                record["route_source"], tuple(sorted(shape(record).items())))].append(record)
    summaries = []
    for key, records in groups.items():
        tier, task_type, model, effort, route, workers, model_status, source, structure = key
        passed = [record for record in records if record["quality"] == "passed"]
        durations = [record["duration_seconds"] for record in passed if record["duration_seconds"] is not None]
        reworks = [record["rework_count"] for record in records if record["rework_count"] is not None]
        costs = defaultdict(list)
        for record in passed:
            for cost in record["billing"]:
                costs[(cost["unit"], cost["kind"])].append(cost["amount"])
        row = {"match_tier": tier, "task_type": task_type, "main_model": model, "main_effort": effort,
               "shape": dict(structure), "route": route, "workers": list(workers),
               "worker_models_status": model_status, "route_source": source,
               "samples": len(records), "passed": len(passed),
               "failed": sum(r["quality"] == "failed" for r in records),
               "partial_or_unknown": sum(r["quality"] in ("partial", "unknown") for r in records),
               "objectives": sorted({r["objective"] for r in records}),
               "median_passed_seconds": median(durations) if durations else None,
               "median_rework_count": median(reworks) if reworks else None,
               "fallback_reasons": dict(Counter(r["fallback_reason"] for r in records)),
               "billing": [{"unit": unit, "kind": kind, "median": median(values),
                            "samples": len(values)} for (unit, kind), values in sorted(costs.items())]}
        for field in ("first_dispatch_seconds", "integration_seconds", "main_implementation_share"):
            values = [r[field] for r in passed if field in r]
            if values:
                row["median_" + field] = median(values)
        summaries.append(row)
    profiles = []
    for (model, effort, task_type), items in observations.items():
        available = [r for r in items if r["failure_reason"] not in
                     {"provider", "unavailable", "environment", "permissions", "input"}]
        evaluated = [r for r in available if r["quality"] != "unknown"]
        first = [r["first_pass"] for r in available if "first_pass" in r]
        result = {"model": model, "effort": effort, "task_type": task_type,
                  "observations": len(items), "evaluated": len(evaluated),
                  "passed": sum(r["quality"] == "passed" for r in evaluated),
                  "first_pass_count": sum(first), "first_pass_samples": len(first),
                  "unknown_quality": len(available) - len(evaluated),
                  "provider_or_environment_failures": len(items) - len(available)}
        for field in ("duration_seconds", "rework_count", "escalations"):
            values = [r[field] for r in available if field in r]
            if values:
                result["median_" + field] = median(values)
        tools = [r for r in items if "tool_successes" in r and "tool_failures" in r]
        if tools:
            result["tool_successes"] = sum(r["tool_successes"] for r in tools)
            result["tool_failures"] = sum(r["tool_failures"] for r in tools)
        profiles.append(result)
    candidates = []
    for tier in (1, 2, 3):
        tier_rows = sorted((r for r in summaries if r["match_tier"] == tier),
                           key=lambda r: (r["passed"] > 0, r["samples"], r["passed"]), reverse=True)
        limit = 6 if tier == 1 else 3
        selected = tier_rows[:limit]
        direct = next((r for r in tier_rows if r["route"] == "direct" and r["passed"]), None)
        if direct is not None and direct not in selected:
            selected[-1] = direct
        candidates.extend(selected)
    return {"matched_samples": sum(len(records) for records in groups.values()),
            "candidates": candidates,
            "model_profiles": sorted(profiles, key=lambda row: row["observations"], reverse=True)[:12]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("record", "lookup"))
    parser.add_argument("workspace", type=Path)
    args = parser.parse_args()
    try:
        data = json.load(sys.stdin)
        workspace = args.workspace.resolve(strict=True)
        if not workspace.is_dir():
            raise ValueError("Workspace must be a directory")
        result = save(workspace, data) if args.action == "record" else summarize(workspace, data)
        print(json.dumps(result, ensure_ascii=False, separators=(",", ":")))
    except (OSError, ValueError, TypeError, KeyError) as error:
        parser.exit(2, f"Experience unavailable: {error}\n")


if __name__ == "__main__":
    main()
