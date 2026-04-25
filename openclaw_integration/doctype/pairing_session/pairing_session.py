from __future__ import annotations

import frappe
from frappe.model.document import Document
from frappe.utils import add_days, now_datetime

from openclaw_integration.constants import PROVIDER_TYPES
from openclaw_integration.services.policies import to_storage_mode
from openclaw_integration.services.site_security import current_site


class PairingSession(Document):
	def validate(self):
		self.site_name = (self.site_name or "").strip() or current_site()
		self.provider_type = (self.provider_type or "").strip().lower()
		if self.provider_type not in PROVIDER_TYPES:
			frappe.throw(f"Unsupported provider type: {self.provider_type}")

		self.external_sender_id = (self.external_sender_id or "").strip()
		self.external_sender_username = (self.external_sender_username or "").strip().lower()
		if self.provider_type == "telegram":
			self.external_sender_username = self.external_sender_username.lstrip("@")

		self.requested_mode = to_storage_mode(self.requested_mode)

		if not self.state_token:
			self.state_token = frappe.generate_hash(length=24)
		if not self.pairing_code:
			self.pairing_code = self.state_token[:6].upper()
		if not self.status:
			self.status = "requested"
		if not self.expires_on:
			self.expires_on = add_days(now_datetime(), 1)
