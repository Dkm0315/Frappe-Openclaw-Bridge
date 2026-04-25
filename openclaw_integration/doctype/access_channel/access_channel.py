from __future__ import annotations

import json
from pathlib import Path

import frappe
from frappe.model.document import Document
from frappe.utils.password import get_decrypted_password

from openclaw_integration.app_settings import get_runtime_defaults, get_shared_secret
from openclaw_integration.bot_runtime.config import RuntimeEnv
from openclaw_integration.bot_runtime.sync import render_openclaw_config
from openclaw_integration.constants import DEFAULT_DM_SCOPE, DEFAULT_PAIRING_POLICY, PROVIDER_TYPES
from openclaw_integration.services.site_security import current_site
from openclaw_integration.services.runtime import runtime_config_pull


class AccessChannel(Document):
	def validate(self):
		self.site_name = (self.site_name or "").strip() or current_site()
		self.provider_type = (self.provider_type or "").strip().lower()
		if self.provider_type not in PROVIDER_TYPES:
			frappe.throw(f"Unsupported provider type: {self.provider_type}")

		self.channel_name = (self.channel_name or "").strip()
		self.dm_scope = (self.dm_scope or DEFAULT_DM_SCOPE).strip().lower()
		self.pairing_policy = (self.pairing_policy or DEFAULT_PAIRING_POLICY).strip().lower()
		self.sync_status = (self.sync_status or "pending").strip().lower()
		if not self.route_key:
			self.route_key = self.channel_name.lower().replace(" ", "-")


def _build_runtime_env() -> RuntimeEnv:
	defaults = get_runtime_defaults()
	shared_secret = get_shared_secret() or "SET_OPENCLAW_SHARED_SECRET"
	return RuntimeEnv(
		frappe_base_url=defaults["public_frappe_url"],
		frappe_shared_secret=shared_secret,
		runtime_id="Frappe OpenClaw Bridge Runtime",
		runtime_host="openclaw-host",
		workspace="~/.openclaw/workspace",
		config_path=Path("~/.openclaw/openclaw.json").expanduser(),
		gateway_port=18789,
		gateway_token="",
		default_model=defaults["default_model"],
		mcp_command="/path/to/python3",
		mcp_args=("-m", "openclaw_integration.bot_runtime.frappe_mcp_server"),
		mcp_cwd="/path/to/openclaw_integration",
		hook_dirs=("/path/to/frappe-openclaw-bridge-plugin/hooks",),
		enable_frappe_agent_bundle=False,
		mcp_extra_env={},
	)


def _build_runtime_payload(channel_name: str) -> dict:
	payload = runtime_config_pull(runtime_id="Frappe OpenClaw Bridge Runtime", runtime_host="openclaw-host")
	payload["channels"] = [channel for channel in payload.get("channels", []) if channel.get("name") == channel_name]
	return payload


@frappe.whitelist()
def get_openclaw_connection_bundle(name: str) -> dict:
	frappe.only_for("System Manager")
	channel_doc = frappe.get_doc("Access Channel", name)
	channel_doc.check_permission("read")

	runtime_env = _build_runtime_env()
	runtime_payload = _build_runtime_payload(channel_doc.name)
	config = render_openclaw_config(runtime_payload, runtime_env)

	config["plugins"]["entries"].pop("frappe-agent", None)
	config.setdefault("channels", {}).setdefault(channel_doc.provider_type, {})
	if channel_doc.provider_type == "telegram":
		config["channels"]["telegram"]["streaming"] = "off"

	missing = []
	if not get_shared_secret():
		missing.append("Set openclaw_shared_secret in the site config before using this profile.")
	if not get_decrypted_password("Access Channel", channel_doc.name, fieldname="bot_token", raise_exception=False):
		missing.append("Set the bot token on this Access Channel before enabling it.")

	setup_steps = [
		"1. Install the native Frappe OpenClaw Bridge plugin on the OpenClaw host.",
		"2. Save this JSON into the target OpenClaw profile config.",
		"3. Set the plugin shared secret to match openclaw_shared_secret in this Frappe site config.",
		"4. Keep channel IDs site-bound so Telegram or Discord sender IDs resolve against this site only.",
		"5. Restart the OpenClaw gateway after saving the config.",
	]

	return {
		"channel_name": channel_doc.name,
		"provider_type": channel_doc.provider_type,
		"site_name": getattr(channel_doc, "site_name", None) or current_site(),
		"secure_defaults": {
			"tools_profile": config.get("tools", {}).get("profile"),
			"telegram_streaming": config.get("channels", {}).get("telegram", {}).get("streaming"),
			"openclaw_erpnext_bridge_enabled": config.get("plugins", {})
			.get("entries", {})
			.get("openclaw-erpnext-bridge", {})
			.get("enabled"),
		},
		"missing_requirements": missing,
		"setup_steps": setup_steps,
		"config_json": json.dumps(config, indent=2),
	}
