"""
Unit tests for the Data Checker (no blockchain needed).

    data-checker/venv/bin/python -m pytest data-checker/tests -v
"""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from checker import (  # noqa: E402
    FAKE_KINDS, CheckResult, HourlyHistory, Reading, build_submission, canonical_text,
    check_capacity_limit, check_night_generation, check_output_vs_sunlight, check_sudden_spike,
    decide, hash_submission, inject_fake_readings, load_sample_csv, submission_rows,
    submission_total_kwh, summarize_reasons, validate_reading, MAX_REASON_LENGTH,
)
from evaluate import evaluate  # noqa: E402

FARM = "0x3C44CdDdB6a900fa2b585dd299e03d12FA4293BC"
CAPACITY = 500
START, END = 1767225600, 1767312000


def reading(kwh, irr, ts="2026-01-01T12:00"):
    return Reading(FARM, ts, kwh, irr)


# ----------------------------------------------------------------------
# Individual rules
# ----------------------------------------------------------------------

class TestNightRule:
    def test_flags_power_without_sunlight(self):
        assert "Night generation" in check_night_generation(reading(120, 0.0))

    def test_allows_zero_power_at_night(self):
        assert check_night_generation(reading(0, 0.0)) is None

    def test_allows_tiny_sensor_noise_at_night(self):
        assert check_night_generation(reading(0.5, 0.0)) is None  # exactly at the limit

    def test_ignores_daytime(self):
        assert check_night_generation(reading(300, 0.8)) is None


class TestSunlightRule:
    def test_flags_full_output_on_cloudy_day(self):
        assert "too high for sunlight" in check_output_vs_sunlight(reading(450, 0.15), CAPACITY)

    def test_allows_output_matching_sunlight(self):
        assert check_output_vs_sunlight(reading(380, 0.85), CAPACITY) is None

    def test_boundary_is_120_percent_of_expected(self):
        expected = CAPACITY * 0.5  # 250 kWh
        assert check_output_vs_sunlight(reading(expected * 1.2, 0.5), CAPACITY) is None
        assert check_output_vs_sunlight(reading(expected * 1.2 + 0.1, 0.5), CAPACITY) is not None

    def test_skipped_when_sunlight_is_too_weak_to_judge(self):
        # expected 500 * 0.009 = 4.5 kWh < MIN_EXPECTED_KWH, so this rule does not apply
        assert check_output_vs_sunlight(reading(9, 0.009), CAPACITY) is None


class TestCapacityRule:
    def test_flags_above_capacity(self):
        assert "Above capacity" in check_capacity_limit(reading(900, 1.0), CAPACITY)

    def test_allows_up_to_105_percent(self):
        assert check_capacity_limit(reading(525, 1.0), CAPACITY) is None
        assert check_capacity_limit(reading(525.1, 1.0), CAPACITY) is not None


class TestSpikeRule:
    def test_flags_more_than_three_times_usual(self):
        assert "Sudden spike" in check_sudden_spike(reading(901, 0.9), 300)

    def test_allows_three_times_usual(self):
        assert check_sudden_spike(reading(900, 0.9), 300) is None

    def test_skipped_without_history(self):
        assert check_sudden_spike(reading(10_000, 0.9), 0) is None


class TestValidateReading:
    def test_valid_reading_has_no_reasons(self):
        assert validate_reading(reading(380, 0.85), CAPACITY, 300) == CheckResult(True, [])

    def test_combines_all_failing_rules(self):
        result = validate_reading(reading(900, 1.0), CAPACITY, 200)
        assert not result.is_valid
        assert len(result.reasons) == 3  # sunlight, capacity, spike

    def test_negative_values_are_invalid(self):
        assert not validate_reading(reading(-1, 0.5), CAPACITY).is_valid
        assert not validate_reading(reading(10, -0.1), CAPACITY).is_valid

    def test_rejects_non_positive_capacity(self):
        with pytest.raises(ValueError):
            validate_reading(reading(1, 0.5), 0)

    def test_clean_sample_data_has_no_false_positives(self):
        rows = load_sample_csv(producer=FARM)
        assert len(rows) == 14 * 24
        assert all(validate_reading(r, CAPACITY).is_valid for r in rows)


# ----------------------------------------------------------------------
# History used by the spike rule
# ----------------------------------------------------------------------

class TestHourlyHistory:
    def test_needs_minimum_history_before_averaging(self):
        h = HourlyHistory()
        h.add([reading(100, 0.5), reading(200, 0.5)])
        assert h.average(FARM, 12) == 0.0
        h.add([reading(300, 0.5)])
        assert h.average(FARM, 12) == 200.0

    def test_is_per_producer_and_case_insensitive(self):
        h = HourlyHistory()
        h.add([reading(100, 0.5)] * 3)
        assert h.average(FARM.lower(), 12) == 100.0
        assert h.average("0xother", 12) == 0.0

    def test_keeps_only_recent_values(self):
        h = HourlyHistory()
        h.add([reading(1, 0.5)] * 30)
        h.add([reading(100, 0.5)] * 30)
        assert h.average(FARM, 12) == 100.0

    def test_save_and_load(self, tmp_path):
        h = HourlyHistory()
        h.add([reading(100, 0.5)] * 3)
        path = tmp_path / "history.json"
        h.save(path)
        assert HourlyHistory.load(path).average(FARM, 12) == 100.0
        assert HourlyHistory.load(tmp_path / "missing.json").data == {}


# ----------------------------------------------------------------------
# Submission format and fingerprint
# ----------------------------------------------------------------------

def sample_submission():
    return build_submission(FARM, [reading(380.5, 0.85), Reading(FARM, "2026-01-01T13:00", 0.0004, 0.0)],
                            START, END)


class TestFingerprint:
    def test_canonical_text_uses_integers_and_lowercase_address(self):
        assert canonical_text(sample_submission()) == (
            "0x3c44cdddb6a900fa2b585dd299e03d12fa4293bc|1767225600|1767312000|"
            "2026-01-01T12:00,380500,850;2026-01-01T13:00,0,0"
        )

    def test_hash_matches_solidity_and_ethers(self):
        # Reference value from ethers.keccak256(ethers.toUtf8Bytes(text)) in Node.js
        assert hash_submission(sample_submission()) == \
            "0x6787efc5af24064b7ee5f1f376b285f5760d99bffb0aeb54482d728506b266ad"

    def test_any_edit_changes_the_hash(self):
        original = hash_submission(sample_submission())
        edited = sample_submission()
        edited["rows"][0]["wh"] += 1
        assert hash_submission(edited) != original
        other_period = sample_submission()
        other_period["periodEnd"] += 1
        assert hash_submission(other_period) != original

    def test_totals_and_round_trip(self):
        s = sample_submission()
        assert submission_total_kwh(s) == 380
        rows = submission_rows(s)
        assert rows[0].energy_kwh == 380.5 and rows[0].irradiance == 0.85


# ----------------------------------------------------------------------
# Full decision for an on-chain reading
# ----------------------------------------------------------------------

def onchain_for(submission, **overrides):
    data = {
        "producer": submission["producer"], "periodStart": submission["periodStart"],
        "periodEnd": submission["periodEnd"], "energyKWh": submission_total_kwh(submission),
        "dataHash": hash_submission(submission),
    }
    data.update(overrides)
    return data


def honest_day():
    rows = [r for r in load_sample_csv(producer=FARM) if r.timestamp.startswith("2026-01-03")]
    return build_submission(FARM, rows, START, END)


class TestDecide:
    def test_approves_honest_day(self):
        s = honest_day()
        assert decide(onchain_for(s), s, CAPACITY).is_valid

    def test_flags_missing_raw_data(self):
        s = honest_day()
        assert decide(onchain_for(s), None, CAPACITY).reasons == ["Raw data not provided"]

    def test_flags_edited_raw_data(self):
        s = honest_day()
        onchain = onchain_for(s)
        s["rows"][10]["wh"] += 50_000  # edited after submitting
        assert decide(onchain, s, CAPACITY).reasons == ["Raw data does not match the on-chain fingerprint"]

    def test_flags_overclaiming(self):
        s = honest_day()
        result = decide(onchain_for(s, energyKWh=submission_total_kwh(s) + 500), s, CAPACITY)
        assert any("Claimed" in r for r in result.reasons)

    def test_flags_wrong_producer_or_period(self):
        s = honest_day()
        s["producer"] = "0x" + "11" * 20
        onchain = onchain_for(s, producer=FARM)
        assert "different producer" in decide(onchain, s, CAPACITY).reasons[0]

        s = honest_day()
        assert any("different period" in r for r in decide(onchain_for(s, periodEnd=END + 1), s, CAPACITY).reasons)

    def test_flags_empty_submission(self):
        s = build_submission(FARM, [], START, END)
        assert any("no rows" in r for r in decide(onchain_for(s), s, CAPACITY).reasons)

    def test_flags_implausible_hours(self):
        s = honest_day()
        s["rows"][2] = {"t": "2026-01-03T02:00", "wh": 80_000, "irr": 0}  # power at 2 am
        result = decide(onchain_for(s), s, CAPACITY)
        assert not result.is_valid and "Night generation" in result.reasons[0]

    def test_uses_history_for_spikes(self):
        s = honest_day()
        history = HourlyHistory()
        history.add([Reading(FARM, "2026-01-01T12:00", 50, 0.9)] * 3)
        result = decide(onchain_for(s), s, CAPACITY, history)
        assert any("Sudden spike" in r for r in result.reasons)


class TestSummarizeReasons:
    def test_single_and_multiple(self):
        assert summarize_reasons(["a"]) == "a"
        assert summarize_reasons(["a", "b"]) == "a (+1 more issue)"
        assert summarize_reasons(["a", "b", "c"]) == "a (+2 more issues)"

    def test_truncates_long_reasons(self):
        text = summarize_reasons(["x" * 500])
        assert len(text) == MAX_REASON_LENGTH and text.endswith("...")


# ----------------------------------------------------------------------
# Fake data and evaluation
# ----------------------------------------------------------------------

class TestEvaluation:
    def test_injection_is_repeatable_and_labelled(self):
        rows = load_sample_csv(producer=FARM)
        a, labels_a = inject_fake_readings(rows, 0.2, seed=7)
        b, labels_b = inject_fake_readings(rows, 0.2, seed=7)
        assert a == b and labels_a == labels_b
        assert set(filter(None, labels_a)) <= set(FAKE_KINDS)
        assert all((x == y) == (lab is None) or y.energy_kwh == 0
                   for x, y, lab in zip(rows, a, labels_a))

    def test_catches_all_obvious_fakes_without_false_alarms(self):
        result = evaluate(load_sample_csv(producer=FARM), CAPACITY, 0.1, range(10))
        for kind in ("night", "double", "spike"):
            caught, total = result["per_kind"][kind]
            assert total > 0 and caught == total
        assert result["false_positive_rate"] == 0.0
