from __future__ import annotations

from typing import Any

import frappe
from frappe.utils.password import get_decrypted_password

from openclaw_integration.app_settings import get_runtime_defaults
from openclaw_integration.services.discovery import create_discovery_snapshot, get_latest_discovery_snapshot
from openclaw_integration.services.policies import summarize_mode_policies
from openclaw_integration.services.site_security import current_site, supports_site_binding


def _serialize_access_channel(channel_doc) -> dict[str, Any]:
	bot_token = get_decrypted_password(
		"Access Channel",
		channel_doc.name,
		fieldname="bot_token",
		raise_exception=False,
	)
	return {
		"name": channel_doc.name,
		"site_name": getattr(channel_doc, "site_name", None) or current_site(),
		"channel_name": channel_doc.channel_name,
		"provider_type": channel_doc.provider_type,
		"enabled": bool(channel_doc.enabled),
		"pairing_policy": channel_doc.pairing_policy,
		"dm_scope": channel_doc.dm_scope,
		"route_key": channel_doc.route_key,
		"bot_identifier": channel_doc.bot_identifier,
		"bot_token": bot_token,
		"provider_runtime_config": frappe.parse_json(channel_doc.provider_runtime_config or "{}"),
		"mode_policy_bundle": channel_doc.mode_policy_bundle,
		"sync_status": channel_doc.sync_status,
		"last_synced_on": channel_doc.last_synced_on,
		"last_sync_error": channel_doc.last_sync_error,
	}


def ensure_default_access_channels() -> None:
	defaults = [
		("Telegram Default", "telegram"),
		("Discord Default", "discord"),
		("Slack Default", "slack"),
		("WhatsApp Default", "whatsapp"),
	]
	for channel_name, provider_type in defaults:
		if frappe.db.exists("Access Channel", channel_name):
			continue
		doc = frappe.get_doc(
			{
				"doctype": "Access Channel",
				"channel_name": channel_name,
				"provider_type": provider_type,
				"enabled": 0,
				"pairing_policy": "pairing",
				"dm_scope": "per-channel-peer",
				"sync_status": "pending",
			}
		)
		if supports_site_binding("Access Channel"):
			doc.site_name = current_site()
		doc.insert(ignore_permissions=True)


def ensure_default_runtime_state() -> None:
	if frappe.db.exists("Runtime Sync State", "Primary OpenClaw Runtime"):
		return

	doc = frappe.get_doc(
		{
			"doctype": "Runtime Sync State",
			"runtime_name": "Primary OpenClaw Runtime",
			"runtime_type": "openclaw_gateway",
			"enabled": 1,
			"status": "degraded",
			"reverse_tunnel_target": "127.0.0.1:18005",
			"last_seen_frappe_url": get_runtime_defaults()["tunnel_frappe_url"],
		}
	)
	doc.insert(ignore_permissions=True)


def runtime_config_pull(runtime_id: str | None = None, runtime_host: str | None = None) -> dict[str, Any]:
	channels = [
		_serialize_access_channel(frappe.get_doc("Access Channel", channel_name))
		for channel_name in frappe.get_all("Access Channel", filters={"enabled": 1}, pluck="name")
	]
	discovery_snapshot = get_latest_discovery_snapshot()
	if not discovery_snapshot.get("name"):
		discovery_snapshot = {
			"name": create_discovery_snapshot(reason="runtime_config_pull").name,
			**get_latest_discovery_snapshot(),
		}

	return {
		"runtime": {
			"runtime_id": runtime_id,
			"runtime_host": runtime_host,
			**get_runtime_defaults(),
		},
		"channels": channels,
		"channel_enablement_map": {channel["provider_type"]: channel["enabled"] for channel in channels},
		"mode_policies": summarize_mode_policies(),
		"discovery_snapshot": discovery_snapshot,
	}


def runtime_heartbeat(
	runtime_id: str,
	runtime_host: str | None = None,
	status: str = "healthy",
	config_path: str | None = None,
) -> dict[str, Any]:
	runtime_name = runtime_id or "Primary OpenClaw Runtime"
	if frappe.db.exists("Runtime Sync State", runtime_name):
		doc = frappe.get_doc("Runtime Sync State", runtime_name)
	else:
		doc = frappe.new_doc("Runtime Sync State")
		doc.runtime_name = runtime_name
		doc.runtime_type = "openclaw_gateway"

	doc.enabled = 1
	doc.status = status
	doc.runtime_host = runtime_host
	doc.last_config_pull_on = frappe.utils.now_datetime()
	doc.last_heartbeat_on = frappe.utils.now_datetime()
	doc.last_seen_frappe_url = get_runtime_defaults()["tunnel_frappe_url"]
	doc.reverse_tunnel_target = "127.0.0.1:18005"
	doc.details_json = frappe.as_json({"config_path": config_path}, indent=2)
	doc.save(ignore_permissions=True)

	return {
		"name": doc.name,
		"status": doc.status,
		"last_heartbeat_on": doc.last_heartbeat_on,
		"runtime_host": doc.runtime_host,
	}


def expire_stale_pairing_sessions() -> None:
	expired_sessions = frappe.get_all(
		"Pairing Session",
		filters={"status": ("in", ["requested", "pending_authenticated"]), "expires_on": ("<", frappe.utils.now_datetime())},
		fields=["name"],
	)
	for session in expired_sessions:
		frappe.db.set_value("Pairing Session", session.name, "status", "expired", update_modified=False)
