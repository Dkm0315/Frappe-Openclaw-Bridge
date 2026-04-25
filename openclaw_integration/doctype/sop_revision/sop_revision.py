from __future__ import annotations

import frappe
from frappe.model.document import Document


class SOPRevision(Document):
	def validate(self):
		self.status = (self.status or "draft").strip().lower()
		self.revision_label = (self.revision_label or "").strip()
		if self.status == "approved" and not self.approved_on:
			self.approved_on = frappe.utils.now_datetime()
		if self.status == "approved" and not self.approved_by and frappe.session.user != "Guest":
			self.approved_by = frappe.session.user
