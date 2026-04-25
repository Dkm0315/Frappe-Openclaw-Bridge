from __future__ import annotations

import os

import frappe
from frappe.utils import get_url

from openclaw_integration.constants import (
	DEFAULT_DM_SCOPE,
	DEFAULT_SUB_ADMIN_ROLE,
	DEFAULT_TUNNEL_FRAPPE_URL,
)


def get_current_site_name() -> str:
	return (frappe.local.site or "").strip()


def ensure_requested_site(site_name: str | None = None) -> str:
	current_site = get_current_site_name()
	requested_site = (site_name or "").strip()
	if requested_site and requested_site != current_site:
		raise frappe.PermissionError(
			f"OpenClaw bridge request targeted site {requested_site}, but this bridge is bound to {current_site}."
		)
	return current_site


def get_sub_admin_role_name() -> str:
	site_config = frappe.get_site_config()
	return (
		os.getenv("OPENCLAW_SUB_ADMIN_ROLE")
		or site_config.get("openclaw_sub_admin_role")
		or DEFAULT_SUB_ADMIN_ROLE
	).strip()


def get_public_frappe_url() -> str:
	site_config = frappe.get_site_config()
	return (
		os.getenv("OPENCLAW_PUBLIC_FRAPPE_URL")
		or site_config.get("openclaw_public_frappe_url")
		or site_config.get("host_name")
		or get_url()
	).rstrip("/")


def get_tunnel_frappe_url() -> str:
	site_config = frappe.get_site_config()
	return (
		os.getenv("OPENCLAW_TUNNEL_FRAPPE_URL")
		or site_config.get("openclaw_tunnel_base_url")
		or DEFAULT_TUNNEL_FRAPPE_URL
	).rstrip("/")


def get_shared_secret() -> str | None:
	site_config = frappe.get_site_config()
	return os.getenv("OPENCLAW_SHARED_SECRET") or site_config.get("openclaw_shared_secret")


def get_default_model() -> str:
	site_config = frappe.get_site_config()
	return (
		os.getenv("OPENCLAW_DEFAULT_MODEL")
		or site_config.get("openclaw_default_model")
		or "gpt-5.4-mini"
	)


def get_runtime_defaults() -> dict[str, str]:
	return {
		"site_name": get_current_site_name(),
		"public_frappe_url": get_public_frappe_url(),
		"tunnel_frappe_url": get_tunnel_frappe_url(),
		"default_model": get_default_model(),
		"dm_scope": DEFAULT_DM_SCOPE,
		"sub_admin_role": get_sub_admin_role_name(),
	}
