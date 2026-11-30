"""
Evaluation: how well does the Data Checker catch fake readings?

    python data-checker/evaluate.py                       # bundled sample data
    python data-checker/evaluate.py --kaggle data/Plant_1_Generation_Data.csv \
                                    data/Plant_1_Weather_Sensor_Data.csv --capacity 7000

Method:
    1. Load genuine hourly readings.
    2. Learn the farm's usual output per hour of day from the genuine data
       (input for the spike rule).
    3. Turn a random share of readings into labelled fakes with
       inject_fake_readings() (night power, doubled output, sudden spike).
    4. Run validate_reading() on every reading and compare with the labels.
    5. Repeat over several random seeds and report the totals.

Writes a Markdown summary to data-checker/results/evaluation.md.
"""

from __future__ import annotations

import argparse
from collections import Counter
from pathlib import Path

from checker import (FAKE_KINDS, HourlyHistory, SAMPLE_CSV, inject_fake_readings,
                     load_kaggle_hourly, load_sample_csv, validate_reading)

RESULTS = Path(__file__).resolve().parent / "results" / "evaluation.md"


def evaluate(rows, capacity_kw: float, fraction: float, seeds: range) -> dict:
    history = HourlyHistory()
    history.add(rows)  # usual output per hour, learned from genuine data
    producer = rows[0].producer_address

    caught, total = Counter(), Counter()
    false_positives = genuine = 0
    for seed in seeds:
        faked, labels = inject_fake_readings(rows, fraction, seed)
        for original, row, label in zip(rows, faked, labels):
            # A "fake" that does not change the energy (e.g. doubling 0 kWh at night) is not a fake
            if label and row.energy_kwh == original.energy_kwh and row.irradiance == original.irradiance:
                label = None
            flagged = not validate_reading(row, capacity_kw, history.average(producer, row.hour)).is_valid
            if label:
                total[label] += 1
                caught[label] += flagged
            else:
                genuine += 1
                false_positives += flagged

    tp = sum(caught.values())
    fakes = sum(total.values())
    return {
        "per_kind": {k: (caught[k], total[k]) for k in FAKE_KINDS},
        "recall": tp / fakes if fakes else 0.0,
        "precision": tp / (tp + false_positives) if tp + false_positives else 0.0,
        "false_positive_rate": false_positives / genuine if genuine else 0.0,
        "fakes": fakes, "genuine": genuine, "false_positives": false_positives,
    }


def to_markdown(result: dict, source: str, capacity_kw: float, fraction: float, n_seeds: int) -> str:
    lines = [
        "# Data Checker evaluation",
        "",
        f"- Data: {source}",
        f"- Farm capacity: {capacity_kw:g} kW",
        f"- Fake share per run: {fraction:.0%}, runs (random seeds): {n_seeds}",
        f"- Readings checked: {result['fakes'] + result['genuine']} "
        f"({result['fakes']} fake, {result['genuine']} genuine)",
        "",
        "| Fake type | Caught | Total | Detection rate |",
        "|---|---|---|---|",
    ]
    for kind, (c, t) in result["per_kind"].items():
        lines.append(f"| {kind} | {c} | {t} | {c / t:.1%} |" if t else f"| {kind} | 0 | 0 | n/a |")
    lines += [
        "",
        f"**Overall detection rate (recall): {result['recall']:.1%}**  ",
        f"**Precision: {result['precision']:.1%}**  ",
        f"**False positive rate on genuine readings: {result['false_positive_rate']:.2%}** "
        f"({result['false_positives']} of {result['genuine']})",
        "",
    ]
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description="Measure the Data Checker's detection rate")
    parser.add_argument("--kaggle", nargs=2, metavar=("GENERATION_CSV", "WEATHER_CSV"))
    parser.add_argument("--capacity", type=float, default=500, help="farm capacity in kW")
    parser.add_argument("--fraction", type=float, default=0.10, help="share of readings to fake")
    parser.add_argument("--seeds", type=int, default=50, help="number of random runs")
    args = parser.parse_args()

    if args.kaggle:
        rows = load_kaggle_hourly(Path(args.kaggle[0]), Path(args.kaggle[1]), "0xfarm")
        source = f"Kaggle solar dataset ({Path(args.kaggle[0]).name})"
    else:
        rows = load_sample_csv(SAMPLE_CSV, "0xfarm")
        source = f"bundled synthetic sample ({SAMPLE_CSV.name}, 14 days hourly)"

    result = evaluate(rows, args.capacity, args.fraction, range(args.seeds))
    report = to_markdown(result, source, args.capacity, args.fraction, args.seeds)
    RESULTS.parent.mkdir(exist_ok=True)
    RESULTS.write_text(report)
    print(report)
    print(f"Saved {RESULTS}")


if __name__ == "__main__":
    main()
