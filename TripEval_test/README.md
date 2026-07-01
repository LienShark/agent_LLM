# TripEval Test Harness

This folder is a sidecar evaluation harness. It does not modify or import the
main travel planner code. The first version runs one offline case so the
evaluation shape is testable without API keys, map providers, or LLM calls.

## What It Measures

The default metrics are inspired by TravelEval's multi-dimensional evaluation,
then extended for this project's stateful revision workflow.

- `travel_quality`: itinerary-level checks such as day coverage, budget fields,
  lodging/flight preservation, and simple schedule sanity.
- `revision_quality`: whether the requested change was made, whether protected
  days stayed stable, and whether top-level trip state stayed consistent.

This is not a full reproduction of TravelEval. It is a safe local prototype for
the thesis evaluation design.

## Two Evaluator Modes

`tripeval_runner.py` focuses on the thesis-specific stateful revision task:

- initial itinerary quality
- whether a revision changes only the requested days
- whether protected days and top-level trip state are preserved
- whether the system returns a proposal-style patch

`traveleval_like_runner.py` focuses on complete-plan quality, closer to
TravelEval's six-dimension framing:

- accuracy
- compliance
- temporality
- spatiality
- economy
- utility

It is still not the official TravelEval benchmark because it does not use the
official China-city sandbox, Gaode Map API, or POI/transport/accommodation
database.

## Run One Offline Case

```bash
python3 TripEval_test/tripeval_runner.py
```

The script reads:

```text
TripEval_test/sample_cases/one_case.json
```

and writes:

```text
TripEval_test/results/one_case_result.json
```

## Run The Nagoya TravelEval-Like Case

```bash
python3 TripEval_test/tripeval_runner.py \
  --case TripEval_test/sample_cases/nagoya_case.json \
  --output TripEval_test/results/nagoya_case_result.json
```

The Nagoya case keeps a `travel_eval_like_query` object that mirrors the
TravelEval query fields (`uid`, `tag`, `start_city`, `target_city`, `days`,
`budget`, preferences, constraints, and natural-language prompt), while the
`systems` section stores the outputs being evaluated.

## How To Use With Real Outputs Later

Replace the `systems` section in `sample_cases/one_case.json` with actual
outputs from:

- this project: `/api/plan` followed by `/api/trip_adjust`
- baseline LLM: current plan plus the same revision instruction

Keep the same top-level fields:

- `initial_plan`
- `revised_plan`
- `revision_proposal` if available

The evaluator accepts either direct revised plans or proposal-style outputs.

## Run Live Baselines

These scripts load `.env` and call real services. They write outputs under
`TripEval_test/results/`.

Project planner + revision workflow:

```bash
.venv/bin/python TripEval_test/run_project_case.py \
  --case TripEval_test/sample_cases/nagoya_case.json \
  --output-case TripEval_test/results/nagoya_project_case.json \
  --output-result TripEval_test/results/nagoya_project_result.json
```

Direct LLM baseline:

```bash
.venv/bin/python TripEval_test/run_llm_baseline_case.py \
  --case TripEval_test/sample_cases/nagoya_case.json \
  --output-case TripEval_test/results/nagoya_llm_baseline_case.json \
  --output-result TripEval_test/results/nagoya_llm_baseline_result.json
```

## Run The Lightweight TravelEval-Like Scorer

Project output:

```bash
.venv/bin/python TripEval_test/traveleval_like_runner.py \
  --case TripEval_test/results/nagoya_no_origin_project_case.json \
  --output TripEval_test/results/nagoya_no_origin_project_traveleval_like_result.json \
  --stages both
```

Direct LLM output:

```bash
.venv/bin/python TripEval_test/traveleval_like_runner.py \
  --case TripEval_test/results/nagoya_no_origin_llm_baseline_case.json \
  --output TripEval_test/results/nagoya_no_origin_llm_traveleval_like_result.json \
  --stages both
```
