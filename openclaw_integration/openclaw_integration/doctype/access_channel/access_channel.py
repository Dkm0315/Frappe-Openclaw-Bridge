from __future__ import annotations

import frappe
from frappe.model.document import Document

from openclaw_integration.constants import DEFAULT_DM_SCOPE, DEFAULT_PAIRING_POLICY, PROVIDER_TYPES


class AccessChannel(Document):
	def validate(self):
		self.provider_type = (self.provider_type or "").strip().lower()
		if self.provider_type not in PROVIDER_TYPES:
			frappe.throw(f"Unsupported provider type: {self.provider_type}")

		self.channel_name = (self.channel_name or "").strip()
		self.dm_scope = (self.dm_scope or DEFAULT_DM_SCOPE).strip().lower()
		self.pairing_policy = (self.pairing_policy or DEFAULT_PAIRING_POLICY).strip().lower()
		self.sync_status = (self.sync_status or "pending").strip().lower()
		if not self.route_key:
			self.route_key = self.channel_name.lower().replace(" ", "-")
