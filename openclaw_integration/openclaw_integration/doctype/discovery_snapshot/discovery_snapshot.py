from __future__ import annotations

import frappe
from frappe.model.document import Document


class DiscoverySnapshot(Document):
	def validate(self):
		self.scope_key = (self.scope_key or "").strip() or frappe.local.site
		self.status = (self.status or "active").strip().lower()
		if not self.captured_on:
			self.captured_on = frappe.utils.now_datetime()
