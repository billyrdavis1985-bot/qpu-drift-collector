#!/usr/bin/env python3
"""
QPU Drift Parser — idempotent SQLite replay layer.

Reads all raw snapshots under data/raw/<backend>/*.json and builds the
SQLite database at data/telemetry.db. Idempotent: re-running on the
same set of raw files produces the same DB. Safe to delete the DB and
rebuild from raw at any time (raw is the source of truth).

This layer is disposable on purpose. If IBM changes schema, update the
extractors below and run `python parser.py --rebuild`.
"""

from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from pathlib import Path
from typing import Any

import yaml


SCHEMA = """
CREATE TABLE IF NOT EXISTS snapshots (
    backend          TEXT NOT NULL,
    calibration_ts   TEXT NOT NULL,
    fetched_at       TEXT NOT NULL,
    schema_hash      TEXT NOT NULL,
    raw_path         TEXT NOT NULL,
    PRIMARY KEY (backend, calibration_ts)
);

CREATE TABLE IF NOT EXISTS qubit_properties (
    backend          TEXT NOT NULL,
    calibration_ts   TEXT NOT NULL,
    qubit_index      INTEGER NOT NULL,
    t1_us            REAL,
    t2_us            REAL,
    readout_error    REAL,
    frequency_ghz    REAL,
    PRIMARY KEY (backend, calibration_ts, qubit_index)
);

CREATE TABLE IF NOT EXISTS gate_properties (
    backend          TEXT NOT NULL,
    calibration_ts   TEXT NOT NULL,
    gate_name        TEXT NOT NULL,
    qubits           TEXT NOT NULL,   -- JSON list, e.g. "[0]" or "[0,1]"
    gate_error       REAL,
    gate_length_ns   REAL,
    PRIMARY KEY (backend, calibration_ts, gate_name, qubits)
);

CREATE INDEX IF NOT EXISTS idx_qubit_ts ON qubit_properties(backend, calibration_ts);
CREATE INDEX IF NOT EXISTS idx_gate_ts  ON gate_properties(backend, calibration_ts);
"""


# ---------- Unit conversion helpers ---------------------------------------

_TIME_TO_US = {"s": 1e6, "ms": 1e3, "us": 1.0, "µs": 1.0, "ns": 1e-3}
_TIME_TO_NS = {"s": 1e9, "ms": 1e6, "us": 1e3, "µs": 1e3, "ns": 1.0}
_FREQ_TO_GHZ = {"Hz": 1e-9, "kHz": 1e-6, "MHz": 1e-3, "GHz": 1.0}


def _convert(val: Any, unit: str, table: dict) -> float | None:
    if val is None or unit is None:
        return None
    factor = table.get(unit)
    return None if factor is None else float(val) * factor


def _find_param(params: Any, name: str) -> dict | None:
    if not isinstance(params, list):
        return None
    for p in params:
        if isinstance(p, dict) and p.get("name") == name:
            return p
    return None


# ---------- Extraction ----------------------------------------------------

def extract_qubit_properties(payload: dict) -> list[tuple]:
    """Return rows: (qubit_index, t1_us, t2_us, readout_error, freq_ghz)."""
    rows = []
    for idx, qparams in enumerate(payload.get("qubits", [])):
        t1 = _find_param(qparams, "T1")
        t2 = _find_param(qparams, "T2")
        ro = _find_param(qparams, "readout_error")
        fq = _find_param(qparams, "frequency")
        rows.append((
            idx,
            _convert(t1["value"], t1["unit"], _TIME_TO_US) if t1 else None,
            _convert(t2["value"], t2["unit"], _TIME_TO_US) if t2 else None,
            float(ro["value"]) if ro and ro.get("value") is not None else None,
            _convert(fq["value"], fq["unit"], _FREQ_TO_GHZ) if fq else None,
        ))
    return rows


def extract_gate_properties(payload: dict) -> list[tuple]:
    """Return rows: (gate_name, qubits_json, gate_error, gate_length_ns)."""
    rows = []
    for g in payload.get("gates", []):
        name = g.get("name") or g.get("gate")
        if name is None:
            continue
        qubits_json = json.dumps(g.get("qubits", []))
        params = g.get("parameters", [])
        err = _find_param(params, "gate_error")
        length = _find_param(params, "gate_length")
        rows.append((
            name,
            qubits_json,
            float(err["value"]) if err and err.get("value") is not None else None,
            _convert(length["value"], length["unit"], _TIME_TO_NS) if length else None,
        ))
    return rows


# ---------- Ingestion -----------------------------------------------------

def ingest_snapshot(conn: sqlite3.Connection, raw_path: Path) -> str:
    """Idempotently ingest one snapshot. Returns 'inserted' or 'skipped'."""
    with open(raw_path) as f:
        env = json.load(f)

    meta = env["_meta"]
    backend, ts = meta["backend"], meta["calibration_ts"]

    cur = conn.execute(
        "SELECT 1 FROM snapshots WHERE backend = ? AND calibration_ts = ?",
        (backend, ts),
    )
    if cur.fetchone():
        return "skipped"

    payload = env["properties"]

    with conn:
        conn.execute(
            "INSERT INTO snapshots (backend, calibration_ts, fetched_at, "
            "schema_hash, raw_path) VALUES (?, ?, ?, ?, ?)",
            (backend, ts, meta["fetched_at"], meta["schema_hash"], str(raw_path)),
        )
        conn.executemany(
            "INSERT INTO qubit_properties (backend, calibration_ts, qubit_index, "
            "t1_us, t2_us, readout_error, frequency_ghz) VALUES (?, ?, ?, ?, ?, ?, ?)",
            [(backend, ts, *row) for row in extract_qubit_properties(payload)],
        )
        conn.executemany(
            "INSERT OR IGNORE INTO gate_properties (backend, calibration_ts, "
            "gate_name, qubits, gate_error, gate_length_ns) VALUES (?, ?, ?, ?, ?, ?)",
            [(backend, ts, *row) for row in extract_gate_properties(payload)],
        )

    return "inserted"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[1])
    ap.add_argument("--config", default="config.yaml")
    ap.add_argument("--rebuild", action="store_true",
                    help="Drop the DB before ingesting")
    args = ap.parse_args(argv)

    cfg = yaml.safe_load(open(args.config))
    data_dir = Path(cfg["data_dir"])
    raw_dir = data_dir / "raw"
    db_path = data_dir / "telemetry.db"

    if args.rebuild and db_path.exists():
        db_path.unlink()

    conn = sqlite3.connect(db_path)
    conn.executescript(SCHEMA)

    if not raw_dir.exists():
        print(f"No raw directory at {raw_dir}; nothing to ingest.")
        conn.close()
        return 0

    inserted = skipped = errors = 0
    for raw_file in sorted(raw_dir.glob("*/*.json")):
        try:
            if ingest_snapshot(conn, raw_file) == "inserted":
                inserted += 1
            else:
                skipped += 1
        except Exception as e:
            errors += 1
            print(f"ERROR ingesting {raw_file}: {e}")

    print(f"parser: inserted={inserted} skipped={skipped} errors={errors}")
    conn.close()
    return 0 if errors == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
