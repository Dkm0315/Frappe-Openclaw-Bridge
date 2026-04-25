from __future__ import annotations

from typing import Any

import frappe

from openclaw_integration.services.identity import build_identity_summary, get_identity_link
from openclaw_integration.services.pairing import impersonate_user
from openclaw_integration.services.policies import is_mode_allowed_for_user, normalize_mode
from openclaw_integration.services.site_security import validate_bridge_site


WRITE_ACTIONS = {"record.insert", "record.update", "helpdesk.ticket.create", "workflow.apply_action"}
DESTRUCTIVE_ACTIONS = {"record.delete", "import.execute"}


def _actor_context(
	*,
	provider_type: str,
	access_channel: str,
	external_sender_id: str | None,
	external_sender_username: str | None,
	requested_mode: str,
	site_name: str | None,
) -> tuple[str, str, Any | None, dict[str, Any] | None]:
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
		return site_name, requested_mode, None, {
			"status": "pairing_required",
			"message": "No active identity link exists for this sender.",
			"site_name": site_name,
		}
	if not is_mode_allowed_for_user(identity_link.frappe_user, requested_mode):
		return site_name, requested_mode, identity_link, {
			"status": "denied",
			"message": "This Frappe user is not allowed to use the requested mode.",
			"identity_link": build_identity_summary(identity_link),
			"site_name": site_name,
		}
	return site_name, requested_mode, identity_link, None


def _safe_permission(doctype: str, ptype: str) -> bool:
	try:
		return bool(frappe.has_permission(doctype, ptype=ptype))
	except Exception:
		return False


def _permitted_doctype_summary() -> list[dict[str, Any]]:
	rows: list[dict[str, Any]] = []
	for item in frappe.get_all(
		"DocType",
		fields=["name", "module", "custom", "is_submittable", "istable", "issingle"],
		order_by="module asc, name asc",
		limit=5000,
	):
		if item.istable:
			continue
		permitted_actions = [
			ptype
			for ptype in ("read", "create", "write", "delete", "submit", "cancel")
			if _safe_permission(item.name, ptype)
		]
		if not permitted_actions:
			continue
		rows.append(
			{
				"name": item.name,
				"module": item.module,
				"custom": bool(item.custom),
				"is_submittable": bool(item.is_submittable),
				"is_single": bool(item.issingle),
				"permitted_actions": permitted_actions,
			}
		)
	return rows


def _installed_app_summary() -> list[dict[str, Any]]:
	apps = frappe.get_installed_apps() or []
	return [{"name": app, "installed": True} for app in apps]


def _workflow_summary() -> list[dict[str, Any]]:
	rows = []
	for workflow in frappe.get_all(
		"Workflow",
		filters={"is_active": 1},
		fields=["name", "document_type", "workflow_state_field"],
		limit=500,
	):
		if _safe_permission(workflow.document_type, "read"):
			rows.append(
				{
					"name": workflow.name,
					"document_type": workflow.document_type,
					"workflow_state_field": workflow.workflow_state_field,
				}
			)
	return rows


def get_capability_catalog(
	*,
	provider_type: str,
	access_channel: str,
	external_sender_id: str | None,
	external_sender_username: str | None,
	requested_mode: str,
	site_name: str | None = None,
	intent_text: str | None = None,
) -> dict[str, Any]:
	site_name, requested_mode, identity_link, early = _actor_context(
		provider_type=provider_type,
		access_channel=access_channel,
		external_sender_id=external_sender_id,
		external_sender_username=external_sender_username,
		requested_mode=requested_mode,
		site_name=site_name,
	)
	if early:
		return early

	with impersonate_user(identity_link.frappe_user):
		doctypes = _permitted_doctype_summary()
		workflows = _workflow_summary()
		reports = frappe.get_all(
			"Report",
			fields=["name", "ref_doctype", "report_type", "module"],
			limit=500,
			order_by="module asc, name asc",
		)
		reports = [
			report
			for report in reports
			if not report.ref_doctype or _safe_permission(report.ref_doctype, "read")
		]

	return {
		"status": "completed",
		"site_name": site_name,
		"requested_mode": requested_mode,
		"identity_link": build_identity_summary(identity_link),
		"catalog": {
			"installed_apps": _installed_app_summary(),
			"doctypes": doctypes,
			"modules": sorted({row["module"] for row in doctypes if row.get("module")}),
			"workflows": workflows,
			"reports": reports,
			"known_actions": [
				"helpdesk.ticket.create",
				"record.insert",
				"record.update",
				"workflow.apply_action",
				"report.run",
				"dashboard.create",
				"data_import.prepare",
			],
			"redaction_policy": "Only capabilities visible to the mapped Frappe user are returned.",
		},
	}


def _extract_helpdesk_args(intent: dict[str, Any], text: str | None) -> dict[str, Any]:
	payload = dict(intent.get("entities") or intent.get("action_args") or {})
	subject = payload.get("subject") or payload.get("title")
	description = payload.get("description") or payload.get("message") or text or subject
	return {
		"subject": subject or "OpenClaw Helpdesk Ticket",
		"description": description or subject or "Created through OpenClaw.",
		"ticket_type": payload.get("ticket_type") or payload.get("type"),
		"priority": payload.get("priority"),
	}


def resolve_intent(
	*,
	provider_type: str,
	access_channel: str,
	external_sender_id: str | None,
	external_sender_username: str | None,
	requested_mode: str,
	intent: dict[str, Any] | None = None,
	text: str | None = None,
	site_name: str | None = None,
) -> dict[str, Any]:
	site_name, requested_mode, identity_link, early = _actor_context(
		provider_type=provider_type,
		access_channel=access_channel,
		external_sender_id=external_sender_id,
		external_sender_username=external_sender_username,
		requested_mode=requested_mode,
		site_name=site_name,
	)
	if early:
		return early

	intent = intent or {}
	text_l = (text or intent.get("text") or "").lower()
	entities = intent.get("entities") or {}
	if not isinstance(entities, dict):
		entities = {}
	requested_app = intent.get("app") or entities.get("app")
	requested_module = intent.get("module") or entities.get("module")
	if requested_app and str(requested_app) not in frappe.get_installed_apps():
		return {
			"status": "denied",
			"message": "The requested app is not installed or not permitted for this Frappe user.",
			"site_name": site_name,
		}
	category = intent.get("category") or "general"
	action_name = intent.get("action_name")
	doctype = intent.get("doctype")
	action_args = intent.get("action_args") or {}

	if not action_name and any(term in text_l for term in ("ticket", "helpdesk", "support issue")):
		action_name = "helpdesk.ticket.create"
		doctype = "HD Ticket"
		category = "helpdesk_ticket"
		action_args = _extract_helpdesk_args(intent, text)
	elif not action_name and "dashboard" in text_l:
		action_name = "dashboard.create"
		category = "dashboard"
	elif not action_name and any(term in text_l for term in ("import", "upload csv", "upload data")):
		action_name = "data_import.prepare"
		category = "data_import"
	elif not action_name and any(term in text_l for term in ("workflow", "approve", "reject", "submit", "cancel")):
		action_name = "workflow.apply_action"
		category = "workflow"
	elif not action_name and any(term in text_l for term in ("report", "analysis", "analyze")):
		action_name = "report.run"
		category = "report"
	elif not action_name:
		action_name = "record.insert" if intent.get("operation") == "create" else "record.read"

	if requested_module:
		with impersonate_user(identity_link.frappe_user):
			permitted_modules = {row["module"] for row in _permitted_doctype_summary()}
		if str(requested_module) not in permitted_modules:
			return {
				"status": "denied",
				"message": "The requested module is not installed or not permitted for this Frappe user.",
				"site_name": site_name,
			}

	return {
		"status": "completed",
		"site_name": site_name,
		"requested_mode": requested_mode,
		"identity_link": build_identity_summary(identity_link),
		"intent": {
			"category": category,
			"action_name": action_name,
			"doctype": doctype,
			"action_args": action_args,
			"requires_capability_catalog": True,
		},
	}


def check_action_permission(
	*,
	provider_type: str,
	access_channel: str,
	external_sender_id: str | None,
	external_sender_username: str | None,
	requested_mode: str,
	action_name: str,
	action_args: dict[str, Any] | None = None,
	site_name: str | None = None,
) -> dict[str, Any]:
	site_name, requested_mode, identity_link, early = _actor_context(
		provider_type=provider_type,
		access_channel=access_channel,
		external_sender_id=external_sender_id,
		external_sender_username=external_sender_username,
		requested_mode=requested_mode,
		site_name=site_name,
	)
	if early:
		return early

	action_args = action_args or {}
	doctype = action_args.get("doctype")
	if action_name == "helpdesk.ticket.create":
		doctype = "HD Ticket"
	ptype = "read"
	if action_name in {"record.insert", "helpdesk.ticket.create", "dashboard.create", "data_import.prepare"}:
		ptype = "create"
	elif action_name in {"record.update", "workflow.apply_action"}:
		ptype = "write"
	elif action_name in DESTRUCTIVE_ACTIONS:
		return {
			"status": "approval_required",
			"allowed": False,
			"message": "This destructive action requires an approval proposal before execution.",
			"site_name": site_name,
		}

	if not doctype and action_name == "report.run":
		return {"status": "completed", "allowed": True, "site_name": site_name}
	if not doctype:
		return {
			"status": "clarification_required",
			"allowed": False,
			"message": "A target DocType is required for this action.",
			"site_name": site_name,
		}

	with impersonate_user(identity_link.frappe_user):
		allowed = _safe_permission(doctype, ptype)

	return {
		"status": "completed" if allowed else "denied",
		"allowed": allowed,
		"message": "Allowed by Frappe permissions." if allowed else "Not permitted for this Frappe user.",
		"doctype": doctype,
		"permission_type": ptype,
		"site_name": site_name,
	}
