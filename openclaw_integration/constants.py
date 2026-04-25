from __future__ import annotations

CONTROL_PLANE_STATUSES = (
	"pairing_required",
	"clarification_required",
	"approval_required",
	"allowed_preview",
	"denied",
	"completed",
	"frappe_offline",
)

MODE_KEYS = ("basic_user", "sub_admin", "admin", "dev")
MODE_ALIASES = {
	"normal_user": "basic_user",
	"basic": "basic_user",
	"user": "basic_user",
	"manager": "sub_admin",
	"sub-admin": "sub_admin",
	"subadmin": "sub_admin",
	"maintainer": "admin",
	"system_manager": "admin",
	"administrator": "admin",
}
MODE_STORAGE_KEYS = {
	"basic_user": "normal_user",
	"sub_admin": "manager",
	"admin": "maintainer",
	"dev": "dev",
}
PROVIDER_TYPES = ("telegram", "discord", "slack", "whatsapp")
SYSTEM_MANAGER_ROLE = "System Manager"
DEFAULT_SUB_ADMIN_ROLE = "OpenClaw Sub-Admin"

DEFAULT_DM_SCOPE = "per-channel-peer"
DEFAULT_PAIRING_POLICY = "pairing"
DEFAULT_TUNNEL_FRAPPE_URL = "http://127.0.0.1:18005"

LOW_RISK_ACTIONS = (
	"helpdesk.ticket.create",
	"record.list",
	"record.read",
	"record.insert",
	"record.update",
	"workflow.apply_action",
	"report.run",
	"dashboard.create",
	"data_import.prepare",
	"export.csv_preview",
	"discovery.refresh",
	"sop.list",
	"sop.conformance",
)

HIGH_RISK_ACTIONS = (
	"record.delete",
	"import.execute",
	"customization.server_script",
	"customization.client_script",
	"customization.custom_field",
	"customization.property_setter",
	"customization.workflow",
	"customization.workspace",
	"customization.app_patch",
)
