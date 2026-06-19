#!/usr/bin/env python3
"""
QPU Drift Status — health check.

Reads status file written by collector.py and reports:
  - Time since last successful run
  - Per-backend last action, calibration timestamp, schema hash
  - Raw snapshot inventory and DB row counts
  - Exits nonzero if last run older than --max-age-hours (drive cron alerts)

Exit codes: 0 fresh, 1 stale (last run too old), 2 broken (no status file).
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import sqlite3
import sys
from pathlib import Path

import yaml


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[1])
    ap.add_argument("--config", default="config.yaml")
    ap.add_argument("--max-age-hours", type=float, default=3.0,
                    help="Exit 1 if last run older than this (default 3h)")
    ap.add_argument("--quiet", action="store_true",
                    help="Suppress output unless stale or broken")
    args = ap.parse_args(argv)

    cfg = yaml.safe_load(open(args.config))
    data_dir = Path(cfg["data_dir"])
    status_path = Path(cfg["status_file"])
    raw_dir = data_dir / "raw"
    db_path = data_dir / "telemetry.db"

    if not status_path.exists():
        print(f"BROKEN: no status file at {status_path}")
        return 2

    status = json.loads(status_path.read_text())
    finished = status.get("run_finished_at") or status.get("run_started_at")
    if not finished:
        print("BROKEN: status file has no run timestamp")
        return 2

    last_run = dt.datetime.fromisoformat(finished)
    if last_run.tzinfo is None:
        last_run = last_run.replace(tzinfo=dt.timezone.utc)
    age_h = (dt.datetime.now(dt.timezone.utc) - last_run).total_seconds() / 3600
    stale = age_h > args.max_age_hours
    errors = status.get("errors", [])

    if not args.quiet or stale or errors:
        print(f"Last run: {finished}  ({age_h:.2f}h ago)")
        print(f"Errors:   {len(errors)}")
        for e in errors:
            print(f"          - {e}")
        for b, s in status.get("backends", {}).items():
            drift = " [SCHEMA_DRIFT]" if s.get("schema_drift") else ""
            print(f"  {b}: action={s.get('action')} "
                  f"ts={s.get('calibration_ts')} "
                  f"schema={s.get('schema_hash')}{drift}")

        if raw_dir.exists():
            print("\nRaw inventory:")
            for bd in sorted(raw_dir.iterdir()):
                if bd.is_dir():
                    print(f"  {bd.name}: {len(list(bd.glob('*.json')))} snapshots")

        if db_path.exists():
            conn = sqlite3.connect(db_path)
            print("\nDB inventory:")
            for backend, n in conn.execute(
                "SELECT backend, COUNT(*) FROM snapshots GROUP BY backend"
            ):
                print(f"  {backend}: {n} snapshots")
            conn.close()

    if stale:
        print(f"\nSTALE: {age_h:.2f}h > {args.max_age_hours}h threshold")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
