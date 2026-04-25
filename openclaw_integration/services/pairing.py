from __future__ import annotations

from contextlib import contextmanager
from typing import Any
from urllib.parse import quote

import frappe
from frappe.utils import add_days, now_datetime

from openclaw_integration.app_settings import get_public_frappe_url
from openclaw_integration.services.identity import (
	build_identity_summary,
	get_identity_link,
	normalize_provider_type,
	normalize_sender_username,
	upsert_identity_link,
)
from openclaw_integration.services.policies import normalize_mode, to_storage_mode
from openclaw_integration.services.site_security import current_site, supports_site_binding, validate_bridge_site


def ensure_oauth_client() -> str:
	app_name = "OpenClaw Integration"
	existing = frappe.get_all("OAuth Client", filters={"app_name": app_name}, pluck="name", limit=1)
	if existing:
		return existing[0]

	callback_url = (
		f"{get_public_frappe_url()}/api/method/openclaw_integration.api.control_plane.oauth_callback"
	)
	oauth_client = frappe.get_doc(
		{
			"doctype": "OAuth Client",
			"app_name": app_name,
			"default_redirect_uri": callback_url,
			"scopes": "all openid",
		}
	)
	oauth_client.insert(ignore_permissions=True)
	return oauth_client.name


def _generate_oauth_bearer_token(frappe_user: str, oauth_client_name: str) -> tuple[str, Any]:
	valid_token = frappe.get_all(
		"OAuth Bearer Token",
		filters={"user": frappe_user, "client": oauth_client_name},
		fields=["name", "access_token", "expiration_time"],
		order_by="creation desc",
		limit=1,
	)
	if valid_token and valid_token[0].expiration_time and valid_token[0].expiration_time > now_datetime():
		return valid_token[0].access_token, valid_token[0].expiration_time

	token_value = frappe.generate_hash(length=40)
	token_doc = frappe.get_doc(
		{
			"doctype": "OAuth Bearer Token",
			"user": frappe_user,
			"client": oauth_client_name,
			"scopes": "all openid",
			"access_token": token_value,
			"refresh_token": frappe.generate_hash(length=40),
			"expiration_time": add_days(now_datetime(), 30),
			"expires_in": 30,
		}
	)
	token_doc.insert(ignore_permissions=True)
	return token_doc.access_token, token_doc.expiration_time


def _get_access_channel(
	channel_name: str | None = None, provider_type: str | None = None, site_name: str | None = None
):
	filters = {"enabled": 1}
	site_name = validate_bridge_site(site_name)
	if supports_site_binding("Access Channel"):
		filters["site_name"] = site_name
	if channel_name:
		filters["name"] = channel_name
	elif provider_type:
		filters["provider_type"] = normalize_provider_type(provider_type)
	else:
		raise frappe.ValidationError("Either a channel name or provider type is required.")

	channel_names = frappe.get_all("Access Channel", filters=filters, pluck="name", limit=1)
	if not channel_names:
		raise frappe.DoesNotExistError("No enabled Access Channel matched the pairing request.")
	return frappe.get_doc("Access Channel", channel_names[0])


def _build_authorization_url(state_token: str) -> str:
	callback = (
		f"{get_public_frappe_url()}/api/method/openclaw_integration.api.control_plane.oauth_callback"
		f"?state={quote(state_token)}"
	)
	return f"{get_public_frappe_url()}/login?redirect-to={quote(callback)}"


def start_pairing(
	provider_type: str,
	external_sender_id: str | None = None,
	external_sender_username: str | None = None,
	requested_mode: str = "basic_user",
	channel_name: str | None = None,
	site_name: str | None = None,
) -> dict[str, Any]:
	site_name = validate_bridge_site(site_name)
	channel_doc = _get_access_channel(channel_name=channel_name, provider_type=provider_type, site_name=site_name)
	provider_type = normalize_provider_type(provider_type)
	external_sender_username = normalize_sender_username(provider_type, external_sender_username)
	requested_mode = normalize_mode(requested_mode)

	pairing_session = frappe.get_doc(
		{
			"doctype": "Pairing Session",
			"access_channel": channel_doc.name,
			"provider_type": provider_type,
			"external_sender_id": (external_sender_id or "").strip(),
			"external_sender_username": external_sender_username,
			"requested_mode": to_storage_mode(requested_mode),
			"status": "requested",
			"expires_on": add_days(now_datetime(), 1),
		}
	)
	if supports_site_binding("Pairing Session"):
		pairing_session.site_name = site_name
	pairing_session.insert(ignore_permissions=True)
	pairing_session.reload()

	auth_url = _build_authorization_url(pairing_session.state_token)
	pairing_session.db_set("authorization_url", auth_url, update_modified=False)

	return {
		"pairing_session_id": pairing_session.name,
		"state_token": pairing_session.state_token,
		"pairing_code": pairing_session.pairing_code,
		"authorization_url": auth_url,
		"provider_type": provider_type,
		"access_channel": channel_doc.name,
		"requested_mode": normalize_mode(pairing_session.requested_mode),
		"expires_on": pairing_session.expires_on,
	}


def get_pairing_status(pairing_session_id: str) -> dict[str, Any]:
	doc = frappe.get_doc("Pairing Session", pairing_session_id)
	response = {
		"name": doc.name,
		"site_name": getattr(doc, "site_name", None) or current_site(),
		"status": doc.status,
		"provider_type": doc.provider_type,
		"requested_mode": normalize_mode(doc.requested_mode),
		"expires_on": doc.expires_on,
		"authorization_url": doc.authorization_url,
	}
	if doc.identity_link and frappe.db.exists("Identity Link", doc.identity_link):
		response["identity_link"] = build_identity_summary(frappe.get_doc("Identity Link", doc.identity_link))
	return response


def complete_pairing_from_callback(state_token: str) -> dict[str, Any]:
	if frappe.session.user == "Guest":
		raise frappe.PermissionError("The pairing callback requires an authenticated Frappe user.")

	pairing_names = frappe.get_all(
		"Pairing Session",
		filters={"state_token": state_token},
		pluck="name",
		limit=1,
	)
	if not pairing_names:
		raise frappe.DoesNotExistError("No pairing session matched the callback state token.")

	pairing_session = frappe.get_doc("Pairing Session", pairing_names[0])
	oauth_client_name = ensure_oauth_client()
	access_token, token_expires_on = _generate_oauth_bearer_token(frappe.session.user, oauth_client_name)
	identity_link = upsert_identity_link(
		site_name=getattr(pairing_session, "site_name", None) or current_site(),
		access_channel=pairing_session.access_channel,
		provider_type=pairing_session.provider_type,
		frappe_user=frappe.session.user,
		external_sender_id=pairing_session.external_sender_id,
		external_sender_username=pairing_session.external_sender_username,
		default_mode=pairing_session.requested_mode,
		paired_via_session=pairing_session.name,
		oauth_access_token=access_token,
		oauth_token_expires_on=token_expires_on,
		metadata_json={"pairing_session": pairing_session.name},
	)
	pairing_session.db_set("status", "paired", update_modified=False)
	pairing_session.db_set("linked_user", frappe.session.user, update_modified=False)
	pairing_session.db_set("identity_link", identity_link.name, update_modified=False)
	pairing_session.db_set("completed_on", now_datetime(), update_modified=False)

	return {
		"pairing_session": pairing_session.name,
		"identity_link": build_identity_summary(identity_link),
		"oauth_client": oauth_client_name,
		"oauth_token_expires_on": token_expires_on,
	}


@contextmanager
def impersonate_user(user: str):
	previous_user = frappe.session.user
	frappe.set_user(user)
	try:
		yield
	finally:
		frappe.set_user(previous_user)


def resolve_actor_context(
	provider_type: str,
	external_sender_id: str | None = None,
	external_sender_username: str | None = None,
	requested_mode: str = "basic_user",
	channel_name: str | None = None,
	site_name: str | None = None,
) -> dict[str, Any]:
	site_name = validate_bridge_site(site_name)
	channel_doc = _get_access_channel(channel_name=channel_name, provider_type=provider_type, site_name=site_name)
	identity_link = get_identity_link(
		provider_type=provider_type,
		external_sender_id=external_sender_id,
		external_sender_username=external_sender_username,
		access_channel=channel_doc.name,
		site_name=site_name,
	)
	if not identity_link:
		return {
			"site_name": site_name,
			"identity_link": None,
			"pairing_required": True,
			"pairing": start_pairing(
				provider_type=provider_type,
				external_sender_id=external_sender_id,
				external_sender_username=external_sender_username,
				requested_mode=normalize_mode(requested_mode),
				channel_name=channel_doc.name,
				site_name=site_name,
			),
		}

	return {
		"site_name": site_name,
		"identity_link": build_identity_summary(identity_link),
		"pairing_required": False,
	}
