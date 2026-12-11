#!/usr/bin/env python3
"""Verify the committed v2265 analysis package and all 56 source-file hashes.

Run from any directory:
  python3 measurements/diagnostics/v2265-frequency-offset-model/verify_v2265_artifacts.py

A complete run hashes every source NPZ and JSON input. Any missing file,
inventory collision, hash mismatch, inconsistent CSV/JSON value, or invalid
row count exits 1.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
from pathlib import Path
from typing import Any

RUNS = {
    "A_v2261r1": "measurements/diagnostics/v2261-gainmatch-level-margin/results/vovans-PC-run-01",
    "B_v2262run1": "measurements/diagnostics/v2262-gainmatch-repeatability/results/vovans-PC-run-01",
    "C_v2263run2": "measurements/diagnostics/v2263-operating-level-qualification/results/vovans-PC-run-02",
    "D_v2263run3": "measurements/diagnostics/v2263-operating-level-qualification/results/vovans-PC-run-03",
}
D4 = Path("measurements/diagnostics/v2264-envelope-event-audit")
D5 = Path("measurements/diagnostics/v2265-frequency-offset-model")
EPS = 1e-5


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def read_json(path: Path) -> Any:
    with path.open("r", encoding="utf-8") as fh:
        return json.load(fh)


def read_csv(path: Path) -> list[dict[str, str]]:
    with path.open("r", encoding="utf-8", newline="") as fh:
        return list(csv.DictReader(fh))


def close(a: Any, b: Any, eps: float = EPS) -> bool:
    try:
        return math.isfinite(float(a)) and math.isfinite(float(b)) and abs(float(a) - float(b)) <= eps
    except (TypeError, ValueError):
        return False


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", type=Path, default=Path("."))
    parser.add_argument("--output-dir", type=Path, default=D5 / "results")
    args = parser.parse_args()
    root = args.root.resolve()
    d4 = root / D4
    d5 = root / D5
    output_dir = args.output_dir if args.output_dir.is_absolute() else root / args.output_dir
    output_dir.mkdir(parents=True, exist_ok=True)

    errors: list[str] = []
    checks: dict[str, Any] = {}

    def require(ok: bool, message: str) -> None:
        if not ok:
            errors.append(message)

    # Source manifests and complete 56-file checksum inventory.
    try:
        npz_manifest = read_json(d4 / "results/INPUT-SHA256SUMS.json")
        json_manifest = read_json(d4 / "results/INPUT-JSON-SHA256SUMS.json")
        inventory = read_json(d5 / "results/INPUT-SHA256SUMS.json")
        require(isinstance(npz_manifest, list), "v2264 NPZ inventory is not a list")
        require(isinstance(json_manifest.get("files"), dict), "v2264 JSON inventory has no files object")
        require(isinstance(inventory.get("files"), dict), "v2265 inventory has no files object")

        expected_npz: dict[str, dict[str, Any]] = {}
        for item in npz_manifest:
            run = item["run"]
            rel = (Path(RUNS[run]) / item["file"]).as_posix()
            require(rel not in expected_npz, f"duplicate NPZ manifest path: {rel}")
            expected_npz[rel] = item

        expected_json = json_manifest["files"]
        expected_paths = set(expected_npz) | set(expected_json)
        current_files = inventory["files"]
        actual_paths = set(current_files)
        missing = sorted(expected_paths - actual_paths)
        extra = sorted(actual_paths - expected_paths)
        require(len(expected_npz) == 26, f"expected 26 NPZ manifest entries, got {len(expected_npz)}")
        require(len(expected_json) == 30, f"expected 30 JSON manifest entries, got {len(expected_json)}")
        require(not missing, f"checksum inventory missing {len(missing)} paths: {missing[:5]}")
        require(not extra, f"checksum inventory has {len(extra)} unexpected paths: {extra[:5]}")
        require(len(actual_paths) == 56, f"checksum inventory has {len(actual_paths)} unique paths, expected 56")

        hash_checked = {"npz": 0, "json": 0}
        for rel in sorted(expected_paths & actual_paths):
            path = root / rel
            if not path.is_file():
                errors.append(f"missing source file: {rel}")
                continue
            record = current_files[rel]
            require(record.get("size_bytes") == path.stat().st_size,
                    f"inventory size differs from actual file: {rel}")
            if rel in expected_npz:
                meta = expected_npz[rel]
                require(record.get("kind") == "npz", f"wrong inventory kind for {rel}")
                require(record.get("run") == meta.get("run"), f"wrong run label for {rel}")
                require(record.get("sha256") == meta.get("sha256"), f"inventory SHA differs from v2264 manifest: {rel}")
                require(path.stat().st_size == int(meta["size_bytes"]), f"source size differs from v2264 manifest: {rel}")
                require(sha256_file(path) == meta["sha256"], f"source SHA differs from v2264 manifest: {rel}")
                hash_checked["npz"] += 1
            else:
                meta = expected_json[rel]
                require(record.get("kind") == "json", f"wrong inventory kind for {rel}")
                require(record.get("sha256") == meta.get("sha256"), f"inventory SHA differs from v2264 JSON manifest: {rel}")
                require(path.stat().st_size == int(meta["size_bytes"]), f"source size differs from v2264 JSON manifest: {rel}")
                require(sha256_file(path) == meta["sha256"], f"source SHA differs from v2264 JSON manifest: {rel}")
                hash_checked["json"] += 1
        require(inventory.get("pinned_commit") == "357be1f3ca508e213e0ab59f3ee7f7afe76a36f5",
                "inventory pinned_commit does not match v2265 input pin")
        counts = inventory.get("counts", {})
        require(counts.get("npz") == 26, f"inventory counts.npz is {counts.get('npz')!r}, expected 26")
        require(counts.get("json") == 30, f"inventory counts.json is {counts.get('json')!r}, expected 30")
        require(counts.get("total") == 56, f"inventory counts.total is {counts.get('total')!r}, expected 56")
        checks["input_inventory"] = {
            "expected_npz": len(expected_npz), "expected_json": len(expected_json),
            "actual_entries": len(actual_paths), "missing_paths": missing,
            "extra_paths": extra, "hashes_checked": hash_checked,
        }
    except Exception as exc:
        errors.append(f"cannot validate input inventory: {type(exc).__name__}: {exc}")

    # Numerical JSON, CSV and report consistency.
    try:
        model = read_json(d5 / "results/frequency-offset-model.json")
        rows = model["rows"]
        residual_json = model["residuals"]
        require(len(rows) == 324, f"frequency-offset-model.json rows={len(rows)}, expected 324")
        row_by_key: dict[tuple[str, str, int, str], dict[str, Any]] = {}
        for row in rows:
            key = (row["run"], row["npz"], int(row["seg"]), row["chan"])
            require(key not in row_by_key, f"duplicate frequency model row: {key}")
            row_by_key[key] = row
            for field in ("f_cmd", "f_meas", "offset_hz", "z_actual_cmd", "z_actual_meas",
                          "z_synmeas_cmd", "z_synmeas_meas", "z_syncmd_cmd", "amp_meas",
                          "phase_meas", "json_z"):
                require(row.get(field) is not None and math.isfinite(float(row[field])),
                        f"missing/nonfinite {field} in row {key}")
            require(close(row.get("z_actual_cmd"), row.get("json_z"), 1e-6),
                    f"production JSON z mismatch in row {key}")

        high = [r for r in rows if float(r["z_actual_cmd"]) >= 4.0]
        require(len(high) == 6, f"high-z windows={len(high)}, expected 6")
        pure_values = [float(r["z_synmeas_cmd"]) for r in rows]
        checks["numerical_model"] = {
            "rows": len(rows), "unique_rows": len(row_by_key), "high_z_rows": len(high),
            "pure_tone_z_min": min(pure_values), "pure_tone_z_max": max(pure_values),
            "max_actual_json_z_delta": max(abs(float(r["z_actual_cmd"]) - float(r["json_z"])) for r in rows),
        }

        matrix = read_csv(d5 / "results/FREQUENCY-OFFSET-MATRIX.csv")
        require(len(matrix) == 324, f"frequency matrix CSV rows={len(matrix)}, expected 324")
        matrix_seen = set()
        for row in matrix:
            key = (row["run"], row["npz"], int(row["seg"]), row["chan"])
            require(key in row_by_key, f"unexpected matrix CSV row {key}")
            require(key not in matrix_seen, f"duplicate matrix CSV row {key}")
            matrix_seen.add(key)
            source = row_by_key.get(key, {})
            for csv_field, json_field in (
                ("z_actual_cmd", "z_actual_cmd"),
                ("z_synmeas_cmd", "z_synmeas_cmd"),
                ("json_z", "json_z"),
                ("offset_hz", "offset_hz"),
            ):
                require(close(row.get(csv_field), source.get(json_field)), f"CSV/JSON mismatch {csv_field}: {key}")
        require(len(matrix_seen) == 324, f"matrix CSV unique keys={len(matrix_seen)}, expected 324")

        phase = read_csv(d5 / "results/PURE-TONE-PHASE-SENSITIVITY.csv")
        phase_rows = [r for r in phase if r["kind"] == "phase"]
        shift_rows = [r for r in phase if r["kind"] == "segshift_ms"]
        require(len(phase_rows) == 96, f"phase sweep rows={len(phase_rows)}, expected 96")
        require(len(shift_rows) == 24, f"segshift rows={len(shift_rows)}, expected 24")
        phase_values = [float(r["z_burst"]) for r in phase]
        require(bool(phase_values) and max(phase_values) < 5.0, "phase/segment-shift pure-tone sensitivity reached z>=5")
        phase_groups: dict[tuple[str, str, str, str], dict[str, int]] = {}
        for row in phase:
            key = (row["run"], row["freq"], row["rep"], row["chan"])
            group = phase_groups.setdefault(key, {"phase": 0, "segshift_ms": 0})
            if row["kind"] in group:
                group[row["kind"]] += 1
        require(len(phase_groups) == 6, f"phase-sensitivity groups={len(phase_groups)}, expected 6")
        require(all(g["phase"] == 16 and g["segshift_ms"] == 4 for g in phase_groups.values()),
                "each sensitivity group must contain 16 phases and 4 segment shifts")
        checks["phase_sensitivity"] = {
            "phase_rows": len(phase_rows), "segment_shift_rows": len(shift_rows),
            "z_min": min(phase_values), "z_max": max(phase_values),
        }

        residual_csv = read_csv(d5 / "results/EVENT-RESIDUALS.csv")
        require(len(residual_csv) == 6, f"event residual rows={len(residual_csv)}, expected 6")
        require(len(residual_json) == 6, f"JSON event residual rows={len(residual_json)}, expected 6")
        def rkey(row: dict[str, Any]) -> tuple[str, str, int, int, str]:
            return (row["run"], row["series"], int(row["freq"]), int(row["rep"]), row["chan"])
        residual_by_key = {rkey(row): row for row in residual_json}
        require(len(residual_by_key) == 6, "duplicate JSON event residual keys")
        for row in residual_csv:
            key = rkey(row)
            require(key in residual_by_key, f"unexpected event residual CSV row {key}")
            source = residual_by_key.get(key, {})
            for field in ("offset_hz", "rms_resid_rel", "max_resid_rel", "z_actual",
                          "z_pure_measured", "z_resid_added"):
                require(close(row.get(field), source.get(field)), f"event residual CSV/JSON mismatch {field}: {key}")
        checks["residuals"] = {"csv_rows": len(residual_csv), "json_rows": len(residual_json)}
    except Exception as exc:
        errors.append(f"cannot validate numerical outputs: {type(exc).__name__}: {exc}")

    result = {"status": "FAIL" if errors else "PASS", "checks": checks, "errors": errors}
    json_path = output_dir / "V2265-COORDINATOR-VERIFY.json"
    md_path = output_dir / "V2265-COORDINATOR-VERIFY.md"
    json_path.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    lines = ["# v2265 coordinator verification", "", f"**Status: {result['status']}**", "", "## Checks", ""]
    for name, value in checks.items():
        lines.append(f"### {name}")
        lines.append("")
        lines.append(json.dumps(value, indent=2, sort_keys=True))
        lines.append("")
    lines.extend(["## Errors", ""])
    lines.extend([f"- {error}" for error in errors] or ["- No errors."])
    lines.extend(["", "Generated by verify_v2265_artifacts.py.", f"Machine-readable report: {json_path.name}."])
    md_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"STATUS={result['status']} errors={len(errors)}")
    print(f"REPORT={md_path}")
    print(f"JSON={json_path}")
    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
