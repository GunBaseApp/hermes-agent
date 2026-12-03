"""Run on the Hermes host, not in GunBase's Worker. No third-party packages."""

import argparse
import hashlib
import hmac
import json
import os
import re
import time
import uuid
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit, urlunsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener


class SenderError(Exception):
    """Safe to show; never includes credentials, payload or response bodies."""


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise SenderError("Receiver redirected; verify the preview endpoint before retrying.")


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise SenderError("Duplicate JSON fields are not permitted.")
        result[key] = value
    return result


def canonical_uuid(value):
    if not isinstance(value, str):
        raise SenderError("A valid UUID is required.")
    try:
        parsed = uuid.UUID(value)
    except ValueError:
        raise SenderError("A valid UUID is required.") from None
    if str(parsed) != value or parsed.variant != uuid.RFC_4122 or parsed.version not in range(1, 9):
        raise SenderError("Use a canonical lowercase UUID.")
    return value


def prepare(raw, env, now=None):
    """Sign unchanged persisted bytes; a retry never allocates an operation key."""
    url = env.get("GUNBASE_RANGE_INTAKE_URL", "")
    sender = env.get("GUNBASE_RANGE_WEBHOOK_SENDER", "")
    owner = env.get("GUNBASE_RANGE_WEBHOOK_OWNER", "")
    secret = env.get("GUNBASE_RANGE_WEBHOOK_SECRET", "")
    try:
        target = urlsplit(url)
        port = target.port
    except ValueError:
        raise SenderError("Invalid receiver URL.") from None
    if (target.scheme != "https" or not target.hostname or target.username or target.password
            or port not in (None, 443) or target.query or target.fragment
            or target.path != "/api/public/range-intake"):
        raise SenderError("Use the HTTPS preview endpoint without credentials or query parameters.")
    if not re.fullmatch(r"[a-zA-Z0-9_-]{1,64}", sender) or not 32 <= len(secret) <= 512:
        raise SenderError("Sender configuration is missing or invalid.")
    canonical_uuid(owner)
    if not raw or len(raw) > 32768:
        raise SenderError("Submission must contain at most 32768 bytes.")
    try:
        payload = json.loads(raw, object_pairs_hook=unique_object)
    except (ValueError, UnicodeError):
        raise SenderError("Submission is not valid JSON.") from None
    if not isinstance(payload, dict) or set(payload) != {"operation_id", "owner_id", "kind", "item"}:
        raise SenderError("Submission requires only operation_id, owner_id, kind and item.")
    operation = canonical_uuid(payload["operation_id"])
    if payload["owner_id"] != owner:
        raise SenderError("Submission owner does not match the authorized sender.")
    if payload["kind"] not in ("firearm", "ammo_new", "ammo_restock") or not isinstance(payload["item"], dict):
        raise SenderError("Submission requires a supported collection kind and item object.")
    if "serial_number" in payload["item"] or "photos" in payload["item"]:
        raise SenderError("Private firearm details must be entered during owner review.")
    timestamp = str(int(time.time() if now is None else now))
    signed = f"{sender}.{timestamp}.{operation}.".encode() + raw
    signature = hmac.new(secret.encode(), signed, hashlib.sha256).hexdigest()
    collection_url = urlunsplit((target.scheme, target.netloc, "/api/public/collection-intake", "", ""))
    return Request(collection_url, data=raw, method="POST", headers={
        "Content-Type": "application/json",
        # Edge firewalls reject Python's default urllib agent with a bare 403.
        "User-Agent": "GunBase-Hermes-Collection-Sender/1",
        "Idempotency-Key": operation,
        "X-GunBase-Sender": sender,
        "X-GunBase-Timestamp": timestamp,
        "X-GunBase-Signature": "sha256=" + signature,
    }), operation


def send(raw, env):
    request, operation = prepare(raw, env)
    try:
        with build_opener(NoRedirect()).open(request, timeout=30) as response:
            if response.status != 202:
                raise SenderError("Receiver did not acknowledge a pending draft.")
            body = response.read(4097)
            if len(body) > 4096:
                raise SenderError("Receiver acknowledgement is oversized.")
            result = json.loads(body)
            if not isinstance(result, dict) or result.get("status") not in ("pending", "confirmed", "discarded") or result.get("operation_id") != operation:
                raise SenderError("Receiver acknowledgement did not match this submission.")
    except HTTPError as error:
        messages = {
            400: "Submission validation failed; inspect the saved submission locally.",
            401: "Signature rejected; check the shared settings and Railway clock.",
            403: "Owner or linked-record ownership rejected.",
            409: "Operation key conflict; do not change content under an existing key.",
            503: "Receiver configuration is unavailable.",
        }
        raise SenderError(messages.get(error.code, "Receiver rejected delivery; retain the original submission.")) from None
    except (URLError, TimeoutError, OSError):
        raise SenderError("Delivery was not confirmed; retry the exact saved submission.") from None
    except (ValueError, UnicodeError):
        raise SenderError("Invalid acknowledgement; retain the original submission for retry.") from None


def main():
    parser = argparse.ArgumentParser(description="Send one saved Hermes collection submission safely.")
    parser.add_argument("submission", type=Path)
    args = parser.parse_args()
    try:
        with args.submission.open("rb") as source:
            raw = source.read(32769)
        send(raw, os.environ)
    except SenderError as error:
        parser.exit(1, str(error) + "\n")
    except OSError:
        parser.exit(1, "Unable to read the saved submission.\n")
    print("Pending draft acknowledged; inventory changes require explicit owner review.")


if __name__ == "__main__":
    main()
