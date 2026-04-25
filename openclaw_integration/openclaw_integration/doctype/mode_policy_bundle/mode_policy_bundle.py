from __future__ import annotations

import json

import frappe
from frappe.model.document import Document

from openclaw_integration.constants import MODE_KEYS


class ModePolicyBundle(Document):
	def validate(self):
		self.mode_key = (self.mode_key or "").strip().lower()
		if self.mode_key not in MODE_KEYS:
			frappe.throw(f"Unsupported mode key: {self.mode_key}")
		self.enabled = 1 if self.enabled is None else self.enabled
		for fieldname in (
			"allowed_low_risk_actions",
			"approval_required_artifacts",
			"blocked_actions",
		):
			value = self.get(fieldname)
			if value:
				try:
					parsed = json.loads(value)
				except Exception as exc:
					frappe.throw(f"{fieldname} must contain valid JSON: {exc}")
				if not isinstance(parsed, list):
					frappe.throw(f"{fieldname} must contain a JSON array.")
