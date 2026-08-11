import json
import urllib.error
import urllib.request

import run_vercel_independent_review as reviewer


def public_catalog_request_json(url: str):
    req = urllib.request.Request(
        url,
        method="GET",
        headers={
            "Content-Type": "application/json",
            "Accept": "application/json",
            "User-Agent": "asa-gatef-independent-review/2.2",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            raw = resp.read()
            return resp.status, json.loads(raw.decode("utf-8"))
    except urllib.error.HTTPError as exc:
        raw = exc.read()
        try:
            parsed = json.loads(raw.decode("utf-8"))
        except Exception:
            parsed = {"raw": raw.decode("utf-8", errors="replace")}
        return exc.code, parsed


original_request_json = reviewer.request_json


def request_json_compat(url: str, api_key: str, *, method: str = "GET", payload=None):
    if url == reviewer.MODELS_ENDPOINT and method == "GET" and payload is None:
        return public_catalog_request_json(url)
    normalized_key = api_key.strip() if isinstance(api_key, str) else api_key
    return original_request_json(url, normalized_key, method=method, payload=payload)


reviewer.request_json = request_json_compat
reviewer.main()
