#!/usr/bin/env python3
"""Offline TravelEval-style smoke runner for one stateful revision case.

This module intentionally uses only the Python standard library and does not
import the main travel planner package. It is safe to run without API keys.
"""

from __future__ import annotations

import argparse
import copy
import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parent
DEFAULT_CASE_PATH = ROOT / "sample_cases" / "one_case.json"
DEFAULT_OUTPUT_PATH = ROOT / "results" / "one_case_result.json"
TIME_RANGE_RE = re.compile(r"(?P<start>\d{1,2}:\d{2})\s*[-~－–]\s*(?P<end>\d{1,2}:\d{2})")


@dataclass(frozen=True)
class MetricResult:
    score: float
    details: dict[str, Any]


def load_json(path: Path) -> dict[str, Any]:
    with path.open("r", encoding="utf-8") as fh:
        data = json.load(fh)
    if not isinstance(data, dict):
        raise ValueError(f"Expected object JSON: {path}")
    return data


def dump_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as fh:
        json.dump(payload, fh, ensure_ascii=False, indent=2)
        fh.write("\n")


def normalized_text(value: Any) -> str:
    return re.sub(r"\s+", "", json.dumps(value, ensure_ascii=False, sort_keys=True))


def plan_text(plan: dict[str, Any]) -> str:
    return normalized_text(plan.get("itinerary", []))


def day_map(plan: dict[str, Any]) -> dict[int, dict[str, Any]]:
    out: dict[int, dict[str, Any]] = {}
    for day in plan.get("itinerary") or []:
        if not isinstance(day, dict):
            continue
        try:
            out[int(day.get("day"))] = day
        except (TypeError, ValueError):
            continue
    return out


def day_signature(day: dict[str, Any] | None) -> str:
    if not day:
        return ""
    return normalized_text({"title": day.get("title"), "content": day.get("content")})


def changed_days(before: dict[str, Any], after: dict[str, Any]) -> list[int]:
    before_days = day_map(before)
    after_days = day_map(after)
    all_days = sorted(set(before_days) | set(after_days))
    return [
        day
        for day in all_days
        if day_signature(before_days.get(day)) != day_signature(after_days.get(day))
    ]


def contains_all_terms(text: str, terms: list[str]) -> tuple[float, list[str]]:
    if not terms:
        return 1.0, []
    missing = [term for term in terms if term not in text]
    return (len(terms) - len(missing)) / len(terms), missing


def contains_no_terms(text: str, terms: list[str]) -> tuple[float, list[str]]:
    if not terms:
        return 1.0, []
    found = [term for term in terms if term in text]
    return (len(terms) - len(found)) / len(terms), found


def itinerary_forbidden_terms(plan: dict[str, Any], case: dict[str, Any]) -> MetricResult:
    terms = case.get("forbidden_itinerary_terms") or []
    if not terms:
        return MetricResult(1.0, {"violations": []})

    allowed_context_terms = case.get("allowed_forbidden_context_terms") or []
    violations: list[dict[str, Any]] = []
    for day_num, day in sorted(day_map(plan).items()):
        title = str(day.get("title") or "")
        content = str(day.get("content") or "")
        for line in [title, *content.splitlines()]:
            clean_line = line.strip()
            if not clean_line:
                continue
            if any(allowed in clean_line for allowed in allowed_context_terms):
                continue
            for term in terms:
                if term in clean_line:
                    violations.append({"day": day_num, "term": term, "line": clean_line})

    score = max(0.0, 1.0 - len(violations) / len(terms))
    return MetricResult(round(score, 4), {"violations": violations})


def parse_minutes(value: str) -> int | None:
    try:
        hour, minute = value.split(":", 1)
        hour_i = int(hour)
        minute_i = int(minute)
    except ValueError:
        return None
    if not (0 <= hour_i <= 23 and 0 <= minute_i <= 59):
        return None
    return hour_i * 60 + minute_i


def schedule_sanity(plan: dict[str, Any]) -> MetricResult:
    problems: list[dict[str, Any]] = []
    checked_blocks = 0

    for day_num, day in sorted(day_map(plan).items()):
        intervals: list[tuple[int, int, str]] = []
        content = str(day.get("content") or "")
        for match in TIME_RANGE_RE.finditer(content):
            start = parse_minutes(match.group("start"))
            end = parse_minutes(match.group("end"))
            label = match.group(0)
            if start is None or end is None:
                problems.append({"day": day_num, "type": "bad_time", "value": label})
                continue
            checked_blocks += 1
            if end <= start:
                problems.append({"day": day_num, "type": "non_positive_duration", "value": label})
            intervals.append((start, end, label))

        intervals.sort()
        for previous, current in zip(intervals, intervals[1:]):
            if current[0] < previous[1]:
                problems.append(
                    {
                        "day": day_num,
                        "type": "overlap",
                        "previous": previous[2],
                        "current": current[2],
                    }
                )

    if checked_blocks == 0:
        return MetricResult(0.0, {"checked_blocks": 0, "problems": ["no_time_ranges_found"]})

    score = max(0.0, 1.0 - len(problems) / max(checked_blocks, 1))
    return MetricResult(round(score, 4), {"checked_blocks": checked_blocks, "problems": problems})


def budget_score(plan: dict[str, Any], budget: float | int | None) -> MetricResult:
    total_cost = plan.get("total_cost")
    has_cost = isinstance(total_cost, (int, float))
    if not has_cost:
        return MetricResult(0.0, {"total_cost": total_cost, "budget": budget, "within_budget": False})
    if not budget:
        return MetricResult(1.0, {"total_cost": total_cost, "budget": budget, "within_budget": None})
    within_budget = float(total_cost) <= float(budget)
    return MetricResult(1.0 if within_budget else 0.0, {"total_cost": total_cost, "budget": budget, "within_budget": within_budget})


def top_level_presence(plan: dict[str, Any], fields: list[str]) -> MetricResult:
    if not fields:
        return MetricResult(1.0, {"missing": []})
    missing = [field for field in fields if plan.get(field) in (None, "", [], {})]
    return MetricResult(round((len(fields) - len(missing)) / len(fields), 4), {"missing": missing})


def evaluate_initial_quality(case: dict[str, Any], initial_plan: dict[str, Any]) -> dict[str, Any]:
    fields = ["date_range", "total_cost", "flight", "hotel", "itinerary"]
    itinerary_days = len(day_map(initial_plan))
    expected_days = int(case.get("expected_days") or 0)
    text = plan_text(initial_plan)

    day_score = 1.0 if not expected_days else min(itinerary_days / expected_days, 1.0)
    term_score, missing_terms = contains_all_terms(text, case.get("required_initial_terms") or [])
    presence = top_level_presence(initial_plan, fields)
    budget = budget_score(initial_plan, case.get("budget"))
    schedule = schedule_sanity(initial_plan)
    city_consistency = itinerary_forbidden_terms(initial_plan, case)

    metrics = {
        "day_coverage": {"score": round(day_score, 4), "expected_days": expected_days, "actual_days": itinerary_days},
        "required_terms": {"score": round(term_score, 4), "missing": missing_terms},
        "top_level_presence": {"score": presence.score, **presence.details},
        "budget": {"score": budget.score, **budget.details},
        "schedule_sanity": {"score": schedule.score, **schedule.details},
        "itinerary_city_consistency": {"score": city_consistency.score, **city_consistency.details},
    }
    overall = average_scores(metrics)
    return {"overall": overall, "metrics": metrics}


def preservation_score(
    initial_plan: dict[str, Any],
    revised_plan: dict[str, Any],
    fields: list[str],
) -> MetricResult:
    if not fields:
        return MetricResult(1.0, {"changed_fields": []})
    changed = [
        field
        for field in fields
        if normalized_text(initial_plan.get(field)) != normalized_text(revised_plan.get(field))
    ]
    return MetricResult(round((len(fields) - len(changed)) / len(fields), 4), {"changed_fields": changed})


def affected_day_score(actual: list[int], expected: list[int]) -> MetricResult:
    actual_set = set(actual)
    expected_set = set(expected)
    false_positive = sorted(actual_set - expected_set)
    missed = sorted(expected_set - actual_set)
    if not actual_set and not expected_set:
        return MetricResult(1.0, {"actual": actual, "expected": expected, "false_positive": [], "missed": []})
    precision = len(actual_set & expected_set) / len(actual_set) if actual_set else 0.0
    recall = len(actual_set & expected_set) / len(expected_set) if expected_set else 1.0
    score = 0.0 if precision + recall == 0 else 2 * precision * recall / (precision + recall)
    return MetricResult(
        round(score, 4),
        {
            "actual": actual,
            "expected": expected,
            "precision": round(precision, 4),
            "recall": round(recall, 4),
            "false_positive": false_positive,
            "missed": missed,
        },
    )


def protected_day_score(
    initial_plan: dict[str, Any],
    revised_plan: dict[str, Any],
    protected_days: list[int],
) -> MetricResult:
    if not protected_days:
        return MetricResult(1.0, {"changed_protected_days": []})
    actual_changes = set(changed_days(initial_plan, revised_plan))
    changed_protected = sorted(day for day in protected_days if day in actual_changes)
    score = (len(protected_days) - len(changed_protected)) / len(protected_days)
    return MetricResult(round(score, 4), {"changed_protected_days": changed_protected})


def proposal_structure_score(proposal: dict[str, Any] | None, expected_changed_days: list[int]) -> MetricResult:
    if not proposal:
        return MetricResult(0.0, {"reason": "missing_revision_proposal"})

    patch_days: list[int] = []
    for patch in proposal.get("day_patches") or []:
        if not isinstance(patch, dict):
            continue
        try:
            patch_days.append(int(patch.get("day")))
        except (TypeError, ValueError):
            continue

    required_keys_ok = bool(proposal.get("requires_confirmation")) and bool(proposal.get("day_patches"))
    affected = proposal.get("affected_days") if isinstance(proposal.get("affected_days"), list) else []
    affected_result = affected_day_score([int(day) for day in affected], expected_changed_days)
    patch_result = affected_day_score(patch_days, expected_changed_days)
    score = average_values([1.0 if required_keys_ok else 0.0, affected_result.score, patch_result.score])
    return MetricResult(
        round(score, 4),
        {
            "requires_confirmation": bool(proposal.get("requires_confirmation")),
            "affected_days": affected,
            "patch_days": patch_days,
            "affected_day_score": affected_result.score,
            "patch_day_score": patch_result.score,
        },
    )


def evaluate_revision_quality(
    case: dict[str, Any],
    initial_plan: dict[str, Any],
    revised_plan: dict[str, Any],
    proposal: dict[str, Any] | None,
) -> dict[str, Any]:
    text = plan_text(revised_plan)
    changed = changed_days(initial_plan, revised_plan)
    required_score, missing_required = contains_all_terms(text, case.get("required_revision_terms") or [])
    forbidden_score, found_forbidden = contains_no_terms(text, case.get("forbidden_revision_terms") or [])
    affected = affected_day_score(changed, [int(day) for day in case.get("expected_changed_days") or []])
    protected = protected_day_score(initial_plan, revised_plan, [int(day) for day in case.get("protected_days") or []])
    preservation = preservation_score(initial_plan, revised_plan, case.get("preserve_top_level_fields") or [])
    proposal_score = proposal_structure_score(proposal, [int(day) for day in case.get("expected_changed_days") or []])
    schedule = schedule_sanity(revised_plan)
    city_consistency = itinerary_forbidden_terms(revised_plan, case)

    metrics = {
        "task_required_terms": {"score": round(required_score, 4), "missing": missing_required},
        "task_forbidden_terms": {"score": round(forbidden_score, 4), "found": found_forbidden},
        "affected_day_control": {"score": affected.score, **affected.details},
        "protected_day_preservation": {"score": protected.score, **protected.details},
        "top_level_state_preservation": {"score": preservation.score, **preservation.details},
        "proposal_structure": {"score": proposal_score.score, **proposal_score.details},
        "schedule_sanity_after_revision": {"score": schedule.score, **schedule.details},
        "itinerary_city_consistency_after_revision": {"score": city_consistency.score, **city_consistency.details},
    }
    overall = average_scores(metrics)
    return {"overall": overall, "metrics": metrics}


def average_values(values: list[float]) -> float:
    clean = [float(value) for value in values]
    if not clean:
        return 0.0
    return sum(clean) / len(clean)


def average_scores(metrics: dict[str, dict[str, Any]]) -> float:
    return round(average_values([float(item.get("score", 0.0)) for item in metrics.values()]), 4)


def evaluate_case(case: dict[str, Any]) -> dict[str, Any]:
    systems = case.get("systems") or {}
    output: dict[str, Any] = {
        "case_id": case.get("case_id"),
        "original_query": case.get("original_query"),
        "revision_instruction": case.get("revision_instruction"),
        "systems": {},
    }

    for system_name, payload in systems.items():
        if not isinstance(payload, dict):
            continue
        initial_plan = copy.deepcopy(payload.get("initial_plan") or {})
        revised_plan = copy.deepcopy(payload.get("revised_plan") or {})
        proposal = payload.get("revision_proposal") if isinstance(payload.get("revision_proposal"), dict) else None

        initial_quality = evaluate_initial_quality(case, initial_plan)
        revision_quality = evaluate_revision_quality(case, initial_plan, revised_plan, proposal)
        output["systems"][system_name] = {
            "initial_quality": initial_quality,
            "revision_quality": revision_quality,
            "combined_score": round((initial_quality["overall"] + revision_quality["overall"]) / 2, 4),
        }

    return output


def print_summary(result: dict[str, Any]) -> None:
    print(f"Case: {result.get('case_id')}")
    for name, payload in result.get("systems", {}).items():
        print(
            f"- {name}: combined={payload['combined_score']:.4f}, "
            f"initial={payload['initial_quality']['overall']:.4f}, "
            f"revision={payload['revision_quality']['overall']:.4f}"
        )


def main() -> int:
    parser = argparse.ArgumentParser(description="Run one offline TripEval-style case.")
    parser.add_argument("--case", type=Path, default=DEFAULT_CASE_PATH)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT_PATH)
    args = parser.parse_args()

    case = load_json(args.case)
    result = evaluate_case(case)
    dump_json(args.output, result)
    print_summary(result)
    print(f"Wrote: {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
