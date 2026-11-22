import hashlib
import hmac
import json
import unittest
from unittest.mock import patch

from hermes_range_sender import NoRedirect, SenderError, prepare, send


class SenderTests(unittest.TestCase):
    def setUp(self):
        self.owner = "11111111-1111-4111-8111-111111111111"
        self.operation = "22222222-2222-4222-8222-222222222222"
        self.env = {
            "GUNBASE_RANGE_INTAKE_URL": "https://example.invalid/api/public/range-intake",
            "GUNBASE_RANGE_WEBHOOK_SENDER": "ZZTEST",
            "GUNBASE_RANGE_WEBHOOK_OWNER": self.owner,
            "GUNBASE_RANGE_WEBHOOK_SECRET": "synthetic-test-only-never-a-live-credential",
        }
        self.raw = json.dumps({"operation_id": self.operation, "owner_id": self.owner,
                               "session": {"session_date": "2026-11-22", "rounds_fired": 0,
                                           "range_name": "ZZTEST", "ammo_entries": []}}).encode()

    def test_exact_signature_contract(self):
        request, _ = prepare(self.raw, self.env, 1795368720)
        signed = f"ZZTEST.1795368720.{self.operation}.".encode() + self.raw
        expected = "sha256=" + hmac.new(self.env["GUNBASE_RANGE_WEBHOOK_SECRET"].encode(), signed, hashlib.sha256).hexdigest()
        self.assertTrue(hmac.compare_digest(request.get_header("X-gunbase-signature"), expected))

    def test_explicit_user_agent_avoids_default_python_agent(self):
        request, _ = prepare(self.raw, self.env, 1795368720)
        self.assertEqual(request.get_header("User-agent"), "GunBase-Hermes-Range-Sender/1")

    def test_retry_retains_key_and_bytes_with_fresh_signature(self):
        first, key1 = prepare(self.raw, self.env, 1795368720)
        second, key2 = prepare(self.raw, self.env, 1795368721)
        self.assertEqual(key1, self.operation)
        self.assertEqual(key1, key2)
        self.assertEqual(first.data, self.raw)
        self.assertEqual(second.data, self.raw)
        self.assertTrue(first.get_header("X-gunbase-signature") != second.get_header("X-gunbase-signature"))

    def test_owner_binding(self):
        payload = json.loads(self.raw)
        payload["owner_id"] = "33333333-3333-4333-8333-333333333333"
        with self.assertRaises(SenderError):
            prepare(json.dumps(payload).encode(), self.env)

    def test_32768_byte_limit(self):
        prepare(self.raw + b" " * (32768 - len(self.raw)), self.env)
        with self.assertRaises(SenderError):
            prepare(self.raw + b" " * (32769 - len(self.raw)), self.env)

    def test_redirect_never_forwards_signature(self):
        with self.assertRaises(SenderError):
            NoRedirect().redirect_request(None, None, 302, "", {}, "https://other.invalid")

    def test_only_exact_pending_acknowledgement_confirms(self):
        with patch("hermes_range_sender.build_opener") as factory:
            response = factory.return_value.open.return_value.__enter__.return_value
            response.status = 202
            response.read.return_value = json.dumps({"status": "pending", "operation_id": self.operation}).encode()
            send(self.raw, self.env)
            response.read.return_value = b'{"status":"pending","operation_id":"wrong"}'
            with self.assertRaises(SenderError):
                send(self.raw, self.env)

    def test_duplicate_fields_rejected(self):
        with self.assertRaises(SenderError):
            prepare(b'{"operation_id":"a","operation_id":"b"}', self.env)


if __name__ == "__main__":
    unittest.main()
