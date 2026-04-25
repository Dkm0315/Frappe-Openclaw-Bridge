from __future__ import annotations

import json
import os
import socket
import sys
from pathlib import Path
from typing import Any


THIS_FILE = Path(__file__).resolve()
APP_ROOT = THIS_FILE.parents[2]
if str(APP_ROOT) not in sys.path:
	sys.path.insert(0, str(APP_ROOT))

from openclaw_integration.bot_runtime.config import RuntimeEnv
from openclaw_integration.bot_runtime.frappe_client import ControlPlaneError, FrappeControlPlaneClient


CONTROL_PLANE_CHANNEL_TYPE = os.getenv("OPENCLAW_TEST_CHANNEL_TYPE", "telegram")
CONTROL_PLANE_CHANNEL_ID = os.getenv("OPENCLAW_TEST_CHANNEL_ID", "Telegram Default")
CONTROL_PLANE_SITE_NAME = os.getenv("OPENCLAW_TEST_SITE_NAME", "")
CONTROL_PLANE_USERNAME = os.getenv("OPENCLAW_TEST_TELEGRAM_USERNAME", "").lstrip("@").lower()
DEFAULT_SESSION_KEY = os.getenv("OPENCLAW_TEST_SESSION_KEY", "telegram-live-test")
DEBUG_LOG_PATH = Path(
	os.getenv("OPENCLAW_MCP_DEBUG_LOG", os.path.expanduser("~/personal/openclaw_frappe_runtime/frappe_mcp_debug.log"))
).expanduser()


def _debug(event: str, **details: Any) -> None:
	try:
		DEBUG_LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
		payload = {"event": event, **details}
		with DEBUG_LOG_PATH.open("a", encoding="utf-8") as handle:
			handle.write(json.dumps(payload, default=str) + "\n")
	except OSError:
		pass


def _runtime_env() -> RuntimeEnv:
	config_path = Path(
		os.getenv("OPENCLAW_CONFIG_PATH", os.path.expanduser("~/.openclaw/openclaw.json"))
	).expanduser()
	config_path.parent.mkdir(parents=True, exist_ok=True)

	return RuntimeEnv(
		frappe_base_url=os.getenv("FRAPPE_BASE_URL", "http://127.0.0.1:18005").rstrip("/"),
		frappe_shared_secret=os.getenv("FRAPPE_SHARED_SECRET", ""),
		runtime_id=os.getenv("OPENCLAW_RUNTIME_ID", "Primary OpenClaw Runtime"),
		runtime_host=os.getenv("OPENCLAW_RUNTIME_HOST", socket.gethostname()),
		workspace=os.path.expanduser(os.getenv("OPENCLAW_WORKSPACE", "~/.openclaw/workspace")),
		config_path=config_path,
		gateway_port=int(os.getenv("OPENCLAW_GATEWAY_PORT", "18789")),
		gateway_token=os.getenv("OPENCLAW_GATEWAY_TOKEN", ""),
		default_model=os.getenv("OPENCLAW_DEFAULT_MODEL", "gpt-5.4-mini"),
		mcp_command=sys.executable,
		mcp_args=("-m", "openclaw_integration.bot_runtime.frappe_mcp_server"),
		mcp_cwd=str(APP_ROOT),
		hook_dirs=(),
		enable_frappe_agent_bundle=False,
		mcp_extra_env={},
	)


def _client() -> FrappeControlPlaneClient:
	return FrappeControlPlaneClient(_runtime_env())


def _call(method_name: str, payload: dict[str, Any]) -> dict[str, Any]:
	payload = dict(payload)
	_debug("control_plane_call_start", method=method_name, payload=payload)
	response = _client().call(method_name, payload)
	result = {
		"status": response.get("status"),
		"correlation_id": response.get("correlation_id"),
		"data": response.get("data") or {},
	}
	_debug("control_plane_call_complete", method=method_name, response=result)
	return result


def _control_plane_identity_payload(
	requested_mode: str,
	external_sender_id: str | None = None,
	external_sender_username: str | None = None,
	channel_name: str | None = None,
	site_name: str | None = None,
	provider_type: str | None = None,
) -> dict[str, Any]:
	channel_type = (provider_type or CONTROL_PLANE_CHANNEL_TYPE).strip().lower()
	resolved_channel_name = (channel_name or "").strip()
	if not resolved_channel_name or resolved_channel_name.strip().lower() == channel_type:
		resolved_channel_name = CONTROL_PLANE_CHANNEL_ID

	return {
		"channel_type": channel_type,
		"channel_id": resolved_channel_name,
		"external_sender_id": (external_sender_id or "").strip(),
		"external_sender_username": (external_sender_username or CONTROL_PLANE_USERNAME).strip(),
		"requested_mode": requested_mode,
		"site_name": (site_name or CONTROL_PLANE_SITE_NAME).strip(),
	}


def _parse_json_blob(value: Any) -> Any:
	if not isinstance(value, str):
		return value

	value = value.strip()
	if not value:
		return value

	try:
		return json.loads(value)
	except json.JSONDecodeError:
		return value


def _parsed_discovery_payload(data: dict[str, Any]) -> dict[str, Any]:
	parsed = dict(data)
	for key in ("summary", "snapshot_json", "installed_apps_json"):
		if key in parsed:
			parsed[key] = _parse_json_blob(parsed[key])
	return parsed


def build_server():
	try:
		from mcp.server.fastmcp import FastMCP
	except ImportError as exc:
		raise SystemExit(
			"The Python `mcp` package is required to run the Frappe MCP bridge. "
			"Install it in the runtime environment before starting this server."
		) from exc

	server = FastMCP("frappe-control-plane")

	@server.tool()
	def frappe_actor_context(
		requested_mode: str = "basic_user",
		external_sender_id: str | None = None,
		external_sender_username: str | None = None,
		channel_name: str | None = None,
		site_name: str | None = None,
		provider_type: str | None = None,
	) -> dict[str, Any]:
		"""Resolve the paired Frappe identity and mode eligibility for the current sender."""
		_debug(
			"tool_start",
			tool="frappe_actor_context",
			requested_mode=requested_mode,
			external_sender_id=external_sender_id,
			external_sender_username=external_sender_username,
			channel_name=channel_name,
			site_name=site_name,
			provider_type=provider_type,
		)
		identity_payload = _control_plane_identity_payload(
			requested_mode,
			external_sender_id=external_sender_id,
			external_sender_username=external_sender_username,
			channel_name=channel_name,
			site_name=site_name,
			provider_type=provider_type,
		)
		response = _call("resolve_actor_context", identity_payload)
		result = {
			"channel_type": identity_payload["channel_type"],
			"channel_id": identity_payload["channel_id"],
			"external_sender_id": identity_payload["external_sender_id"],
			"external_sender_username": identity_payload["external_sender_username"],
			"requested_mode": requested_mode,
			"site_name": identity_payload["site_name"],
			**response,
		}
		_debug("tool_complete", tool="frappe_actor_context", result=result)
		return result

	@server.tool()
	def frappe_operating_context(
		requested_mode: str = "basic_user",
		refresh_discovery: bool = False,
		sop_profile: str | None = None,
		mode_policy_bundle: str | None = None,
		limit: int = 20,
		external_sender_id: str | None = None,
		external_sender_username: str | None = None,
		channel_name: str | None = None,
		site_name: str | None = None,
		provider_type: str | None = None,
	) -> dict[str, Any]:
		"""Fetch live discovery metadata plus approved SOP context from Frappe for grounding."""
		_debug(
			"tool_start",
			tool="frappe_operating_context",
			requested_mode=requested_mode,
			refresh_discovery=refresh_discovery,
			sop_profile=sop_profile,
			mode_policy_bundle=mode_policy_bundle,
			limit=limit,
			external_sender_id=external_sender_id,
			external_sender_username=external_sender_username,
			channel_name=channel_name,
			site_name=site_name,
			provider_type=provider_type,
		)
		identity_payload = _control_plane_identity_payload(
			requested_mode,
			external_sender_id=external_sender_id,
			external_sender_username=external_sender_username,
			channel_name=channel_name,
			site_name=site_name,
			provider_type=provider_type,
		)
		discovery_response = _call(
			"get_discovery_snapshot",
			{
				**identity_payload,
				"refresh": 1 if refresh_discovery else 0,
			},
		)
		sop_response = _call(
			"get_sop_context",
			{
				"sop_profile": sop_profile,
				"mode_policy_bundle": mode_policy_bundle,
				"limit": limit,
			},
		)
		result = {
			"discovery": {
				"status": discovery_response["status"],
				"data": _parsed_discovery_payload(discovery_response["data"]),
			},
			"sop": sop_response,
		}
		_debug("tool_complete", tool="frappe_operating_context", result=result)
		return result

	@server.tool()
	def frappe_run_action(
		requested_mode: str,
		action_name: str,
		action_args: dict[str, Any],
		artifact_type: str | None = None,
		session_key: str = DEFAULT_SESSION_KEY,
		auto_apply_low_risk: bool = True,
		external_sender_id: str | None = None,
		external_sender_username: str | None = None,
		channel_name: str | None = None,
		site_name: str | None = None,
		provider_type: str | None = None,
	) -> dict[str, Any]:
		"""Submit a governed Frappe action request and optionally auto-apply low-risk actions."""
		_debug(
			"tool_start",
			tool="frappe_run_action",
			requested_mode=requested_mode,
			action_name=action_name,
			artifact_type=artifact_type,
			session_key=session_key,
			auto_apply_low_risk=auto_apply_low_risk,
			external_sender_id=external_sender_id,
			external_sender_username=external_sender_username,
			channel_name=channel_name,
			site_name=site_name,
			provider_type=provider_type,
		)
		identity_payload = _control_plane_identity_payload(
			requested_mode,
			external_sender_id=external_sender_id,
			external_sender_username=external_sender_username,
			channel_name=channel_name,
			site_name=site_name,
			provider_type=provider_type,
		)
		submit_response = _call(
			"submit_action_request",
			{
				**identity_payload,
				"session_key": session_key,
				"action_name": action_name,
				"action_args": action_args,
				"artifact_type": artifact_type,
			},
		)
		result = {
			"submit": submit_response,
			"auto_applied": False,
		}

		if submit_response["status"] != "allowed_preview" or not auto_apply_low_risk:
			_debug("tool_complete", tool="frappe_run_action", result=result)
			return result

		proposal_id = submit_response["data"].get("proposal_id")
		apply_response = _call(
			"apply_approved_action",
			{
				**identity_payload,
				"session_key": session_key,
				"proposal_id": proposal_id,
			},
		)
		result["auto_applied"] = True
		result["apply"] = apply_response
		_debug("tool_complete", tool="frappe_run_action", result=result)
		return result

	@server.tool()
	def frappe_confirm_proposal(
		proposal_id: str,
		approval_notes: str | None = None,
		external_sender_id: str | None = None,
		external_sender_username: str | None = None,
		channel_name: str | None = None,
		site_name: str | None = None,
		provider_type: str | None = None,
	) -> dict[str, Any]:
		"""Confirm a previously created Action Proposal for the current sender identity."""
		_debug(
			"tool_start",
			tool="frappe_confirm_proposal",
			proposal_id=proposal_id,
			external_sender_id=external_sender_id,
			external_sender_username=external_sender_username,
			channel_name=channel_name,
			site_name=site_name,
			provider_type=provider_type,
		)
		identity_payload = _control_plane_identity_payload(
			"basic_user",
			external_sender_id=external_sender_id,
			external_sender_username=external_sender_username,
			channel_name=channel_name,
			site_name=site_name,
			provider_type=provider_type,
		)
		result = _call(
			"confirm_action",
			{
				"channel_type": identity_payload["channel_type"],
				"channel_id": identity_payload["channel_id"],
				"external_sender_id": identity_payload["external_sender_id"],
				"external_sender_username": identity_payload["external_sender_username"],
				"site_name": identity_payload["site_name"],
				"proposal_id": proposal_id,
				"approval_notes": approval_notes,
			},
		)
		_debug("tool_complete", tool="frappe_confirm_proposal", result=result)
		return result

	return server


def main() -> int:
	try:
		_debug("server_start")
		server = build_server()
		server.run(transport="stdio")
		return 0
	except ControlPlaneError as exc:
		_debug("server_control_plane_error", error=str(exc))
		print(f"Control-plane error: {exc}", file=sys.stderr)
		return 1
	except Exception as exc:  # pragma: no cover - operational guardrail
		_debug("server_unhandled_error", error=repr(exc))
		raise


if __name__ == "__main__":
	raise SystemExit(main())
