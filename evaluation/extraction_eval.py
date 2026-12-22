"""Evaluate development receipt extractions, with fixture answers isolated.

Run from the repository root:
    python -m evaluation.extraction_eval --archive path/to/TravelRescue_AI_Data.zip
"""

from __future__ import annotations

import argparse
import json
import time
from pathlib import Path
from zipfile import ZipFile

from backend.extraction import FIELDS, ExtractionError, extract_pdf
from backend.llm import model_config


def _read_jsonl(archive: ZipFile, name: str) -> list[dict]:
    return [
        json.loads(line) for line in archive.read(name).splitlines() if line.strip()
    ]


def collect_predictions(
    archive: ZipFile, split: str, live: bool, delay_seconds: float = 0
) -> dict:
    """Collect model/parser outputs before reading any answers for scoring."""
    if split not in ("train", "validation"):
        raise ValueError("Evaluation is limited to development and validation splits.")
    predictions = {}
    for index, case in enumerate(_read_jsonl(archive, f"{split}/inputs.jsonl")):
        if live and index and delay_seconds > 0:
            time.sleep(delay_seconds)
        case_id = case["case_id"]
        try:
            predictions[case_id] = extract_pdf(
                archive.read(f"{split}/{case['document']}"), live=live
            )
        except ExtractionError as exc:
            predictions[case_id] = {
                "bookings": [],
                "mode": "error",
                "questions": [str(exc)],
                "warnings": [],
            }
    return predictions


def score_predictions(predictions: dict, answers: list[dict]) -> dict:
    total_fields = 0
    correct_fields = 0
    fully_correct = 0
    cases = []
    for answer in answers:
        case_id = answer["case_id"]
        prediction = predictions.get(case_id, {})
        fields = 0
        mismatches = []
        unused = list(prediction.get("bookings", []))
        for target in answer["bookings"]:
            # Match each booking once by ID, then by kind to count wrong IDs
            # independently of other correctly extracted fields.
            booking = next(
                (item for item in unused if item.get("id") == target["id"]), None
            )
            if booking is None:
                booking = next(
                    (item for item in unused if item.get("kind") == target["kind"]),
                    None,
                )
            if booking is not None:
                unused.remove(booking)
            for field in FIELDS:
                total_fields += 1
                if booking is not None and booking.get(field) == target[field]:
                    fields += 1
                    correct_fields += 1
                else:
                    mismatches.append(
                        {"expected_booking_id": target["id"], "field": field}
                    )
        mode = prediction.get("mode", "missing")
        questions = prediction.get("questions", [])
        if not mismatches and not unused and not questions:
            fully_correct += 1
        cases.append(
            {
                "case_id": case_id,
                "extraction_mode": mode,
                "fields_matched": fields,
                "fields_expected": len(answer["bookings"]) * len(FIELDS),
                "mismatches": mismatches,
                "unexpected_booking_count": len(unused),
                "questions": questions,
                "warnings": prediction.get("warnings", []),
                "model_metadata": prediction.get("model_metadata", {}),
            }
        )
    mode_counts: dict[str, int] = {}
    mode_scores: dict[str, dict] = {}
    provider_counts: dict[str, int] = {}
    for case in cases:
        mode = case["extraction_mode"]
        provider = case.get("model_metadata", {}).get("provider", mode)
        provider_counts[provider] = provider_counts.get(provider, 0) + 1
        mode_counts[mode] = mode_counts.get(mode, 0) + 1
        bucket = mode_scores.setdefault(
            mode, {"fields_matched": 0, "fields_expected": 0}
        )
        bucket["fields_matched"] += case["fields_matched"]
        bucket["fields_expected"] += case["fields_expected"]
    return {
        "fields_matched": correct_fields,
        "fields_expected": total_fields,
        "accuracy": correct_fields / total_fields if total_fields else None,
        "fully_correct_and_no_questions": fully_correct,
        "cases": len(cases),
        "mode_counts": mode_counts,
        "mode_scores": mode_scores,
        "provider_counts": provider_counts,
        "case_results": cases,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", required=True, type=Path)
    parser.add_argument(
        "--split", choices=["train", "validation", "both"], default="both"
    )
    parser.add_argument("--mode", choices=["offline", "live"], default="offline")
    parser.add_argument("--delay-seconds", type=float, default=0)
    parser.add_argument(
        "--output", type=Path, help="Optional JSON summary destination."
    )
    args = parser.parse_args()
    splits = ["train", "validation"] if args.split == "both" else [args.split]
    with ZipFile(args.archive) as archive:
        predictions = {
            split: collect_predictions(
                archive, split, args.mode == "live", args.delay_seconds
            )
            for split in splits
        }
        results = {
            split: score_predictions(
                predictions[split], _read_jsonl(archive, f"{split}/answers.jsonl")
            )
            for split in splits
        }
    report = {
        "requested_mode": args.mode,
        "primary_provider": model_config().provider if args.mode == "live" else None,
        "splits": results,
        "note": "Development fixtures only. Live fallback is counted separately from model extraction.",
    }
    if args.output:
        args.output.write_text(
            json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8"
        )
    for split, result in results.items():
        print(
            f"{split}: {result['fields_matched']}/{result['fields_expected']} exact fields"
            f" across {result['cases']} cases, mode counts {result['mode_counts']}"
        )
    if args.mode == "live" and any(
        result["provider_counts"].get(report["primary_provider"], 0) != result["cases"]
        for result in results.values()
    ):
        print("Live evaluation incomplete: one or more cases used fallback or failed.")
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
