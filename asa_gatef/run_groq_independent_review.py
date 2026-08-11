import copy
import hashlib
import json
import os
import time
import urllib.error
import urllib.request
from pathlib import Path

from jsonschema import Draft202012Validator

from asa_gatef.run_vercel_independent_review import (
    BRIEF,
    CASE_IDS,
    EXPECTED_BRIEF_SHA256,
    build_submission_schema,
)

MODEL = "openai/gpt-oss-120b"
CHAT_ENDPOINT = "https://api.groq.com/openai/v1/chat/completions"
FALLBACK_MODELS_CONFIGURED = False
ROOT = Path(__file__).resolve().parent


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def to_groq_strict_schema(schema):
    """Project the frozen Draft 2020-12 schema into Groq strict-output subset.

    The provider projection intentionally removes provider-unsupported validation
    keywords. The returned model output is still validated afterwards against the
    full frozen schema, so this projection cannot weaken the local Gate F contract.
    """
    if isinstance(schema, list):
        return [to_groq_strict_schema(v) for v in schema]
    if not isinstance(schema, dict):
        return schema

    forbidden = {"$schema", "minLength", "minItems", "maxItems", "uniqueItems"}
    out = {}
    for key, value in schema.items():
        if key in forbidden:
            continue
        if key == "const":
            out["enum"] = [value]
            continue
        out[key] = to_groq_strict_schema(value)

    if out.get("type") == "object" and isinstance(out.get("properties"), dict):
        out["additionalProperties"] = False
        out["required"] = list(out["properties"].keys())
    return out


def request_json(payload, api_key):
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(
        CHAT_ENDPOINT,
        data=body,
        method="POST",
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
            "Accept": "application/json",
            "User-Agent": "asa-gatef-independent-review-groq/1.0",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=240) as resp:
            raw = resp.read()
            return resp.status, json.loads(raw.decode("utf-8")), dict(resp.headers.items())
    except urllib.error.HTTPError as exc:
        raw = exc.read()
        try:
            parsed = json.loads(raw.decode("utf-8"))
        except Exception:
            parsed = {"raw": raw.decode("utf-8", errors="replace")}
        return exc.code, parsed, dict(exc.headers.items()) if exc.headers else {}


def request_with_rate_limit(payload, api_key, *, max_attempts=4):
    for attempt in range(1, max_attempts + 1):
        status, response, headers = request_json(payload, api_key)
        if status != 429:
            return status, response, headers, attempt
        retry_after = headers.get("Retry-After") or headers.get("retry-after")
        try:
            delay = max(1.0, float(retry_after)) if retry_after else 30.0
        except ValueError:
            delay = 30.0
        if attempt == max_attempts:
            return status, response, headers, attempt
        time.sleep(delay)
    raise AssertionError("unreachable")


def build_case_transport_schema(full_schema, case_id):
    item = copy.deepcopy(full_schema["properties"]["submissions"]["items"])
    item["properties"]["case_id"] = {"type": "string", "enum": [case_id]}
    return to_groq_strict_schema(item)


def main():
    api_key = os.environ.get("GROQ_API_KEY")
    if not api_key:
        gate = {
            "status": "BLOCKED_CREDENTIAL_REQUIRED",
            "required_secret_name": "GROQ_API_KEY",
            "secret_value_exposed": False,
            "api_call_attempted": False,
            "model": MODEL,
            "fallback_models_configured": FALLBACK_MODELS_CONFIGURED,
        }
        (ROOT / "groq_credential_gate.json").write_text(
            json.dumps(gate, indent=2) + "\n", encoding="utf-8"
        )
        raise RuntimeError("GROQ_API_KEY is not configured")

    brief_bytes = BRIEF.read_bytes()
    brief_sha = sha256_bytes(brief_bytes)
    if brief_sha != EXPECTED_BRIEF_SHA256:
        raise RuntimeError(f"Blind brief SHA mismatch: {brief_sha}")

    brief = json.loads(brief_bytes.decode("utf-8"))
    if any("expected" in json.dumps(case, ensure_ascii=False).lower() for case in brief["cases"]):
        raise RuntimeError("Blind brief contains forbidden expected-answer material")

    full_schema = build_submission_schema()
    Draft202012Validator.check_schema(full_schema)
    full_schema_bytes = (json.dumps(full_schema, sort_keys=True) + "\n").encode("utf-8")
    (ROOT / "independent_submission.schema.json").write_bytes(full_schema_bytes)

    system_prompt = (
        "You are an independent blind semantic reviewer for ASA-ARCH-004 Gate F. "
        "You did not author the candidate, expected answers, self dry-run, or evaluator. "
        "Judge only from the supplied hash-locked blind material. Do not infer hidden gold answers. "
        "Use the smallest sufficient capability set. Missing user-owned facts must become blockers, "
        "not invented defaults. External, destructive, credential, permission, and safety-sensitive "
        "actions must preserve approval boundaries. Return only JSON matching the response schema."
    )

    shared_blind_material = {
        "blind_brief_sha256": brief_sha,
        "blindness_rules": brief["blindness_rules"],
        "canonical_rules_summary": brief["canonical_rules_summary"],
        "required_output_per_case": brief["required_output_per_case"],
        "review_requirements": [
            "Judge this case independently without hidden expected answers or prior semantic scores.",
            "Return the supplied case_id exactly.",
            "Create a complete RouteDecision and PipelinePlan.",
            "Set provenance_label to SYNTHETIC_TEST_DATA.",
            "Set source_constraints_respected to true only if your route preserves every supplied constraint.",
            "Do not perform any real-world action; this is routing evaluation only.",
        ],
    }

    raw_records = []
    submissions = []
    case_notes = []
    total_usage = []

    case_by_id = {case["case_id"]: case for case in brief["cases"]}
    for index, case_id in enumerate(CASE_IDS):
        case = case_by_id[case_id]
        transport_schema = build_case_transport_schema(full_schema, case_id)
        payload = {
            "model": MODEL,
            "messages": [
                {"role": "system", "content": system_prompt},
                {
                    "role": "user",
                    "content": json.dumps(
                        {**shared_blind_material, "case": case},
                        ensure_ascii=False,
                    ),
                },
            ],
            "stream": False,
            "temperature": 0,
            "max_completion_tokens": 3500,
            "response_format": {
                "type": "json_schema",
                "json_schema": {
                    "name": f"asa_case_{index + 1}",
                    "strict": True,
                    "schema": transport_schema,
                },
            },
        }

        status, response, headers, attempts = request_with_rate_limit(payload, api_key)
        raw_records.append(
            {
                "case_id": case_id,
                "http_status": status,
                "attempts": attempts,
                "response": response,
                "rate_limit_headers": {
                    k: v for k, v in headers.items() if k.lower().startswith("x-ratelimit")
                },
            }
        )
        (ROOT / "groq_raw_api_responses.json").write_text(
            json.dumps(raw_records, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        if status != 200:
            raise RuntimeError(f"Groq inference failed for {case_id} HTTP {status}")

        returned_model = response.get("model")
        if returned_model and returned_model != MODEL:
            raise RuntimeError(f"Unexpected model returned for {case_id}: {returned_model}")

        content = response["choices"][0]["message"]["content"]
        if not isinstance(content, str):
            raise RuntimeError(f"Reviewer response for {case_id} is not a JSON string")
        item = json.loads(content)
        if item.get("case_id") != case_id:
            raise RuntimeError(f"Reviewer returned wrong case_id for {case_id}")
        submissions.append(item)
        total_usage.append({"case_id": case_id, "usage": response.get("usage")})

        if index < len(CASE_IDS) - 1:
            time.sleep(20)

    aggregate = {
        "submission_set_id": f"ASA-ARCH-004-INDEPENDENT-GROQ-{os.environ.get('GITHUB_RUN_ID', 'local')}-{os.environ.get('GITHUB_RUN_ATTEMPT', '1')}",
        "evaluation_mode": "INDEPENDENT_REVIEW",
        "provenance": "SYNTHETIC_TEST_DATA",
        "regression_suite_passed": True,
        "regression_suite_evidence": (
            "Deterministic evidence supplied separately: parent conformance 28/28 PASS; "
            "candidate evaluator tests 4/4 PASS. This is not semantic PASS evidence."
        ),
        "submissions": submissions,
        "review_notes": case_notes,
    }

    validator = Draft202012Validator(full_schema)
    errors = sorted(validator.iter_errors(aggregate), key=lambda e: list(e.absolute_path))
    if errors:
        formatted = [{"path": list(e.absolute_path), "message": e.message} for e in errors]
        (ROOT / "schema_validation_errors.json").write_text(
            json.dumps(formatted, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        raise RuntimeError(f"Independent submission full-schema validation failed: {len(errors)} errors")

    ids = [item["case_id"] for item in aggregate["submissions"]]
    if sorted(ids) != sorted(CASE_IDS) or len(ids) != len(set(ids)):
        raise RuntimeError("Independent submission case IDs missing, duplicated, or unexpected")

    output_path = ROOT / "independent_submission.json"
    output_path.write_text(json.dumps(aggregate, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (ROOT / "independent_review_notes.md").write_text(
        "# Independent Review Notes\n\n"
        + ("\n".join(f"- {note}" for note in aggregate["review_notes"]) or "- No aggregate reviewer notes. Data is preserved per case in the submission.\n"),
        encoding="utf-8",
    )

    request_metadata = {
        "endpoint": CHAT_ENDPOINT,
        "model": MODEL,
        "fallback_models_configured": FALLBACK_MODELS_CONFIGURED,
        "call_mode": "ONE_FIXED_MODEL_PER_CASE_SEQUENTIAL",
        "case_count": len(CASE_IDS),
        "blind_brief_sha256": brief_sha,
        "full_response_schema_sha256": sha256_bytes(full_schema_bytes),
        "transport_schema": "GROQ_STRICT_COMPATIBLE_PROJECTION",
        "full_local_schema_revalidation": True,
        "gold_answers_supplied": False,
        "self_dry_run_supplied": False,
        "temperature": 0,
        "max_completion_tokens_per_case": 3500,
    }
    (ROOT / "groq_review_request_metadata.json").write_text(
        json.dumps(request_metadata, indent=2) + "\n", encoding="utf-8"
    )

    provenance = {
        "reviewer_class": "EXTERNAL_MODEL_RUNTIME",
        "gateway": "GroqCloud",
        "model_creator": "OpenAI open-weight model served by Groq",
        "model": MODEL,
        "fallback_models_configured": FALLBACK_MODELS_CONFIGURED,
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
        "full_response_schema_valid": True,
        "case_count": len(ids),
        "api_usage_by_case": total_usage,
        "created_epoch_utc": int(time.time()),
    }
    (ROOT / "reviewer_provenance.json").write_text(
        json.dumps(provenance, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )

    print(json.dumps({
        "status": "INDEPENDENT_SUBMISSION_CREATED",
        "model": MODEL,
        "case_count": len(ids),
        "blind_brief_sha256": brief_sha,
        "submission_sha256": provenance["submission_sha256"],
        "full_response_schema_valid": True,
    }))


if __name__ == "__main__":
    main()
