"""Tests that never call Groq (the Groq client is mocked)."""

import json
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pymupdf
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).parent.parent))
import extract  # noqa: E402
from main import app  # noqa: E402

client = TestClient(app)


def make_pdf(pages: int = 1) -> bytes:
    doc = pymupdf.open()
    for _ in range(pages):
        doc.new_page().insert_text((72, 72), "Hemoglobin 13.5 g/dL")
    return doc.tobytes()


def fake_groq_reply(text: str):
    """Build an object shaped like a Groq chat completion response."""
    return SimpleNamespace(
        choices=[SimpleNamespace(message=SimpleNamespace(content=text))],
        usage=SimpleNamespace(prompt_tokens=100, completion_tokens=50),
    )


def test_pdf_converts_to_one_image():
    images = extract.pdf_to_images(make_pdf(1))
    assert len(images) == 1
    assert extract.detect_file_type(images[0]) == "png"


def test_txt_file_is_rejected():
    res = client.post("/api/extract", files={"file": ("report.txt", b"hello", "text/plain")})
    assert res.status_code == 400
    assert "error" in res.json()


def test_fake_extension_is_rejected():
    # A text file renamed to .jpg must still be rejected (we check bytes, not the name).
    res = client.post("/api/extract", files={"file": ("report.jpg", b"not an image", "image/jpeg")})
    assert res.status_code == 400


def test_endpoint_returns_valid_json(monkeypatch):
    reply = {
        "report_type": "cbc",
        "lab_name": "Test Lab",
        "report_date": "01-Jan-2026",
        "patient": {"age": 30, "sex": "F"},
        "tests": [{"section": None, "name": "Hemoglobin", "value": "10.1", "unit": "g/dL",
                   "reference_range": "12.0 - 15.5", "flag": "L"}],
        "warnings": [],
    }
    fake_client = MagicMock()
    # Model wraps the JSON in extra text; the app must strip it.
    fake_client.chat.completions.create.return_value = fake_groq_reply(
        "Here you go:\n```json\n" + json.dumps(reply) + "\n```"
    )
    monkeypatch.setattr(extract, "Groq", lambda api_key=None: fake_client)
    monkeypatch.setenv("GROQ_VISION_MODEL", "test-model")

    res = client.post("/api/extract", files={"file": ("r.pdf", make_pdf(1), "application/pdf")})
    assert res.status_code == 200
    data = res.json()
    assert data["report_type"] == "cbc"
    assert data["tests"][0]["value"] == "10.1"
    assert data["meta"]["pages"] == 1
    assert data["meta"]["model"] == "test-model"
    assert data["meta"]["input_tokens"] == 100


def test_invalid_json_twice_gives_502(monkeypatch):
    fake_client = MagicMock()
    fake_client.chat.completions.create.return_value = fake_groq_reply("sorry, no json")
    monkeypatch.setattr(extract, "Groq", lambda api_key=None: fake_client)

    res = client.post("/api/extract", files={"file": ("r.pdf", make_pdf(1), "application/pdf")})
    assert res.status_code == 502
    assert fake_client.chat.completions.create.call_count == 2  # first try + one retry
