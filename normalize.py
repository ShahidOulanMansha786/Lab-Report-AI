"""Turn extracted (printed) lab tests into standard values for the rule book.

Plain Python, no AI. Everything is driven by small tables:
  - synonyms.yaml          printed test name  -> standard name
  - UNIT_CONVERSIONS       printed unit       -> standard unit + factor
  - TEST_UNIT_CONVERSIONS  (test, unit)       -> standard unit + factor (when it depends on the test)
"""

import re
from pathlib import Path

import yaml

SYNONYMS_FILE = Path(__file__).parent / "synonyms.yaml"

# Unit conversions that are the same for every test.
# Keys are "clean" units (see clean_unit): lower case, no spaces, µ -> u, ×10⁹ -> 10^9.
UNIT_CONVERSIONS = {
    "/cmm":        ("10^3/uL", 1 / 1000),  # 7,500 /cmm -> 7.5 x10^3/uL
    "10^9/l":      ("10^3/uL", 1),
    "10^3/ul":     ("10^3/uL", 1),
    "million/cmm": ("10^6/uL", 1),
    "10^12/l":     ("10^6/uL", 1),
    "10^6/ul":     ("10^6/uL", 1),
    "g/l":         ("g/dL", 1 / 10),
    "l/l":         ("%", 100),             # haematocrit 0.45 L/L -> 45 %
}

# Unit conversions that depend on the test (molar mass differs per substance).
TEST_UNIT_CONVERSIONS = {
    ("bilirubin_total", "umol/l"):    ("mg/dL", 1 / 17.1),
    ("bilirubin_direct", "umol/l"):   ("mg/dL", 1 / 17.1),
    ("bilirubin_indirect", "umol/l"): ("mg/dL", 1 / 17.1),
    ("creatinine", "umol/l"):         ("mg/dL", 1 / 88.4),
    ("uric_acid", "umol/l"):          ("mg/dL", 1 / 59.48),
    ("urea", "mmol/l"):               ("mg/dL", 6.006),
    ("glucose_fasting", "mmol/l"):    ("mg/dL", 18.016),
    ("glucose_random", "mmol/l"):     ("mg/dL", 18.016),
}

BUN_TO_UREA = 2.14  # the rule book uses urea; urea (mg/dL) = BUN (mg/dL) x 2.14

SUPERSCRIPTS = str.maketrans("⁰¹²³⁴⁵⁶⁷⁸⁹", "0123456789")
NUMBER = r"[-+]?\d*\.?\d+"


# ---------- Test names ----------

def name_key(name: str) -> str:
    """'S.G.P.T. ' -> 'sgpt', 'Total  Protein' -> 'totalprotein': lower case, no dots, no spaces."""
    return re.sub(r"[\s.]+", "", name).lower()


def load_synonyms() -> dict[str, str]:
    """Read synonyms.yaml into {name_key: std_name}."""
    data = yaml.safe_load(SYNONYMS_FILE.read_text())
    lookup = {}
    for std_name, printed_names in data.items():
        lookup[name_key(std_name)] = std_name
        for printed in printed_names:
            lookup[name_key(printed)] = std_name
    return lookup


SYNONYMS = load_synonyms()


def standard_name(printed_name: str) -> str | None:
    return SYNONYMS.get(name_key(printed_name or ""))


# ---------- Units ----------

def clean_unit(unit: str | None) -> str:
    """'×10⁹/L' -> '10^9/l', 'µmol/L' -> 'umol/l', 'x10^3/uL' -> '10^3/ul'."""
    if not unit:
        return ""
    u = unit.strip().lower().replace(" ", "")
    u = u.replace("µ", "u").replace("μ", "u").replace("×", "x")
    u = re.sub(r"10([⁰¹²³⁴⁵⁶⁷⁸⁹]+)", lambda m: "10^" + m.group(1).translate(SUPERSCRIPTS), u)
    if u.startswith("x10"):
        u = u[1:]
    return u


def unit_conversion(std_name: str | None, unit: str | None) -> tuple[str | None, float]:
    """Return (standard unit, factor). Unknown units are kept as printed with factor 1."""
    key = clean_unit(unit)
    if (std_name, key) in TEST_UNIT_CONVERSIONS:
        return TEST_UNIT_CONVERSIONS[(std_name, key)]
    if key in UNIT_CONVERSIONS:
        return UNIT_CONVERSIONS[key]
    return (unit or None), 1


# ---------- Values ----------

def to_number(text: str) -> float | None:
    """'7,500' -> 7500, '10.4 L' -> 10.4, '145*' -> 145. Returns None if not a number."""
    text = text.replace(",", "").strip()
    match = re.fullmatch(rf"({NUMBER})\s*(\*|h|l|high|low)?\s*\*?", text, re.IGNORECASE)
    return float(match.group(1)) if match else None


def parse_qualitative(text: str) -> tuple[bool | None, float | None]:
    """'Positive (3.42)' -> (True, 3.42), 'Non-Reactive' -> (False, None), '12.5' -> (None, None)."""
    lower = text.lower()
    if "negative" in lower or "non-reactive" in lower or "non reactive" in lower:
        positive = False
    elif "positive" in lower or "reactive" in lower:
        positive = True
    else:
        return None, None
    index = re.search(rf"\(\s*({NUMBER})\s*\)", text)
    return positive, (float(index.group(1)) if index else None)


# ---------- Reference ranges ----------

def parse_range(text: str | None, sex: str | None) -> tuple[float | None, float | None]:
    """Return (low, high) from a printed range. None where there is no limit.

    '13.0 - 17.0', '130 – 170', '< 140', '> 60', 'M: 13.0-17.0  F: 12.0-15.5'.
    Text-only ranges like 'NEGATIVE' or 'Neg < 0.90; Pos > 1.10' give (None, None).
    """
    if not text or re.search(r"neg|pos|reactive", text, re.IGNORECASE):
        return None, None
    text = text.replace(",", "")

    # Separate ranges for men and women: keep the patient's one.
    if re.search(r"\bM\s*:", text) and re.search(r"\bF\s*:", text):
        if sex not in ("M", "F"):
            return None, None
        part = re.search(rf"\b{sex}\s*:\s*([^A-Za-z]+)", text)
        text = part.group(1) if part else ""

    if m := re.search(rf"({NUMBER})\s*[-–—]\s*({NUMBER})", text):
        return float(m.group(1)), float(m.group(2))
    if m := re.search(rf"[<≤]\s*=?\s*({NUMBER})", text):
        return None, float(m.group(1))
    if m := re.search(rf"[>≥]\s*=?\s*({NUMBER})", text):
        return float(m.group(1)), None
    return None, None


def compute_flag(value, low, high) -> str | None:
    if value is None:
        return None
    if low is not None and value < low:
        return "L"
    if high is not None and value > high:
        return "H"
    return None


# ---------- Main functions ----------

def scale(x: float | None, factor: float) -> float | None:
    return None if x is None else round(x * factor, 3)


def normalize_test(test: dict, sex: str | None = None) -> tuple[dict, list[str]]:
    """Normalize one extracted test. Returns (result, warnings)."""
    warnings = []
    printed_value = str(test.get("value") or "")
    std_name = standard_name(test.get("name"))
    if std_name is None:
        warnings.append(f"Unknown test name: {test.get('name')!r}")

    result = {
        # printed fields, unchanged
        "section": test.get("section"),
        "name": test.get("name"),
        "value": test.get("value"),
        "unit": test.get("unit"),
        "reference_range": test.get("reference_range"),
        "flag_printed": test.get("flag"),
        # standard fields
        "std_name": std_name,
        "value_std": None,
        "unit_std": None,
        "ref_low": None,
        "ref_high": None,
        "result_positive": None,
        "index_value": None,
        "flag": None,
    }

    # Qualitative results (dengue): positive / negative, maybe with an index number.
    positive, index = parse_qualitative(printed_value)
    if positive is not None:
        result["result_positive"] = positive
        result["index_value"] = index
        result["flag"] = "H" if positive else None
        return result, warnings

    # Numeric results.
    value = to_number(printed_value)
    if value is None:
        warnings.append(f"Could not read a number for {test.get('name')!r}: {printed_value!r}")
        return result, warnings

    unit_std, factor = unit_conversion(std_name, test.get("unit"))
    low, high = parse_range(test.get("reference_range"), sex)
    result["value_std"] = scale(value, factor)
    result["unit_std"] = unit_std
    result["ref_low"] = scale(low, factor)
    result["ref_high"] = scale(high, factor)
    result["flag"] = compute_flag(result["value_std"], result["ref_low"], result["ref_high"])
    return result, warnings


def bun_as_urea(bun: dict) -> dict:
    """Make an extra 'urea' row from a BUN row, because the rule book uses urea."""
    urea = dict(bun)
    urea["std_name"] = "urea"
    urea["derived_from"] = "bun"
    for key in ("value_std", "ref_low", "ref_high"):
        urea[key] = scale(bun[key], BUN_TO_UREA)
    urea["flag"] = compute_flag(urea["value_std"], urea["ref_low"], urea["ref_high"])
    return urea


def normalize_report(report: dict) -> dict:
    """Normalize all tests of an extracted report. Returns {'tests': [...], 'warnings': [...]}."""
    sex = (report.get("patient") or {}).get("sex")
    tests, warnings = [], []
    for test in report.get("tests", []):
        result, test_warnings = normalize_test(test, sex)
        tests.append(result)
        warnings.extend(test_warnings)

    names = {t["std_name"] for t in tests}
    for t in list(tests):
        if t["std_name"] == "bun" and "urea" not in names and t["value_std"] is not None:
            tests.append(bun_as_urea(t))
    return {"tests": tests, "warnings": warnings}
