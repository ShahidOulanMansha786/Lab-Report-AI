# Lab Report Reader (v1)

Upload a photo or PDF of a lab report (CBC, LFT, RFT, Sugar, Dengue). A Groq vision model
reads it and returns the tests as JSON, shown in a table.

Automated reading, not a diagnosis. Uploaded files are sent to Groq and never saved to disk.

## Setup

```bash
# 1. Create a virtual environment and install packages
python3 -m venv .venv            # or: uv venv
source .venv/bin/activate
pip install -r requirements.txt  # or: uv pip install -r requirements.txt

# 2. Add your keys
cp .env.example .env             # then edit .env: GROQ_API_KEY, GROQ_VISION_MODEL, GROQ_TEXT_MODEL
```

## Run

```bash
uvicorn main:app --reload --port 8000
```

Open http://localhost:8000, choose a file, click **Analyze**.

To try it from your phone (same Wi-Fi), start with `--host 0.0.0.0` and open
`http://<your-computer-ip>:8000`. The file picker can open the camera.

## API

- `GET /health` → `{"status": "ok"}`
- `POST /api/analyze` (form field `file`: jpg, png, webp or pdf, max 10 MB): full pipeline
  extract → normalize → rules → explain. Returns `extracted`, `normalized`, `rules`,
  `explanation` (null if the text model failed) and `explanation_error`.
- `POST /api/extract` (same upload): only reads the report into JSON

```bash
curl -F "file=@data/dataset/pdf/cbc_004.pdf" http://localhost:8000/api/analyze
```

Errors are JSON `{"error": "..."}`: 400 wrong file type, 413 too big, 502 Groq failed.

## Tests

```bash
pytest -q
```

The tests mock Groq, so they need no API key and no internet.

## Files

| File | What it does |
| --- | --- |
| `main.py` | FastAPI app: routes, file checks, error responses |
| `extract.py` | File type check, PDF → images, resize, Groq call, JSON validation |
| `normalize.py` | Printed tests → standard names, values, units and ranges (no AI) |
| `rules.py` | Applies the rule book (`medical_rules_v1.yaml`) → findings, severity, specialist (no AI) |
| `synonyms.yaml` | Printed test name → standard name (built from `answer_key.csv`) |
| `explain.py` | Sends only the rules output to the Groq text model for a plain-English explanation |
| `prompts/extract_prompt.txt` | Instructions sent to the vision model |
| `prompts/explain_prompt.txt` | Instructions sent to the text model |
| `static/index.html` | The web page (HTML + CSS + JS in one file) |
| `tests/test_extract.py` | Tests with a mocked Groq client |
| `tests/test_normalize.py` | Normalizer tests, incl. all 50 labelled reports |
| `tests/test_analyze.py` | `explain.py` and `/api/analyze` with Groq mocked |
| `tests/test_rules.py` | Rule book tests: labelled scenarios + one table row per rule |
