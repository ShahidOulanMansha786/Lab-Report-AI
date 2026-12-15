"""Tests for explain.py and /api/analyze. Groq is always mocked."""

import json
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pymupdf
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).parent.parent))
import explain  # noqa: E402
import extract  # noqa: E402
from main import app  # noqa: E402
from rules import evaluate  # noqa: E402

client = TestClient(app)


def make_pdf() -> bytes:
    doc = pymupdf.open()
    doc.new_page().insert_text((72, 72), "Hemoglobin 6.0 g/dL")
    return doc.tobytes()


def groq_reply(data) -> SimpleNamespace:
    text = data if isinstance(data, str) else json.dumps(data)
    return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=text))],
                           usage=SimpleNamespace(prompt_tokens=10, completion_tokens=5))


def fake_groq(monkeypatch, module, reply=None, error=None) -> MagicMock:
    """Replace module.Groq with a fake client. Returns the fake so tests can inspect calls."""
    fake = MagicMock()
    if error:
        fake.chat.completions.create.side_effect = error
    else:
        fake.chat.completions.create.return_value = groq_reply(reply)
    monkeypatch.setattr(module, "Groq", lambda api_key=None: fake)
    return fake


def extracted_report(hb_value: str) -> dict:
    return {
        "report_type": "cbc", "lab_name": "Test Lab", "report_date": "01-Jan-2026",
        "patient": {"age": 40, "sex": "F"},
        "tests": [{"section": None, "name": "Hemoglobin", "value": hb_value, "unit": "g/dL",
                   "reference_range": "12.0 - 15.5", "flag": "L"}],
        "warnings": [],
    }


EXPLANATION = {
    "summary": "Your hemoglobin is low.",
    "per_finding": [{"rule_id": "hb_low", "explanation": "Low hemoglobin may be a sign of anemia."},
                    {"rule_id": "made_up_rule", "explanation": "This finding does not exist."}],
    "questions_to_ask_doctor": ["Why is it low?", "Do I need more tests?", "When to retest?", "Extra?"],
}


# ---------- explain.py ----------

def hb_rules_output(value=9.0):
    tests = [{"std_name": "hemoglobin", "value_std": value, "ref_low": 12.0, "ref_high": 15.5}]
    return evaluate(tests, "cbc", 40, "F")


def test_explain_sends_only_rules_output(monkeypatch):
    fake = fake_groq(monkeypatch, explain, EXPLANATION)
    explanation, error = explain.explain_results(hb_rules_output())

    assert error is None
    assert explanation["summary"] == "Your hemoglobin is low."
    assert [p["rule_id"] for p in explanation["per_finding"]] == ["hb_low"]  # made-up one dropped
    assert len(explanation["questions_to_ask_doctor"]) == 3

    sent = json.dumps(fake.chat.completions.create.call_args.kwargs["messages"])
    assert "image_url" not in sent           # never the image
    assert "hb_low" in sent and "moderate" in sent
    assert "age" not in json.loads(fake.chat.completions.create.call_args.kwargs["messages"][1]["content"])


def test_explain_failure_returns_none(monkeypatch):
    fake_groq(monkeypatch, explain, error=ConnectionError("network down"))
    explanation, error = explain.explain_results(hb_rules_output())
    assert explanation is None
    assert "ConnectionError" in error


def test_explain_invalid_json_retries_once(monkeypatch):
    fake = fake_groq(monkeypatch, explain, "not json at all")
    explanation, error = explain.explain_results(hb_rules_output())
    assert explanation is None and error
    assert fake.chat.completions.create.call_count == 2


# ---------- /api/analyze ----------

def test_analyze_full_pipeline(monkeypatch):
    fake_groq(monkeypatch, extract, extracted_report("9.0 L"))
    fake_groq(monkeypatch, explain, EXPLANATION)

    res = client.post("/api/analyze", files={"file": ("r.pdf", make_pdf(), "application/pdf")})
    assert res.status_code == 200
    data = res.json()
    assert set(data) == {"extracted", "normalized", "rules", "explanation", "explanation_error"}
    assert data["extracted"]["tests"][0]["value"] == "9.0 L"
    assert data["normalized"]["tests"][0]["value_std"] == 9.0
    assert data["rules"]["overall_severity"] == "moderate"
    assert data["rules"]["emergency"] is False
    assert data["explanation"]["summary"] == "Your hemoglobin is low."


def test_analyze_emergency(monkeypatch):
    fake_groq(monkeypatch, extract, extracted_report("6.0"))
    fake_groq(monkeypatch, explain, EXPLANATION)

    data = client.post("/api/analyze", files={"file": ("r.pdf", make_pdf(), "application/pdf")}).json()
    assert data["rules"]["overall_severity"] == "critical"
    assert data["rules"]["emergency"] is True


def test_analyze_works_when_explanation_fails(monkeypatch):
    fake_groq(monkeypatch, extract, extracted_report("9.0"))
    fake_groq(monkeypatch, explain, error=ConnectionError("network down"))

    res = client.post("/api/analyze", files={"file": ("r.pdf", make_pdf(), "application/pdf")})
    assert res.status_code == 200
    data = res.json()
    assert data["explanation"] is None
    assert data["explanation_error"]
    assert data["rules"]["overall_severity"] == "moderate"  # rule book result still there


def test_analyze_rejects_txt():
    res = client.post("/api/analyze", files={"file": ("r.txt", b"hello", "text/plain")})
    assert res.status_code == 400


def test_analyze_extraction_failure_is_502(monkeypatch):
    fake_groq(monkeypatch, extract, error=ConnectionError("network down"))
    res = client.post("/api/analyze", files={"file": ("r.pdf", make_pdf(), "application/pdf")})
    assert res.status_code == 502
