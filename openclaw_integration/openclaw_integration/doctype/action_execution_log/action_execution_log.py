from __future__ import annotations

from frappe.model.document import Document


class ActionExecutionLog(Document):
	def validate(self):
		self.requested_mode = (self.requested_mode or "normal_user").strip().lower()
		self.action_name = (self.action_name or "").strip().lower()
		self.response_status = (self.response_status or "completed").strip().lower()
