"""Apply the rule book (medical_rules_v1.yaml) to normalized lab tests.

Plain Python, no AI. The rule book alone decides condition, severity and specialist.

Input: the tests from normalize.normalize_report(), each with
    std_name, value_std, ref_low, ref_high, result_positive
How it works (from the YAML header):
    1. Compute derived values (anc, r_ratio, dengue_active, urea from BUN).
    2. For each rule, find its test; skip the rule if the test is missing.
    3. Check the bands top to bottom; the first band that matches wins.
    4. Check the patterns (combinations of tests).
    5. Overall severity = the highest severity of all findings.
"""

import operator
from pathlib import Path

import yaml

RULES_FILE = Path(__file__).parent / "medical_rules_v1.yaml"
BOOK = yaml.safe_load(RULES_FILE.read_text())

LEVELS = {level["id"]: level for level in BOOK["severity_levels"]}
RANK = {level_id: level["rank"] for level_id, level in LEVELS.items()}

# The YAML's rule of thumb when a rule names no specialist.
DEFAULT_SPECIALIST = {"normal": None, "mild": "gp", "moderate": "gp",
                      "severe": "internal_medicine", "critical": "emergency"}

OPERATORS = {"<": operator.lt, "<=": operator.le, ">": operator.gt, ">=": operator.ge}
BUN_TO_UREA = 2.14


# ---------- Collect the test values ----------

def collect_tests(tests: list[dict]) -> dict:
    """{std_name: {"value", "low", "high", "positive"}}. The first row of each test wins."""
    found = {}
    for t in tests:
        name = t.get("std_name")
        if name and name not in found:
            found[name] = {"value": t.get("value_std"), "low": t.get("ref_low"),
                           "high": t.get("ref_high"), "positive": t.get("result_positive")}
    return found


def add_derived(tests: dict) -> None:
    """Add anc, r_ratio, urea (from BUN) and dengue_active to the tests dict."""
    def value(name):
        return tests.get(name, {}).get("value")

    def uln(name):  # upper limit of normal = the lab's upper reference value
        return tests.get(name, {}).get("high")

    if value("urea") is None and value("bun") is not None:
        bun = tests["bun"]
        tests["urea"] = {"value": bun["value"] * BUN_TO_UREA, "positive": None,
                         "low": bun["low"] and bun["low"] * BUN_TO_UREA,
                         "high": bun["high"] and bun["high"] * BUN_TO_UREA}

    if value("wbc") is not None and value("neutrophils") is not None:
        tests["anc"] = {"value": value("wbc") * value("neutrophils") / 100,
                        "low": None, "high": None, "positive": None}

    if all([value("alt"), uln("alt"), value("alp"), uln("alp")]):
        r_ratio = (value("alt") / uln("alt")) / (value("alp") / uln("alp"))
        tests["r_ratio"] = {"value": r_ratio, "low": None, "high": None, "positive": None}

    tests["dengue_active"] = (tests.get("dengue_ns1", {}).get("positive") is True
                              or tests.get("dengue_igm", {}).get("positive") is True)


# ---------- Single-test rules ----------

def band_matches(band: dict, test: dict, sex: str | None) -> bool:
    """True if every condition in the band is true for this test value."""
    v, low, high = test["value"], test["low"], test["high"]
    checks = {
        "lt":        lambda n: v < n,
        "lte":       lambda n: v <= n,
        "gt":        lambda n: v > n,
        "gte":       lambda n: v >= n,
        "below_ref": lambda _: low is not None and v < low,
        "above_ref": lambda _: high is not None and v > high,
        "x_uln_gt":  lambda n: bool(high) and v / high > n,
        "x_uln_gte": lambda n: bool(high) and v / high >= n,
        "sex":       lambda s: s == sex,
    }
    return all(check(band[key]) for key, check in checks.items() if key in band)


def make_finding(rule_id, test, value, condition, severity, specialist=None,
                 label=None, explain=None, action=None, note=None, unit=None,
                 follow_up=None) -> dict:
    """follow_up = the specialist to see after emergency care (critical findings only)."""
    specialist = specialist or DEFAULT_SPECIALIST[severity]
    return {
        "rule_id": rule_id,
        "test": test,
        "value": value,
        "unit": unit,
        "condition": condition,
        "label": label,
        "severity": severity,
        "specialist": specialist,
        "specialist_title": BOOK["specialists"][specialist]["title"] if specialist else None,
        "follow_up": follow_up,
        "follow_up_title": BOOK["specialists"][follow_up]["title"] if follow_up else None,
        "explain": explain,
        "action": action or LEVELS[severity]["action"],
        "note": note,
    }


def explain_for(rule: dict, label: str | None) -> str | None:
    """Most rules have 'explain'. The sugar rules have special texts chosen by the band label."""
    label = (label or "").lower()
    if "prediabetes" in label and "explain_prediabetes" in rule:
        return rule["explain_prediabetes"]
    if "diabetes range" in label and "explain_diabetes_range" in rule:
        return rule["explain_diabetes_range"]
    return rule.get("explain")


def apply_rule(rule: dict, tests: dict, sex: str | None) -> dict | None:
    test = tests.get(rule["test"])
    if not test or test["value"] is None:
        return None
    for band in rule["bands"]:
        if band_matches(band, test, sex):
            return make_finding(rule["id"], rule["test"], round(test["value"], 2),
                                rule["condition"], band["severity"], band.get("specialist"),
                                band.get("label"), explain_for(rule, band.get("label")),
                                unit=rule.get("unit"), follow_up=band.get("follow_up"))
    # eGFR 60-89: "Report as normal, with this note."
    if "note_60_89" in rule and 60 <= test["value"] < 90:
        return make_finding(rule["id"], rule["test"], test["value"], rule["condition"],
                            "normal", label="Mildly decreased (G2) - normal on its own",
                            note=rule["note_60_89"], unit=rule.get("unit"))
    return None


def apply_dengue_serology(rule: dict, tests: dict) -> dict | None:
    """Pick the matching case: active infection, past infection (IgG only) or all negative."""
    results = {name: tests[name]["positive"]
               for name in ("dengue_ns1", "dengue_igm", "dengue_igg")
               if name in tests and tests[name]["positive"] is not None}
    if not results:
        return None
    if tests["dengue_active"]:
        case = rule["cases"][0]
    elif results.get("dengue_igg"):
        case = rule["cases"][1]
    else:  # all negative
        case = rule["cases"][2]
    value = ", ".join(f"{name}: {'positive' if pos else 'negative'}" for name, pos in results.items())
    return make_finding(rule["id"], "dengue", value, rule["condition"], case["severity"],
                        case.get("specialist"), case.get("label"), action=case.get("action_override"),
                        note=case.get("note"))


# ---------- Patterns ----------

def condition_true(text: str, tests: dict) -> bool:
    """Check one pattern condition, e.g. 'hemoglobin below_ref', 'mcv < 80', 'alt x_uln > 3'."""
    if text == "dengue_active":
        return tests["dengue_active"]
    name, *rest = text.split()
    test = tests.get(name)
    if not test or test["value"] is None:
        return False
    v, low, high = test["value"], test["low"], test["high"]
    if rest == ["below_ref"]:
        return low is not None and v < low
    if rest == ["above_ref"]:
        return high is not None and v > high
    if rest == ["within_ref"]:
        return (low is None or v >= low) and (high is None or v <= high) and (low, high) != (None, None)
    if rest[0] == "x_uln":
        return bool(high) and OPERATORS[rest[1]](v / high, float(rest[2]))
    return OPERATORS[rest[0]](v, float(rest[1]))


def pattern_tests(pattern: dict) -> list[str]:
    return [cond.split()[0] for cond in pattern["when"]]


def apply_pattern(pattern: dict, tests: dict, findings: list[dict]) -> dict | None:
    if not all(condition_true(cond, tests) for cond in pattern["when"]):
        return None

    # Findings of the tests in this pattern (for 'keep' and 'at_least').
    involved = [f for f in findings if f["test"] in pattern_tests(pattern)
                or (f["test"] == "dengue" and "dengue_active" in pattern["when"])]
    worst = max(involved, key=lambda f: RANK[f["severity"]], default=None)

    rule = pattern["severity"].split()
    specialist = pattern.get("specialist")
    follow_up = pattern.get("follow_up")
    if rule[0] == "same_as":
        source = next((f for f in findings if f["rule_id"] == rule[1]), None)
        severity = source["severity"] if source else "mild"
        specialist = specialist or (source and source["specialist"])
        follow_up = follow_up or (source and source["follow_up"])
    elif rule[0] == "keep":
        severity = worst["severity"] if worst else "mild"
        specialist = specialist or (worst and worst["specialist"])
        follow_up = follow_up or (worst and worst["follow_up"])
    elif rule[0] == "at_least":
        severity = rule[1]
        if worst and RANK[worst["severity"]] > RANK[severity]:
            severity = worst["severity"]
            follow_up = follow_up or worst["follow_up"]
    else:  # a fixed severity, e.g. 'mild' or 'critical'
        severity = rule[0]

    # Critical always means the emergency department first (the YAML's rule of thumb).
    # A specialist named by the pattern then becomes the follow-up.
    if severity == "critical" and specialist not in (None, "emergency"):
        specialist, follow_up = "emergency", specialist

    return make_finding(pattern["id"], " + ".join(pattern_tests(pattern)), None,
                        pattern["condition"], severity, specialist,
                        explain=pattern.get("explain"), action=pattern.get("action_override"),
                        follow_up=follow_up)


# ---------- Main function ----------

def evaluate(tests: list[dict], report_type: str | None = None,
             age: float | None = None, sex: str | None = None) -> dict:
    """Apply the rule book. Returns findings, overall severity/action, emergency and disclaimer."""
    if age is not None and age < BOOK["scope"]["min_age"]:
        return {"out_of_scope": True, "message": BOOK["scope"]["out_of_scope_message"].strip(),
                "findings": [], "overall_severity": None, "overall_action": None,
                "emergency": False, "disclaimer": BOOK["disclaimer"].strip()}

    values = collect_tests(tests)
    add_derived(values)

    findings = []
    for rule in BOOK["rules"]:
        if report_type not in (None, "unknown") and report_type not in rule["panels"]:
            continue
        if rule.get("only_if") and not values.get(rule["only_if"]):
            continue
        if "cases" in rule:
            finding = apply_dengue_serology(rule, values)
        else:
            finding = apply_rule(rule, values, sex)
        if finding:
            findings.append(finding)

    for pattern in BOOK["patterns"]:
        finding = apply_pattern(pattern, values, findings)
        if finding:
            findings.append(finding)

    overall = max((f["severity"] for f in findings), key=RANK.get, default="normal")
    return {
        "out_of_scope": False,
        "findings": findings,
        "overall_severity": overall,
        "overall_label": LEVELS[overall]["label"],
        "overall_action": LEVELS[overall]["action"],
        "emergency": overall == "critical",
        "disclaimer": BOOK["disclaimer"].strip(),
    }
