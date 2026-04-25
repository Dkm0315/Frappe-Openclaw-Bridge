from __future__ import annotations

import frappe

from openclaw_integration.constants import CONTROL_PLANE_STATUSES


def build_response(
	status: str,
	data: dict | list | None = None,
	message: str | None = None,
	correlation_id: str | None = None,
	http_status_code: int | None = None,
) -> dict:
	if status not in CONTROL_PLANE_STATUSES:
		raise ValueError(f"Unsupported control-plane status: {status}")

	if http_status_code:
		frappe.local.response["http_status_code"] = http_status_code

	return {
		"status": status,
		"message": message,
		"correlation_id": correlation_id,
		"data": data or {},
	}
