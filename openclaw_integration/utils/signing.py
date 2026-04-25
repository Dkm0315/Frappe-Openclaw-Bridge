from __future__ import annotations

import hashlib
import hmac
import json
import time
from datetime import datetime
from typing import Any

import frappe
from frappe.utils import get_datetime

from openclaw_integration.app_settings import get_shared_secret

MAX_TIMESTAMP_SKEW_SECONDS = 300
SIGNATURE_HEADER = "X-OpenClaw-Signature"


def get_request_payload() -> dict[str, Any]:
	request = getattr(frappe.local, "request", None)
	if request and getattr(request, "data", None):
		try:
			payload = json.loads(request.data)
			if isinstance(payload, dict):
				return payload
		except Exception:
			pass

	form_dict = dict(getattr(frappe.local, "form_dict", {}) or {})
	form_dict.pop("cmd", None)
	return form_dict


def build_signature(payload: dict[str, Any], secret: str) -> str:
	body = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str)
	return hmac.new(secret.encode(), body.encode(), hashlib.sha256).hexdigest()


def _parse_timestamp(raw_value: Any) -> int:
	if raw_value in (None, ""):
		raise frappe.ValidationError("Missing timestamp.")

	if isinstance(raw_value, (int, float)):
		return int(raw_value)

	value = str(raw_value).strip()
	if value.isdigit():
		return int(value)

	datetime_value: datetime = get_datetime(value)
	return int(datetime_value.timestamp())


def validate_timestamp(raw_value: Any) -> int:
	timestamp = _parse_timestamp(raw_value)
	if abs(int(time.time()) - timestamp) > MAX_TIMESTAMP_SKEW_SECONDS:
		raise frappe.PermissionError("Signed request timestamp is outside the accepted window.")
	return timestamp


def require_signed_request(required_fields: list[str] | tuple[str, ...] | None = None) -> dict[str, Any]:
	payload = get_request_payload()
	required_fields = list(required_fields or [])
	missing_fields = [field for field in required_fields if payload.get(field) in (None, "")]
	if missing_fields:
		raise frappe.ValidationError(f"Missing required request fields: {', '.join(missing_fields)}")

	secret = get_shared_secret()
	if not secret:
		raise frappe.PermissionError(
			"OpenClaw shared secret is not configured. Set openclaw_shared_secret in site config."
		)

	validate_timestamp(payload.get("timestamp"))
	received_signature = (
		frappe.get_request_header(SIGNATURE_HEADER)
		or payload.get("signature")
		or payload.get("request_signature")
		or ""
	)
	if not received_signature:
		raise frappe.PermissionError("Missing signed request header.")

	expected_signature = build_signature(payload, secret)
	if not hmac.compare_digest(received_signature, expected_signature):
		raise frappe.PermissionError("Invalid OpenClaw request signature.")

	return payload
