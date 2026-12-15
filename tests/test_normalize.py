"""Tests for normalize.py: small examples, plus every report in data/dataset/labels/."""

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(ROOT))
from normalize import normalize_report, normalize_test, parse_range, unit_conversion  # noqa: E402

LABEL_FILES = sorted((ROOT / "data" / "dataset" / "labels").glob("*.json"))


def norm(name, value, unit=None, ref=None, sex=None):
    result, _ = normalize_test(
        {"name": name, "value": value, "unit": unit, "reference_range": ref}, sex
    )
    return result


# ---------- Small examples ----------

@pytest.mark.parametrize("printed, std", [
    ("HGB", "hemoglobin"), ("Hb", "hemoglobin"), ("Haemoglobin (Hb)", "hemoglobin"),
    ("TLC", "wbc"), ("WBC Count", "wbc"), ("S.G.P.T.", "alt"), ("  sgpt ", "alt"),
])
def test_synonyms(printed, std):
    assert norm(printed, "1")["std_name"] == std


def test_values():
    assert norm("WBC", "7,500", "/cmm")["value_std"] == 7.5
    assert norm("Hemoglobin", "10.4 L", "g/dL")["value_std"] == 10.4
    assert norm("Hemoglobin", "18.2*", "g/dL")["value_std"] == 18.2
    assert norm("Hemoglobin", "18.2H", "g/dL")["value_std"] == 18.2


def test_dengue_results():
    r = norm("Dengue NS1 Antigen (ELISA)", "Positive (3.42)", "Index", "Neg < 0.90; Pos > 1.10")
    assert (r["result_positive"], r["index_value"], r["value_std"]) == (True, 3.42, None)
    assert norm("DENGUE IGM", "Reactive")["result_positive"] is True
    assert norm("DENGUE IGM", "POSITIVE")["result_positive"] is True
    assert norm("DENGUE IGM", "Non-Reactive")["result_positive"] is False
    assert norm("DENGUE IGM", "NEGATIVE")["result_positive"] is False


@pytest.mark.parametrize("name, unit, unit_std, factor", [
    ("Platelets", "/cmm", "10^3/uL", 1 / 1000),
    ("Hemoglobin", "g/L", "g/dL", 0.1),
    ("HCT", "L/L", "%", 100),
    ("Bilirubin Total", "µmol/L", "mg/dL", 1 / 17.1),
    ("Creatinine", "umol/L", "mg/dL", 1 / 88.4),
    ("Uric Acid", "µmol/L", "mg/dL", 1 / 59.48),
    ("Urea", "mmol/L", "mg/dL", 6.006),
    ("Glucose Random", "mmol/L", "mg/dL", 18.016),
    ("WBC", "×10⁹/L", "10^3/uL", 1),
    ("Sodium", "mmol/L", "mmol/L", 1),  # already standard: unchanged
])
def test_unit_conversions(name, unit, unit_std, factor):
    std_name = norm(name, "1")["std_name"]
    assert unit_conversion(std_name, unit) == pytest.approx((unit_std, factor))


@pytest.mark.parametrize("text, sex, expected", [
    ("13.0 - 17.0", None, (13.0, 17.0)),
    ("130 – 170", None, (130, 170)),
    ("13.0-17.0", None, (13.0, 17.0)),
    ("150,000 - 450,000", None, (150000, 450000)),
    ("< 140", None, (None, 140)),
    ("> 60", None, (60, None)),
    ("M: 13.0-17.0  F: 12.0-15.5", "M", (13.0, 17.0)),
    ("M: 13.0-17.0  F: 12.0-15.5", "F", (12.0, 15.5)),
    ("M: 13.0-17.0  F: 12.0-15.5", None, (None, None)),
    ("Neg < 0.90; Pos > 1.10", None, (None, None)),
    ("NEGATIVE", None, (None, None)),
])
def test_ranges(text, sex, expected):
    assert parse_range(text, sex) == expected


def test_range_is_converted_and_flag_computed():
    r = norm("Hemoglobin", "109", "g/L", "130 – 170")
    assert (r["value_std"], r["ref_low"], r["ref_high"], r["flag"]) == (10.9, 13.0, 17.0, "L")


def test_bun_adds_urea_row():
    report = {"tests": [{"name": "BUN", "value": "20", "unit": "mg/dL", "reference_range": "7.0-21.0"}]}
    tests = normalize_report(report)["tests"]
    assert [t["std_name"] for t in tests] == ["bun", "urea"]
    assert tests[1]["value_std"] == pytest.approx(42.8)


def test_unknown_test_is_kept_with_warning():
    out = normalize_report({"tests": [{"name": "Vitamin Q", "value": "5"}]})
    assert out["tests"][0]["std_name"] is None
    assert out["tests"][0]["value_std"] == 5
    assert "Vitamin Q" in out["warnings"][0]


# ---------- Every labelled report ----------

def last_digit_step(printed: str) -> float:
    """'4.4' -> 0.1, '30' -> 1, '6,401' -> 1: the size of one step in the last printed digit."""
    number = printed.replace(",", "").split()[0]
    decimals = len(number.split(".")[1]) if "." in number else 0
    return 10 ** -decimals


@pytest.mark.parametrize("label_file", LABEL_FILES, ids=lambda p: p.stem)
def test_matches_label(label_file):
    label = json.loads(label_file.read_text())
    sex = label["patient"]["sex"]
    for t in label["tests"]:
        printed = {"name": t["name_printed"], "value": t["value_printed"],
                   "unit": t["unit_printed"], "reference_range": t["ref_printed"]}
        result, _ = normalize_test(printed, sex)
        where = f"{label_file.stem} / {t['name_printed']} = {t['value_printed']!r}"

        assert result["std_name"] == t["std_name"], where

        if t["value_std"] is None:  # qualitative (dengue) result
            assert result["value_std"] is None, where
            assert result["result_positive"] == t["result_positive"], where
            continue

        # Allowed error: 1 %, or one step of the last printed digit (converted), whichever is
        # bigger. Printed values are rounded (0.485 L/L is printed "0.49"), so the hidden digits
        # can't be recovered; the labels are also rounded (urea is stored in whole mg/dL).
        _, factor = unit_conversion(t["std_name"], t["unit_printed"])
        tolerance = max(0.01 * abs(t["value_std"]), last_digit_step(t["value_printed"]) * factor)
        assert result["value_std"] == pytest.approx(t["value_std"], abs=tolerance), where
