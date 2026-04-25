from __future__ import annotations

from frappe.model.document import Document

from openclaw_integration.services.policies import classify_action_risk
from openclaw_integration.services.policies import to_storage_mode
from openclaw_integration.services.site_security import current_site


class ActionProposal(Document):
	def validate(self):
		self.site_name = (self.site_name or "").strip() or current_site()
		self.requested_mode = to_storage_mode(self.requested_mode)
		self.action_name = (self.action_name or "").strip().lower()
		self.artifact_type = (self.artifact_type or self.action_name).strip().lower()
		self.risk_level = (self.risk_level or classify_action_risk(self.action_name, self.artifact_type)).strip().lower()
		self.status = (self.status or "draft").strip().lower()
