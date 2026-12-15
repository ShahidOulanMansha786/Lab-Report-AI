"""Turn an uploaded lab report (image or PDF) into structured JSON using a Groq vision model."""

import base64
import io
import json
import os
import time
from pathlib import Path
from typing import Literal

import pymupdf
from groq import Groq, RateLimitError
from PIL import Image
from pydantic import BaseModel, ValidationError

PROMPT_FILE = Path(__file__).parent / "prompts" / "extract_prompt.txt"
MAX_PAGES = 3
PDF_DPI = 200
MAX_SIDE = 2000  # longest image side in pixels
RATE_LIMIT_RETRIES = 3


# ---------- JSON format (Pydantic models) ----------

class Patient(BaseModel):
    age: int | float | None = None
    sex: Literal["M", "F"] | None = None


class Test(BaseModel):
    section: str | None = None
    name: str
    value: str
    unit: str | None = None
    reference_range: str | None = None
    flag: str | None = None


class Report(BaseModel):
    report_type: Literal["cbc", "lft", "rft", "sugar", "dengue", "unknown"] = "unknown"
    lab_name: str | None = None
    report_date: str | None = None
    patient: Patient = Patient()
    tests: list[Test] = []
    warnings: list[str] = []


class GroqError(Exception):
    """Raised when Groq fails or never returns usable JSON."""


# ---------- File type detection ----------

def detect_file_type(data: bytes) -> str | None:
    """Look at the first bytes (magic numbers). Returns 'jpg', 'png', 'webp', 'pdf' or None."""
    if data.startswith(b"\xff\xd8\xff"):
        return "jpg"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "webp"
    if data.startswith(b"%PDF"):
        return "pdf"
    return None


# ---------- Image preparation ----------

def pdf_to_images(data: bytes) -> list[bytes]:
    """Render each PDF page (max 3) to PNG bytes at 200 DPI."""
    images = []
    with pymupdf.open(stream=data, filetype="pdf") as doc:
        for page in list(doc)[:MAX_PAGES]:
            images.append(page.get_pixmap(dpi=PDF_DPI).tobytes("png"))
    return images


def shrink_image(data: bytes) -> bytes:
    """Make the longest side at most 2000 px and return JPEG bytes."""
    img = Image.open(io.BytesIO(data))
    img = img.convert("RGB")
    img.thumbnail((MAX_SIDE, MAX_SIDE))  # keeps aspect ratio, only shrinks
    out = io.BytesIO()
    img.save(out, format="JPEG", quality=90)
    return out.getvalue()


def prepare_images(data: bytes, file_type: str) -> list[bytes]:
    pages = pdf_to_images(data) if file_type == "pdf" else [data]
    return [shrink_image(p) for p in pages]


# ---------- Groq call ----------

def strip_to_json(text: str) -> str:
    """Keep only the part from the first '{' to the last '}' (removes ```json fences, chatter)."""
    start, end = text.find("{"), text.rfind("}")
    if start == -1 or end == -1:
        return text
    return text[start : end + 1]


def call_groq(client: Groq, model: str, messages: list):
    """Call Groq, waiting and retrying on rate-limit (429) errors."""
    for attempt in range(RATE_LIMIT_RETRIES + 1):
        try:
            return client.chat.completions.create(
                model=model,
                messages=messages,
                temperature=0,
                response_format={"type": "json_object"},
            )
        except RateLimitError:
            if attempt == RATE_LIMIT_RETRIES:
                raise
            time.sleep(2 ** attempt * 2)  # 2s, 4s, 8s


def extract_report(images: list[bytes]) -> dict:
    """Send images to Groq and return the validated report plus meta info."""
    model = os.getenv("GROQ_VISION_MODEL")
    client = Groq(api_key=os.getenv("GROQ_API_KEY"))
    prompt = PROMPT_FILE.read_text()

    content = [{"type": "text", "text": prompt}]
    for img in images:
        b64 = base64.b64encode(img).decode()
        content.append({"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{b64}"}})
    messages = [{"role": "user", "content": content}]

    started = time.time()
    tokens_in = tokens_out = 0
    report = None
    try:
        for _ in range(2):  # first try + one retry if the JSON is invalid
            response = call_groq(client, model, messages)
            if response.usage:
                tokens_in += response.usage.prompt_tokens
                tokens_out += response.usage.completion_tokens
            text = response.choices[0].message.content or ""
            try:
                report = Report.model_validate(json.loads(strip_to_json(text)))
                break
            except (json.JSONDecodeError, ValidationError):
                continue
    except Exception as e:  # network, auth, rate limit after retries, ...
        raise GroqError(f"Groq request failed: {type(e).__name__}") from e

    if report is None:
        raise GroqError("The model did not return valid JSON.")

    result = report.model_dump()
    result["meta"] = {
        "model": model,
        "pages": len(images),
        "time_ms": int((time.time() - started) * 1000),
        "input_tokens": tokens_in,
        "output_tokens": tokens_out,
    }
    return result
