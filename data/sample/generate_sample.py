"""
Generates data/sample/sunny_farm_hourly.csv: 14 days of SYNTHETIC hourly data
for a 500 kW solar farm in Phoenix in January. It lets the demo, oracle and
tests run without downloading the Kaggle dataset. Values follow a simple
physical model (sun curve x daily cloud cover x panel efficiency) and the
random seed is fixed, so the file is always identical.

    python data/sample/generate_sample.py
"""
import csv
import math
import random
from datetime import datetime, timedelta
from pathlib import Path

CAPACITY_KW = 500
SUNRISE, SUNSET = 7.0, 18.0     # local hours, January in Phoenix
OUT = Path(__file__).with_name("sunny_farm_hourly.csv")


def main() -> None:
    rng = random.Random(540)
    start = datetime(2026, 1, 1)
    with open(OUT, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["timestamp", "energy_kwh", "irradiance", "module_temp_c"])
        for day in range(14):
            clouds = rng.choice([1.0, 1.0, 0.95, 0.85, 0.6, 0.35])   # daily cloud cover factor
            for hour in range(24):
                mid = hour + 0.5
                sun = math.sin(math.pi * (mid - SUNRISE) / (SUNSET - SUNRISE)) if SUNRISE < mid < SUNSET else 0.0
                irradiance = max(0.0, 0.92 * sun * clouds * rng.uniform(0.92, 1.05))
                efficiency = rng.uniform(0.86, 0.97)                # inverter + temperature losses
                energy = CAPACITY_KW * irradiance * efficiency
                temp = 8 + 30 * irradiance + rng.uniform(-1, 1)
                ts = start + timedelta(days=day, hours=hour)
                w.writerow([ts.strftime("%Y-%m-%dT%H:%M"), f"{energy:.3f}", f"{irradiance:.3f}", f"{temp:.1f}"])
    print(f"Wrote {OUT}")


if __name__ == "__main__":
    main()
