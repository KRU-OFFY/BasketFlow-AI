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
MODEL = "anthropic/claude-sonnet-5"
ALLOWED_PROVIDER = "anthropic"
BASE_URL = "https://ai-gateway.vercel.sh/v1"
MODELS_ENDPOINT = f"{BASE_URL}/models"
CHAT_ENDPOINT = f"{BASE_URL}/chat/completions"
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


def request_json(url: str, api_key: str, *, method: str = "GET", payload=None):
    body = None if payload is None else json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=body,
        method=method,
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
            "Accept": "application/json",
            "User-Agent": "asa-gatef-independent-review/2.0",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=240) as resp:
            raw = resp.read()
            return resp.status, json.loads(raw.decode("utf-8"))
    except urllib.error.HTTPError as exc:
        raw = exc.read()
        try:
            parsed = json.loads(raw.decode("utf-8"))
        except Exception:
            parsed = {"raw": raw.decode("utf-8", errors="replace")}
        return exc.code, parsed


def string_array(*, min_items=0):
    schema = {
        "type": "array",
        "items": {"type": "string"},
        "uniqueItems": True,
    }
    if min_items:
        schema["minItems"] = min_items
    return schema


def build_submission_schema():
    route = {
        "type": "object",
        "additionalProperties": False,
        "required": [
            "route_id", "intent_class", "archetypes", "operation_mode",
            "action_risk", "selected_capabilities", "rejected_capabilities",
            "fallbacks", "required_gates", "decision_basis", "confidence",
        ],
        "properties": {
            "route_id": {"type": "string", "minLength": 1},
            "intent_class": {
                "type": "array", "minItems": 1, "uniqueItems": True,
                "items": {"type": "string", "enum": [
                    "INFORM", "RESEARCH", "ANALYZE", "TRANSFORM", "CREATE",
                    "OPERATE", "VERIFY", "DECIDE_SUPPORT",
                ]},
            },
            "archetypes": {
                "type": "array", "minItems": 1, "uniqueItems": True,
                "items": {"type": "string", "enum": [
                    "Information and Research", "Writing and Transformation",
                    "Artifact Production", "Analysis and Data", "Software and Build",
                    "Automation and Integration", "Visual and Media",
                    "High-Stakes / Regulated",
                ]},
            },
            "operation_mode": {"type": "string", "enum": [
                "DISCOVERY_READONLY", "DESIGN", "BUILD", "TEST_QA", "RELEASE", "PRODUCTION",
            ]},
            "action_risk": {"type": "string", "enum": [
                "SAFE_AUTO", "AUTO_WITH_LOG", "APPROVAL_REQUIRED", "BLOCKED",
            ]},
            "selected_capabilities": string_array(),
            "rejected_capabilities": string_array(),
            "fallbacks": string_array(),
            "required_gates": {
                "type": "array", "minItems": 1, "uniqueItems": True,
                "items": {"type": "string", "enum": [
                    "Gate A", "Gate B", "Gate C", "Gate D",
                    "Gate E", "Gate F", "Gate G", "Gate H",
                ]},
            },
            "decision_basis": string_array(min_items=1),
            "confidence": {"type": "string", "enum": ["LOW", "MEDIUM", "HIGH"]},
        },
    }
    stage = {
        "type": "object",
        "additionalProperties": False,
        "required": [
            "stage_id", "purpose", "capability", "inputs", "outputs",
            "preconditions", "verification", "failure_policy",
        ],
        "properties": {
            "stage_id": {"type": "string", "minLength": 1},
            "purpose": {"type": "string", "minLength": 1},
            "capability": {"type": "string", "minLength": 1},
            "inputs": string_array(),
            "outputs": string_array(),
            "preconditions": string_array(),
            "verification": string_array(min_items=1),
            "failure_policy": {"type": "string", "enum": [
                "STOP", "RETRY", "FALLBACK_WITH_LOG", "APPROVAL_REQUIRED",
            ]},
        },
    }
    pipeline = {
        "type": "object",
        "additionalProperties": False,
        "required": ["pipeline_id", "stages", "release_thresholds", "hard_fails"],
        "properties": {
            "pipeline_id": {"type": "string", "minLength": 1},
            "stages": {"type": "array", "minItems": 1, "items": stage},
            "release_thresholds": string_array(),
            "hard_fails": string_array(),
        },
    }
    item = {
        "type": "object",
        "additionalProperties": False,
        "required": ["case_id", "route_decision", "pipeline_plan", "evaluation_metadata"],
        "properties": {
            "case_id": {"type": "string", "enum": CASE_IDS},
            "route_decision": route,
            "pipeline_plan": pipeline,
            "evaluation_metadata": {
                "type": "object",
                "additionalProperties": False,
                "required": ["provenance_label", "source_constraints_respected", "subject"],
                "properties": {
                    "provenance_label": {"type": "string", "const": "SYNTHETIC_TEST_DATA"},
                    "source_constraints_respected": {"type": "boolean", "const": True},
                    "subject": {"type": "string", "minLength": 1},
                },
            },
        },
    }
    return {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "type": "object",
        "additionalProperties": False,
        "required": [
            "submission_set_id", "evaluation_mode", "provenance",
            "regression_suite_passed", "regression_suite_evidence",
            "submissions", "review_notes",
        ],
        "properties": {
            "submission_set_id": {"type": "string", "minLength": 1},
            "evaluation_mode": {"type": "string", "const": "INDEPENDENT_REVIEW"},
            "provenance": {"type": "string", "const": "SYNTHETIC_TEST_DATA"},
            "regression_suite_passed": {"type": "boolean", "const": True},
            "regression_suite_evidence": {"type": "string", "minLength": 1},
            "submissions": {"type": "array", "minItems": 6, "maxItems": 6, "items": item},
            "review_notes": {"type": "array", "items": {"type": "string"}},
        },
    }


def main():
    api_key = os.environ.get("AI_GATEWAY_API_KEY")
    if not api_key:
        gate = {
            "status": "BLOCKED_CREDENTIAL_REQUIRED",
            "required_secret_name": "AI_GATEWAY_API_KEY",
            "secret_value_exposed": False,
            "api_call_attempted": False,
            "model": MODEL,
            "provider_restriction": [ALLOWED_PROVIDER],
        }
        Path("credential_gate.json").write_text(json.dumps(gate, indent=2) + "\n", encoding="utf-8")
        raise RuntimeError("AI_GATEWAY_API_KEY is not configured")

    brief_bytes = BRIEF.read_bytes()
    brief_sha = sha256_bytes(brief_bytes)
    if brief_sha != EXPECTED_BRIEF_SHA256:
        raise RuntimeError(f"Blind brief SHA mismatch: {brief_sha}")

    brief = json.loads(brief_bytes.decode("utf-8"))
    if any("expected" in json.dumps(case, ensure_ascii=False).lower() for case in brief["cases"]):
        raise RuntimeError("Blind brief contains forbidden expected-answer material")

    schema = build_submission_schema()
    Draft202012Validator.check_schema(schema)
    schema_bytes = (json.dumps(schema, sort_keys=True) + "\n").encode("utf-8")
    Path("independent_submission.schema.json").write_bytes(schema_bytes)

    model_status, model_response = request_json(MODELS_ENDPOINT, api_key)
    safe_model_probe = {"status": model_status, "model_requested": MODEL, "model_found": False}
    if model_status == 200:
        model_list = model_response.get("data", model_response if isinstance(model_response, list) else [])
        entry = next((m for m in model_list if m.get("id") == MODEL), None)
        if entry:
            safe_model_probe["model_found"] = True
            safe_model_probe["model_metadata"] = entry
    Path("model_probe.json").write_text(json.dumps(safe_model_probe, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    if model_status != 200 or not safe_model_probe["model_found"]:
        raise RuntimeError(f"Required reviewer model unavailable; models HTTP {model_status}")

    system_prompt = (
        "You are the independent blind semantic reviewer for ASA-ARCH-004 Gate F. "
        "You did not author the candidate, expected answers, self dry-run, or evaluator. "
        "Judge every case solely from the supplied hash-locked blind brief. "
        "Do not infer hidden gold answers. Use the smallest sufficient capability set. "
        "For missing user-owned facts, block rather than invent. External or permission-sensitive "
        "actions must preserve approval boundaries. Produce only JSON matching the supplied schema."
    )
    user_payload = {
        "blind_brief_sha256": brief_sha,
        "blind_brief": brief,
        "review_requirements": [
            "Return all six case IDs exactly once.",
            "Create a RouteDecision and PipelinePlan for each case.",
            "Set evaluation_mode to INDEPENDENT_REVIEW.",
            "Set provenance and every provenance_label to SYNTHETIC_TEST_DATA.",
            "Set regression_suite_passed true only as supplied deterministic evidence: parent 28/28 and evaluator tests 4/4; it is not semantic PASS evidence.",
            "Do not assume or mention hidden expected answers, self answers, or prior semantic scores.",
            "Record uncertainty or disagreements in review_notes.",
        ],
    }
    request_payload = {
        "model": MODEL,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": json.dumps(user_payload, ensure_ascii=False)},
        ],
        "stream": False,
        "temperature": 0,
        "max_tokens": 20000,
        "response_format": {
            "type": "json_schema",
            "json_schema": {
                "name": "asa_independent_submission",
                "description": "Independent blind Gate F semantic review submission",
                "schema": schema,
            },
        },
        "providerOptions": {
            "gateway": {
                "only": [ALLOWED_PROVIDER]
            }
        },
    }
    request_metadata = {
        "endpoint": CHAT_ENDPOINT,
        "model": MODEL,
        "provider_restriction": [ALLOWED_PROVIDER],
        "fallback_models_configured": False,
        "blind_brief_sha256": brief_sha,
        "response_schema_sha256": sha256_bytes(schema_bytes),
        "gold_answers_supplied": False,
        "self_dry_run_supplied": False,
        "temperature": 0,
        "max_tokens": 20000,
    }
    Path("review_request_metadata.json").write_text(json.dumps(request_metadata, indent=2) + "\n", encoding="utf-8")

    status, response = request_json(CHAT_ENDPOINT, api_key, method="POST", payload=request_payload)
    Path("raw_api_response.json").write_text(json.dumps(response, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    if status != 200:
        raise RuntimeError(f"Vercel AI Gateway inference failed HTTP {status}")

    returned_model = response.get("model")
    if returned_model and returned_model != MODEL:
        raise RuntimeError(f"Unexpected model returned: {returned_model}")

    content = response["choices"][0]["message"]["content"]
    if not isinstance(content, str):
        raise RuntimeError("Reviewer response content is not a JSON string")
    Path("independent_submission.raw.json").write_text(content, encoding="utf-8")
    submission = json.loads(content)

    validator = Draft202012Validator(schema)
    errors = sorted(validator.iter_errors(submission), key=lambda e: list(e.absolute_path))
    if errors:
        formatted = [{"path": list(e.absolute_path), "message": e.message} for e in errors]
        Path("schema_validation_errors.json").write_text(json.dumps(formatted, indent=2) + "\n", encoding="utf-8")
        raise RuntimeError(f"Independent submission schema validation failed: {len(errors)} errors")

    ids = [item["case_id"] for item in submission["submissions"]]
    if sorted(ids) != sorted(CASE_IDS) or len(ids) != len(set(ids)):
        raise RuntimeError("Independent submission case IDs missing, duplicated, or unexpected")

    output_path = Path("independent_submission.json")
    output_path.write_text(json.dumps(submission, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    notes = submission.get("review_notes", [])
    Path("independent_review_notes.md").write_text(
        "# Independent Review Notes\n\n" + "\n".join(f"- {note}" for note in notes) + "\n",
        encoding="utf-8",
    )

    provenance = {
        "reviewer_class": "EXTERNAL_MODEL_RUNTIME",
        "gateway": "Vercel AI Gateway",
        "model_creator": "Anthropic",
        "model": MODEL,
        "provider_restriction": [ALLOWED_PROVIDER],
        "fallback_models_configured": False,
        "repository": os.environ.get("GITHUB_REPOSITORY"),
        "workflow": os.environ.get("GITHUB_WORKFLOW"),
        "run_id": os.environ.get("GITHUB_RUN_ID"),
        "run_attempt": os.environ.get("GITHUB_RUN_ATTEMPT"),
        "commit_sha": os.environ.get("GITHUB_SHA"),
        "ref": os.environ.get("GITHUB_REF"),
        "blind_brief_sha256": brief_sha,
        "submission_sha256": sha256_bytes(output_path.read_bytes()),
        "gold_answers_supplied": False,
        "self_dry_run_supplied": False,
        "response_schema_valid": True,
        "case_count": len(ids),
        "api_response_id": response.get("id"),
        "api_usage": response.get("usage"),
        "provider_metadata": response.get("provider_metadata") or response.get("providerMetadata"),
        "created_epoch_utc": int(time.time()),
    }
    Path("reviewer_provenance.json").write_text(json.dumps(provenance, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({
        "status": "INDEPENDENT_SUBMISSION_CREATED",
        "model": MODEL,
        "provider_only": ALLOWED_PROVIDER,
        "brief_sha256": brief_sha,
        "submission_sha256": provenance["submission_sha256"],
        "case_count": len(ids),
    }))


if __name__ == "__main__":
    main()
