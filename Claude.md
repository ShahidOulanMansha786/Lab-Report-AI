# Lab Report AI

Semester project by Shahid and Oulan. Users upload a medical lab report (photo or PDF).
A Groq vision model reads it into JSON. Our rule book (data/medical_rules_v1.yaml) decides
Condition + Severity + Specialist. A Groq text model only explains the result in simple English.
Report types: CBC, LFT, RFT, Sugar, Dengue. English only.

## Keep it simple
- Beginners' project: small, readable files, clear names, short functions, comments where useful.
- Stack: Python 3.11+, FastAPI, Pydantic, PyMuPDF, groq SDK, PyYAML, pytest.
- Frontend: one static index.html with plain HTML, CSS and vanilla JS. No frameworks, no build step.

## Rules
- The LLM never decides severity, condition or specialist. Only the rule book does.
- Read keys and model names from .env. Never hard-code them.
- Never save uploaded files to disk. Never log images, patient names or keys.
- Never extract the patient's name. Only age and sex.
- data/ holds local test data (50 synthetic reports: pdf/, scan/, photo/, labels/, answer_key.csv).

## Commands
- Run: uvicorn main:app --reload --port 8000
- Tests: pytest -q