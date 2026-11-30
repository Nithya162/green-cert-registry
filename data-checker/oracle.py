"""
Data Checker oracle: reviews every Pending reading and records the decision on chain.

    python data-checker/oracle.py            # process all pending readings once
    python data-checker/oracle.py --watch    # keep running, check every few seconds

For each Pending reading on CertificateRegistry:
    1. Load the producer's raw data file data/submissions/<dataHash>.json
    2. checker.decide(): fingerprint matches, producer/period match,
       claimed energy = metered energy, every hour passes the four rules
    3. Valid      -> approveReading(id)           (certificates are issued)
       Suspicious -> flagReading(id, reason)      (regulator reviews it)

Approved hourly values are remembered in data-checker/.oracle_history.json so
the spike rule can compare new data with what each farm usually produces.

The oracle signs with CHECKER_PRIVATE_KEY from .env. That account must be the
one the regulator set with RoleRegistry.setDataChecker().
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

from checker import SUBMISSIONS_DIR, HourlyHistory, decide, submission_rows, summarize_reasons
from chain import Chain, ChainError

HISTORY_FILE = Path(__file__).resolve().parent / ".oracle_history.json"


def load_submission(data_hash: str) -> dict | None:
    path = SUBMISSIONS_DIR / f"{data_hash.lower()}.json"
    return json.loads(path.read_text()) if path.exists() else None


def process_pending(chain: Chain, account, history: HourlyHistory) -> int:
    """Decides every Pending reading. Returns how many were processed."""
    if not chain.roles.functions.isDataChecker(account.address).call():
        raise ChainError(f"{account.address} is not the Data Checker set in RoleRegistry")

    processed = 0
    total = chain.certs.functions.totalReadings().call()
    for reading_id in range(1, total + 1):
        reading = chain.reading(reading_id)
        if reading["status"] != "Pending":
            continue

        submission = load_submission(reading["dataHash"])
        capacity = chain.capacity_kw(reading["producer"])
        result = decide(reading, submission, capacity, history)

        try:
            if result.is_valid:
                chain.send(account, chain.certs.functions.approveReading(reading_id))
                issued = chain.certs.functions.totalCertificates().call()
                history.add(submission_rows(submission))
                print(f"[APPROVE] reading #{reading_id}: {reading['energyKWh']} kWh "
                      f"(certificates in system: {issued})")
            else:
                reason = summarize_reasons(result.reasons)
                chain.send(account, chain.certs.functions.flagReading(reading_id, reason))
                print(f"[FLAG   ] reading #{reading_id}: {reason}")
                for extra in result.reasons[1:4]:
                    print(f"           - {extra}")
            processed += 1
        except ChainError as err:
            # e.g. the producer was suspended meanwhile; leave it for the regulator
            print(f"[SKIP   ] reading #{reading_id}: {err}")

    history.save(HISTORY_FILE)
    return processed


def main() -> int:
    parser = argparse.ArgumentParser(description="Data Checker oracle")
    parser.add_argument("--watch", action="store_true", help="keep checking for new readings")
    parser.add_argument("--interval", type=float, default=5.0, help="seconds between checks with --watch")
    args = parser.parse_args()

    try:
        chain = Chain()
        account = chain.account("CHECKER_PRIVATE_KEY")
        history = HourlyHistory.load(HISTORY_FILE)
        print(f"Data Checker {account.address} on chain {chain.chain_id}")
        while True:
            count = process_pending(chain, account, history)
            if not args.watch:
                print(f"Done: {count} reading(s) processed.")
                return 0
            time.sleep(args.interval)
    except ChainError as err:
        print(f"Error: {err}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 0


if __name__ == "__main__":
    sys.exit(main())
