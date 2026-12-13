"""Strict quality gate for the frozen Persona benchmark corpora.

This module is deliberately free of Persona and Anon Core imports so the gate
logic itself can be unit-tested in the public repository, where the approved
compiled core wheel is not available.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

CORE_COMPAT = Path(__file__).with_name("core-compat.json")


def quality_failures(report: dict[str, Any]) -> list[str]:
    """Return every reason a quality report is not a clean 100% run.

    The gate is intentionally exact rather than threshold-based: the frozen
    corpora are small, annotated, and already measured at 100%, so any missed
    occurrence, false positive, changed label/control, residual value, failed
    round trip, or failed declared-limit policy is a regression to explain.
    """
    failures: list[str] = []
    detection = report.get("detection", {})
    overall = detection.get("overall", {})
    if overall.get("tp", 0) <= 0:
        failures.append("detection: no true positives were measured")
    for key in ("fn", "fp"):
        if overall.get(key):
            failures.append(f"detection overall: {key}={overall[key]}, expected 0")
    for metric in ("precision", "recall", "f1"):
        if overall.get(metric) != 1.0:
            failures.append(f"detection overall: {metric}={overall.get(metric)!r}, expected 1.0")
    for kind, row in sorted(detection.get("by_kind", {}).items()):
        for key in ("fn", "fp"):
            if row.get(key):
                failures.append(f"detection {kind}: {key}={row[key]}, expected 0")
        for metric in ("precision", "recall", "f1"):
            if row.get(metric) != 1.0:
                failures.append(f"detection {kind}: {metric}={row.get(metric)!r}, expected 1.0")

    workflow = report.get("workflow", {})
    exact_pairs = (
        ("masked_outputs", "documents"),
        ("control_occurrences_preserved", "control_occurrences_in_outputs"),
        ("field_labels_preserved", "field_labels_in_outputs"),
        ("exact_text_round_trips", "documents"),
    )
    for actual_key, expected_key in exact_pairs:
        if workflow.get(actual_key) != workflow.get(expected_key):
            failures.append(
                f"workflow: {actual_key}={workflow.get(actual_key)!r}, "
                f"expected {expected_key}={workflow.get(expected_key)!r}"
            )
    for key in ("intact_residual_occurrences", "incomplete_or_wrong_kind_occurrences"):
        if workflow.get(key):
            failures.append(f"workflow: {key}={workflow[key]}, expected 0")

    for policy in report.get("policies", []):
        if not policy.get("passed"):
            failures.append(f"policy {policy.get('id', '?')}: not passed")
    return failures


def core_compat_failures(environment: dict[str, Any], manifest_path: Path = CORE_COMPAT) -> list[str]:
    """Check the measured core against the approved compatibility manifest.

    The core version alone is not enough: the pre- and post-fix benchmark runs
    both reported ``persona-anon-core 0.1.0`` with different engine hashes.
    A manifest entry therefore pins version, engine hash, Python minor, and
    platform family together. Add a new entry only together with the measured
    report that proves that build on that platform.
    """
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    version = environment.get("packages", {}).get("persona-anon-core")
    engine_hash = environment.get("core_engine_sha256")
    python = str(environment.get("python", ""))
    python_minor = ".".join(python.split(".")[:2])
    system = str(environment.get("system", ""))

    for entry in manifest.get("approved", []):
        if (
            entry.get("persona-anon-core") == version
            and entry.get("core_engine_sha256") == engine_hash
            and entry.get("python") == python_minor
            and system.startswith(str(entry.get("system_prefix", "")))
        ):
            return []
    return [
        "core compatibility: no approved manifest entry for "
        f"persona-anon-core={version!r}, core_engine_sha256={engine_hash!r}, "
        f"python={python_minor!r}, system={system!r}; "
        "measure this build and add it to benchmarks/core-compat.json with its report"
    ]
