#!/usr/bin/env python3
"""Lightweight TravelEval-like evaluator for complete itinerary quality.

This runner is intentionally a sidecar approximation. It borrows TravelEval's
six-dimension framing, but it does not use the official sandbox, Gaode API, or
China-city POI database. Use it to compare project outputs with a direct LLM
baseline on the same local case files.
"""

from __future__ import annotations

import argparse
import json
import math
import re
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parent
DEFAULT_CASE_PATH = ROOT / "results" / "nagoya_no_origin_project_case.json"
DEFAULT_OUTPUT_PATH = ROOT / "results" / "nagoya_no_origin_project_traveleval_like_result.json"
TIME_RANGE_RE = re.compile(r"(?P<start>\d{1,2}:\d{2})\s*[-~－–]\s*(?P<end>\d{1,2}:\d{2})")
DISTANCE_RE = re.compile(r"約\s*(?P<km>\d+(?:\.\d+)?)\s*km")


def load_json(path: Path) -> dict[str, Any]:
    with path.open("r", encoding="utf-8") as fh:
        data = json.load(fh)
    if not isinstance(data, dict):
        raise ValueError(f"Expected JSON object: {path}")
    return data


def dump_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as fh:
        json.dump(payload, fh, ensure_ascii=False, indent=2)
        fh.write("\n")


def clamp(value: float, low: float = 0.0, high: float = 1.0) -> float:
    return max(low, min(high, value))


def avg(values: list[float]) -> float:
    clean = [float(value) for value in values if value is not None and not math.isnan(float(value))]
    return round(sum(clean) / len(clean), 4) if clean else 0.0


def metric(score: float, **details: Any) -> dict[str, Any]:
    return {"score": round(clamp(score), 4), **details}


def normalized_text(value: Any) -> str:
    return re.sub(r"\s+", "", json.dumps(value, ensure_ascii=False, sort_keys=True))


def plan_text(plan: dict[str, Any]) -> str:
    return normalized_text(plan)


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


def day_lines(day: dict[str, Any]) -> list[str]:
    lines = []
    title = str(day.get("title") or "").strip()
    if title:
        lines.append(title)
    content = str(day.get("content") or "")
    for raw in content.splitlines():
        line = raw.strip(" \t•-")
        if line:
            lines.append(line)
    return lines


def all_activity_lines(plan: dict[str, Any]) -> list[tuple[int, str]]:
    out: list[tuple[int, str]] = []
    for day_num, day in sorted(day_map(plan).items()):
        for line in day_lines(day):
            out.append((day_num, line))
    return out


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


def extract_intervals(plan: dict[str, Any]) -> dict[int, list[tuple[int, int, str]]]:
    intervals: dict[int, list[tuple[int, int, str]]] = {}
    for day_num, day in sorted(day_map(plan).items()):
        day_intervals: list[tuple[int, int, str]] = []
        content = str(day.get("content") or "")
        for match in TIME_RANGE_RE.finditer(content):
            start = parse_minutes(match.group("start"))
            end = parse_minutes(match.group("end"))
            if start is not None and end is not None:
                day_intervals.append((start, end, match.group(0)))
        intervals[day_num] = sorted(day_intervals)
    return intervals


def schedule_validity(plan: dict[str, Any]) -> dict[str, Any]:
    problems: list[dict[str, Any]] = []
    checked = 0
    for day_num, intervals in extract_intervals(plan).items():
        checked += len(intervals)
        for start, end, label in intervals:
            if end <= start:
                problems.append({"day": day_num, "type": "non_positive_duration", "value": label})
        for previous, current in zip(intervals, intervals[1:]):
            if current[0] < previous[1]:
                problems.append({"day": day_num, "type": "overlap", "previous": previous[2], "current": current[2]})
    if checked == 0:
        return metric(0.0, checked_blocks=0, problems=["no_time_ranges_found"])
    return metric(1.0 - len(problems) / checked, checked_blocks=checked, problems=problems)


def term_coverage(text: str, terms: list[str]) -> dict[str, Any]:
    clean_terms = [term for term in terms if term]
    if not clean_terms:
        return metric(1.0, missing=[])
    missing = [term for term in clean_terms if term not in text]
    return metric((len(clean_terms) - len(missing)) / len(clean_terms), missing=missing)


def forbidden_term_score(plan: dict[str, Any], case: dict[str, Any]) -> dict[str, Any]:
    terms = case.get("forbidden_itinerary_terms") or []
    allowed_context = case.get("allowed_forbidden_context_terms") or []
    if not terms:
        return metric(1.0, violations=[])

    violations: list[dict[str, Any]] = []
    for day_num, line in all_activity_lines(plan):
        if any(allowed in line for allowed in allowed_context):
            continue
        for term in terms:
            if term in line:
                violations.append({"day": day_num, "term": term, "line": line})
    return metric(1.0 - len(violations) / len(terms), violations=violations)


def route_distance_realism(plan: dict[str, Any]) -> dict[str, Any]:
    extreme_legs: list[dict[str, Any]] = []
    observed = 0
    for day_num, day in sorted(day_map(plan).items()):
        leg_text = str(day.get("leg_distances") or "")
        for match in DISTANCE_RE.finditer(leg_text):
            observed += 1
            km = float(match.group("km"))
            if km > 80:
                extreme_legs.append({"day": day_num, "km": km})
    if observed == 0:
        return metric(1.0, observed_legs=0, extreme_legs=[], note="no_explicit_leg_distances")
    return metric(1.0 - len(extreme_legs) / observed, observed_legs=observed, extreme_legs=extreme_legs)


def top_level_presence(plan: dict[str, Any], fields: list[str]) -> dict[str, Any]:
    missing = [field for field in fields if plan.get(field) in (None, "", [], {})]
    return metric((len(fields) - len(missing)) / len(fields), missing=missing)


def budget_compliance(plan: dict[str, Any], case: dict[str, Any]) -> dict[str, Any]:
    budget = case.get("budget")
    total = plan.get("total_cost")
    if not isinstance(total, (int, float)):
        return metric(0.0, total_cost=total, budget=budget, within_budget=False)
    if not isinstance(budget, (int, float)) or budget <= 0:
        return metric(1.0, total_cost=total, budget=budget, within_budget=None)
    return metric(1.0 if float(total) <= float(budget) else 0.0, total_cost=total, budget=budget, within_budget=float(total) <= float(budget))


def day_count_compliance(plan: dict[str, Any], case: dict[str, Any]) -> dict[str, Any]:
    expected = int(case.get("expected_days") or 0)
    actual = len(day_map(plan))
    if not expected:
        return metric(1.0, expected_days=expected, actual_days=actual)
    return metric(min(actual / expected, 1.0) if expected else 1.0, expected_days=expected, actual_days=actual)


def numeric_values(value: Any) -> list[float]:
    out: list[float] = []
    if isinstance(value, bool):
        return out
    if isinstance(value, (int, float)):
        out.append(float(value))
    elif isinstance(value, dict):
        for inner in value.values():
            out.extend(numeric_values(inner))
    elif isinstance(value, list):
        for inner in value:
            out.extend(numeric_values(inner))
    return out


def cost_evidence_score(plan: dict[str, Any]) -> dict[str, Any]:
    total = plan.get("total_cost")
    has_total = isinstance(total, (int, float))
    evidence_sources: list[str] = []
    inferred = 0.0

    breakdown = plan.get("cost_breakdown")
    if isinstance(breakdown, dict):
        values = {key: value for key, value in breakdown.items() if isinstance(value, (int, float)) and key != "total"}
        if values:
            inferred += sum(float(value) for value in values.values())
            evidence_sources.append("cost_breakdown")
    elif isinstance(breakdown, str):
        values = [float(item) for item in re.findall(r"\d+(?:\.\d+)?", breakdown)]
        if values:
            inferred += max(values)
            evidence_sources.append("cost_breakdown_text")

    flight = plan.get("flight")
    if isinstance(flight, dict) and "cost_breakdown" not in evidence_sources and "cost_breakdown_text" not in evidence_sources:
        price = flight.get("price")
        if isinstance(price, (int, float)):
            inferred += float(price)
            evidence_sources.append("flight_price")
        return_flight = flight.get("return_flight")
        if isinstance(return_flight, dict) and isinstance(return_flight.get("price"), (int, float)):
            inferred += float(return_flight["price"])
            evidence_sources.append("return_flight_price")

    hotel = plan.get("hotel")
    if isinstance(hotel, dict):
        if isinstance(hotel.get("total_cost"), (int, float)):
            inferred += float(hotel["total_cost"])
            evidence_sources.append("hotel_total_cost")
        elif isinstance(hotel.get("price"), (int, float)):
            nights = hotel.get("nights") if isinstance(hotel.get("nights"), (int, float)) else 1
            inferred += float(hotel["price"]) * float(nights)
            evidence_sources.append("hotel_price")

    if not has_total:
        return metric(0.0, evidence_sources=evidence_sources, inferred_cost=inferred, total_cost=total)
    if not evidence_sources:
        return metric(0.5, evidence_sources=[], inferred_cost=None, total_cost=total, note="total_without_breakdown")
    if inferred <= 0:
        return metric(0.5, evidence_sources=evidence_sources, inferred_cost=inferred, total_cost=total)

    relative_gap = abs(float(total) - inferred) / max(float(total), inferred, 1.0)
    return metric(1.0 - relative_gap, evidence_sources=evidence_sources, inferred_cost=round(inferred, 2), total_cost=total, relative_gap=round(relative_gap, 4))


def time_utilization(plan: dict[str, Any]) -> dict[str, Any]:
    per_day: dict[int, dict[str, float]] = {}
    scores: list[float] = []
    for day_num, intervals in extract_intervals(plan).items():
        if not intervals:
            continue
        active = sum(max(0, end - start) for start, end, _ in intervals)
        span = max(end for _, end, _ in intervals) - min(start for start, _, _ in intervals)
        utilization = active / span if span > 0 else 0.0
        score = clamp(1.0 - abs(utilization - 0.7) / 0.7)
        per_day[day_num] = {"active_minutes": active, "span_minutes": span, "utilization": round(utilization, 4), "score": round(score, 4)}
        scores.append(score)
    return metric(avg(scores), per_day=per_day)


def pace_alignment(plan: dict[str, Any]) -> dict[str, Any]:
    per_day: dict[int, dict[str, Any]] = {}
    scores: list[float] = []
    for day_num, day in sorted(day_map(plan).items()):
        count = len([line for line in day_lines(day) if TIME_RANGE_RE.search(line)])
        if count == 0:
            count = max(0, len(day_lines(day)) - 1)
        if 2 <= count <= 4:
            score = 1.0
        elif count == 1 or count == 5:
            score = 0.75
        elif count == 6:
            score = 0.5
        else:
            score = 0.25 if count > 0 else 0.0
        per_day[day_num] = {"activity_count": count, "score": score}
        scores.append(score)
    return metric(avg(scores), per_day=per_day)


def terms_from_query(case: dict[str, Any]) -> dict[str, list[str]]:
    query = case.get("travel_eval_like_query") or {}
    attractions = ((query.get("attractions") or {}).get("preferences") or [])
    diet = ((query.get("diet") or {}).get("preferences") or [])
    accommodations = ((query.get("accommodations") or {}).get("preferences") or [])
    return {
        "attraction_terms": [str(term) for term in attractions],
        "diet_terms": [str(term) for term in diet],
        "accommodation_terms": [str(term) for term in accommodations],
    }


def activity_diversity(plan: dict[str, Any]) -> dict[str, Any]:
    categories = {
        "food": ["飯", "豬排", "鰻", "餐", "晚餐", "午餐", "美食"],
        "culture": ["城", "博物館", "美術館", "科學館", "紀念館", "神宮"],
        "shopping": ["購物", "商店", "商店街", "PARCO", "伴手禮"],
        "anime": ["吉卜力", "動漫", "橡子"],
        "transport": ["機場", "車站", "移動", "抵達", "回程"],
        "leisure": ["自由活動", "散步", "夜景", "觀景"],
    }
    found: set[str] = set()
    for _, line in all_activity_lines(plan):
        for category, markers in categories.items():
            if any(marker in line for marker in markers):
                found.add(category)
    return metric(min(len(found) / 4, 1.0), categories=sorted(found), target_categories=4)


def dimension_score(metrics: dict[str, dict[str, Any]]) -> dict[str, Any]:
    return {"score": avg([float(item.get("score", 0.0)) for item in metrics.values()]), "metrics": metrics}


def evaluate_full_plan(case: dict[str, Any], plan: dict[str, Any], stage: str) -> dict[str, Any]:
    text = plan_text(plan)
    query_terms = terms_from_query(case)
    target_city = ((case.get("travel_eval_like_query") or {}).get("target_city") or "").strip()
    required_terms = list(case.get("required_initial_terms") or [])
    if stage == "revised":
        required_terms += list(case.get("required_revision_terms") or [])

    stage_required = term_coverage(text, required_terms)
    city_score = forbidden_term_score(plan, case)
    schedule = schedule_validity(plan)
    route_score = route_distance_realism(plan)

    schema_fields = ["date_range", "total_cost", "itinerary"]
    if query_terms["accommodation_terms"]:
        schema_fields.append("hotel")

    accuracy = dimension_score(
        {
            "schedule_validity": schedule,
            "city_factuality_proxy": city_score,
            "cost_accounting_consistency": cost_evidence_score(plan),
            "route_distance_realism": route_score,
        }
    )

    compliance = dimension_score(
        {
            "budget_compliance": budget_compliance(plan, case),
            "day_count_compliance": day_count_compliance(plan, case),
            "schema_completeness": top_level_presence(plan, schema_fields),
            "required_request_coverage": stage_required,
            "accommodation_preference": term_coverage(text, query_terms["accommodation_terms"]),
        }
    )

    temporality = dimension_score(
        {
            "schedule_validity": schedule,
            "daily_time_utilization": time_utilization(plan),
            "pace_alignment": pace_alignment(plan),
        }
    )

    spatiality = dimension_score(
        {
            "destination_consistency": city_score,
            "route_distance_realism": route_score,
            "destination_anchor_presence": term_coverage(text, [target_city] if target_city else []),
            "station_or_lodging_anchor": term_coverage(text, ["名古屋站"] if target_city == "名古屋" else []),
        }
    )

    coverage_terms = list(dict.fromkeys(required_terms + query_terms["attraction_terms"] + query_terms["diet_terms"]))
    coverage = term_coverage(text, coverage_terms)
    budget = case.get("budget")
    total = plan.get("total_cost")
    spend_ratio = float(total) / float(budget) if isinstance(total, (int, float)) and isinstance(budget, (int, float)) and budget > 0 else 1.0
    budget_efficiency = metric(clamp(float(coverage["score"]) / max(spend_ratio, 0.25)), coverage_score=coverage["score"], spend_ratio=round(spend_ratio, 4))

    economy = dimension_score(
        {
            "budget_compliance": budget_compliance(plan, case),
            "cost_evidence": cost_evidence_score(plan),
            "budget_efficiency_proxy": budget_efficiency,
            "lodging_cost_presence": top_level_presence(plan, ["hotel"]) if query_terms["accommodation_terms"] else metric(1.0),
        }
    )

    utility = dimension_score(
        {
            "preference_coverage": coverage,
            "diet_coverage": term_coverage(text, query_terms["diet_terms"]),
            "attraction_coverage": term_coverage(text, query_terms["attraction_terms"]),
            "experience_diversity": activity_diversity(plan),
            "density_alignment": pace_alignment(plan),
        }
    )

    dimensions = {
        "accuracy": accuracy,
        "compliance": compliance,
        "temporality": temporality,
        "spatiality": spatiality,
        "economy": economy,
        "utility": utility,
    }
    return {
        "stage": stage,
        "overall": avg([payload["score"] for payload in dimensions.values()]),
        "dimensions": dimensions,
        "note": "TravelEval-like local approximation; not official TravelEval score.",
    }


def evaluate_case(case: dict[str, Any], stages: list[str]) -> dict[str, Any]:
    output = {
        "case_id": case.get("case_id"),
        "original_query": case.get("original_query"),
        "revision_instruction": case.get("revision_instruction"),
        "systems": {},
        "method_note": "Six-dimension full-plan evaluator inspired by TravelEval. It uses local case rules, not the official sandbox.",
    }
    for system_name, payload in (case.get("systems") or {}).items():
        if not isinstance(payload, dict):
            continue
        system_result: dict[str, Any] = {}
        for stage in stages:
            key = "initial_plan" if stage == "initial" else "revised_plan"
            plan = payload.get(key)
            if isinstance(plan, dict):
                system_result[stage] = evaluate_full_plan(case, plan, stage)
        if system_result:
            stage_scores = [result["overall"] for result in system_result.values()]
            system_result["average_over_stages"] = round(sum(stage_scores) / len(stage_scores), 4)
            output["systems"][system_name] = system_result
    return output


def print_summary(result: dict[str, Any]) -> None:
    print(f"Case: {result.get('case_id')}")
    for system_name, payload in result.get("systems", {}).items():
        stages = []
        for stage in ("initial", "revised"):
            if stage in payload:
                stages.append(f"{stage}={payload[stage]['overall']:.4f}")
        print(f"- {system_name}: avg={payload['average_over_stages']:.4f}, " + ", ".join(stages))


def main() -> int:
    parser = argparse.ArgumentParser(description="Run a lightweight TravelEval-like six-dimension evaluator.")
    parser.add_argument("--case", type=Path, default=DEFAULT_CASE_PATH)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT_PATH)
    parser.add_argument("--stages", choices=["initial", "revised", "both"], default="both")
    args = parser.parse_args()

    case = load_json(args.case)
    stages = ["initial", "revised"] if args.stages == "both" else [args.stages]
    result = evaluate_case(case, stages)
    dump_json(args.output, result)
    print_summary(result)
    print(f"Wrote: {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
