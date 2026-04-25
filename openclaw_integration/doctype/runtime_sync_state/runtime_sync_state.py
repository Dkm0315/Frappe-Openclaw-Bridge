from __future__ import annotations

from frappe.model.document import Document


class RuntimeSyncState(Document):
	def validate(self):
		self.runtime_name = (self.runtime_name or "").strip()
		self.runtime_type = (self.runtime_type or "openclaw_gateway").strip().lower()
		self.status = (self.status or "degraded").strip().lower()
		self.reverse_tunnel_target = (self.reverse_tunnel_target or "127.0.0.1:18005").strip()
