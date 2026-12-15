"""Explain the rule book result in simple English with a Groq text model.

Only the rules output (findings + overall severity) is sent: never the image, never patient
details. The model only explains; severity, condition and specialist come from rules.py.
"""

import json
import os
from pathlib import Path

from groq import Groq
from pydantic import BaseModel, ValidationError

from extract import call_groq, strip_to_json

PROMPT_FILE = Path(__file__).parent / "prompts" / "explain_prompt.txt"

# The only finding fields the model gets to see.
FINDING_FIELDS = ["rule_id", "test", "value", "unit", "condition", "label", "severity",
                  "specialist_title", "follow_up_title", "action", "explain", "note"]


class FindingExplanation(BaseModel):
    rule_id: str
    explanation: str


class Explanation(BaseModel):
    summary: str
    per_finding: list[FindingExplanation] = []
    questions_to_ask_doctor: list[str] = []


def model_input(rules_output: dict) -> dict:
    """The data we send to the model: overall result + findings, nothing else."""
    return {
        "overall_severity": rules_output["overall_severity"],
        "overall_action": rules_output["overall_action"],
        "findings": [{k: f.get(k) for k in FINDING_FIELDS} for f in rules_output["findings"]],
    }


def explain_results(rules_output: dict) -> tuple[dict | None, str | None]:
    """Return (explanation, error). On any failure: (None, short error message)."""
    if rules_output.get("out_of_scope"):
        return None, "No explanation for reports outside the rule book's scope."

    messages = [
        {"role": "system", "content": PROMPT_FILE.read_text()},
        {"role": "user", "content": json.dumps(model_input(rules_output))},
    ]
    try:
        client = Groq(api_key=os.getenv("GROQ_API_KEY"))
        for _ in range(2):  # first try + one retry if the JSON is invalid
            response = call_groq(client, os.getenv("GROQ_TEXT_MODEL"), messages)
            text = response.choices[0].message.content or ""
            try:
                explanation = Explanation.model_validate(json.loads(strip_to_json(text)))
                break
            except (json.JSONDecodeError, ValidationError):
                continue
        else:
            return None, "The explanation model did not return valid JSON."
    except Exception as e:  # network, auth, rate limit after retries, ...
        return None, f"Explanation failed: {type(e).__name__}"

    # Keep only explanations for findings that really exist, and at most 3 questions.
    known_ids = {f["rule_id"] for f in rules_output["findings"]}
    explanation.per_finding = [p for p in explanation.per_finding if p.rule_id in known_ids]
    explanation.questions_to_ask_doctor = explanation.questions_to_ask_doctor[:3]
    return explanation.model_dump(), None
