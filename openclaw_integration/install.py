from __future__ import annotations

import secrets

import frappe
from frappe.installer import update_site_config

from openclaw_integration.app_settings import get_sub_admin_role_name
from openclaw_integration.services.pairing import ensure_oauth_client
from openclaw_integration.services.policies import ensure_default_mode_policy_bundles
from openclaw_integration.services.runtime import ensure_default_access_channels, ensure_default_runtime_state


def after_install() -> None:
	ensure_site_config()
	ensure_oauth_client()
	ensure_sub_admin_role()
	ensure_default_mode_policy_bundles()
	ensure_default_access_channels()
	ensure_default_runtime_state()


def ensure_site_config() -> None:
	site_config = frappe.get_site_config()
	if not site_config.get("openclaw_shared_secret"):
		update_site_config("openclaw_shared_secret", secrets.token_hex(32), validate=False)
	if not site_config.get("openclaw_tunnel_base_url"):
		update_site_config("openclaw_tunnel_base_url", "http://127.0.0.1:18005", validate=False)
	if not site_config.get("openclaw_default_model"):
		update_site_config("openclaw_default_model", "gpt-5.4-mini", validate=False)
	if not site_config.get("openclaw_sub_admin_role"):
		update_site_config("openclaw_sub_admin_role", get_sub_admin_role_name(), validate=False)


def ensure_sub_admin_role() -> None:
	role_name = get_sub_admin_role_name()
	if frappe.db.exists("Role", role_name):
		return
	role = frappe.get_doc({"doctype": "Role", "role_name": role_name})
	role.insert(ignore_permissions=True)
