from __future__ import annotations

from typing import Any

import frappe

from openclaw_integration.app_settings import ensure_requested_site, get_current_site_name


def current_site() -> str:
	return get_current_site_name()


def validate_bridge_site(site_name: str | None = None) -> str:
	return ensure_requested_site(site_name)


def stamp_site(payload: dict[str, Any], site_name: str | None = None) -> dict[str, Any]:
	payload["site_name"] = validate_bridge_site(site_name)
	return payload


def supports_site_binding(doctype: str) -> bool:
	result = frappe.db.sql(f"SHOW COLUMNS FROM `tab{doctype}` LIKE 'site_name'")
	return bool(result)
