"""FastAPI app: serves the web page, /api/extract and /api/analyze."""

from pathlib import Path

from dotenv import load_dotenv
from fastapi import FastAPI, UploadFile
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from explain import explain_results
from extract import GroqError, detect_file_type, extract_report, prepare_images
from normalize import normalize_report
from rules import evaluate

load_dotenv()

MAX_BYTES = 10 * 1024 * 1024  # 10 MB
STATIC_DIR = Path(__file__).parent / "static"

app = FastAPI(title="Lab Report Reader")
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


class UploadError(Exception):
    def __init__(self, status: int, message: str):
        self.status, self.message = status, message


def error(status: int, message: str) -> JSONResponse:
    return JSONResponse(status_code=status, content={"error": message})


async def read_images(file: UploadFile) -> list[bytes]:
    """Check the upload and turn it into images. Raises UploadError (400/413)."""
    # Read into memory only; the file is never written to disk.
    data = await file.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise UploadError(413, "File is too big. The maximum size is 10 MB.")

    file_type = detect_file_type(data)
    if file_type is None:
        raise UploadError(400, "Unsupported file type. Please upload a JPG, PNG, WEBP or PDF.")

    try:
        images = prepare_images(data, file_type)
    except Exception:
        raise UploadError(400, "Could not open the file. It may be damaged.")
    if not images:
        raise UploadError(400, "The PDF has no pages.")
    return images


@app.get("/")
def index():
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/health")
def health():
    return {"status": "ok"}


@app.post("/api/extract")
async def extract(file: UploadFile):
    """Only read the report into JSON (no rules, no explanation)."""
    try:
        return extract_report(await read_images(file))
    except UploadError as e:
        return error(e.status, e.message)
    except GroqError as e:
        return error(502, f"Could not read the report right now. {e}")


@app.post("/api/analyze")
async def analyze(file: UploadFile):
    """Full pipeline: extract -> normalize -> rules -> explain."""
    try:
        extracted = extract_report(await read_images(file))
    except UploadError as e:
        return error(e.status, e.message)
    except GroqError as e:
        return error(502, f"Could not read the report right now. {e}")

    normalized = normalize_report(extracted)
    patient = extracted["patient"]
    rules_output = evaluate(normalized["tests"], extracted["report_type"],
                            patient["age"], patient["sex"])

    # If the explanation fails we still return the rule book result.
    explanation, explanation_error = explain_results(rules_output)

    return {
        "extracted": extracted,
        "normalized": normalized,
        "rules": rules_output,
        "explanation": explanation,
        "explanation_error": explanation_error,
    }
