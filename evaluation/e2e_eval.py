"""End-to-end evaluation on development data; held-out cases stay isolated."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from zipfile import ZipFile

from pydantic import ValidationError

from backend.domain import RecoveryRequest, recover
from backend.llm import model_config
from evaluation.extraction_eval import (
    _read_jsonl,
    collect_predictions,
    score_predictions,
)


def compare_decision(actual: dict, expected: dict) -> list[str]:
    if not actual:
        return ["no valid recovery result"]
    mismatches = []
    for key in ("state", "policy_check", "potential_refund_inr", "rank"):
        if actual.get(key) != expected.get(key):
            mismatches.append(key)
    fields = ("id", "cash_inr", "arr", "hotel_contact", "activity_at_risk")
    actual_options = {
        item["id"]: {field: item.get(field) for field in fields}
        for item in actual.get("viable", [])
    }
    expected_options = {
        item["id"]: {field: item.get(field) for field in fields}
        for item in expected.get("viable", [])
    }
    if actual_options != expected_options:
        mismatches.append("viable_options")
    return mismatches


def collect_decisions(archive: ZipFile, split: str, extracted: dict) -> dict:
    predictions = {}
    for case in _read_jsonl(archive, f"{split}/inputs.jsonl"):
        case_id = case["case_id"]
        documents = extracted[case_id]
        try:
            if documents["questions"]:
                raise ValueError("Unresolved extraction questions")
            request = RecoveryRequest.model_validate(
                {"case": case, "bookings": documents["bookings"]}
            )
            predictions[case_id] = {"result": recover(request)}
        except (ValueError, ValidationError) as exc:
            predictions[case_id] = {"error": str(exc)}
    return predictions


def evaluate(
    archive: ZipFile, splits: list[str], live: bool, delay_seconds: float = 0
) -> dict:
    # Complete all predictions first. Reference files are read in the evaluation
    # process only, after extraction and decision generation have finished.
    extractions = {
        split: collect_predictions(archive, split, live, delay_seconds)
        for split in splits
    }
    decisions = {
        split: collect_decisions(archive, split, extractions[split]) for split in splits
    }
    reports = {}
    for split in splits:
        answers = _read_jsonl(archive, f"{split}/answers.jsonl")
        extraction_report = score_predictions(extractions[split], answers)
        cases = []
        for expected in answers:
            case_id = expected["case_id"]
            prediction = decisions[split].get(case_id, {})
            mismatches = compare_decision(prediction.get("result", {}), expected)
            cases.append(
                {
                    "case_id": case_id,
                    "extraction_mode": extractions[split][case_id]["mode"],
                    "mismatches": mismatches,
                    "error": prediction.get("error"),
                }
            )
        reports[split] = {
            "extraction": extraction_report,
            "decision_cases_passed": sum(not case["mismatches"] for case in cases),
            "decision_cases_total": len(cases),
            "case_results": cases,
        }
    return {
        "requested_mode": "live" if live else "offline",
        "primary_provider": model_config().provider if live else None,
        "splits": reports,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, required=True)
    parser.add_argument(
        "--split", choices=["train", "validation", "both"], default="both"
    )
    parser.add_argument("--mode", choices=["offline", "live"], default="offline")
    parser.add_argument("--delay-seconds", type=float, default=0)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    splits = ["train", "validation"] if args.split == "both" else [args.split]
    with ZipFile(args.archive) as archive:
        report = evaluate(archive, splits, args.mode == "live", args.delay_seconds)
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(
            json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
        )
    passed = True
    for split, result in report["splits"].items():
        extraction = result["extraction"]
        print(
            f"{split}: {extraction['fields_matched']}/{extraction['fields_expected']} exact extraction fields; "
            f"{result['decision_cases_passed']}/{result['decision_cases_total']} exact decisions; "
            f"mode counts {extraction['mode_counts']}"
        )
        passed &= result["decision_cases_passed"] == result["decision_cases_total"]
        passed &= extraction["fields_matched"] == extraction["fields_expected"]
        if args.mode == "live":
            passed &= (
                extraction["provider_counts"].get(report["primary_provider"], 0)
                == extraction["cases"]
            )
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
