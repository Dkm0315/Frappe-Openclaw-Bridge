from __future__ import annotations

from frappe.model.document import Document

from openclaw_integration.services.policies import to_storage_mode
from openclaw_integration.services.site_security import current_site


class ActionExecutionLog(Document):
	def validate(self):
		self.site_name = (self.site_name or "").strip() or current_site()
		self.requested_mode = to_storage_mode(self.requested_mode)
		self.action_name = (self.action_name or "").strip().lower()
		self.response_status = (self.response_status or "completed").strip().lower()
