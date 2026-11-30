"""
Producer tool: turns one day of meter data into an on-chain reading.

    python data-checker/producer.py --day 2026-01-03
    python data-checker/producer.py --day 2026-01-04 --fake night     # simulate cheating

Steps:
    1. Take the hourly rows for that day (bundled sample CSV, or --csv).
    2. Save them as a submission file data/submissions/<dataHash>.json.
       This is the raw data the Data Checker will review off chain.
    3. Call CertificateRegistry.submitReading(periodStart, periodEnd, energyKWh, dataHash)
       with the producer's key (PRODUCER_PRIVATE_KEY in .env).

--fake lets you play a dishonest farm for the demo:
    night      add power at 2 am with no sunlight
    double     double every hour's output
    spike      one midday hour far above anything the panels can make
    overclaim  submit honest raw data but claim 500 kWh more on chain
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

from checker import (Reading, SAMPLE_CSV, SUBMISSIONS_DIR, build_submission, group_by_day,
                     hash_submission, load_sample_csv, submission_total_kwh)
from chain import Chain, ChainError

DAY_SECONDS = 86400


def make_rows(csv_path: Path, day: str, producer: str, fake: str | None) -> list[Reading]:
    days = group_by_day(load_sample_csv(csv_path, producer))
    if day not in days:
        raise SystemExit(f"No data for {day}. Available days: {', '.join(sorted(days))}")
    rows = days[day]
    if fake == "night":
        rows = [Reading(r.producer_address, r.timestamp, 80.0, 0.0) if r.hour == 2 else r for r in rows]
    elif fake == "double":
        rows = [Reading(r.producer_address, r.timestamp, r.energy_kwh * 2, r.irradiance) for r in rows]
    elif fake == "spike":
        rows = [Reading(r.producer_address, r.timestamp, r.energy_kwh * 4 + 100, r.irradiance)
                if r.hour == 12 else r for r in rows]
    return rows


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--day", required=True, help="day to submit, e.g. 2026-01-03")
    parser.add_argument("--csv", type=Path, default=SAMPLE_CSV, help="hourly CSV (default: bundled sample)")
    parser.add_argument("--fake", choices=["night", "double", "spike", "overclaim"])
    parser.add_argument("--key-env", default="PRODUCER_PRIVATE_KEY", help="env var holding the producer key")
    args = parser.parse_args()

    try:
        chain = Chain()
        account = chain.account(args.key_env)
        rows = make_rows(args.csv, args.day, account.address, args.fake)

        # Period = the whole UTC day covered by the rows
        start = int(datetime.fromisoformat(args.day).replace(tzinfo=timezone.utc).timestamp())
        submission = build_submission(account.address, rows, start, start + DAY_SECONDS)
        data_hash = hash_submission(submission)
        energy = submission_total_kwh(submission) + (500 if args.fake == "overclaim" else 0)

        # Save the raw data for the Data Checker, named by its fingerprint
        SUBMISSIONS_DIR.mkdir(parents=True, exist_ok=True)
        (SUBMISSIONS_DIR / f"{data_hash}.json").write_text(json.dumps(submission, indent=1))

        chain.send(account, chain.certs.functions.submitReading(start, start + DAY_SECONDS, energy, data_hash))
        reading_id = chain.certs.functions.totalReadings().call()
        label = f" (fake: {args.fake})" if args.fake else ""
        print(f"Submitted reading #{reading_id}: {args.day}, {energy} kWh{label}")
        print(f"  dataHash {data_hash}")
        return 0
    except ChainError as err:
        print(f"Error: {err}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
