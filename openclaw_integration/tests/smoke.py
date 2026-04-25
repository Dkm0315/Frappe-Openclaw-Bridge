from __future__ import annotations

from contextlib import suppress

import frappe

from openclaw_integration.install import after_install
from openclaw_integration.services.actions import (
	apply_approved_action,
	confirm_action,
	submit_action_request,
)
from openclaw_integration.services.identity import upsert_identity_link
from openclaw_integration.services.pairing import resolve_actor_context
from openclaw_integration.services.runtime import runtime_config_pull


def _cleanup_docs(created_docs: list[tuple[str, str]]) -> None:
	for doctype, name in reversed(created_docs):
		with suppress(Exception):
			if frappe.db.exists(doctype, name):
				frappe.delete_doc(doctype, name, force=1, ignore_permissions=True)


def _make_user(created_docs: list[tuple[str, str]]) -> str:
	email = f"openclaw.smoke.{frappe.generate_hash(length=8)}@example.com"
	user = frappe.get_doc(
		{
			"doctype": "User",
			"email": email,
			"first_name": "OpenClaw",
			"last_name": "Smoke",
			"enabled": 1,
			"new_password": "Test@123456",
			"send_welcome_email": 0,
		}
	)
	user.insert(ignore_permissions=True)
	created_docs.append(("User", user.name))
	return user.name


def _link_identity(
	*,
	channel_name: str,
	frappe_user: str,
	external_sender_id: str,
	default_mode: str,
	created_docs: list[tuple[str, str]],
) -> str:
	identity = upsert_identity_link(
		access_channel=channel_name,
		provider_type="telegram",
		frappe_user=frappe_user,
		external_sender_id=external_sender_id,
		external_sender_username=f"user_{external_sender_id}",
		default_mode=default_mode,
	)
	created_docs.append(("Identity Link", identity.name))
	return identity.name


def run() -> dict:
	created_docs: list[tuple[str, str]] = []
	try:
		after_install()
		channel = frappe.get_doc("Access Channel", "Telegram Default")
		if not channel.enabled:
			channel.enabled = 1
			channel.save(ignore_permissions=True)

		channel_name = channel.name
		plain_user = _make_user(created_docs)

		results = {}

		runtime = runtime_config_pull(runtime_id="smoke-runtime")
		assert runtime["runtime"]["public_frappe_url"] == "http://127.0.0.1:8005"
		assert runtime["runtime"]["tunnel_frappe_url"] == "http://127.0.0.1:18005"
		assert runtime["runtime"]["dm_scope"] == "per-channel-peer"
		results["runtime_config_pull"] = "passed"

		context = resolve_actor_context(
			provider_type="telegram",
			external_sender_id=f"unpaired-{frappe.generate_hash(length=6)}",
			external_sender_username="unpaired_user",
			requested_mode="normal_user",
			channel_name=channel_name,
		)
		assert context["pairing_required"] is True
		created_docs.append(("Pairing Session", context["pairing"]["pairing_session_id"]))
		results["unpaired_sender_pairing_flow"] = "passed"

		normal_sender = f"normal-{frappe.generate_hash(length=6)}"
		_link_identity(
			channel_name=channel_name,
			frappe_user=plain_user,
			external_sender_id=normal_sender,
			default_mode="normal_user",
			created_docs=created_docs,
		)
		normal_request = submit_action_request(
			provider_type="telegram",
			access_channel=channel_name,
			external_sender_id=normal_sender,
			external_sender_username=f"user_{normal_sender}",
			requested_mode="normal_user",
			session_key=f"session-{normal_sender}",
			action_name="record.list",
			action_args={"doctype": "ToDo", "fields": ["name"], "limit": 1},
			correlation_id=f"corr-{normal_sender}",
		)
		assert normal_request["status"] == "allowed_preview"
		created_docs.append(("Action Proposal", normal_request["proposal_id"]))
		results["normal_user_low_risk_preview"] = "passed"

		manager_request = submit_action_request(
			provider_type="telegram",
			access_channel=channel_name,
			external_sender_id=normal_sender,
			external_sender_username=f"user_{normal_sender}",
			requested_mode="manager",
			session_key=f"session-manager-{normal_sender}",
			action_name="record.list",
			action_args={"doctype": "ToDo", "fields": ["name"], "limit": 1},
			correlation_id=f"corr-manager-{normal_sender}",
		)
		assert manager_request["status"] == "denied"
		results["manager_mode_denied_without_roles"] = "passed"

		manager_sender = f"manager-{frappe.generate_hash(length=6)}"
		_link_identity(
			channel_name=channel_name,
			frappe_user="Administrator",
			external_sender_id=manager_sender,
			default_mode="manager",
			created_docs=created_docs,
		)
		manager_allowed = submit_action_request(
			provider_type="telegram",
			access_channel=channel_name,
			external_sender_id=manager_sender,
			external_sender_username=f"user_{manager_sender}",
			requested_mode="manager",
			session_key=f"session-{manager_sender}",
			action_name="record.list",
			action_args={"doctype": "ToDo", "fields": ["name"], "limit": 1},
			correlation_id=f"corr-{manager_sender}",
		)
		assert manager_allowed["status"] == "allowed_preview"
		created_docs.append(("Action Proposal", manager_allowed["proposal_id"]))
		results["manager_mode_allowed_with_system_manager_role"] = "passed"

		maintainer_sender = f"maintainer-{frappe.generate_hash(length=6)}"
		_link_identity(
			channel_name=channel_name,
			frappe_user="Administrator",
			external_sender_id=maintainer_sender,
			default_mode="maintainer",
			created_docs=created_docs,
		)
		maintainer_request = submit_action_request(
			provider_type="telegram",
			access_channel=channel_name,
			external_sender_id=maintainer_sender,
			external_sender_username=f"user_{maintainer_sender}",
			requested_mode="maintainer",
			session_key=f"session-{maintainer_sender}",
			action_name="customization.apply",
			action_args={"target": "Server Script"},
			artifact_type="customization.server_script",
			correlation_id=f"corr-{maintainer_sender}",
		)
		assert maintainer_request["status"] == "approval_required"
		created_docs.append(("Action Proposal", maintainer_request["proposal_id"]))
		results["maintainer_high_risk_requires_approval"] = "passed"

		maintainer_allowed = submit_action_request(
			provider_type="telegram",
			access_channel=channel_name,
			external_sender_id=maintainer_sender,
			external_sender_username=f"user_{maintainer_sender}",
			requested_mode="maintainer",
			session_key=f"session-allowed-{maintainer_sender}",
			action_name="record.list",
			action_args={"doctype": "ToDo", "fields": ["name"], "limit": 1},
			correlation_id=f"corr-allowed-{maintainer_sender}",
		)
		assert maintainer_allowed["status"] == "allowed_preview"
		created_docs.append(("Action Proposal", maintainer_allowed["proposal_id"]))
		results["maintainer_low_risk_allowed"] = "passed"

		dev_sender = f"dev-{frappe.generate_hash(length=6)}"
		_link_identity(
			channel_name=channel_name,
			frappe_user="Administrator",
			external_sender_id=dev_sender,
			default_mode="dev",
			created_docs=created_docs,
		)
		dev_request = submit_action_request(
			provider_type="telegram",
			access_channel=channel_name,
			external_sender_id=dev_sender,
			external_sender_username=f"user_{dev_sender}",
			requested_mode="dev",
			session_key=f"session-{dev_sender}",
			action_name="record.insert",
			action_args={
				"doctype": "ToDo",
				"data": {"description": f"OpenClaw smoke {dev_sender}"},
			},
			correlation_id=f"corr-{dev_sender}",
		)
		assert dev_request["status"] == "allowed_preview"
		created_docs.append(("Action Proposal", dev_request["proposal_id"]))

		dev_high_risk = submit_action_request(
			provider_type="telegram",
			access_channel=channel_name,
			external_sender_id=dev_sender,
			external_sender_username=f"user_{dev_sender}",
			requested_mode="dev",
			session_key=f"session-highrisk-{dev_sender}",
			action_name="customization.apply",
			action_args={"target": "Workflow"},
			artifact_type="customization.workflow",
			correlation_id=f"corr-highrisk-{dev_sender}",
		)
		assert dev_high_risk["status"] == "approval_required"
		created_docs.append(("Action Proposal", dev_high_risk["proposal_id"]))
		results["dev_high_risk_requires_approval"] = "passed"

		confirmed = confirm_action(
			proposal_id=dev_request["proposal_id"],
			provider_type="telegram",
			access_channel=channel_name,
			external_sender_id=dev_sender,
			external_sender_username=f"user_{dev_sender}",
		)
		assert confirmed["status"] == "completed"

		applied = apply_approved_action(
			provider_type="telegram",
			access_channel=channel_name,
			external_sender_id=dev_sender,
			external_sender_username=f"user_{dev_sender}",
			requested_mode="dev",
			session_key=f"session-{dev_sender}",
			proposal_id=dev_request["proposal_id"],
			correlation_id=f"corr-apply-{dev_sender}",
		)
		assert applied["status"] == "completed"
		assert applied["result"]["doctype"] == "ToDo"
		created_docs.append(("ToDo", applied["result"]["name"]))
		results["dev_confirm_and_apply_low_risk_action"] = "passed"

		return {"ok": True, "results": results}
	finally:
		_cleanup_docs(created_docs)
