from __future__ import annotations

import frappe
from frappe.model.document import Document

from openclaw_integration.constants import MODE_KEYS, PROVIDER_TYPES


class IdentityLink(Document):
	def validate(self):
		self.provider_type = (self.provider_type or "").strip().lower()
		if self.provider_type not in PROVIDER_TYPES:
			frappe.throw(f"Unsupported provider type: {self.provider_type}")

		self.external_sender_id = (self.external_sender_id or "").strip()
		self.external_sender_username = (self.external_sender_username or "").strip().lower()
		if self.provider_type == "telegram":
			self.external_sender_username = self.external_sender_username.lstrip("@")

		if not self.external_sender_id and not self.external_sender_username:
			frappe.throw("Either External Sender ID or External Sender Username is required.")

		if self.default_mode not in MODE_KEYS:
			self.default_mode = "normal_user"

		self.status = (self.status or "active").strip().lower()
