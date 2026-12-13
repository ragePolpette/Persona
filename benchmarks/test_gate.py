from __future__ import annotations

import copy
import importlib.util
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("benchmark_gate", ROOT / "benchmarks" / "gate.py")
assert SPEC and SPEC.loader
gate = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(gate)


def perfect_report() -> dict:
    return {
        "detection": {
            "overall": {"tp": 50, "fn": 0, "fp": 0, "precision": 1.0, "recall": 1.0, "f1": 1.0},
            "by_kind": {
                "AZIENDA": {"tp": 5, "fn": 0, "fp": 0, "precision": 1.0, "recall": 1.0, "f1": 1.0},
            },
        },
        "workflow": {
            "documents": 13,
            "masked_outputs": 13,
            "intact_residual_occurrences": 0,
            "incomplete_or_wrong_kind_occurrences": 0,
            "control_occurrences_in_outputs": 28,
            "control_occurrences_preserved": 28,
            "field_labels_in_outputs": 76,
            "field_labels_preserved": 76,
            "exact_text_round_trips": 13,
        },
        "policies": [{"id": "scansione-pdf", "passed": True}],
    }


def test_gate_accepts_only_a_clean_100_percent_report() -> None:
    assert gate.quality_failures(perfect_report()) == []


def test_gate_rejects_false_positives_labels_and_residuals() -> None:
    report = copy.deepcopy(perfect_report())
    report["detection"]["overall"].update(fp=1, precision=0.98, f1=0.99)
    report["detection"]["by_kind"]["AZIENDA"].update(fp=1, precision=0.8333, f1=0.9091)
    report["workflow"]["field_labels_preserved"] = 75
    report["workflow"]["intact_residual_occurrences"] = 1
    report["policies"][0]["passed"] = False

    failures = gate.quality_failures(report)

    assert any("fp=1" in failure for failure in failures)
    assert any("field_labels_preserved=75" in failure for failure in failures)
    assert any("intact_residual_occurrences=1" in failure for failure in failures)
    assert any("scansione-pdf" in failure for failure in failures)


def test_core_compat_requires_the_measured_hash_not_just_the_version() -> None:
    manifest = json.loads((ROOT / "benchmarks" / "core-compat.json").read_text(encoding="utf-8"))
    approved = manifest["approved"][0]
    environment = {
        "system": "Linux-6.18.64-x86_64-with-glibc2.41",
        "python": "3.12.16",
        "core_engine_sha256": approved["core_engine_sha256"],
        "packages": {"persona-anon-core": approved["persona-anon-core"]},
    }
    assert gate.core_compat_failures(environment) == []

    environment["core_engine_sha256"] = "0" * 64
    assert gate.core_compat_failures(environment)
