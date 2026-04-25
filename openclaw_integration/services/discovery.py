from __future__ import annotations

from pathlib import Path
from typing import Any

import frappe
from frappe.utils import get_bench_path

from openclaw_integration.services.identity import build_identity_summary, get_identity_link
from openclaw_integration.services.pairing import impersonate_user
from openclaw_integration.services.policies import is_mode_allowed_for_user, normalize_mode
from openclaw_integration.services.site_security import validate_bridge_site


def _get_records_if_doctype_exists(doctype_name: str, fields: list[str], limit: int = 200) -> list[dict[str, Any]]:
	if not frappe.db.exists("DocType", doctype_name):
		return []
	return frappe.get_all(doctype_name, fields=fields, limit=limit, order_by="modified desc")


def build_discovery_payload(site_name: str | None = None) -> dict[str, Any]:
	site_name = site_name or frappe.local.site
	installed_apps = frappe.get_installed_apps()
	bench_path = Path(get_bench_path())
	doctypes = frappe.get_all(
		"DocType",
		fields=["name", "module", "custom", "is_submittable", "issingle", "track_changes"],
		limit=5000,
		order_by="modified desc",
	)
	custom_fields = _get_records_if_doctype_exists(
		"Custom Field",
		["name", "dt", "fieldname", "fieldtype"],
		limit=1000,
	)
	property_setters = _get_records_if_doctype_exists(
		"Property Setter",
		["name", "doc_type", "field_name", "property", "value"],
		limit=1000,
	)
	reports = _get_records_if_doctype_exists(
		"Report",
		["name", "ref_doctype", "report_type", "module"],
		limit=1000,
	)
	workflows = _get_records_if_doctype_exists(
		"Workflow",
		["name", "document_type", "is_active"],
		limit=200,
	)
	workspaces = _get_records_if_doctype_exists(
		"Workspace",
		["name", "module", "public"],
		limit=200,
	)
	server_scripts = _get_records_if_doctype_exists(
		"Server Script",
		["name", "script_type", "reference_doctype", "disabled"],
		limit=500,
	)
	client_scripts = _get_records_if_doctype_exists(
		"Client Script",
		["name", "dt", "enabled", "view"],
		limit=500,
	)
	app_code = []
	for app_name in installed_apps:
		app_path = bench_path / "apps" / app_name
		hooks_path = app_path / app_name / "hooks.py"
		if app_path.exists():
			app_code.append(
				{
					"app_name": app_name,
					"app_path": str(app_path),
					"has_hooks": hooks_path.exists(),
					"hooks_path": str(hooks_path) if hooks_path.exists() else None,
				}
			)

	summary = {
		"site": site_name,
		"installed_app_count": len(installed_apps),
		"doctype_count": len(doctypes),
		"custom_field_count": len(custom_fields),
		"property_setter_count": len(property_setters),
		"report_count": len(reports),
		"workflow_count": len(workflows),
		"workspace_count": len(workspaces),
		"server_script_count": len(server_scripts),
		"client_script_count": len(client_scripts),
		"app_code_count": len(app_code),
	}

	return {
		"summary": summary,
		"installed_apps": installed_apps,
		"doctypes": doctypes,
		"custom_fields": custom_fields,
		"property_setters": property_setters,
		"reports": reports,
		"workflows": workflows,
		"workspaces": workspaces,
		"server_scripts": server_scripts,
		"client_scripts": client_scripts,
		"app_code": app_code,
	}


def create_discovery_snapshot(reason: str | None = None) -> frappe.model.document.Document:
	payload = build_discovery_payload()
	doc = frappe.get_doc(
		{
			"doctype": "Discovery Snapshot",
			"scope_key": frappe.local.site,
			"status": "active",
			"reason": reason or "manual",
			"captured_on": frappe.utils.now_datetime(),
			"summary": frappe.as_json(payload["summary"], indent=2),
			"snapshot_json": frappe.as_json(payload, indent=2),
			"installed_apps_json": frappe.as_json(payload["installed_apps"], indent=2),
		}
	)
	doc.insert(ignore_permissions=True)
	return doc


def get_latest_discovery_snapshot() -> dict[str, Any]:
	snapshot_name = frappe.get_all(
		"Discovery Snapshot",
		fields=["name"],
		filters={"scope_key": frappe.local.site},
		order_by="captured_on desc, creation desc",
		limit=1,
	)
	if snapshot_name:
		doc = frappe.get_doc("Discovery Snapshot", snapshot_name[0].name)
		return {
			"name": doc.name,
			"scope_key": doc.scope_key,
			"status": doc.status,
			"captured_on": doc.captured_on,
			"summary": doc.summary,
			"snapshot_json": doc.snapshot_json,
			"installed_apps_json": doc.installed_apps_json,
		}

	return {
		"name": None,
		"scope_key": frappe.local.site,
		"status": "missing",
		"captured_on": None,
		"summary": None,
		"snapshot_json": None,
		"installed_apps_json": None,
	}


def get_discovery_context(
	*,
	provider_type: str,
	access_channel: str,
	external_sender_id: str | None,
	external_sender_username: str | None,
	requested_mode: str,
	refresh: bool = False,
	site_name: str | None = None,
) -> dict[str, Any]:
	site_name = validate_bridge_site(site_name)
	requested_mode = normalize_mode(requested_mode)
	identity_link = get_identity_link(
		provider_type=provider_type,
		external_sender_id=external_sender_id,
		external_sender_username=external_sender_username,
		access_channel=access_channel,
		site_name=site_name,
	)
	if not identity_link:
		return {"status": "pairing_required", "message": "No active identity link exists for this sender."}

	if not is_mode_allowed_for_user(identity_link.frappe_user, requested_mode):
		return {
			"status": "denied",
			"message": f"User {identity_link.frappe_user} is not allowed to use mode {requested_mode}.",
			"identity_link": build_identity_summary(identity_link),
			"site_name": site_name,
		}

	if requested_mode == "basic_user":
		return {
			"status": "restricted",
			"message": "Discovery metadata is only available in sub_admin, admin, or dev mode.",
			"identity_link": build_identity_summary(identity_link),
			"site_name": site_name,
			"requested_mode": requested_mode,
		}

	with impersonate_user(identity_link.frappe_user):
		if refresh:
			data = {
				"snapshot": create_discovery_snapshot(reason=f"remote_refresh:{requested_mode}").name,
				"latest": get_latest_discovery_snapshot(),
			}
		else:
			data = get_latest_discovery_snapshot()

	return {
		"status": "completed",
		"identity_link": build_identity_summary(identity_link),
		"site_name": site_name,
		"requested_mode": requested_mode,
		"discovery": data,
	}


def refresh_daily_discovery_snapshot() -> None:
	create_discovery_snapshot(reason="scheduled_daily_refresh")
