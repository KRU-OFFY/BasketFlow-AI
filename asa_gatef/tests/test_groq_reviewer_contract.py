import importlib
import os
import unittest


def collect_keys(node):
    keys = set()
    if isinstance(node, dict):
        keys.update(node.keys())
        for value in node.values():
            keys.update(collect_keys(value))
    elif isinstance(node, list):
        for value in node:
            keys.update(collect_keys(value))
    return keys


class GroqReviewerContractTests(unittest.TestCase):
    def test_runner_contract_is_frozen_and_fail_safe(self):
        mod = importlib.import_module("asa_gatef.run_groq_independent_review")
        self.assertEqual(
            mod.EXPECTED_BRIEF_SHA256,
            "5303ac68875a5c7c38b839966d1bf6f9449210df70af18d1a9049bd3527ad910",
        )
        self.assertEqual(mod.MODEL, "openai/gpt-oss-120b")
        self.assertEqual(mod.CHAT_ENDPOINT, "https://api.groq.com/openai/v1/chat/completions")
        self.assertFalse(mod.FALLBACK_MODELS_CONFIGURED)

        schema = mod.build_submission_schema()
        self.assertEqual(schema["$schema"], "https://json-schema.org/draft/2020-12/schema")
        self.assertFalse(schema["additionalProperties"])
        self.assertEqual(schema["properties"]["evaluation_mode"]["const"], "INDEPENDENT_REVIEW")
        self.assertEqual(schema["properties"]["provenance"]["const"], "SYNTHETIC_TEST_DATA")

    def test_transport_schema_is_strict_compatible_projection(self):
        mod = importlib.import_module("asa_gatef.run_groq_independent_review")
        full = mod.build_submission_schema()["properties"]["submissions"]["items"]
        transport = mod.to_groq_strict_schema(full)
        keys = collect_keys(transport)
        for forbidden in ("minLength", "minItems", "maxItems", "uniqueItems", "const", "$schema"):
            self.assertNotIn(forbidden, keys)
        self.assertFalse(transport["additionalProperties"])
        self.assertEqual(set(transport["required"]), set(transport["properties"]))

    def test_missing_groq_key_blocks_before_network(self):
        mod = importlib.import_module("asa_gatef.run_groq_independent_review")
        old = os.environ.pop("GROQ_API_KEY", None)
        try:
            with self.assertRaisesRegex(RuntimeError, "GROQ_API_KEY is not configured"):
                mod.main()
        finally:
            if old is not None:
                os.environ["GROQ_API_KEY"] = old


if __name__ == "__main__":
    unittest.main()
