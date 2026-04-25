from __future__ import annotations

from typing import Any

import frappe
from frappe.desk.query_report import run as run_query_report
from frappe.model.workflow import apply_workflow

from openclaw_integration.services.identity import build_identity_summary, get_identity_link
from openclaw_integration.services.pairing import impersonate_user
from openclaw_integration.services.policies import (
	classify_action_risk,
	get_mode_policy_bundle,
	is_mode_allowed_for_user,
	normalize_mode,
	requires_approval,
	to_storage_mode,
)
from openclaw_integration.services.site_security import supports_site_binding, validate_bridge_site


def _create_action_proposal(
	*,
	requested_by: str,
	access_channel: str,
	identity_link: str,
	session_key: str,
	requested_mode: str,
	action_name: str,
	artifact_type: str | None,
	risk_level: str,
	status: str,
	summary: str,
	site_name: str,
	request_payload: dict[str, Any],
	correlation_id: str | None,
) -> frappe.model.document.Document:
	doc = frappe.get_doc(
		{
			"doctype": "Action Proposal",
			"requested_by": requested_by,
			"access_channel": access_channel,
			"identity_link": identity_link,
			"session_key": session_key,
			"requested_mode": to_storage_mode(requested_mode),
			"action_name": action_name,
			"artifact_type": artifact_type or action_name,
			"risk_level": risk_level,
			"status": status,
			"summary": summary,
			"request_payload": frappe.as_json(request_payload, indent=2),
			"correlation_id": correlation_id,
		}
	)
	if supports_site_binding("Action Proposal"):
		doc.site_name = site_name
	doc.insert(ignore_permissions=True)
	return doc


def _create_execution_log(
	*,
	action_proposal: str | None,
	actor_user: str,
	access_channel: str,
	identity_link: str,
	session_key: str,
	requested_mode: str,
	action_name: str,
	response_status: str,
	site_name: str,
	request_payload: dict[str, Any],
	response_payload: dict[str, Any] | list | str | None,
	error_message: str | None = None,
	correlation_id: str | None = None,
) -> None:
	doc = frappe.get_doc(
		{
			"doctype": "Action Execution Log",
			"action_proposal": action_proposal,
			"actor_user": actor_user,
			"access_channel": access_channel,
			"identity_link": identity_link,
			"session_key": session_key,
			"requested_mode": to_storage_mode(requested_mode),
			"action_name": action_name,
			"response_status": response_status,
			"request_payload": frappe.as_json(request_payload, indent=2),
			"response_payload": frappe.as_json(response_payload, indent=2) if response_payload else None,
			"error_message": error_message,
			"correlation_id": correlation_id,
		}
	)
	if supports_site_binding("Action Execution Log"):
		doc.site_name = site_name
	doc.insert(ignore_permissions=True)


def _execute_record_list(action_args: dict[str, Any]) -> dict[str, Any]:
	doctype = action_args.get("doctype")
	fields = action_args.get("fields") or ["name", "modified"]
	filters = action_args.get("filters") or {}
	limit = int(action_args.get("limit") or 20)
	if not doctype:
		raise frappe.ValidationError("record.list requires a doctype.")
	rows = frappe.get_list(doctype, filters=filters, fields=fields, page_length=limit)
	return {"rows": rows, "count": len(rows)}


def _execute_record_read(action_args: dict[str, Any]) -> dict[str, Any]:
	doctype = action_args.get("doctype")
	name = action_args.get("name")
	if not doctype or not name:
		raise frappe.ValidationError("record.read requires both doctype and name.")
	doc = frappe.get_doc(doctype, name)
	doc.check_permission("read")
	return {"document": doc.as_dict()}


def _execute_record_insert(action_args: dict[str, Any]) -> dict[str, Any]:
	doctype, data = _normalize_record_insert_args(action_args)
	if not doctype:
		raise frappe.ValidationError("record.insert requires a doctype.")
	doc = frappe.get_doc({"doctype": doctype, **data})
	doc.insert()
	return {"doctype": doc.doctype, "name": doc.name}


def _normalize_record_insert_args(action_args: dict[str, Any]) -> tuple[str | None, dict[str, Any]]:
	action_args = action_args or {}
	document = action_args.get("document")
	if isinstance(document, dict):
		doctype = document.get("doctype") or action_args.get("doctype")
		data = {key: value for key, value in document.items() if key != "doctype"}
		return doctype, data

	doctype = action_args.get("doctype")
	data = action_args.get("data")
	if isinstance(data, dict):
		return doctype, data

	reserved = {"doctype", "data", "document", "action_name", "artifact_type"}
	inline_data = {key: value for key, value in action_args.items() if key not in reserved}
	return doctype, inline_data


def _execute_record_update(action_args: dict[str, Any]) -> dict[str, Any]:
	doctype = action_args.get("doctype")
	name = action_args.get("name")
	data = action_args.get("data") or {}
	if not doctype or not name:
		raise frappe.ValidationError("record.update requires doctype and name.")
	doc = frappe.get_doc(doctype, name)
	doc.check_permission("write")
	doc.update(data)
	doc.save()
	return {"doctype": doc.doctype, "name": doc.name}


def _execute_report_run(action_args: dict[str, Any]) -> dict[str, Any]:
	report_name = action_args.get("report_name")
	filters = action_args.get("filters") or {}
	if not report_name:
		raise frappe.ValidationError("report.run requires report_name.")
	result = run_query_report(report_name, filters=filters)
	return {
		"columns": result.get("columns"),
		"result": result.get("result"),
		"message": result.get("message"),
		"chart": result.get("chart"),
		"report_summary": result.get("report_summary"),
	}


def _execute_export_csv_preview(action_args: dict[str, Any]) -> dict[str, Any]:
	payload = _execute_record_list(action_args)
	rows = payload["rows"]
	if not rows:
		return {"columns": [], "rows": []}
	columns = list(rows[0].keys())
	return {"columns": columns, "rows": rows}


def _execute_helpdesk_ticket_create(action_args: dict[str, Any]) -> dict[str, Any]:
	if not frappe.db.exists("DocType", "HD Ticket"):
		raise frappe.DoesNotExistError("Helpdesk is not installed or HD Ticket is not available.")

	actor_user = frappe.session.user
	data = dict(action_args or {})
	subject = data.get("subject") or data.get("title") or "OpenClaw Helpdesk Ticket"
	description = data.get("description") or data.get("message") or subject
	payload = {
		"doctype": "HD Ticket",
		"subject": subject,
		"description": description,
	}
	for field in ("ticket_type", "priority", "customer", "contact", "raised_by", "agent_group", "custom_category"):
		if data.get(field):
			payload[field] = data[field]

	try:
		from helpdesk.helpdesk.doctype.hd_ticket.api import new as create_ticket

		doc = create_ticket(payload, attachments=data.get("attachments") or [])
	except Exception:
		doc = frappe.get_doc(payload)
		doc.insert()
	frappe.set_user(actor_user)
	frappe.db.set_value(doc.doctype, doc.name, "owner", actor_user, update_modified=False)
	frappe.db.set_value(doc.doctype, doc.name, "modified_by", actor_user, update_modified=False)
	doc.reload()

	return {
		"doctype": doc.doctype,
		"name": doc.name,
		"owner": doc.owner,
		"modified_by": doc.modified_by,
		"subject": doc.get("subject"),
	}


def _execute_workflow_apply_action(action_args: dict[str, Any]) -> dict[str, Any]:
	doctype = action_args.get("doctype")
	name = action_args.get("name")
	workflow_action = action_args.get("workflow_action") or action_args.get("action")
	if not doctype or not name or not workflow_action:
		raise frappe.ValidationError("workflow.apply_action requires doctype, name, and workflow_action.")
	doc = frappe.get_doc(doctype, name)
	doc.check_permission("write")
	updated = apply_workflow(doc, workflow_action)
	return {"doctype": updated.doctype, "name": updated.name, "workflow_action": workflow_action}


def _execute_dashboard_create(action_args: dict[str, Any]) -> dict[str, Any]:
	dashboard_name = action_args.get("dashboard_name") or action_args.get("name")
	if not dashboard_name:
		raise frappe.ValidationError("dashboard.create requires dashboard_name.")
	doc = frappe.get_doc(
		{
			"doctype": "Dashboard",
			"dashboard_name": dashboard_name,
			"is_standard": "No",
			"module": action_args.get("module") or "Custom",
		}
	)
	doc.insert()
	return {"doctype": doc.doctype, "name": doc.name}


def _execute_data_import_prepare(action_args: dict[str, Any]) -> dict[str, Any]:
	reference_doctype = action_args.get("reference_doctype") or action_args.get("doctype")
	if not reference_doctype:
		raise frappe.ValidationError("data_import.prepare requires reference_doctype.")
	doc = frappe.get_doc(
		{
			"doctype": "Data Import",
			"reference_doctype": reference_doctype,
			"import_type": action_args.get("import_type") or "Insert New Records",
		}
	)
	doc.insert()
	return {"doctype": doc.doctype, "name": doc.name, "reference_doctype": reference_doctype}


def _execute_sop_list(action_args: dict[str, Any]) -> dict[str, Any]:
	filters = {"status": "approved"}
	if action_args.get("sop_profile"):
		filters["sop_profile"] = action_args["sop_profile"]
	revisions = frappe.get_all(
		"SOP Revision",
		filters=filters,
		fields=["name", "sop_profile", "revision_label", "approved_on", "approved_by"],
		limit=int(action_args.get("limit") or 20),
		order_by="approved_on desc, creation desc",
	)
	return {"revisions": revisions}


ACTION_EXECUTORS = {
	"helpdesk.ticket.create": _execute_helpdesk_ticket_create,
	"record.list": _execute_record_list,
	"record.read": _execute_record_read,
	"record.insert": _execute_record_insert,
	"record.update": _execute_record_update,
	"workflow.apply_action": _execute_workflow_apply_action,
	"report.run": _execute_report_run,
	"dashboard.create": _execute_dashboard_create,
	"data_import.prepare": _execute_data_import_prepare,
	"export.csv_preview": _execute_export_csv_preview,
	"sop.list": _execute_sop_list,
}


def submit_action_request(
	*,
	provider_type: str,
	access_channel: str,
	external_sender_id: str | None,
	external_sender_username: str | None,
	requested_mode: str,
	session_key: str,
	action_name: str,
	action_args: dict[str, Any],
	artifact_type: str | None = None,
	correlation_id: str | None = None,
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
		}

	mode_policy = get_mode_policy_bundle(requested_mode)
	risk_level = classify_action_risk(action_name, artifact_type)
	needs_approval = requires_approval(requested_mode, action_name, artifact_type)
	status = "approval_required" if needs_approval else "allowed_preview"
	proposal_status = "approval_required" if needs_approval else "ready_for_confirmation"
	summary = f"{action_name} requested in {requested_mode} mode for {identity_link.frappe_user}"
	proposal = _create_action_proposal(
		requested_by=identity_link.frappe_user,
		site_name=site_name,
		access_channel=identity_link.access_channel,
		identity_link=identity_link.name,
		session_key=session_key,
		requested_mode=requested_mode,
		action_name=action_name,
		artifact_type=artifact_type,
		risk_level=risk_level,
		status=proposal_status,
		summary=summary,
		request_payload={"action_name": action_name, "action_args": action_args},
		correlation_id=correlation_id,
	)
	return {
		"status": status,
		"message": "Approval required for this action." if needs_approval else "Action is ready for confirmation.",
		"identity_link": build_identity_summary(identity_link),
		"mode_policy": mode_policy,
		"proposal_id": proposal.name,
		"risk_level": risk_level,
		"site_name": site_name,
		"preview": {
			"action_name": action_name,
			"artifact_type": artifact_type or action_name,
			"requested_mode": requested_mode,
			"action_args": action_args,
		},
	}


def confirm_action(
	*,
	proposal_id: str,
	provider_type: str,
	access_channel: str,
	external_sender_id: str | None,
	external_sender_username: str | None,
	approval_notes: str | None = None,
	site_name: str | None = None,
) -> dict[str, Any]:
	site_name = validate_bridge_site(site_name)
	identity_link = get_identity_link(
		provider_type=provider_type,
		external_sender_id=external_sender_id,
		external_sender_username=external_sender_username,
		access_channel=access_channel,
		site_name=site_name,
	)
	if not identity_link:
		return {"status": "pairing_required", "message": "No active identity link exists for this sender."}

	proposal = frappe.get_doc("Action Proposal", proposal_id)
	proposal_site = getattr(proposal, "site_name", None) or site_name
	if proposal.identity_link != identity_link.name or proposal_site != site_name:
		return {"status": "denied", "message": "This proposal does not belong to the current identity link."}

	proposal.db_set("status", "approved", update_modified=False)
	proposal.db_set("approval_notes", approval_notes, update_modified=False)
	return {
		"status": "completed",
		"message": "Action proposal confirmed.",
		"proposal_id": proposal.name,
	}


def apply_approved_action(
	*,
	provider_type: str,
	access_channel: str,
	external_sender_id: str | None,
	external_sender_username: str | None,
	requested_mode: str,
	session_key: str,
	proposal_id: str | None = None,
	action_name: str | None = None,
	action_args: dict[str, Any] | None = None,
	correlation_id: str | None = None,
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

	proposal = frappe.get_doc("Action Proposal", proposal_id) if proposal_id else None
	if proposal:
		action_name = proposal.action_name
		action_args = frappe.parse_json(proposal.request_payload or "{}").get("action_args") or {}
		requested_mode = normalize_mode(proposal.requested_mode)
		proposal_site = getattr(proposal, "site_name", None) or site_name
		if proposal_site != site_name:
			return {"status": "denied", "message": "This proposal belongs to a different site."}
		if proposal.status not in {"approved", "ready_for_confirmation"}:
			return {
				"status": "approval_required",
				"message": "This proposal has not been confirmed yet.",
				"proposal_id": proposal.name,
			}
	else:
		proposal = None
		action_args = action_args or {}

	if action_name not in ACTION_EXECUTORS:
		return {
			"status": "clarification_required",
			"message": f"Action {action_name} is not implemented yet.",
		}

	if not is_mode_allowed_for_user(identity_link.frappe_user, requested_mode):
		return {
			"status": "denied",
			"message": f"User {identity_link.frappe_user} is not allowed to use mode {requested_mode}.",
		}

	executor = ACTION_EXECUTORS[action_name]
	try:
		with impersonate_user(identity_link.frappe_user):
			result = executor(action_args)
		if proposal:
			proposal.db_set("status", "applied", update_modified=False)
			proposal.db_set("execution_result", frappe.as_json(result, indent=2), update_modified=False)
		_create_execution_log(
			action_proposal=proposal.name if proposal else None,
			actor_user=identity_link.frappe_user,
			site_name=site_name,
			access_channel=identity_link.access_channel,
			identity_link=identity_link.name,
			session_key=session_key,
			requested_mode=requested_mode,
			action_name=action_name,
			response_status="completed",
			request_payload={"action_name": action_name, "action_args": action_args},
			response_payload=result,
			correlation_id=correlation_id,
		)
		return {"status": "completed", "result": result, "proposal_id": proposal.name if proposal else None}
	except Exception as exc:
		if proposal:
			proposal.db_set("status", "failed", update_modified=False)
		_create_execution_log(
			action_proposal=proposal.name if proposal else None,
			actor_user=identity_link.frappe_user,
			site_name=site_name,
			access_channel=identity_link.access_channel,
			identity_link=identity_link.name,
			session_key=session_key,
			requested_mode=requested_mode,
			action_name=action_name,
			response_status="denied",
			request_payload={"action_name": action_name, "action_args": action_args},
			response_payload=None,
			error_message=frappe.get_traceback(),
			correlation_id=correlation_id,
		)
		return {"status": "denied", "message": str(exc)}
