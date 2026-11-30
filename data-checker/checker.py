"""
Data Checker core (off-chain oracle logic, no blockchain code here)

Validates solar generation data BEFORE any certificate is created.
A blockchain keeps records safe from later edits, but it cannot tell whether
the data was true when it was entered. This module fills that gap.

What lives here (pure Python, easy to unit test):
    - Reading / CheckResult data types
    - The four plausibility rules and validate_reading()
    - The submission file format and its keccak256 fingerprint (dataHash),
      computed exactly like Solidity's keccak256(bytes(text))
    - decide(): the full approve-or-flag decision for one on-chain reading
    - Dataset loaders (bundled sample CSV and the Kaggle solar dataset)
    - inject_fake_readings(): creates labelled fake data for evaluation

Blockchain I/O lives in oracle.py (Data Checker) and producer.py (farm side).

Run a quick demo on sample readings:
    python data-checker/checker.py
"""

from __future__ import annotations

import csv
import json
import random
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from statistics import mean
from typing import Dict, Iterable, List, Optional, Tuple

from eth_utils import keccak

# ----------------------------------------------------------------------
# Thresholds for the plausibility rules
# ----------------------------------------------------------------------
NIGHT_IRRADIANCE_LIMIT = 0.01      # sunlight below this (kW/m2) counts as "no sun"
NIGHT_POWER_LIMIT_KW = 0.5         # power above this at night is suspicious
MAX_EFFICIENCY_RATIO = 1.2         # output may be at most 120% of what the sunlight explains
MIN_EXPECTED_KWH = 5.0             # below this the sunlight rule is too noisy to apply
CAPACITY_MARGIN = 1.05             # output may not exceed 105% of installed capacity (matches the contract)
SPIKE_FACTOR = 3.0                 # output more than 3x the farm's usual level at that hour
MIN_HISTORY_FOR_SPIKE = 3          # need this many past values before judging spikes

# Flag reasons are stored on chain, so keep them short to save gas
MAX_REASON_LENGTH = 200

REPO_ROOT = Path(__file__).resolve().parent.parent
SUBMISSIONS_DIR = REPO_ROOT / "data" / "submissions"
SAMPLE_CSV = REPO_ROOT / "data" / "sample" / "sunny_farm_hourly.csv"


@dataclass
class Reading:
    """One hourly generation reading from a producer."""
    producer_address: str
    timestamp: str          # ISO time of the start of the hour, e.g. 2026-01-01T12:00
    energy_kwh: float       # energy the producer reports for that hour
    irradiance: float       # sunlight level from the weather sensor, kW/m2 (1.0 = full sun)
    module_temp_c: Optional[float] = None

    @property
    def hour(self) -> int:
        return int(self.timestamp[11:13])


@dataclass
class CheckResult:
    """Outcome of validating one reading (or one whole submission)."""
    is_valid: bool
    reasons: List[str] = field(default_factory=list)  # empty when valid, otherwise why it was flagged


# ----------------------------------------------------------------------
# Plausibility rules (each returns a reason string if the rule fails)
# ----------------------------------------------------------------------

def check_night_generation(reading: Reading) -> Optional[str]:
    """Flags power reported when there is no sunlight (e.g. 2 am)."""
    if reading.irradiance < NIGHT_IRRADIANCE_LIMIT and reading.energy_kwh > NIGHT_POWER_LIMIT_KW:
        return f"Night generation: {reading.energy_kwh:g} kWh with no sunlight at {reading.timestamp}"
    return None


def check_output_vs_sunlight(reading: Reading, capacity_kw: float) -> Optional[str]:
    """Flags output that is too high for the measured sunlight (e.g. cloudy day, full output)."""
    # Irradiance is in kW/m2, where 1.0 is full sun. A farm in full sun makes
    # roughly its capacity, so expected output is capacity x irradiance.
    expected_kwh = capacity_kw * reading.irradiance
    if (reading.irradiance >= NIGHT_IRRADIANCE_LIMIT
            and expected_kwh >= MIN_EXPECTED_KWH
            and reading.energy_kwh > expected_kwh * MAX_EFFICIENCY_RATIO):
        return (f"Output too high for sunlight at {reading.timestamp}: "
                f"{reading.energy_kwh:g} kWh vs ~{expected_kwh:.0f} expected")
    return None


def check_capacity_limit(reading: Reading, capacity_kw: float) -> Optional[str]:
    """Flags output above what the installed panels can physically produce."""
    # For an hourly reading, kWh can never be more than the kW capacity (plus a small margin)
    limit = capacity_kw * CAPACITY_MARGIN
    if reading.energy_kwh > limit:
        return f"Above capacity at {reading.timestamp}: {reading.energy_kwh:g} kWh, limit {limit:.0f}"
    return None


def check_sudden_spike(reading: Reading, recent_average_kwh: float) -> Optional[str]:
    """Flags output far above the farm's own recent average at the same hour."""
    if recent_average_kwh > 0 and reading.energy_kwh > recent_average_kwh * SPIKE_FACTOR:
        return (f"Sudden spike at {reading.timestamp}: {reading.energy_kwh:g} kWh is over "
                f"{SPIKE_FACTOR:g}x the usual {recent_average_kwh:.0f}")
    return None


def validate_reading(reading: Reading, capacity_kw: float, recent_average_kwh: float = 0.0) -> CheckResult:
    """Runs every rule on one hourly reading and combines the results."""
    if capacity_kw <= 0:
        raise ValueError("capacity_kw must be positive")
    if reading.energy_kwh < 0 or reading.irradiance < 0:
        return CheckResult(False, [f"Negative value at {reading.timestamp}"])
    checks = [
        check_night_generation(reading),
        check_output_vs_sunlight(reading, capacity_kw),
        check_capacity_limit(reading, capacity_kw),
        check_sudden_spike(reading, recent_average_kwh),
    ]
    reasons = [r for r in checks if r is not None]
    return CheckResult(is_valid=not reasons, reasons=reasons)


# ----------------------------------------------------------------------
# Usual output per hour of day (input for the spike rule)
# ----------------------------------------------------------------------

class HourlyHistory:
    """
    Remembers each producer's approved hourly output so the spike rule can
    compare a new reading with what this farm usually makes at that hour.
    Stored as JSON so the oracle keeps its memory between runs.
    """

    def __init__(self, data: Optional[Dict[str, Dict[str, List[float]]]] = None):
        # {producer_address_lower: {"hour": [kwh, kwh, ...]}}
        self.data = data or {}

    def average(self, producer: str, hour: int) -> float:
        values = self.data.get(producer.lower(), {}).get(str(hour), [])
        return mean(values) if len(values) >= MIN_HISTORY_FOR_SPIKE else 0.0

    def add(self, rows: Iterable[Reading], keep_last: int = 30) -> None:
        for r in rows:
            values = self.data.setdefault(r.producer_address.lower(), {}).setdefault(str(r.hour), [])
            values.append(r.energy_kwh)
            del values[:-keep_last]

    @classmethod
    def load(cls, path: Path) -> "HourlyHistory":
        return cls(json.loads(path.read_text())) if path.exists() else cls()

    def save(self, path: Path) -> None:
        path.write_text(json.dumps(self.data, indent=1))


# ----------------------------------------------------------------------
# Submission format and fingerprint (dataHash)
# ----------------------------------------------------------------------
#
# A producer's submission is a JSON file with the raw hourly data behind one
# on-chain reading. Values are stored as INTEGERS (Wh and W/m2) so Python and
# JavaScript produce the exact same text, and therefore the same hash.
#
#   {
#     "producer": "0xabc...",
#     "periodStart": 1767225600,          # unix seconds
#     "periodEnd":   1767312000,
#     "rows": [ {"t": "2026-01-01T12:00", "wh": 380000, "irr": 850}, ... ]
#   }
#
# The canonical text is
#   "<producer lowercase>|<periodStart>|<periodEnd>|<t>,<wh>,<irr>;<t>,<wh>,<irr>;..."
# and dataHash = keccak256(utf8(canonical text)), identical to Solidity
# keccak256(bytes(text)) and ethers.keccak256(ethers.toUtf8Bytes(text)).
# Because producer and period are part of the text, the same raw data
# cannot be reused for another farm or another time window.

def canonical_text(submission: dict) -> str:
    rows = ";".join(f"{row['t']},{int(row['wh'])},{int(row['irr'])}" for row in submission["rows"])
    return f"{submission['producer'].lower()}|{int(submission['periodStart'])}|{int(submission['periodEnd'])}|{rows}"


def hash_submission(submission: dict) -> str:
    """Returns the 0x-prefixed keccak256 fingerprint stored on chain as dataHash."""
    return "0x" + keccak(text=canonical_text(submission)).hex()


def submission_total_kwh(submission: dict) -> int:
    """Whole kWh covered by the submission (what the producer may claim on chain)."""
    return sum(int(row["wh"]) for row in submission["rows"]) // 1000


def submission_rows(submission: dict) -> List[Reading]:
    """Converts the integer rows of a submission back into Reading objects."""
    return [Reading(submission["producer"], row["t"], int(row["wh"]) / 1000, int(row["irr"]) / 1000)
            for row in submission["rows"]]


def build_submission(producer: str, rows: List[Reading], period_start: int, period_end: int) -> dict:
    """Builds a submission dict from hourly readings (used by producer.py)."""
    return {
        "producer": producer,
        "periodStart": int(period_start),
        "periodEnd": int(period_end),
        "rows": [{"t": r.timestamp, "wh": round(r.energy_kwh * 1000), "irr": round(r.irradiance * 1000)}
                 for r in rows],
    }


# ----------------------------------------------------------------------
# Full decision for one on-chain reading
# ----------------------------------------------------------------------

def decide(onchain: dict, submission: Optional[dict], capacity_kw: float,
           history: Optional[HourlyHistory] = None) -> CheckResult:
    """
    Decides whether an on-chain reading should be approved or flagged.

    onchain: {"producer", "periodStart", "periodEnd", "energyKWh", "dataHash"}
             as read from CertificateRegistry.getReading()
    submission: the producer's raw data file, or None if it was never provided

    Checks, in order:
      1. The raw data exists and its fingerprint matches the on-chain dataHash
         (proves nobody edited the data after submitting).
      2. Producer and period in the file match the on-chain reading.
      3. The claimed energy equals the metered total (no over-claiming).
      4. Every hourly row passes the four plausibility rules.
    """
    history = history or HourlyHistory()
    if submission is None:
        return CheckResult(False, ["Raw data not provided"])

    if hash_submission(submission).lower() != onchain["dataHash"].lower():
        return CheckResult(False, ["Raw data does not match the on-chain fingerprint"])

    reasons: List[str] = []
    if submission["producer"].lower() != onchain["producer"].lower():
        reasons.append("Raw data belongs to a different producer")
    if (int(submission["periodStart"]) != int(onchain["periodStart"])
            or int(submission["periodEnd"]) != int(onchain["periodEnd"])):
        reasons.append("Raw data covers a different period")
    if not submission["rows"]:
        reasons.append("Raw data has no rows")

    metered = submission_total_kwh(submission)
    if int(onchain["energyKWh"]) != metered:
        reasons.append(f"Claimed {onchain['energyKWh']} kWh but meter data totals {metered} kWh")

    for row in submission_rows(submission):
        result = validate_reading(row, capacity_kw, history.average(row.producer_address, row.hour))
        reasons.extend(result.reasons)

    return CheckResult(is_valid=not reasons, reasons=reasons)


def summarize_reasons(reasons: List[str]) -> str:
    """Short, single-line reason for flagReading (stored on chain)."""
    text = reasons[0]
    if len(reasons) > 1:
        text += f" (+{len(reasons) - 1} more issue{'s' if len(reasons) > 2 else ''})"
    return text if len(text) <= MAX_REASON_LENGTH else text[:MAX_REASON_LENGTH - 3] + "..."


# ----------------------------------------------------------------------
# Datasets
# ----------------------------------------------------------------------

def load_sample_csv(path: Path = SAMPLE_CSV, producer: str = "") -> List[Reading]:
    """Loads the bundled hourly sample (columns: timestamp, energy_kwh, irradiance, module_temp_c)."""
    with open(path, newline="") as f:
        return [Reading(producer, row["timestamp"], float(row["energy_kwh"]), float(row["irradiance"]),
                        float(row["module_temp_c"]) if row.get("module_temp_c") else None)
                for row in csv.DictReader(f)]


def load_kaggle_hourly(generation_csv: Path, weather_csv: Path, producer: str = "",
                       scale_to_kw: float = 1.0) -> List[Reading]:
    """
    Loads the Kaggle "Solar Power Generation Data" files for one plant
    (e.g. Plant_1_Generation_Data.csv + Plant_1_Weather_Sensor_Data.csv) and
    turns them into hourly readings.

    The generation file has AC_POWER (kW) per inverter every 15 minutes, so
    hourly energy = sum over inverters and 15-min slots of AC_POWER x 0.25 h.
    IRRADIATION in the weather file is already kW/m2. scale_to_kw lets you
    scale the plant down to the capacity registered on chain.
    """
    import pandas as pd

    gen = pd.read_csv(generation_csv)
    weather = pd.read_csv(weather_csv)
    gen["DATE_TIME"] = pd.to_datetime(gen["DATE_TIME"], dayfirst=True, format="mixed")
    weather["DATE_TIME"] = pd.to_datetime(weather["DATE_TIME"], format="mixed")

    gen["hour"] = gen["DATE_TIME"].dt.floor("h")
    weather["hour"] = weather["DATE_TIME"].dt.floor("h")
    energy = (gen.groupby("hour")["AC_POWER"].sum() * 0.25 * scale_to_kw).rename("energy_kwh")
    sun = weather.groupby("hour").agg(irradiance=("IRRADIATION", "mean"),
                                      module_temp_c=("MODULE_TEMPERATURE", "mean"))
    hourly = sun.join(energy, how="inner").dropna().sort_index()

    return [Reading(producer, ts.strftime("%Y-%m-%dT%H:%M"), round(float(r.energy_kwh), 3),
                    round(float(r.irradiance), 3), round(float(r.module_temp_c), 1))
            for ts, r in hourly.iterrows()]


def group_by_day(rows: List[Reading]) -> Dict[str, List[Reading]]:
    days: Dict[str, List[Reading]] = defaultdict(list)
    for r in rows:
        days[r.timestamp[:10]].append(r)
    return dict(days)


# ----------------------------------------------------------------------
# Evaluation helper: labelled fake data
# ----------------------------------------------------------------------

FAKE_KINDS = ("night", "double", "spike", "subtle")


def inject_fake_readings(rows: List[Reading], fraction: float = 0.05,
                         seed: int = 42) -> Tuple[List[Reading], List[Optional[str]]]:
    """
    Changes a share of real readings into fake ones to measure how many the
    checker catches. Returns (rows, labels) where labels[i] is the kind of
    fake (see FAKE_KINDS) or None if row i is genuine.

      night  : power reported while the sensor shows no sunlight
      double : output doubled (classic over-reporting)
      spike  : output x4 + 100 kWh (a sudden, implausible jump)
      subtle : output +20% (hard case: stays inside normal panel efficiency,
               included to show the limits of rule-based checks)
    """
    rng = random.Random(seed)  # fixed seed so results can be repeated
    faked: List[Reading] = []
    labels: List[Optional[str]] = []
    for r in rows:
        kind = None
        if rng.random() < fraction:
            kind = rng.choice(FAKE_KINDS)
            if kind == "night":
                r = Reading(r.producer_address, r.timestamp, max(r.energy_kwh, 50.0), 0.0, r.module_temp_c)
            elif kind == "double":
                r = Reading(r.producer_address, r.timestamp, r.energy_kwh * 2, r.irradiance, r.module_temp_c)
            elif kind == "subtle":
                r = Reading(r.producer_address, r.timestamp, r.energy_kwh * 1.2, r.irradiance, r.module_temp_c)
            else:
                r = Reading(r.producer_address, r.timestamp, r.energy_kwh * 4 + 100, r.irradiance, r.module_temp_c)
        faked.append(r)
        labels.append(kind)
    return faked, labels


# ----------------------------------------------------------------------
# Demo
# ----------------------------------------------------------------------

def _demo() -> None:
    """Checks a few sample readings for a 500 kW farm and prints the decision for each."""
    capacity_kw = 500
    usual_kwh = 300  # the farm's typical output around midday
    farm = "0xSunnyFarm"
    samples = [
        ("Sunny midday, normal output", Reading(farm, "2026-01-01T12:00", 380, 0.85)),
        ("Cloudy afternoon, low output", Reading(farm, "2026-01-01T15:00", 90, 0.20)),
        ("2 am, power reported",         Reading(farm, "2026-01-02T02:00", 120, 0.00)),
        ("Cloudy, but full output",      Reading(farm, "2026-01-02T13:00", 450, 0.15)),
        ("More than panels can make",    Reading(farm, "2026-01-02T12:00", 900, 1.00)),
    ]
    print(f"Data Checker demo  (farm capacity {capacity_kw} kW, usual output {usual_kwh} kWh)\n")
    for label, reading in samples:
        result = validate_reading(reading, capacity_kw, usual_kwh)
        decision = "APPROVE" if result.is_valid else "FLAG"
        print(f"[{decision:7}] {label}: {reading.energy_kwh:g} kWh, sunlight {reading.irradiance}")
        for reason in result.reasons:
            print(f"           - {reason}")

    submission = build_submission("0x" + "ab" * 20, [r for _, r in samples[:2]], 1767225600, 1767312000)
    print(f"\nSubmission fingerprint (dataHash): {hash_submission(submission)}")


if __name__ == "__main__":
    _demo()
