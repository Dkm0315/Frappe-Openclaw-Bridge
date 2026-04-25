from __future__ import annotations

import io
import json
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch

from openclaw_integration.bot_runtime.config import RuntimeEnv
from openclaw_integration.bot_runtime.sync import main, render_openclaw_config


class TestBotRuntimeSync(TestCase):
	def test_render_openclaw_config_uses_current_openclaw_shape(self):
		env = RuntimeEnv(
			frappe_base_url="http://127.0.0.1:18005",
			frappe_shared_secret="secret",
			runtime_id="Primary OpenClaw Runtime",
			runtime_host="test-host",
			workspace="/tmp/openclaw-workspace",
			config_path=Path("/tmp/openclaw.json"),
			gateway_port=18789,
			gateway_token="",
			default_model="gpt-5.4-mini",
			mcp_command="/usr/bin/python3",
			mcp_args=("-m", "openclaw_integration.bot_runtime.frappe_mcp_server"),
			mcp_cwd="/tmp/openclaw-bridge",
			hook_dirs=("/tmp/openclaw-hooks",),
			enable_frappe_agent_bundle=True,
			mcp_extra_env={"PYTHONPATH": "/tmp/openclaw-bridge"},
		)
		runtime_payload = {
			"runtime": {
				"site_name": "site1.local",
				"public_frappe_url": "http://127.0.0.1:8005",
				"dm_scope": "per-channel-peer",
				"default_model": "gpt-5.4-mini",
			},
			"channels": [
				{
					"name": "Telegram Default",
					"provider_type": "telegram",
					"enabled": 1,
					"pairing_policy": "pairing",
					"bot_token": "masked-token",
					"provider_runtime_config": {},
				}
			],
		}

		config = render_openclaw_config(runtime_payload, env)

		self.assertEqual(config["tools"]["profile"], "messaging")
		self.assertIn("sessions_history", config["tools"]["deny"])
		self.assertIn("subagents", config["tools"]["deny"])
		self.assertEqual(config["channels"]["telegram"]["streaming"], "off")
		self.assertEqual(config["agents"]["defaults"]["model"]["primary"], "openai/gpt-5.4-mini")
		self.assertEqual(config["channels"]["telegram"]["botToken"], "masked-token")
		self.assertEqual(config["channels"]["telegram"]["dmPolicy"], "pairing")
		self.assertEqual(
			config["mcp"]["servers"]["frappe"]["command"],
			"/usr/bin/python3",
		)
		self.assertEqual(
			config["mcp"]["servers"]["frappe"]["cwd"],
			"/tmp/openclaw-bridge",
		)
		self.assertEqual(
			config["mcp"]["servers"]["frappe"]["env"]["OPENCLAW_TEST_SITE_NAME"],
			"site1.local",
		)
		self.assertNotIn("PYTHONPATH", config["mcp"]["servers"]["frappe"]["env"])
		self.assertTrue(config["plugins"]["entries"]["openclaw-erpnext-bridge"]["enabled"])
		self.assertEqual(
			config["plugins"]["entries"]["openclaw-erpnext-bridge"]["config"]["frappeBaseUrl"],
			"http://127.0.0.1:8005",
		)
		self.assertEqual(config["hooks"]["internal"]["load"]["extraDirs"], ["/tmp/openclaw-hooks"])
		self.assertEqual(
			config["hooks"]["internal"]["entries"]["frappe-bridge-session-context"]["env"]["FRAPPE_OPENCLAW_CHANNEL_NAME"],
			"Telegram Default",
		)

	def test_render_channel_config_overwrites_rotated_telegram_token(self):
		env = RuntimeEnv(
			frappe_base_url="http://127.0.0.1:18005",
			frappe_shared_secret="secret",
			runtime_id="Primary OpenClaw Runtime",
			runtime_host="test-host",
			workspace="/tmp/openclaw-workspace",
			config_path=Path("/tmp/openclaw.json"),
			gateway_port=18789,
			gateway_token="",
			default_model="gpt-5.4-mini",
			mcp_command="/usr/bin/python3",
			mcp_args=("-m", "openclaw_integration.bot_runtime.frappe_mcp_server"),
			mcp_cwd="/tmp/openclaw-bridge",
			hook_dirs=(),
			enable_frappe_agent_bundle=False,
			mcp_extra_env={},
		)
		runtime_payload = {
			"runtime": {"site_name": "site1.local"},
			"channels": [
				{
					"name": "Telegram Default",
					"provider_type": "telegram",
					"enabled": 1,
					"pairing_policy": "pairing",
					"bot_token": "new-token",
					"provider_runtime_config": {"botToken": "old-token"},
				}
			],
		}

		config = render_openclaw_config(runtime_payload, env)

		self.assertEqual(config["channels"]["telegram"]["botToken"], "new-token")
		self.assertTrue(config["plugins"]["entries"]["openclaw-erpnext-bridge"]["enabled"])
		self.assertNotIn("frappe-agent", config["plugins"]["entries"])

	def test_main_prints_sync_result(self):
		with patch(
			"openclaw_integration.bot_runtime.sync.sync_once",
			return_value={"gateway_config": {"channels": {"telegram": {"botToken": "masked-token"}}}},
		):
			with patch("sys.stdout", new_callable=io.StringIO) as stdout:
				exit_code = main()

		self.assertEqual(exit_code, 0)
		self.assertEqual(
			json.loads(stdout.getvalue()),
			{"gateway_config": {"channels": {"telegram": {"botToken": "masked-token"}}}},
		)
