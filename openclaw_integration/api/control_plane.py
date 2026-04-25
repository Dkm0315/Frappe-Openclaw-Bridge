from __future__ import annotations

import frappe

from openclaw_integration.services.actions import (
	apply_approved_action as apply_approved_action_payload,
	confirm_action as confirm_action_payload,
	submit_action_request as submit_action_request_payload,
)
from openclaw_integration.services.capabilities import (
	check_action_permission as check_action_permission_payload,
	get_capability_catalog as get_capability_catalog_payload,
	resolve_intent as resolve_intent_payload,
)
from openclaw_integration.services.discovery import get_discovery_context
from openclaw_integration.services.pairing import (
	complete_pairing_from_callback,
	get_pairing_status,
	resolve_actor_context as resolve_actor_context_payload,
	start_pairing as start_pairing_payload,
)
from openclaw_integration.services.runtime import (
	runtime_config_pull as runtime_config_pull_payload,
	runtime_heartbeat as runtime_heartbeat_payload,
)
from openclaw_integration.services.sop import analyze_sop_conformance as analyze_sop_conformance_payload
from openclaw_integration.services.sop import get_sop_context_payload
from openclaw_integration.utils.response import build_response
from openclaw_integration.utils.signing import require_signed_request


@frappe.whitelist(allow_guest=True)
def runtime_config_pull():
	payload = require_signed_request(required_fields=["correlation_id", "timestamp", "runtime_id"])
	data = runtime_config_pull_payload(
		runtime_id=payload.get("runtime_id"),
		runtime_host=payload.get("runtime_host"),
	)
	return build_response("completed", data=data, correlation_id=payload.get("correlation_id"))


@frappe.whitelist(allow_guest=True)
def runtime_heartbeat():
	payload = require_signed_request(required_fields=["correlation_id", "timestamp", "runtime_id"])
	data = runtime_heartbeat_payload(
		runtime_id=payload.get("runtime_id"),
		runtime_host=payload.get("runtime_host"),
		status=payload.get("status") or "healthy",
		config_path=payload.get("config_path"),
	)
	return build_response("completed", data=data, correlation_id=payload.get("correlation_id"))


@frappe.whitelist(allow_guest=True)
def start_pairing():
	payload = require_signed_request(
		required_fields=["correlation_id", "timestamp", "channel_type", "requested_mode"]
	)
	data = start_pairing_payload(
		provider_type=payload.get("channel_type"),
		external_sender_id=payload.get("external_sender_id"),
		external_sender_username=payload.get("external_sender_username"),
		requested_mode=payload.get("requested_mode") or "basic_user",
		channel_name=payload.get("channel_id"),
		site_name=payload.get("site_name"),
	)
	return build_response("pairing_required", data=data, correlation_id=payload.get("correlation_id"))


@frappe.whitelist(allow_guest=True)
def pairing_status():
	payload = require_signed_request(required_fields=["correlation_id", "timestamp", "pairing_session_id"])
	data = get_pairing_status(payload.get("pairing_session_id"))
	status = "completed" if data.get("status") == "paired" else "pairing_required"
	return build_response(status, data=data, correlation_id=payload.get("correlation_id"))


@frappe.whitelist(allow_guest=True)
def oauth_callback():
	state_token = frappe.form_dict.get("state")
	data = complete_pairing_from_callback(state_token)
	return (
		"<html><body style='font-family:sans-serif;padding:32px;'>"
		"<h2>OpenClaw pairing complete</h2>"
		f"<p>Identity link <strong>{data['identity_link']['name']}</strong> is now active for "
		f"<strong>{data['identity_link']['frappe_user']}</strong>.</p>"
		"<p>You can return to OpenClaw and continue the conversation.</p>"
		"</body></html>"
	)


@frappe.whitelist(allow_guest=True)
def resolve_actor_context():
	payload = require_signed_request(
		required_fields=["correlation_id", "timestamp", "channel_type", "requested_mode"]
	)
	data = resolve_actor_context_payload(
		provider_type=payload.get("channel_type"),
		external_sender_id=payload.get("external_sender_id"),
		external_sender_username=payload.get("external_sender_username"),
		requested_mode=payload.get("requested_mode") or "basic_user",
		channel_name=payload.get("channel_id"),
		site_name=payload.get("site_name"),
	)
	status = "pairing_required" if data.get("pairing_required") else "completed"
	return build_response(status, data=data, correlation_id=payload.get("correlation_id"))


@frappe.whitelist(allow_guest=True)
def get_discovery_snapshot():
	payload = require_signed_request(
		required_fields=["correlation_id", "timestamp", "channel_type", "channel_id", "requested_mode"]
	)
	data = get_discovery_context(
		provider_type=payload.get("channel_type"),
		access_channel=payload.get("channel_id"),
		external_sender_id=payload.get("external_sender_id"),
		external_sender_username=payload.get("external_sender_username"),
		requested_mode=payload.get("requested_mode") or "basic_user",
		refresh=bool(frappe.utils.cint(payload.get("refresh"))),
		site_name=payload.get("site_name"),
	)
	return build_response(data.pop("status"), data=data, correlation_id=payload.get("correlation_id"))


@frappe.whitelist(allow_guest=True)
def get_capability_catalog():
	payload = require_signed_request(
		required_fields=["correlation_id", "timestamp", "channel_type", "channel_id", "requested_mode"]
	)
	data = get_capability_catalog_payload(
		provider_type=payload.get("channel_type"),
		access_channel=payload.get("channel_id"),
		external_sender_id=payload.get("external_sender_id"),
		external_sender_username=payload.get("external_sender_username"),
		requested_mode=payload.get("requested_mode") or "basic_user",
		site_name=payload.get("site_name"),
		intent_text=payload.get("intent_text"),
	)
	return build_response(data.pop("status"), data=data, correlation_id=payload.get("correlation_id"))


@frappe.whitelist(allow_guest=True)
def resolve_intent():
	payload = require_signed_request(
		required_fields=["correlation_id", "timestamp", "channel_type", "channel_id", "requested_mode"]
	)
	data = resolve_intent_payload(
		provider_type=payload.get("channel_type"),
		access_channel=payload.get("channel_id"),
		external_sender_id=payload.get("external_sender_id"),
		external_sender_username=payload.get("external_sender_username"),
		requested_mode=payload.get("requested_mode") or "basic_user",
		intent=payload.get("intent") or {},
		text=payload.get("text"),
		site_name=payload.get("site_name"),
	)
	return build_response(data.pop("status"), data=data, correlation_id=payload.get("correlation_id"))


@frappe.whitelist(allow_guest=True)
def check_action_permission():
	payload = require_signed_request(
		required_fields=[
			"correlation_id",
			"timestamp",
			"channel_type",
			"channel_id",
			"requested_mode",
			"action_name",
		]
	)
	data = check_action_permission_payload(
		provider_type=payload.get("channel_type"),
		access_channel=payload.get("channel_id"),
		external_sender_id=payload.get("external_sender_id"),
		external_sender_username=payload.get("external_sender_username"),
		requested_mode=payload.get("requested_mode") or "basic_user",
		action_name=payload.get("action_name"),
		action_args=payload.get("action_args") or {},
		site_name=payload.get("site_name"),
	)
	return build_response(data.pop("status"), data=data, correlation_id=payload.get("correlation_id"))


@frappe.whitelist(allow_guest=True)
def get_sop_context():
	payload = require_signed_request(required_fields=["correlation_id", "timestamp"])
	data = get_sop_context_payload(
		sop_profile=payload.get("sop_profile"),
		mode_policy_bundle=payload.get("mode_policy_bundle"),
		limit=payload.get("limit"),
	)
	return build_response("completed", data=data, correlation_id=payload.get("correlation_id"))


@frappe.whitelist(allow_guest=True)
def analyze_sop_conformance():
	payload = require_signed_request(required_fields=["correlation_id", "timestamp"])
	data = analyze_sop_conformance_payload(
		sop_profile=payload.get("sop_profile"),
		sop_revision=payload.get("sop_revision"),
		raw_sop_content=payload.get("raw_sop_content"),
		limit=payload.get("limit"),
	)
	return build_response("completed", data=data, correlation_id=payload.get("correlation_id"))


@frappe.whitelist(allow_guest=True)
def submit_action_request():
	payload = require_signed_request(
		required_fields=["correlation_id", "timestamp", "channel_type", "channel_id", "requested_mode", "action_name"]
	)
	data = submit_action_request_payload(
		provider_type=payload.get("channel_type"),
		access_channel=payload.get("channel_id"),
		external_sender_id=payload.get("external_sender_id"),
		external_sender_username=payload.get("external_sender_username"),
		requested_mode=payload.get("requested_mode"),
		session_key=payload.get("session_key") or payload.get("correlation_id"),
		action_name=payload.get("action_name"),
		action_args=payload.get("action_args") or {},
		artifact_type=payload.get("artifact_type"),
		correlation_id=payload.get("correlation_id"),
		site_name=payload.get("site_name"),
	)
	return build_response(data.pop("status"), data=data, correlation_id=payload.get("correlation_id"))


@frappe.whitelist(allow_guest=True)
def confirm_action():
	payload = require_signed_request(
		required_fields=["correlation_id", "timestamp", "channel_type", "channel_id", "proposal_id"]
	)
	data = confirm_action_payload(
		proposal_id=payload.get("proposal_id"),
		provider_type=payload.get("channel_type"),
		access_channel=payload.get("channel_id"),
		external_sender_id=payload.get("external_sender_id"),
		external_sender_username=payload.get("external_sender_username"),
		approval_notes=payload.get("approval_notes"),
		site_name=payload.get("site_name"),
	)
	return build_response(data.pop("status"), data=data, correlation_id=payload.get("correlation_id"))


@frappe.whitelist(allow_guest=True)
def apply_approved_action():
	payload = require_signed_request(
		required_fields=["correlation_id", "timestamp", "channel_type", "channel_id", "requested_mode"]
	)
	data = apply_approved_action_payload(
		provider_type=payload.get("channel_type"),
		access_channel=payload.get("channel_id"),
		external_sender_id=payload.get("external_sender_id"),
		external_sender_username=payload.get("external_sender_username"),
		requested_mode=payload.get("requested_mode"),
		session_key=payload.get("session_key") or payload.get("correlation_id"),
		proposal_id=payload.get("proposal_id"),
		action_name=payload.get("action_name"),
		action_args=payload.get("action_args") or {},
		correlation_id=payload.get("correlation_id"),
		site_name=payload.get("site_name"),
	)
	return build_response(data.pop("status"), data=data, correlation_id=payload.get("correlation_id"))
