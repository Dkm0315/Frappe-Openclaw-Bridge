from __future__ import annotations

from typing import Any

import frappe

from openclaw_integration.constants import PROVIDER_TYPES
from openclaw_integration.services.policies import normalize_mode, to_storage_mode
from openclaw_integration.services.site_security import current_site, supports_site_binding, validate_bridge_site


def normalize_provider_type(value: str | None) -> str:
	provider_type = (value or "").strip().lower()
	if provider_type not in PROVIDER_TYPES:
		raise frappe.ValidationError(f"Unsupported provider type: {value}")
	return provider_type


def normalize_sender_username(provider_type: str, value: str | None) -> str:
	username = (value or "").strip()
	if provider_type == "telegram":
		username = username.lstrip("@")
	return username.lower()


def get_identity_link(
	provider_type: str,
	external_sender_id: str | None = None,
	external_sender_username: str | None = None,
	access_channel: str | None = None,
	site_name: str | None = None,
) -> frappe.model.document.Document | None:
	site_name = validate_bridge_site(site_name)
	provider_type = normalize_provider_type(provider_type)
	filters: dict[str, Any] = {
		"provider_type": provider_type,
		"status": "active",
	}
	if supports_site_binding("Identity Link"):
		filters["site_name"] = site_name
	if access_channel:
		filters["access_channel"] = access_channel

	or_filters = []
	if external_sender_id:
		or_filters.append({"external_sender_id": str(external_sender_id).strip()})
	if external_sender_username:
		or_filters.append(
			{"external_sender_username": normalize_sender_username(provider_type, external_sender_username)}
		)

	if not or_filters:
		return None

	identity_names = frappe.get_all(
		"Identity Link",
		filters=filters,
		or_filters=or_filters,
		pluck="name",
		limit=1,
	)
	if not identity_names:
		return None

	return frappe.get_doc("Identity Link", identity_names[0])


def upsert_identity_link(
	access_channel: str,
	provider_type: str,
	frappe_user: str,
	external_sender_id: str | None = None,
	external_sender_username: str | None = None,
	default_mode: str = "normal_user",
	paired_via_session: str | None = None,
	oauth_access_token: str | None = None,
	oauth_token_expires_on: str | None = None,
	metadata_json: dict | None = None,
	site_name: str | None = None,
) -> frappe.model.document.Document:
	site_name = validate_bridge_site(site_name)
	provider_type = normalize_provider_type(provider_type)
	default_mode = normalize_mode(default_mode)
	identity_link = get_identity_link(
		provider_type=provider_type,
		external_sender_id=external_sender_id,
		external_sender_username=external_sender_username,
		access_channel=access_channel,
		site_name=site_name,
	)
	if not identity_link:
		identity_link = frappe.new_doc("Identity Link")

	if supports_site_binding("Identity Link"):
		identity_link.site_name = site_name
	identity_link.access_channel = access_channel
	identity_link.provider_type = provider_type
	identity_link.external_sender_id = (external_sender_id or "").strip()
	identity_link.external_sender_username = normalize_sender_username(
		provider_type, external_sender_username
	)
	identity_link.frappe_user = frappe_user
	identity_link.status = "active"
	identity_link.default_mode = to_storage_mode(default_mode)
	identity_link.paired_via_session = paired_via_session
	identity_link.oauth_token_expires_on = oauth_token_expires_on
	identity_link.last_authenticated_on = frappe.utils.now_datetime()
	identity_link.metadata_json = frappe.as_json(metadata_json or {}, indent=2)
	identity_link.save(ignore_permissions=True)

	if oauth_access_token:
		identity_link.db_set("oauth_access_token", oauth_access_token, update_modified=False)

	return identity_link


def build_identity_summary(identity_link) -> dict[str, Any]:
	return {
		"name": identity_link.name,
		"site_name": getattr(identity_link, "site_name", None) or current_site(),
		"access_channel": identity_link.access_channel,
		"provider_type": identity_link.provider_type,
		"frappe_user": identity_link.frappe_user,
		"default_mode": normalize_mode(identity_link.default_mode),
		"status": identity_link.status,
		"external_sender_id": identity_link.external_sender_id,
		"external_sender_username": identity_link.external_sender_username,
		"last_authenticated_on": identity_link.last_authenticated_on,
	}
