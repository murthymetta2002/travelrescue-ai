"""Evaluate the frozen build on the 12 synthetic held-out cases exactly once.

Run only after validation tuning and the live provider smoke test are complete.
The marker is written before any held-out prediction to prevent accidental reruns.
Predictions are saved before answer keys are opened.
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.metadata
import json
import re
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from zipfile import ZipFile

from backend.extraction import ExtractionError, extract_pdf
from backend.llm import model_config
from evaluation.e2e_eval import collect_decisions, compare_decision
from evaluation.extraction_eval import _read_jsonl, score_predictions

ROOT = Path(__file__).resolve().parents[1]
RESULTS = ROOT / "evaluation" / "private" / "heldout"


def write_json(path: Path, value: object) -> None:
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")


def fingerprint(root: Path) -> dict:
    subjects = [root / "fixtures" / "rules.json", root / "requirements.txt"]
    subjects.extend(sorted((root / "backend").glob("*.py")))
    subjects.extend(sorted((root / "evaluation").glob("*.py")))
    subjects.extend(sorted((root / "frontend" / "src").glob("*.*")))
    subjects.append(root / "frontend" / "package.json")
    subjects.append(root / "frontend" / "package-lock.json")
    return {
        str(path.relative_to(root)): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in subjects
    }


def run(archive_path: Path, delay_seconds: float = 4) -> dict:
    config = model_config()
    if not config.key:
        raise SystemExit(
            "Configure the selected model provider key and verify live development extraction first."
        )
    model = config.model
    if config.provider == "openai" and not re.search(r"-\d{4}-\d{2}-\d{2}$", model):
        raise SystemExit(
            "Set OPENAI_MODEL to the model snapshot validated during development."
        )
    if config.provider == "gemini" and ("latest" in model or "preview" in model):
        raise SystemExit(
            "Set GEMINI_MODEL to a stable model validated during development."
        )
    if RESULTS.exists():
        raise SystemExit(
            "The held-out run already has a marker or results. Review the previous run."
        )
    with ZipFile(archive_path) as archive:
        # Preflight on a development receipt, without reading any test records.
        preflight = extract_pdf(
            archive.read("train/documents/T01.pdf"), live=True, allow_fallback=False
        )
        if preflight["mode"] != "live" or preflight["questions"]:
            raise SystemExit(
                "Live preflight did not return a verified extraction. Resolve this on development data."
            )
        if preflight.get("model_metadata", {}).get("provider") != config.provider:
            raise SystemExit(
                "The primary provider is unavailable; holdout evaluation requires the frozen primary model."
            )
        if (
            config.provider == "opencode"
            and preflight.get("model_metadata", {}).get("plan") != config.plan
        ):
            raise SystemExit("OpenCode plan differs from the configured primary plan.")
        version = preflight.get("model_metadata", {}).get("model_version")
        if not isinstance(version, str) or not version:
            raise SystemExit(
                "The provider did not identify the model version during preflight."
            )

        RESULTS.mkdir(parents=True, exist_ok=False)
        manifest = {
            "provider": config.provider,
            "model": model,
            "plan": config.plan if config.provider == "opencode" else None,
            "observed_model_version": version,
            "started_at": datetime.now(timezone.utc).isoformat(),
            "files": fingerprint(ROOT),
            "archive_sha256": hashlib.sha256(archive_path.read_bytes()).hexdigest(),
            "python_version": sys.version,
            "dependencies": {
                name: importlib.metadata.version(name)
                for name in (
                    "fastapi",
                    "pydantic",
                    "pypdf",
                    "requests",
                    "python-dotenv",
                )
            },
        }
        write_json(RESULTS / "manifest.json", manifest)
        heldout_inputs = _read_jsonl(archive, "test/inputs.jsonl")
        if (
            len(heldout_inputs) != 12
            or len({case["case_id"] for case in heldout_inputs}) != 12
        ):
            raise SystemExit(
                "The final evaluation requires 12 distinct held-out case inputs."
            )
        extractions = {}
        for case in heldout_inputs:
            if delay_seconds > 0:
                time.sleep(delay_seconds)
            case_id = case["case_id"]
            try:
                extractions[case_id] = extract_pdf(
                    archive.read(f"test/{case['document']}"),
                    live=True,
                    allow_fallback=False,
                )
                if extractions[case_id].get("mode") != "live":
                    # The app's offline rescue is useful in production, but it
                    # cannot count as a held-out primary-model prediction.
                    extractions[case_id] = {
                        "bookings": [],
                        "questions": ["Primary model extraction unavailable."],
                        "warnings": extractions[case_id].get("warnings", []),
                        "mode": "error",
                    }
            except ExtractionError as exc:
                extractions[case_id] = {
                    "bookings": [],
                    "questions": [str(exc)],
                    "warnings": [],
                    "mode": "error",
                }
            # Retain partial predictions if the network or process fails.
            write_json(RESULTS / "extractions.json", extractions)
        decisions = collect_decisions(archive, "test", extractions)
        write_json(RESULTS / "decisions.json", decisions)

        answers = _read_jsonl(archive, "test/answers.jsonl")
        if len(answers) != 12 or {answer["case_id"] for answer in answers} != set(
            extractions
        ):
            raise SystemExit(
                "Held-out references do not match the 12 saved predictions."
            )
        extraction_score = score_predictions(extractions, answers)
        cases = [
            {
                "case_id": expected["case_id"],
                "mismatches": compare_decision(
                    decisions[expected["case_id"]].get("result", {}), expected
                ),
                "extraction_mode": extractions[expected["case_id"]]["mode"],
            }
            for expected in answers
        ]
        complete_live = extraction_score["mode_counts"].get("live", 0) == len(
            answers
        ) and all(
            item.get("model_metadata", {}).get("model_version") == version
            and item.get("model_metadata", {}).get("provider") == config.provider
            and item.get("model_metadata", {}).get("model") == model
            and (
                config.provider != "opencode"
                or item.get("model_metadata", {}).get("plan") == config.plan
            )
            for item in extractions.values()
        )
        metric_counts = {
            key: sum(
                decisions[expected["case_id"]].get("result", {}).get(key)
                == expected[key]
                and "result" in decisions[expected["case_id"]]
                for expected in answers
            )
            for key in ("state", "policy_check", "potential_refund_inr", "rank")
        }
        metric_counts["viable_options"] = sum(
            "viable_options" not in case["mismatches"]
            and "no valid recovery result" not in case["mismatches"]
            for case in cases
        )
        total = len(answers)
        quality_pass = (
            complete_live
            and extraction_score["fields_expected"] == 336
            and extraction_score["accuracy"] >= 0.95
            and metric_counts["state"] >= 11
            and all(
                metric_counts[key] == total
                for key in (
                    "policy_check",
                    "potential_refund_inr",
                    "rank",
                    "viable_options",
                )
            )
        )
        report = {
            "provider": config.provider,
            "model": model,
            "observed_model_version": version,
            "completed_at": datetime.now(timezone.utc).isoformat(),
            "complete_live_run": complete_live,
            "quality_targets_passed": quality_pass,
            "metric_counts": metric_counts,
            "extraction": extraction_score,
            "exact_decisions": sum(not case["mismatches"] for case in cases),
            "cases": cases,
        }
        write_json(RESULTS / "report.json", report)
        return report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", required=True, type=Path)
    parser.add_argument("--delay-seconds", type=float, default=4)
    parser.add_argument(
        "--freeze-and-run-once",
        action="store_true",
        help="Confirm the model, prompt, code and rules are frozen.",
    )
    args = parser.parse_args()
    if not args.freeze_and_run_once:
        parser.error(
            "Specify --freeze-and-run-once when ready for the final held-out evaluation."
        )
    if args.delay_seconds < 0:
        parser.error("--delay-seconds must be nonnegative")
    report = run(args.archive, args.delay_seconds)
    print(
        f"Holdout fields: {report['extraction']['fields_matched']}/"
        f"{report['extraction']['fields_expected']}; exact decisions: "
        f"{report['exact_decisions']}/{len(report['cases'])}; "
        f"fully live: {report['complete_live_run']}; "
        f"quality targets passed: {report['quality_targets_passed']}"
    )
    return 0 if report["quality_targets_passed"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
