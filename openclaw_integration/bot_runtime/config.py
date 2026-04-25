from __future__ import annotations

import os
import shlex
import socket
import sys
from dataclasses import dataclass
from pathlib import Path
import json


@dataclass
class RuntimeEnv:
	frappe_base_url: str
	frappe_shared_secret: str
	runtime_id: str
	runtime_host: str
	workspace: str
	config_path: Path
	gateway_port: int
	gateway_token: str
	default_model: str
	mcp_command: str
	mcp_args: tuple[str, ...]
	mcp_cwd: str
	hook_dirs: tuple[str, ...]
	enable_frappe_agent_bundle: bool
	mcp_extra_env: dict[str, str]


def load_runtime_env() -> RuntimeEnv:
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
		mcp_command=os.getenv("OPENCLAW_MCP_COMMAND", sys.executable),
		mcp_args=tuple(
			shlex.split(
				os.getenv("OPENCLAW_MCP_ARGS", "-m openclaw_integration.bot_runtime.frappe_mcp_server")
			)
		),
		mcp_cwd=os.getenv(
			"OPENCLAW_MCP_CWD",
			str(Path(__file__).resolve().parents[2]),
		),
		hook_dirs=tuple(
			path
			for path in os.getenv("OPENCLAW_HOOK_DIRS", "").split(os.pathsep)
			if path.strip()
		),
		enable_frappe_agent_bundle=os.getenv("OPENCLAW_ENABLE_FRAPPE_AGENT", "0").strip().lower()
		not in {"0", "false", "no"},
		mcp_extra_env={
			str(key): str(value)
			for key, value in (json.loads(os.getenv("OPENCLAW_MCP_EXTRA_ENV_JSON", "{}")) or {}).items()
		},
	)
