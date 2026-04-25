from __future__ import annotations

import json
from typing import Any

from openclaw_integration.bot_runtime.config import RuntimeEnv, load_runtime_env
from openclaw_integration.bot_runtime.frappe_client import ControlPlaneError, FrappeControlPlaneClient


def _merge_dict(base: dict[str, Any], overlay: dict[str, Any]) -> dict[str, Any]:
	result = dict(base)
	for key, value in overlay.items():
		if isinstance(value, dict) and isinstance(result.get(key), dict):
			result[key] = _merge_dict(result[key], value)
		else:
			result[key] = value
	return result


def _normalize_model_ref(model: str | None) -> str:
	model_ref = (model or "").strip()
	if not model_ref:
		return "openai/gpt-5.4-mini"
	if "/" in model_ref:
		return model_ref
	return f"openai/{model_ref}"


def _render_tools_config() -> dict[str, Any]:
	return {
		"profile": "messaging",
		"deny": [
			"sessions_list",
			"sessions_history",
			"sessions_send",
			"sessions_spawn",
			"sessions_yield",
			"subagents",
		],
	}


def _render_channel_config(channel: dict[str, Any]) -> tuple[str, dict[str, Any]]:
	provider = channel["provider_type"]
	config = dict(channel.get("provider_runtime_config") or {})
	config["enabled"] = bool(channel.get("enabled"))
	config.setdefault("dmPolicy", channel.get("pairing_policy") or "pairing")

	if provider == "telegram" and channel.get("bot_token"):
		config["botToken"] = channel["bot_token"]
		config.setdefault("streaming", "off")

	return provider, config


def _render_hook_config(runtime_payload: dict[str, Any], env: RuntimeEnv) -> dict[str, Any] | None:
	if not env.hook_dirs:
		return None

	runtime = runtime_payload.get("runtime") or {}
	channels = runtime_payload.get("channels") or []
	primary_channel = next((channel for channel in channels if channel.get("enabled")), None) or {}
	channel_provider = (primary_channel.get("provider_type") or "telegram").strip().lower()
	channel_name = (
		primary_channel.get("name")
		or primary_channel.get("channel_name")
		or f"{channel_provider.title()} Default"
	)

	return {
		"internal": {
			"load": {
				"extraDirs": list(env.hook_dirs),
			},
			"entries": {
				"frappe-bridge-session-context": {
					"enabled": True,
					"env": {
						"FRAPPE_OPENCLAW_PROVIDER": channel_provider,
						"FRAPPE_OPENCLAW_SITE_NAME": runtime.get("site_name") or "",
						"FRAPPE_OPENCLAW_CHANNEL_NAME": channel_name,
					},
				},
			},
		},
	}


def _render_mcp_config(runtime_payload: dict[str, Any], env: RuntimeEnv) -> dict[str, Any]:
	runtime = runtime_payload.get("runtime") or {}
	channels = runtime_payload.get("channels") or []
	primary_channel = next((channel for channel in channels if channel.get("enabled")), None) or {}

	channel_provider = (primary_channel.get("provider_type") or "telegram").strip().lower()
	channel_name = (
		primary_channel.get("name")
		or primary_channel.get("channel_name")
		or f"{channel_provider.title()} Default"
	)
	public_frappe_url = (runtime.get("public_frappe_url") or env.frappe_base_url).rstrip("/")
	server_env = {
		"FRAPPE_BASE_URL": public_frappe_url,
		"FRAPPE_SHARED_SECRET": env.frappe_shared_secret,
		"OPENCLAW_RUNTIME_ID": runtime.get("runtime_id") or env.runtime_id,
		"OPENCLAW_RUNTIME_HOST": runtime.get("runtime_host") or env.runtime_host,
		"OPENCLAW_WORKSPACE": env.workspace,
		"OPENCLAW_DEFAULT_MODEL": runtime.get("default_model") or env.default_model,
		"OPENCLAW_TEST_CHANNEL_TYPE": channel_provider,
		"OPENCLAW_TEST_CHANNEL_ID": channel_name,
		"OPENCLAW_TEST_SITE_NAME": runtime.get("site_name") or "",
	}
	server_env.update(
		{
			key: value
			for key, value in env.mcp_extra_env.items()
			if key.strip().upper() != "PYTHONPATH"
		}
	)

	return {
		"servers": {
			"frappe": {
				"command": env.mcp_command,
				"args": list(env.mcp_args),
				"cwd": env.mcp_cwd,
				"env": server_env,
			}
		}
	}


def _render_plugin_config(runtime_payload: dict[str, Any], env: RuntimeEnv) -> dict[str, Any]:
	runtime = runtime_payload.get("runtime") or {}
	channels = runtime_payload.get("channels") or []
	primary_channel = next((channel for channel in channels if channel.get("enabled")), None) or {}
	return {
		"entries": {
			"openclaw-erpnext-bridge": {
				"enabled": True,
				"config": {
					"frappeBaseUrl": (runtime.get("public_frappe_url") or env.frappe_base_url).rstrip("/"),
					"sharedSecret": env.frappe_shared_secret,
					"siteName": runtime.get("site_name") or "",
					"defaultMode": "basic_user",
					"defaultChannelType": (primary_channel.get("provider_type") or "telegram").strip().lower(),
					"defaultAccessChannel": primary_channel.get("name") or primary_channel.get("channel_name") or "Telegram Default",
				},
			},
		}
	}


def render_openclaw_config(runtime_payload: dict[str, Any], env: RuntimeEnv) -> dict[str, Any]:
	runtime = runtime_payload.get("runtime") or {}
	model_ref = _normalize_model_ref(runtime.get("default_model") or env.default_model)
	config: dict[str, Any] = {
		"gateway": {
			"mode": "local",
			"bind": "loopback",
			"port": env.gateway_port,
		},
		"session": {
			"dmScope": runtime.get("dm_scope", "per-channel-peer"),
		},
		"tools": _render_tools_config(),
		"mcp": _render_mcp_config(runtime_payload, env),
		"agents": {
			"defaults": {
				"workspace": env.workspace,
				"model": {
					"primary": model_ref,
				},
			},
			},
			"channels": {},
			"plugins": _render_plugin_config(runtime_payload, env),
		}

	if env.gateway_token:
		config["gateway"]["auth"] = {"mode": "token", "token": env.gateway_token}

	for channel in runtime_payload.get("channels") or []:
			provider, provider_config = _render_channel_config(channel)
			current_config = config["channels"].get(provider, {})
			config["channels"][provider] = _merge_dict(current_config, provider_config)

	hook_config = _render_hook_config(runtime_payload, env)
	if hook_config:
		config["hooks"] = hook_config

	return config


def _load_existing_config(env: RuntimeEnv) -> dict[str, Any]:
	if not env.config_path.exists():
		return {}

	try:
		return json.loads(env.config_path.read_text(encoding="utf-8"))
	except json.JSONDecodeError:
		# If the current file is malformed, prefer regenerating a working config snapshot.
		return {}


def sync_once(env: RuntimeEnv | None = None) -> dict[str, Any]:
	env = env or load_runtime_env()
	client = FrappeControlPlaneClient(env)
	runtime_response = client.call(
		"runtime_config_pull",
		{
			"runtime_id": env.runtime_id,
			"runtime_host": env.runtime_host,
		},
	)
	runtime_payload = runtime_response.get("data") or {}
	managed_config = render_openclaw_config(runtime_payload, env)
	config = _merge_dict(_load_existing_config(env), managed_config)
	env.config_path.write_text(json.dumps(config, indent=2), encoding="utf-8")
	heartbeat = client.call(
		"runtime_heartbeat",
		{
			"runtime_id": env.runtime_id,
			"runtime_host": env.runtime_host,
			"status": "healthy",
			"config_path": str(env.config_path),
		},
	)
	return {
		"config_path": str(env.config_path),
		"gateway_config": config,
		"runtime_response": runtime_response,
		"heartbeat": heartbeat,
	}


def main() -> int:
	try:
		result = sync_once()
	except ControlPlaneError as exc:
		print(f"Control-plane sync failed: {exc}")
		return 1

	print(json.dumps(result, indent=2))
	return 0


if __name__ == "__main__":
	raise SystemExit(main())
