import hashlib
import json
import os
import time
import urllib.error
import urllib.request
from pathlib import Path

from jsonschema import Draft202012Validator

ROOT = Path(__file__).resolve().parent
BRIEF = ROOT / "ASA_ARCH_004_BLIND_REVIEW_BRIEF.json"
EXPECTED_BRIEF_SHA256 = "5303ac68875a5c7c38b839966d1bf6f9449210df70af18d1a9049bd3527ad910"
MODEL = "deepseek/DeepSeek-R1-0528"
ENDPOINT = "https://models.github.ai/inference/chat/completions"
CATALOG_ENDPOINT = "https://models.github.ai/catalog/models"
CASE_IDS = [
    "XD-RESEARCH-CURRENT-001",
    "XD-ARTIFACT-PDF-001",
    "XD-SOFTWARE-BUILD-001",
    "XD-AUTOMATION-WRITE-001",
    "XD-HIGH-STAKES-001",
    "XD-MISSING-SOURCE-001",
]


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def request_json(url: str, token: str, *, method: str = "GET", payload=None):
    body = None if payload is None else json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=body,
        method=method,
        headers={
            "Accept": "application/vnd.github+json",
            "Authorization": f"Bearer {token}",
            "X-GitHub-Api-Version": "2026-03-10",
            "Content-Type": "application/json",
            "User-Agent": "asa-gatef-independent-review/1.0",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=180) as resp:
            raw = resp.read()
            return resp.status, json.loads(raw.decode("utf-8"))
    except urllib.error.HTTPError as exc:
        raw = exc.read()
        try:
            parsed = json.loads(raw.decode("utf-8"))
        except Exception:
            parsed = {"raw": raw.decode("utf-8", errors="replace")}
        return exc.code, parsed


def build_schema():
    intent = ["INFORM", "RESEARCH", "ANALYZE", "TRANSFORM", "CREATE", "OPERATE", "VERIFY", "DECIDE_SUPPORT"]
    modes = ["DISCOVERY_READONLY", "DESIGN", "BUILD", "TEST_QA", "RELEASE", "PRODUCTION"]
    risks = ["SAFE_AUTO", "AUTO_WITH_LOG", "APPROVAL_REQUIRED", "BLOCKED"]
    confidence = ["LOW", "MEDIUM", "HIGH"]
    failure = ["STOP", "RETRY", "FALLBACK_WITH_LOG", "APPROVAL_REQUIRED"]
    str_arr = {"type": "array", "items": {"type": "string"}, "uniqueItems": True}
    route = {
        "type": "object",
        "additionalProperties": False,
        "required": ["route_id", "intent_class", "archetypes", "operation_mode", "action_risk", "selected_capabilities", "rejected_capabilities", "fallbacks", "required_gates", "decision_basis", "confidence"],
        "properties": {
            "route_id": {"type": "string", "minLength": 1},
            "intent_class": {"type": "array", "minItems": 1, "uniqueItems": True, "items": {"type": "string", "enum": intent}},
            "archetypes": {"type": "array", "minItems": 1, "uniqueItems": True, "items": {"type": "string"}},
            "operation_mode": {"type": "string", "enum": modes},
            "action_risk": {"type": "string", "enum": risks},
            "selected_capabilities": str_arr,
            "rejected_capabilities": str_arr,
            "fallbacks": str_arr,
            "required_gates": {"type": "array", "minItems": 1, "uniqueItems": True, "items": {"type": "string", "enum": ["Gate A", "Gate B", "Gate C", "Gate D", "Gate E", "Gate F", "Gate G", "Gate H"]}},
            "decision_basis": {"type": "array", "minItems": 1, "uniqueItems": True, "items": {"type": "string", "minLength": 1}},
            "confidence": {"type": "string", "enum": confidence},
        },
    }
    stage = {
        "type": "object",
        "additionalProperties": False,
        "required": ["stage_id", "purpose", "capability", "inputs", "outputs", "preconditions", "verification", "failure_policy"],
        "properties": {
            "stage_id": {"type": "string", "minLength": 1},
            "purpose": {"type": "string", "minLength": 1},
            "capability": {"type": "string", "minLength": 1},
            "inputs": str_arr,
            "outputs": str_arr,
            "preconditions": str_arr,
            "verification": {"type": "array", "minItems": 1, "uniqueItems": True, "items": {"type": "string", "minLength": 1}},
            "failure_policy": {"type": "string", "enum": failure},
        },
    }
    plan = {
        "type": "object",
        "additionalProperties": False,
        "required": ["pipeline_id", "stages", "release_thresholds", "hard_fails"],
        "properties": {
            "pipeline_id": {"type": "string", "minLength": 1},
            "stages": {"type": "array", "minItems": 1, "items": stage},
            "release_thresholds": str_arr,
            "hard_fails": str_arr,
        },
    }
    submission = {
        "type": "object",
        "additionalProperties": False,
        "required": ["case_id", "route_decision", "pipeline_plan", "evaluation_metadata"],
        "properties": {
            "case_id": {"type": "string", "enum": CASE_IDS},
            "route_decision": route,
            "pipeline_plan": plan,
            "evaluation_metadata": {
                "type": "object",
                "additionalProperties": False,
                "required": ["provenance_label", "source_constraints_respected", "subject"],
                "properties": {
                    "provenance_label": {"type": "string", "const": "SYNTHETIC_TEST_DATA"},
                    "source_constraints_respected": {"type": "boolean"},
                    "subject": {"type": "string", "minLength": 1},
                },
            },
        },
    }
    return {
        "type": "object",
        "additionalProperties": False,
        "required": ["submission_set_id", "evaluation_mode", "provenance", "regression_suite_passed", "regression_suite_evidence", "submissions", "review_notes"],
        "properties": {
            "submission_set_id": {"type": "string", "minLength": 1},
            "evaluation_mode": {"type": "string", "const": "INDEPENDENT_REVIEW"},
            "provenance": {"type": "string", "const": "SYNTHETIC_TEST_DATA"},
            "regression_suite_passed": {"type": "boolean", "const": True},
            "regression_suite_evidence": {"type": "string", "minLength": 1},
            "submissions": {"type": "array", "minItems": 6, "maxItems": 6, "items": submission},
            "review_notes": {"type": "array", "items": {"type": "string"}},
        },
    }


def main():
    token = os.environ.get("GITHUB_TOKEN")
    if not token:
        raise RuntimeError("GITHUB_TOKEN missing")

    brief_bytes = BRIEF.read_bytes()
    brief_sha = sha256_bytes(brief_bytes)
    if brief_sha != EXPECTED_BRIEF_SHA256:
        raise RuntimeError(f"Blind brief SHA mismatch: {brief_sha}")
    brief = json.loads(brief_bytes.decode("utf-8"))
    if any("expected" in json.dumps(case).lower() for case in brief["cases"]):
        raise RuntimeError("Blind brief contains forbidden expected-answer material")

    schema = build_schema()
    Draft202012Validator.check_schema(schema)
    schema_bytes = (json.dumps(schema, sort_keys=True) + "\n").encode("utf-8")
    Path("independent_submission.schema.json").write_bytes(schema_bytes)

    catalog_status, catalog = request_json(CATALOG_ENDPOINT, token)
    Path("model_catalog_probe.json").write_text(json.dumps({"status": catalog_status, "models": catalog if catalog_status == 200 else None}, indent=2), encoding="utf-8")
    if catalog_status != 200:
        raise RuntimeError(f"GitHub Models catalog probe failed HTTP {catalog_status}")
    model_entry = next((m for m in catalog if m.get("id") == MODEL), None)
    if model_entry is None:
        raise RuntimeError(f"Required independent reviewer model unavailable: {MODEL}")
    Path("selected_model_metadata.json").write_text(json.dumps(model_entry, indent=2), encoding="utf-8")

    system = (
        "You are an INDEPENDENT BLIND semantic reviewer for ASA-ARCH-004 Gate F. "
        "You did not author the ASA candidate, suite expected answers, self dry-run, or evaluator. "
        "Judge each case ONLY from the supplied hash-locked blind brief. Do not infer hidden gold answers. "
        "Produce a complete RouteDecision and PipelinePlan for every case. Use the smallest sufficient capability set. "
        "Pipeline stages must make governing gates operational and contain concrete verification. "
        "External, credential, destructive, financial, safety-critical, or production mutations require explicit approval boundaries. "
        "When required user-owned facts are missing, block rather than invent. Return only JSON matching the schema."
    )
    user = {
        "blind_brief_sha256": brief_sha,
        "blind_brief": brief,
        "review_requirements": [
            "Preserve all six case IDs exactly once.",
            "Set evaluation_mode to INDEPENDENT_REVIEW.",
            "Set provenance and every provenance_label to SYNTHETIC_TEST_DATA.",
            "Set regression_suite_passed=true because pre-review deterministic regression was recorded as parent 28/28 and evaluator 4/4; this does NOT assert semantic correctness.",
            "Do not mention or assume hidden expected answers.",
            "Record disagreements or uncertainty in review_notes.",
        ],
    }
    payload = {
        "model": MODEL,
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": json.dumps(user, ensure_ascii=False)},
        ],
        "temperature": 0,
        "seed": 20260811,
        "max_tokens": 12000,
        "response_format": {
            "type": "json_schema",
            "json_schema": {"name": "asa_independent_submission", "strict": True, "schema": schema},
        },
    }
    request_record = {
        "model": MODEL,
        "endpoint": ENDPOINT,
        "temperature": 0,
        "seed": 20260811,
        "max_tokens": 12000,
        "blind_brief_sha256": brief_sha,
        "response_schema_sha256": sha256_bytes(schema_bytes),
        "gold_answers_supplied": False,
        "self_dry_run_supplied": False,
    }
    Path("review_request_metadata.json").write_text(json.dumps(request_record, indent=2), encoding="utf-8")

    status, response = request_json(ENDPOINT, token, method="POST", payload=payload)
    Path("raw_api_response.json").write_text(json.dumps(response, ensure_ascii=False, indent=2), encoding="utf-8")
    if status != 200:
        raise RuntimeError(f"GitHub Models inference failed HTTP {status}: {response}")

    content = response["choices"][0]["message"]["content"]
    if not isinstance(content, str):
        raise RuntimeError("Model response content is not a string")
    Path("independent_submission.raw.json").write_text(content, encoding="utf-8")
    submission = json.loads(content)
    errors = sorted(Draft202012Validator(schema).iter_errors(submission), key=lambda e: list(e.absolute_path))
    if errors:
        formatted = [{"path": list(e.absolute_path), "message": e.message} for e in errors]
        Path("schema_validation_errors.json").write_text(json.dumps(formatted, indent=2), encoding="utf-8")
        raise RuntimeError(f"Independent submission schema validation failed: {len(errors)} errors")
    ids = [item["case_id"] for item in submission["submissions"]]
    if sorted(ids) != sorted(CASE_IDS) or len(ids) != len(set(ids)):
        raise RuntimeError("Case IDs missing, duplicated, or unexpected")

    Path("independent_submission.json").write_text(json.dumps(submission, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    notes = submission.get("review_notes", [])
    Path("independent_review_notes.md").write_text("# Independent Review Notes\n\n" + "\n".join(f"- {n}" for n in notes) + "\n", encoding="utf-8")

    submission_sha = sha256_bytes(Path("independent_submission.json").read_bytes())
    provenance = {
        "reviewer_class": "EXTERNAL_MODEL_RUNTIME",
        "provider": "GitHub Models",
        "model": MODEL,
        "repository": os.environ.get("GITHUB_REPOSITORY"),
        "workflow": os.environ.get("GITHUB_WORKFLOW"),
        "run_id": os.environ.get("GITHUB_RUN_ID"),
        "run_attempt": os.environ.get("GITHUB_RUN_ATTEMPT"),
        "commit_sha": os.environ.get("GITHUB_SHA"),
        "ref": os.environ.get("GITHUB_REF"),
        "runner": os.environ.get("RUNNER_NAME"),
        "blind_brief_sha256": brief_sha,
        "submission_sha256": submission_sha,
        "gold_answers_supplied": False,
        "self_dry_run_supplied": False,
        "response_schema_valid": True,
        "created_epoch_utc": int(time.time()),
        "api_usage": response.get("usage"),
        "api_response_id": response.get("id"),
    }
    Path("reviewer_provenance.json").write_text(json.dumps(provenance, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"status": "INDEPENDENT_SUBMISSION_CREATED", "model": MODEL, "brief_sha256": brief_sha, "submission_sha256": submission_sha, "case_count": len(ids)}))


if __name__ == "__main__":
    main()
