from __future__ import annotations

from frappe.model.document import Document


class SOPProfile(Document):
	def validate(self):
		self.profile_name = (self.profile_name or "").strip()
		self.scope_type = (self.scope_type or "global").strip().lower()
		self.scope_value = (self.scope_value or "").strip()
