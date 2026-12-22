"""Check browser replay decisions against the existing Python rule engine."""

import json
import random
import subprocess
from pathlib import Path

import pytest

from backend.domain import RecoveryRequest, recover
from evaluation.stress import base_request, mutated

ROOT = Path(__file__).resolve().parents[1]


def test_browser_recovery_matches_python(tmp_path):
    if not (ROOT / "frontend" / "node_modules" / "esbuild").exists():
        pytest.skip("Install frontend dependencies to run offline parity tests.")
    bundle = tmp_path / "offline.cjs"
    build = (
        "require('./frontend/node_modules/esbuild').buildSync({"
        "entryPoints:['frontend/src/offline.ts'],bundle:true,platform:'node',"
        "format:'cjs',outfile:process.argv[1]})"
    )
    subprocess.run(["node", "-e", build, str(bundle)], cwd=ROOT, check=True)
    rng = random.Random(108)
    base = base_request()
    cases = [mutated(base, rng) for _ in range(100)]
    runner = (
        "const fs=require('fs'),engine=require(process.argv[1]);"
        "for(const c of JSON.parse(fs.readFileSync(0,'utf8')))"
        "console.log(JSON.stringify(engine.recoverOffline(c)))"
    )
    result = subprocess.run(
        ["node", "-e", runner, str(bundle)],
        cwd=ROOT,
        input=json.dumps(cases),
        text=True,
        capture_output=True,
        check=True,
    )
    for case, line in zip(cases, result.stdout.splitlines(), strict=True):
        actual = json.loads(line)
        expected = recover(RecoveryRequest.model_validate(case))
        for field in (
            "state",
            "policy_check",
            "rank",
            "potential_refund_inr",
            "budget_shortfall_inr",
        ):
            assert actual[field] == expected[field]
        assert {quote["id"] for quote in actual["viable"]} == {
            quote["id"] for quote in expected["viable"]
        }
