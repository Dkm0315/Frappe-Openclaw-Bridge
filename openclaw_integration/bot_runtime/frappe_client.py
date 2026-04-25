from __future__ import annotations

import json
import hashlib
import hmac
import time
import urllib.error
import urllib.request
from typing import Any
from uuid import uuid4

from openclaw_integration.bot_runtime.config import RuntimeEnv


class ControlPlaneError(RuntimeError):
	pass


def build_signature(payload: dict[str, Any], secret: str) -> str:
	body = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str)
	return hmac.new(secret.encode(), body.encode(), hashlib.sha256).hexdigest()


class FrappeControlPlaneClient:
	def __init__(self, env: RuntimeEnv):
		self.env = env

	def _signed_payload(self, payload: dict[str, Any]) -> tuple[bytes, dict[str, str], str]:
		payload = {
			"correlation_id": payload.get("correlation_id") or str(uuid4()),
			"timestamp": payload.get("timestamp") or int(time.time()),
			**payload,
		}
		signature = build_signature(payload, self.env.frappe_shared_secret)
		data = json.dumps(payload).encode()
		headers = {
			"Content-Type": "application/json",
			"X-OpenClaw-Signature": signature,
		}
		return data, headers, payload["correlation_id"]

	def call(self, method_name: str, payload: dict[str, Any]) -> dict[str, Any]:
		if not self.env.frappe_shared_secret:
			raise ControlPlaneError("FRAPPE_SHARED_SECRET is required for control-plane sync.")

		data, headers, correlation_id = self._signed_payload(payload)
		url = f"{self.env.frappe_base_url}/api/method/openclaw_integration.api.control_plane.{method_name}"
		request = urllib.request.Request(url, data=data, headers=headers, method="POST")
		try:
			with urllib.request.urlopen(request, timeout=20) as response:
				raw_body = response.read().decode() or "{}"
		except urllib.error.URLError as exc:
			raise ControlPlaneError(str(exc)) from exc

		parsed = json.loads(raw_body)
		if isinstance(parsed, dict) and isinstance(parsed.get("message"), dict):
			parsed = parsed["message"]
		parsed.setdefault("correlation_id", correlation_id)
		return parsed
