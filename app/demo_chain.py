"""
Demo engine for the Streamlit app.

Runs the real contracts (compiled bytecode in app/contracts.json) on a private,
in-memory Ethereum chain (eth-tester + py-evm). Every visitor gets a fresh
chain with the same demo members, so anyone can test every role without a
wallet, keys or test ETH, and nobody can break the demo for others.

The Data Checker decisions use the same Python code as the real oracle
(data-checker/checker.py).
"""

from __future__ import annotations

import json
import sys
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Optional

from web3 import EthereumTesterProvider, Web3

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "data-checker"))

from checker import (CAPACITY_MARGIN, HourlyHistory, Reading, build_submission,  # noqa: E402
                     canonical_text, check_capacity_limit, check_night_generation, check_output_vs_sunlight,
                     check_sudden_spike, decide, group_by_day, hash_submission, load_sample_csv,
                     submission_rows, submission_total_kwh, summarize_reasons)

CONTRACTS = json.loads((ROOT / "app" / "contracts.json").read_text())
SAMPLE_DAYS = group_by_day(load_sample_csv())          # 14 days of hourly data
DAY = 86400

READING_STATUS = ["Pending", "Approved", "Flagged", "Rejected"]
CERT_STATUS = ["Active", "Retired"]
PRODUCER_STATUS = ["Not registered", "Active", "Suspended"]

# Demo accounts (index into the chain's unlocked test accounts)
ACCOUNTS = {
    "Regulator": 0,
    "Data Checker": 1,
    "Sunny Farm": 2,
    "Company X": 3,
    "Company Y": 4,
    "Windy Farm": 5,
    "Shady Farm": 6,   # never registered: used to show what outsiders cannot do
}
CUSTOM_FARM_ACCOUNTS = [7, 8, 9]   # free accounts for farms that visitors register themselves
ROLE_OF = {
    "Regulator": "Regulator", "Data Checker": "Data Checker", "Sunny Farm": "Producer",
    "Windy Farm": "Producer", "Company X": "Buyer", "Company Y": "Buyer", "Shady Farm": "Not registered",
}

FAKE_TYPES = {
    "Honest data": None,
    "Fake: power at night": "night",
    "Fake: doubled output": "double",
    "Fake: impossible spike": "spike",
    "Fake: claims more than metered": "overclaim",
}

# Plain-English explanations of every contract error
FRIENDLY = {
    "Unauthorized": "This account does not have the role needed for this action.",
    "AccessControlUnauthorizedAccount": "Only the regulator can do this.",
    "NotCertificateOwner": "Only the current owner of a certificate can sell or retire it.",
    "CertificateAlreadyRetired": "This certificate is already retired. It can never be sold or claimed again, "
                                 "so it cannot be double counted.",
    "ReceiverNotBuyer": "Certificates can only be sold to registered buyers.",
    "SelfTransfer": "You already own this certificate.",
    "DuplicateDataHash": "This exact meter data was already submitted. The same data cannot earn certificates twice.",
    "OverlappingPeriod": "This farm already reported energy for (part of) this period. "
                         "The same hours cannot be claimed twice.",
    "ExceedsCapacity": "The claimed energy is more than this farm's panels could physically produce in that time.",
    "InvalidPeriod": "The period is invalid: it must end after it starts and cannot be in the future.",
    "PeriodTooLong": "One reading can cover at most 31 days.",
    "ZeroEnergy": "The energy must be greater than zero.",
    "EnergyAboveLimit": "One reading can claim at most 100 MWh.",
    "InvalidDataHash": "The data fingerprint is missing.",
    "ReadingNotFound": "There is no reading with that number.",
    "InvalidReadingStatus": "This reading is not in the right state for that action (it may already be decided).",
    "ProducerNotActive": "This farm is suspended, so it cannot receive certificates.",
    "CertificateNotFound": "There is no certificate with that number.",
    "EmptyField": "Please fill in all fields.",
    "ZeroAddress": "Please choose an account.",
    "InvalidCapacity": "Capacity must be greater than zero.",
    "ProducerAlreadyRegistered": "This account is already registered as a producer.",
    "BuyerAlreadyRegistered": "This account is already registered as a buyer.",
    "NotABuyer": "This account is not a registered buyer.",
    "ProducerNotSuspended": "This farm is not suspended.",
    "RoleConflict": "This account already has another role. One account cannot be, for example, "
                    "both a farm and the Data Checker.",
    "AlreadyDataChecker": "This account is already the Data Checker.",
    "UseDedicatedFunction": "Use the dedicated registration function for this role.",
    "EnforcedPause": "The registry is paused by the regulator. No changes are possible until it is unpaused.",
}


@dataclass
class Outcome:
    ok: bool
    message: str          # plain-English result
    detail: str = ""      # contract error name, for the curious
    tx: str = ""          # transaction hash (successful transactions)
    block: int = 0
    gas: int = 0

    @property
    def tx_line(self) -> str:
        return f"Tx {self.tx[:10]}…{self.tx[-6:]} · block {self.block} · gas used {self.gas:,}" if self.tx else ""


def fmt_time(ts: int) -> str:
    return datetime.fromtimestamp(int(ts), tz=timezone.utc).strftime("%d %b %Y %H:%M UTC")


def fmt_day(ts: int) -> str:
    return datetime.fromtimestamp(int(ts), tz=timezone.utc).strftime("%d %b %Y")


class DemoChain:
    """One private blockchain with the system deployed and demo members registered."""

    def __init__(self, seed: bool = True):
        self.w3 = Web3(EthereumTesterProvider())
        accounts = self.w3.eth.accounts
        self.address = {name: accounts[i] for name, i in ACCOUNTS.items()}
        self.name_of = {a.lower(): n for n, a in self.address.items()}
        self.role_of = dict(ROLE_OF)
        self.custom_farms: list[str] = []
        self.submissions: dict[str, dict] = {}   # dataHash -> raw data (what the Data Checker reads)
        self.hourly_history = HourlyHistory()           # approved output per hour, for the spike rule
        self.last_tx: Optional[Outcome] = None

        self.roles = self._deploy("RoleRegistry", self.address["Regulator"])
        self.certs = self._deploy("CertificateRegistry", self.roles.address)

        reg = "Regulator"
        self.send(reg, self.roles.functions.registerProducer(
            self.address["Sunny Farm"], "Sunny Farm", "MTR-1001", "Phoenix, AZ", 500))
        self.send(reg, self.roles.functions.registerProducer(
            self.address["Windy Farm"], "Windy Farm", "MTR-2002", "Flagstaff, AZ", 500))
        self.send(reg, self.roles.functions.registerBuyer(self.address["Company X"], "Company X"))
        self.send(reg, self.roles.functions.registerBuyer(self.address["Company Y"], "Company Y"))
        self.send(reg, self.roles.functions.setDataChecker(self.address["Data Checker"]))

        if seed:
            # A little history so the explorer is not empty: two honest days, approved
            for day in sorted(SAMPLE_DAYS)[:2]:
                self.submit_reading("Sunny Farm", day, None)
            self.run_data_checker()

    # ------------------------------------------------------------------ plumbing
    def _deploy(self, name: str, arg: str):
        spec = CONTRACTS[name]
        factory = self.w3.eth.contract(abi=spec["abi"], bytecode=spec["bytecode"])
        tx = factory.constructor(arg).transact({"from": self.address["Regulator"]})
        receipt = self.w3.eth.wait_for_transaction_receipt(tx)
        return self.w3.eth.contract(address=receipt.contractAddress, abi=spec["abi"])

    def send(self, actor: str, fn, success: str = "Done.") -> Outcome:
        """Sends a transaction as `actor` and explains the result in plain English."""
        try:
            tx = fn.transact({"from": self.address[actor]})
            receipt = self.w3.eth.wait_for_transaction_receipt(tx)
            outcome = Outcome(True, success, tx="0x" + tx.hex().removeprefix("0x"),
                              block=receipt.blockNumber, gas=receipt.gasUsed)
            self.last_tx = outcome
            return outcome
        except Exception as err:  # reverts surface differently per backend; decode below
            name, detail = self._decode(err)
            if not name and not detail.startswith("0x"):
                raise
            return Outcome(False, FRIENDLY.get(name, "The blockchain rejected this action."), detail)

    @staticmethod
    def _revert_data(err: Exception) -> Optional[str]:
        """Finds the raw revert bytes anywhere in the exception chain."""
        seen: Optional[BaseException] = err
        while seen is not None:
            data = getattr(seen, "data", None)
            if isinstance(data, dict):
                data = data.get("data")
            if isinstance(data, str) and data.startswith("0x"):
                return data
            for arg in getattr(seen, "args", ()):
                if isinstance(arg, (bytes, bytearray)):
                    return "0x" + bytes(arg).hex()
            seen = seen.__cause__ or seen.__context__
        return None

    def _decode(self, err: Exception) -> tuple[str, str]:
        data = self._revert_data(err)
        if isinstance(data, str) and data.startswith("0x") and len(data) >= 10:
            for contract in (self.certs, self.roles):
                for item in contract.abi:
                    if item.get("type") != "error":
                        continue
                    types = [i["type"] for i in item["inputs"]]
                    sig = f"{item['name']}({','.join(types)})"
                    if Web3.keccak(text=sig).hex().removeprefix("0x")[:8] == data[2:10]:
                        args = self.w3.codec.decode(types, bytes.fromhex(data[10:])) if types else ()
                        shown = ", ".join(self.label(a) if isinstance(a, str) and a.startswith("0x") else
                                          ("0x" + a.hex()[:12] + "…" if isinstance(a, bytes) else str(a))
                                          for a in args)
                        return item["name"], f"{item['name']}({shown})"
        return "", data or str(err)

    def label(self, address: str) -> str:
        if not address or int(address, 16) == 0:
            return "–"
        return self.name_of.get(address.lower(), f"{address[:6]}…{address[-4:]}")

    # ------------------------------------------------------------------ actions
    @staticmethod
    def completed_hours(day: str) -> int:
        """Hours of `day` (UTC) that have finished. 24 for past days, fewer for today.
        The contract refuses periods that end in the future, so today only covers finished hours."""
        start = int(datetime.fromisoformat(day).replace(tzinfo=timezone.utc).timestamp())
        return max(0, min(24, (int(time.time()) - start) // 3600))

    @staticmethod
    def profile_for(day: str) -> str:
        """Picks one of the 14 sample days as the generation profile for any date."""
        days = sorted(SAMPLE_DAYS)
        return day if day in SAMPLE_DAYS else days[datetime.fromisoformat(day).toordinal() % len(days)]

    def submit_reading(self, producer: str, day: str, fake: Optional[str]) -> Outcome:
        """Builds a reading for `day` from a sample generation profile (optionally faked) and submits it."""
        hours = self.completed_hours(day)
        if hours == 0:
            return Outcome(False, "No hour of this day has finished yet, so there is nothing to report. "
                                  "Choose an earlier day.")
        address = self.address[producer]
        profile = SAMPLE_DAYS[self.profile_for(day)][:hours]
        rows = [Reading(address, f"{day}T{r.hour:02d}:00", r.energy_kwh, r.irradiance) for r in profile]
        night_hour = 2 if hours > 2 else 0
        sunny = [r.hour for r in rows if r.irradiance > 0.2]
        spike_hour = 12 if hours > 12 else (sunny[-1] if sunny else rows[-1].hour)
        if fake == "night":
            rows = [Reading(address, r.timestamp, 80.0, 0.0) if r.hour == night_hour else r for r in rows]
        elif fake == "double":
            rows = [Reading(address, r.timestamp, r.energy_kwh * 2, r.irradiance) for r in rows]
        elif fake == "spike":
            rows = [Reading(address, r.timestamp, r.energy_kwh * 4 + 100, r.irradiance) if r.hour == spike_hour
                    else r for r in rows]
        start = int(datetime.fromisoformat(day).replace(tzinfo=timezone.utc).timestamp())
        end = start + hours * 3600
        submission = build_submission(address, rows, start, end)
        data_hash = hash_submission(submission)
        energy = submission_total_kwh(submission) + (500 if fake == "overclaim" else 0)
        if energy == 0:
            return Outcome(False, f"The farm produced no energy between 00:00 and {hours:02d}:00 UTC (no sunlight "
                                  "yet), so there is nothing to report. Choose an earlier day.")

        outcome = self.send(producer, self.certs.functions.submitReading(start, end, energy, data_hash))
        if outcome.ok:
            self.submissions[data_hash] = submission
            reading_id = self.certs.functions.totalReadings().call()
            span = "full day" if hours == 24 else f"00:00–{hours:02d}:00 UTC so far"
            outcome.message = (f"Reading #{reading_id} submitted: {energy:,} kWh for {fmt_day(start)} ({span}). "
                               f"Next: run the Data Checker to approve or flag it.")
        return outcome

    def run_data_checker(self) -> list[dict]:
        """Checks every pending reading with the real Data Checker rules and records the decision."""
        return [self.check_reading(r) for r in self.readings() if r["status"] == "Pending"]

    def check_reading(self, r: dict) -> dict:
        """Runs the Data Checker on one pending reading and records approve/flag on chain."""
        onchain = {"producer": r["producer"], "periodStart": r["start"], "periodEnd": r["end"],
                   "energyKWh": r["energy"], "dataHash": r["hash"]}
        capacity = self.roles.functions.getProducer(r["producer"]).call()[3]
        submission = self.submissions.get(r["hash"].lower())
        hours = self.hourly_checks(submission, capacity) if submission else []
        decision = decide(onchain, submission, capacity, self.hourly_history)
        before = self.certs.functions.totalCertificates().call()
        if decision.is_valid:
            outcome = self.send("Data Checker", self.certs.functions.approveReading(r["id"]))
            issued = self.certs.functions.totalCertificates().call() - before
            text = f"Approved: {issued} certificate(s) issued" if outcome.ok else outcome.message
            if outcome.ok:
                self.hourly_history.add(submission_rows(submission))
        else:
            issued = 0
            reason = summarize_reasons(decision.reasons)
            outcome = self.send("Data Checker", self.certs.functions.flagReading(r["id"], reason))
            text = "Flagged for the regulator" if outcome.ok else outcome.message
        return {"reading": r["id"], "farm": self.label(r["producer"]), "approved": decision.is_valid and outcome.ok,
                "result": text, "reasons": decision.reasons, "issued": issued, "hours": hours, "outcome": outcome}

    def hourly_checks(self, submission: dict, capacity_kw: float) -> list[dict]:
        """Result of each plausibility rule for each hour (for the step-by-step view)."""
        rows = []
        for row in submission_rows(submission):
            usual = self.hourly_history.average(row.producer_address, row.hour)
            night = check_night_generation(row)
            sun = check_output_vs_sunlight(row, capacity_kw)
            cap = check_capacity_limit(row, capacity_kw)
            spike = check_sudden_spike(row, usual)
            rows.append({"hour": row.timestamp[11:16], "kwh": row.energy_kwh, "sun": row.irradiance,
                         "expected": capacity_kw * row.irradiance, "night": night is None, "sunlight": sun is None,
                         "capacity": cap is None, "spike": spike is None,
                         "ok": not any((night, sun, cap, spike))})
        return rows

    # ------------------------------------------------------------------ visitor's own data
    def add_farm(self, name: str, location: str, capacity_kw: int) -> Outcome:
        """Registers a farm the visitor names (the regulator signs the transaction)."""
        name = name.strip()
        if not name or not location.strip():
            return Outcome(False, "Please enter a farm name and location.")
        if name in self.address:
            return Outcome(False, f"“{name}” is already used. Choose another name.")
        if len(self.custom_farms) >= len(CUSTOM_FARM_ACCOUNTS):
            return Outcome(False, "This demo allows three custom farms. Restart the demo to add more.")
        address = self.w3.eth.accounts[CUSTOM_FARM_ACCOUNTS[len(self.custom_farms)]]
        meter = f"MTR-{3001 + len(self.custom_farms)}"
        outcome = self.send("Regulator", self.roles.functions.registerProducer(
            address, name, meter, location.strip(), int(capacity_kw)),
            f"{name} registered by the regulator: {capacity_kw:,} kW, meter {meter}, {location.strip()}.")
        if outcome.ok:
            self.address[name] = address
            self.name_of[address.lower()] = name
            self.role_of[name] = "Producer"
            self.custom_farms.append(name)
        return outcome

    def capacity(self, producer: str) -> int:
        return self.roles.functions.getProducer(self.address[producer]).call()[3]

    def last_period_end(self, producer: str) -> int:
        return self.certs.functions.getLastPeriodEnd(self.address[producer]).call()

    def process_custom(self, producer: str, day: str, hours: list[tuple[int, float, float]],
                       claimed_kwh: Optional[int] = None) -> dict:
        """
        Full pipeline for data the visitor typed in:
          1. build the submission and its keccak256 fingerprint
          2. on-chain checks (submitReading)
          3. Data Checker (approve or flag), hour by hour
        Returns everything needed to show each stage.
        """
        address = self.address[producer]
        used = self.completed_hours(day)          # today: only finished hours
        rows = [Reading(address, f"{day}T{h:02d}:00", float(kwh), float(sun)) for h, kwh, sun in hours if h < used]
        start = int(datetime.fromisoformat(day).replace(tzinfo=timezone.utc).timestamp())
        end = start + used * 3600
        submission = build_submission(address, rows, start, end)
        metered = submission_total_kwh(submission)
        claimed = metered if claimed_kwh is None else int(claimed_kwh)
        capacity = self.capacity(producer)
        result = {
            "canonical": canonical_text(submission), "hash": hash_submission(submission),
            "metered": metered, "claimed": claimed, "start": start, "capacity": capacity,
            "max_possible": int(capacity * used * CAPACITY_MARGIN),
            "last_end": self.last_period_end(producer), "submit": None, "check": None, "hours_used": used,
        }
        if used == 0:
            result["submit"] = Outcome(False, "No hour of this day has finished yet. Choose an earlier day.")
            return result
        submit = self.send(producer, self.certs.functions.submitReading(start, end, claimed, result["hash"]),
                           f"Accepted by the smart contract as reading #"
                           f"{self.certs.functions.totalReadings().call() + 1}.")
        result["submit"] = submit
        if submit.ok:
            self.submissions[result["hash"]] = submission
            reading = self.readings()[-1]
            result["check"] = self.check_reading(reading)
            result["pending_after"] = self.certs.functions.getPendingEnergyKWh(address).call()
        return result

    def info(self) -> dict:
        """Technical facts for the sidebar."""
        return {
            "chain_id": self.w3.eth.chain_id, "block": self.w3.eth.block_number,
            "roles": self.roles.address, "certs": self.certs.address,
        }

    def act(self, actor: str, fn: Callable, success: str) -> Outcome:
        return self.send(actor, fn, success)

    # ------------------------------------------------------------------ reads
    def readings(self) -> list[dict]:
        out = []
        for i in range(1, self.certs.functions.totalReadings().call() + 1):
            r = self.certs.functions.getReading(i).call()
            out.append({"id": r[0], "producer": r[1], "start": r[2], "end": r[3], "energy": r[4],
                        "hash": "0x" + r[5].hex().removeprefix("0x"), "status": READING_STATUS[r[6]],
                        "note": r[7]})
        return out

    def certificates(self) -> list[dict]:
        out = []
        for i in range(1, self.certs.functions.totalCertificates().call() + 1):
            c = self.certs.functions.getCertificate(i).call()
            out.append({"id": c[0], "reading": c[1], "producer": c[2], "owner": c[3], "issued": c[4],
                        "status": CERT_STATUS[c[5]], "retiredBy": c[6], "note": c[7]})
        return out

    def certificates_of(self, actor: str) -> list[dict]:
        me = self.address[actor].lower()
        return [c for c in self.certificates() if c["owner"].lower() == me]

    def history(self, certificate_id: int) -> list[str]:
        events = []
        for ev in (self.certs.events.CertificateIssued, self.certs.events.CertificateTransferred,
                   self.certs.events.CertificateRetired):
            events += ev.get_logs(from_block=0, argument_filters={"certificateId": certificate_id})
        events.sort(key=lambda e: (e.blockNumber, e.logIndex))
        lines = []
        for e in events:
            when = fmt_time(self.w3.eth.get_block(e.blockNumber).timestamp)
            a = e.args
            if e.event == "CertificateIssued":
                lines.append((when, "Issued", f"to {self.label(a.producer)} from reading #{a.readingId}"))
            elif e.event == "CertificateTransferred":
                lines.append((when, "Sold", f"{self.label(a['from'])} → {self.label(a.to)}"))
            else:
                lines.append((when, "Retired", f"by {self.label(a.owner)}: “{a.note}”"))
        return lines

    def members(self) -> list[dict]:
        rows = []
        for name in ("Sunny Farm", "Windy Farm", *self.custom_farms):
            p = self.roles.functions.getProducer(self.address[name]).call()
            rows.append({"Name": name, "Role": "Producer (solar farm)", "Status": PRODUCER_STATUS[p[4]],
                         "Details": f"{p[3]} kW · meter {p[1]} · {p[2]}"})
        for name in ("Company X", "Company Y"):
            active = self.roles.functions.isBuyer(self.address[name]).call()
            rows.append({"Name": name, "Role": "Buyer (company)", "Status": "Active" if active else "Removed",
                         "Details": ""})
        rows.append({"Name": "Data Checker", "Role": "Oracle", "Status": "Active", "Details": "Checks meter data"})
        rows.append({"Name": "Regulator", "Role": "Energy authority", "Status": "Active", "Details": ""})
        return rows

    def producer_status(self, name: str) -> str:
        return PRODUCER_STATUS[self.roles.functions.getProducer(self.address[name]).call()[4]]

    def next_free_day(self, producer: str) -> Optional[str]:
        """First sample day after this farm's latest reading (readings must not overlap)."""
        last_end = self.certs.functions.getLastPeriodEnd(self.address[producer]).call()
        for day in sorted(SAMPLE_DAYS):
            start = int(datetime.fromisoformat(day).replace(tzinfo=timezone.utc).timestamp())
            if start >= last_end:
                return day
        return None

    def stats(self) -> dict:
        readings, certs = self.readings(), self.certificates()
        return {
            "certificates": len(certs),
            "retired": sum(c["status"] == "Retired" for c in certs),
            "kwh": sum(r["energy"] for r in readings if r["status"] == "Approved"),
            "readings": len(readings),
            "flagged": sum(r["status"] in ("Flagged", "Rejected") for r in readings),
            "pending": sum(r["status"] == "Pending" for r in readings),
            "paused": self.certs.functions.paused().call(),
        }
