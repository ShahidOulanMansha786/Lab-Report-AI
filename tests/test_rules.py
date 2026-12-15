"""Tests for rules.py. No AI: they use the ground-truth labels and hand-made values."""

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(ROOT))
from rules import evaluate  # noqa: E402

LABELS = [json.loads(p.read_text()) for p in sorted((ROOT / "data/dataset/labels").glob("*.json"))]

# Typical lab reference ranges (low, high), used by the hand-made tests.
REF = {
    "hemoglobin": (12.0, 15.5), "wbc": (4.0, 11.0), "platelets": (150, 450), "hct": (36, 46),
    "neutrophils": (40, 75), "mcv": (80, 100), "potassium": (3.5, 5.1), "sodium": (135, 145),
    "glucose_fasting": (70, 99), "glucose_random": (None, 140), "hba1c": (4.0, 5.6),
    "egfr": (60, None), "creatinine": (0.6, 1.1), "bun": (7, 21), "alt": (0, 40), "alp": (40, 129),
    "bilirubin_total": (0.1, 1.2), "bilirubin_direct": (0.0, 0.3),
}


def run(report_type=None, sex="F", age=40, **values):
    """evaluate() with tests given as name=value (True/False for dengue results)."""
    tests = []
    for name, value in values.items():
        if isinstance(value, bool):
            tests.append({"std_name": name, "result_positive": value})
        else:
            low, high = REF.get(name, (None, None))
            tests.append({"std_name": name, "value_std": value, "ref_low": low, "ref_high": high})
    return evaluate(tests, report_type, age, sex)


def severity_of(result, rule_id):
    return next((f["severity"] for f in result["findings"] if f["rule_id"] == rule_id), None)


def from_label(label):
    tests = [{"std_name": t["std_name"], "value_std": t["value_std"], "ref_low": t["ref_low_std"],
              "ref_high": t["ref_high_std"], "result_positive": t["result_positive"]}
             for t in label["tests"]]
    return evaluate(tests, label["report_type"], label["patient"]["age"], label["patient"]["sex"])


def labels_with(*scenarios):
    return [lab for lab in LABELS if lab["generator_scenario"] in scenarios]


# ---------- Ground-truth labels ----------

@pytest.mark.parametrize("label", labels_with("normal", "negative"), ids=lambda l: l["report_id"])
def test_normal_reports_are_normal(label):
    result = from_label(label)
    assert result["overall_severity"] == "normal"
    assert result["emergency"] is False


@pytest.mark.parametrize("label", labels_with("severe_anemia_pattern", "dengue_very_low_platelets"),
                         ids=lambda l: l["report_id"])
def test_critical_reports(label):
    result = from_label(label)
    assert result["overall_severity"] == "critical"
    assert result["emergency"] is True


@pytest.mark.parametrize("label", labels_with("past_infection_igg_only"), ids=lambda l: l["report_id"])
def test_past_dengue_is_normal(label):
    result = from_label(label)
    assert result["overall_severity"] == "normal"
    assert "Past dengue" in result["findings"][0]["label"]


def test_label_scenarios_exist():
    # Guard: if data/ is missing, the tests above would silently run on nothing.
    assert len(labels_with("normal", "negative")) >= 5
    assert len(labels_with("severe_anemia_pattern", "dengue_very_low_platelets")) >= 2


# ---------- Single rules, table-driven: (rule_id, test values, expected severity) ----------

CASES = [
    ("hb_low", {"hemoglobin": 6.5}, "critical"),
    ("hb_low", {"hemoglobin": 7.5}, "severe"),
    ("hb_low", {"hemoglobin": 10.0}, "moderate"),
    ("hb_low", {"hemoglobin": 11.5}, "mild"),
    ("hb_low", {"hemoglobin": 13.0}, None),
    ("hb_high", {"hemoglobin": 17.0}, "moderate"),                # women: > 16.5
    ("hb_high", {"hemoglobin": 17.0, "sex": "M"}, "mild"),        # men: > 18.5
    ("wbc_high", {"wbc": 30.0}, "severe"),
    ("wbc_low", {"wbc": 2.5}, "moderate"),
    ("anc_low", {"wbc": 3.0, "neutrophils": 30}, "severe"),       # anc = 0.9
    ("plt_low", {"platelets": 15, "report_type": "cbc"}, "critical"),
    ("plt_low", {"platelets": 120, "report_type": "dengue"}, None),  # dengue uses its own rule
    ("alt_high", {"alt": 50}, "mild"),
    ("alt_high", {"alt": 250}, "moderate"),                       # 6.25 x ULN
    ("alt_high", {"alt": 1000}, "severe"),
    ("bili_high", {"bilirubin_total": 3.0}, "moderate"),
    ("egfr_low", {"egfr": 10}, "critical"),
    ("egfr_low", {"egfr": 40}, "moderate"),
    ("egfr_low", {"egfr": 75}, "normal"),                         # 60-89: normal with a note
    ("egfr_low", {"egfr": 95}, None),
    ("creatinine_high", {"creatinine": 2.5}, "moderate"),
    ("urea_high", {"bun": 60}, "severe"),                         # urea = 60 x 2.14 = 128
    ("k_high", {"potassium": 6.6}, "critical"),
    ("k_high", {"potassium": 6.5}, "critical"),                   # gte
    ("k_high", {"potassium": 5.3}, "mild"),
    ("k_low", {"potassium": 2.8}, "severe"),
    ("k_low", {"potassium": 3.3}, "moderate"),
    ("na_low", {"sodium": 119}, "critical"),
    ("na_low", {"sodium": 120}, "severe"),
    ("glucose_fasting", {"glucose_fasting": 35}, "critical"),
    ("glucose_fasting", {"glucose_fasting": 50}, "severe"),
    ("glucose_fasting", {"glucose_fasting": 110}, "mild"),
    ("glucose_fasting", {"glucose_fasting": 130}, "moderate"),
    ("glucose_fasting", {"glucose_fasting": 90}, None),
    ("glucose_random", {"glucose_random": 250}, "moderate"),
    ("hba1c", {"hba1c": 6.0}, "mild"),
    ("hba1c", {"hba1c": 9.5}, "severe"),
    ("dengue_serology", {"dengue_ns1": True, "dengue_igm": False, "dengue_igg": False}, "moderate"),
    ("dengue_serology", {"dengue_ns1": False, "dengue_igm": False, "dengue_igg": True}, "normal"),
    ("dengue_platelets", {"dengue_igm": True, "platelets": 15}, "critical"),
    ("dengue_platelets", {"dengue_igm": False, "platelets": 15, "report_type": "dengue"}, None),
]


@pytest.mark.parametrize("rule_id, values, expected", CASES)
def test_rule(rule_id, values, expected):
    assert severity_of(run(**values), rule_id) == expected


# ---------- Patterns ----------

def test_microcytic_anemia_same_as_hb_low():
    result = run(hemoglobin=9.0, mcv=70)
    assert severity_of(result, "microcytic_anemia") == severity_of(result, "hb_low") == "moderate"


def test_pancytopenia_at_least_severe():
    result = run(report_type="cbc", hemoglobin=11.5, wbc=3.5, platelets=120)
    assert severity_of(result, "pancytopenia") == "severe"
    assert result["overall_severity"] == "severe"


def test_gilbert_pattern_is_mild():
    result = run(bilirubin_total=1.8, bilirubin_direct=0.2, alt=20, alp=80)
    assert severity_of(result, "isolated_indirect_bilirubin") == "mild"


def test_dengue_warning_signs():
    result = run(report_type="dengue", dengue_ns1=True, platelets=80, hct=50)
    assert severity_of(result, "dengue_warning_lab") == "severe"
    assert "today" in next(f for f in result["findings"] if f["rule_id"] == "dengue_warning_lab")["action"]


def test_dengue_liver_is_critical():
    result = run(report_type="dengue", dengue_igm=True, alt=1200)
    assert severity_of(result, "dengue_liver") == "critical"
    assert result["emergency"] is True


# ---------- Output and scope ----------

def test_output_fields():
    result = run(potassium=6.6)
    finding = result["findings"][0]
    assert finding["specialist"] == "emergency"
    assert finding["action"].startswith("Seek emergency")
    assert result["overall_action"].startswith("Seek emergency")
    assert result["disclaimer"].startswith("This is an automated explanation")


def test_under_18_is_out_of_scope():
    result = run(age=15, hemoglobin=6.0)
    assert result["out_of_scope"] is True
    assert result["findings"] == []
    assert "non-pregnant adults" in result["message"]


# ---------- Follow-up specialist after emergency care ----------

def finding(result, rule_id):
    return next(f for f in result["findings"] if f["rule_id"] == rule_id)


def test_every_critical_band_has_follow_up():
    from rules import BOOK
    for rule in BOOK["rules"]:
        for band in rule.get("bands", []):
            if band["severity"] == "critical":
                assert band.get("follow_up") in BOOK["specialists"], rule["id"]


@pytest.mark.parametrize("values, rule_id, follow_up", [
    ({"hemoglobin": 6.2}, "hb_low", "hematologist"),
    ({"potassium": 6.6}, "k_high", "nephrologist"),
    ({"egfr": 10}, "egfr_low", "nephrologist"),
    ({"glucose_fasting": 35}, "glucose_fasting", "endocrinologist"),
    ({"dengue_ns1": True, "platelets": 15}, "dengue_platelets", "internal_medicine"),
])
def test_critical_has_emergency_then_follow_up(values, rule_id, follow_up):
    f = finding(run(**values), rule_id)
    assert (f["severity"], f["specialist"], f["follow_up"]) == ("critical", "emergency", follow_up)
    assert f["follow_up_title"]


def test_non_critical_has_no_follow_up():
    f = finding(run(hemoglobin=7.5), "hb_low")
    assert (f["specialist"], f["follow_up"]) == ("hematologist", None)


def test_patterns_copy_follow_up():
    # cbc_004-like: Hb 6.2 with small red cells
    assert finding(run(hemoglobin=6.2, mcv=70), "microcytic_anemia")["follow_up"] == "hematologist"
    # dengue warning signs, made critical by very low platelets
    f = finding(run(report_type="dengue", dengue_ns1=True, platelets=15, hct=50), "dengue_warning_lab")
    assert (f["severity"], f["follow_up"]) == ("critical", "internal_medicine")


def test_critical_pattern_with_own_specialist_goes_to_emergency_first():
    f = finding(run(report_type="cbc", hemoglobin=6.0, wbc=3.5, platelets=120), "pancytopenia")
    assert (f["severity"], f["specialist"], f["follow_up"]) == ("critical", "emergency", "hematologist")
