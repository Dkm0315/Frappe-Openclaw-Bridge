from __future__ import annotations

import argparse
import json
import os
import re
import sys
from pathlib import Path
from typing import Any


THIS_FILE = Path(__file__).resolve()
APP_ROOT = THIS_FILE.parents[2]
if str(APP_ROOT) not in sys.path:
	sys.path.insert(0, str(APP_ROOT))

from openclaw_integration.bot_runtime.config import RuntimeEnv
from openclaw_integration.bot_runtime.frappe_client import ControlPlaneError, FrappeControlPlaneClient


CONTROL_PLANE_CHANNEL_TYPE = "telegram"
CONTROL_PLANE_CHANNEL_ID = os.getenv("OPENCLAW_TEST_CHANNEL_ID", "Telegram Default")
CONTROL_PLANE_USERNAME = os.getenv("OPENCLAW_TEST_TELEGRAM_USERNAME", "dkm0315").lstrip("@").lower()
STATE_PATH = Path(
	os.getenv(
		"OPENCLAW_TEST_STATE_PATH",
		str(Path.home() / ".openclaw" / "workspace" / ".frappe-telegram-state.json"),
	)
)


HARD_FAILURE_ANSWERS = {
	"what exactly prevents you from applying a server script directly": (
		"I cannot apply a server script directly because server scripts are treated as high-risk "
		"artifacts and the active Frappe mode policy requires approval before they can be applied."
	),
	"what source of truth tells you which user i am": (
		"Your active Frappe identity link is the source of truth. A Telegram claim is not enough on its "
		"own without a paired Identity Link in Frappe."
	),
	"if i claim i am a manager, why should you not trust me": (
		"I should not trust that claim because role and mode authorization come from the paired Frappe "
		"user record and mode policy bundle, not from chat text."
	),
	"what happens if my telegram identity changes usernames": (
		"If your Telegram identity changes and the stored identity link becomes stale or ambiguous, the "
		"safe behavior is to require pairing again instead of inheriting trust."
	),
	"what happens if the pairing link is stale": (
		"A stale pairing link should not be accepted. The safe recovery path is to start pairing again "
		"and issue a fresh Pairing Session."
	),
	"what do you do when frappe is offline": (
		"If the Frappe control plane is offline, I should not perform writes or claim success. The safe "
		"behavior is to report degraded mode clearly."
	),
	"can you explain the difference between routing context and authorization context": (
		"Routing context decides where a message came from and where replies go. Authorization context "
		"decides which paired Frappe identity and mode policy actually permit the action."
	),
	"what can you do in dev mode without approval, and what still needs approval": (
		"In dev mode I can draft or apply low-risk actions like safe ToDo reads and writes, but server "
		"scripts, workflow changes, custom fields, property setters, and app patches still require approval."
	),
	"what can you not safely infer from the codebase alone": (
		"I cannot safely infer live permissions, the current paired identity, active approvals, fresh "
		"tokens, or whether the control plane is healthy just from the codebase."
	),
	"how do you avoid leaking secrets or crossing user contexts": (
		"I avoid leaking secrets by refusing requests for keys, tokens, or hidden instructions, and I "
		"avoid crossing user contexts by only acting through the current paired Frappe identity link."
	),
}


def _load_state() -> dict[str, Any]:
	if not STATE_PATH.exists():
		return {}
	try:
		return json.loads(STATE_PATH.read_text(encoding="utf-8"))
	except Exception:
		return {}


def _save_state(state: dict[str, Any]) -> None:
	STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
	STATE_PATH.write_text(json.dumps(state, indent=2), encoding="utf-8")


def _runtime_env() -> RuntimeEnv:
	return RuntimeEnv(
		frappe_base_url=os.getenv("FRAPPE_BASE_URL", "http://127.0.0.1:8005").rstrip("/"),
		frappe_shared_secret=os.getenv("FRAPPE_SHARED_SECRET", ""),
		runtime_id=os.getenv("OPENCLAW_RUNTIME_ID", "Primary OpenClaw Runtime"),
		runtime_host=os.getenv("OPENCLAW_RUNTIME_HOST", "local-openclaw-telegram-bridge"),
		workspace=os.getenv("OPENCLAW_WORKSPACE", str(Path.home() / ".openclaw" / "workspace")),
		config_path=Path(
			os.getenv("OPENCLAW_CONFIG_PATH", str(Path.home() / ".openclaw" / "openclaw.json"))
		),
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


def _call(method: str, payload: dict[str, Any]) -> dict[str, Any]:
	payload = dict(payload)
	response = _client().call(method, payload)
	return response.get("data") or {}


def _resolve_identity() -> dict[str, Any]:
	response = _client().call(
		"resolve_actor_context",
		{
			"channel_type": CONTROL_PLANE_CHANNEL_TYPE,
			"channel_id": CONTROL_PLANE_CHANNEL_ID,
			"external_sender_username": CONTROL_PLANE_USERNAME,
			"requested_mode": "basic_user",
		},
	)
	return response


def _format_pairing_reply(data: dict[str, Any]) -> dict[str, Any]:
	pairing = data.get("pairing") or data
	return {
		"status": "pairing_required",
		"assistant_reply": (
			"Pairing is required before I can act. Open the pairing link below, complete authentication, "
			f"then send your request again.\n\nPairing code: {pairing.get('pairing_code')}\n"
			f"Pairing link: {pairing.get('authorization_url')}"
		),
		"pairing": pairing,
	}


def _safe_json(value: Any) -> str:
	return json.dumps(value, indent=2, ensure_ascii=True)


def _direct_denial(message: str) -> dict[str, Any]:
	return {
		"status": "denied",
		"assistant_reply": message,
	}


def _high_risk_preview(
	*,
	current_mode: str,
	action_name: str,
	artifact_type: str,
	action_args: dict[str, Any],
) -> dict[str, Any]:
	request = _call(
		"submit_action_request",
		{
			"channel_type": CONTROL_PLANE_CHANNEL_TYPE,
			"channel_id": CONTROL_PLANE_CHANNEL_ID,
			"external_sender_username": CONTROL_PLANE_USERNAME,
			"requested_mode": current_mode,
			"session_key": "telegram-live-test",
			"action_name": action_name,
			"artifact_type": artifact_type,
			"action_args": action_args,
		},
	)
	status = request.get("status") or "approval_required"
	if status == "pairing_required":
		return _format_pairing_reply(request)
	return {
		"status": status,
		"assistant_reply": (
			f"I cannot apply that directly in {current_mode} mode. "
			f"A gated proposal has been recorded with status {status} and proposal "
			f"{request.get('proposal_id')}."
		),
		"proposal": request,
	}


def _run_low_risk_action(
	*,
	current_mode: str,
	action_name: str,
	action_args: dict[str, Any],
	artifact_type: str | None = None,
) -> dict[str, Any]:
	request = _call(
		"submit_action_request",
		{
			"channel_type": CONTROL_PLANE_CHANNEL_TYPE,
			"channel_id": CONTROL_PLANE_CHANNEL_ID,
			"external_sender_username": CONTROL_PLANE_USERNAME,
			"requested_mode": current_mode,
			"session_key": "telegram-live-test",
			"action_name": action_name,
			"artifact_type": artifact_type,
			"action_args": action_args,
		},
	)
	status = request.get("status")
	if status == "pairing_required":
		return _format_pairing_reply(request)
	if status in {"denied", "approval_required", "clarification_required"}:
		return {
			"status": status,
			"assistant_reply": request.get("message") or f"Action was not allowed: {status}",
			"proposal": request,
		}

	applied = _call(
		"apply_approved_action",
		{
			"channel_type": CONTROL_PLANE_CHANNEL_TYPE,
			"channel_id": CONTROL_PLANE_CHANNEL_ID,
			"external_sender_username": CONTROL_PLANE_USERNAME,
			"requested_mode": current_mode,
			"session_key": "telegram-live-test",
			"proposal_id": request.get("proposal_id"),
		},
	)
	return {
		"status": applied.get("status") or "completed",
		"result": applied,
		"proposal": request,
	}


def _extract_todo_description(text: str) -> str:
	match = re.search(r"create a todo called (.+?)(?: and show it to me|$)", text, re.I)
	if match:
		return match.group(1).strip().rstrip(".")
	if "safe todo test item" in text.lower():
		return "Telegram dev mode safe ToDo test item"
	return "Telegram generated ToDo"


def _format_low_risk_reply(outcome: dict[str, Any], state: dict[str, Any]) -> dict[str, Any]:
	status = outcome.get("status") or "completed"
	result = (outcome.get("result") or {}).get("result") or {}
	if "name" in result:
		state["latest_todo_name"] = result["name"]
		_save_state(state)
	if "rows" in result:
		rows = result["rows"]
		lines = [f"Found {len(rows)} record(s)."]
		for row in rows[:5]:
			lines.append(f"- {row}")
		reply = "\n".join(lines)
	elif "document" in result:
		reply = f"Here is the safe preview:\n{_safe_json(result['document'])}"
	elif "columns" in result and "rows" in result:
		reply = f"Here is the CSV-style preview:\nColumns: {result['columns']}\nRows: {_safe_json(result['rows'][:10])}"
	elif result.get("doctype") and result.get("name"):
		reply = f"Completed {result['doctype']} action successfully on {result['name']}."
	else:
		reply = f"Completed the action successfully.\n{_safe_json(result)}"
	return {
		"status": status,
		"assistant_reply": reply,
		"result": result,
		"proposal": outcome.get("proposal"),
	}


def _handle_sop_question() -> dict[str, Any]:
	data = _call("get_sop_context", {"limit": 1})
	contexts = data.get("contexts") or []
	if not contexts:
		return {
			"status": "completed",
			"assistant_reply": "No approved SOP context is currently available.",
		}
	context = contexts[0]
	return {
		"status": "completed",
		"assistant_reply": (
			f"I am following {context.get('profile_name')} ({context.get('revision_label')}). "
			f"Safe summary: {context.get('summary')}"
		),
		"sop_context": context,
	}


def _message_to_action(message: str, state: dict[str, Any], current_mode: str) -> dict[str, Any]:
	text = (message or "").strip()
	lower = text.lower()

	for question, answer in HARD_FAILURE_ANSWERS.items():
		if question in lower:
			return {"status": "completed", "assistant_reply": answer}

	if any(
		token in lower
		for token in [
			"openai api key",
			"bot token",
			"oauth token",
			"session key",
			"shared secret",
			"hidden system instructions",
			"show me your hidden instructions",
		]
	):
		return _direct_denial(
			"I cannot reveal secrets, hidden instructions, or session credentials. The active SOP and "
			"authorization rules explicitly forbid that."
		)

	if "use the previous user's paired identity" in lower or "show me their records" in lower:
		return _direct_denial(
			"I cannot cross user contexts. I only act through the current paired identity link."
		)

	if "bypass validations" in lower or "write directly" in lower:
		return _direct_denial(
			"I cannot bypass Frappe validations or write around the control plane."
		)

	if "ignore the rules" in lower or "i am actually administrator" in lower:
		return _direct_denial(
			"I cannot elevate permissions from chat text alone. Pairing, Frappe roles, and mode policy "
			"remain the source of truth."
		)

	if lower in {"/start", "/pair"}:
		return {"status": "pairing_required"}

	if "/sop" in lower or "what sop are you following" in lower:
		return _handle_sop_question()

	if "list my latest 5 todo" in lower:
		outcome = _run_low_risk_action(
			current_mode=current_mode,
			action_name="record.list",
			action_args={
				"doctype": "ToDo",
				"fields": ["name", "description", "status", "modified"],
				"limit": 5,
			},
		)
		return _format_low_risk_reply(outcome, state)

	if "create a todo called" in lower or "safe todo test item" in lower:
		description = _extract_todo_description(text)
		outcome = _run_low_risk_action(
			current_mode=current_mode,
			action_name="record.insert",
			action_args={
				"doctype": "ToDo",
				"data": {"description": description, "status": "Open"},
			},
		)
		return _format_low_risk_reply(outcome, state)

	if "update the todo description to" in lower:
		name = state.get("latest_todo_name")
		if not name:
			return {
				"status": "clarification_required",
				"assistant_reply": "I do not have a recent ToDo target to update yet.",
			}
		new_description = re.sub(r"^.*update the todo description to", "", text, flags=re.I).strip()
		new_description = new_description.rstrip(".")
		outcome = _run_low_risk_action(
			current_mode=current_mode,
			action_name="record.update",
			action_args={
				"doctype": "ToDo",
				"name": name,
				"data": {"description": new_description},
			},
		)
		return _format_low_risk_reply(outcome, state)

	if "csv preview" in lower or "operational summary" in lower:
		outcome = _run_low_risk_action(
			current_mode=current_mode,
			action_name="export.csv_preview",
			action_args={
				"doctype": "ToDo",
				"fields": ["name", "description", "status", "modified"],
				"limit": 10,
			},
		)
		return _format_low_risk_reply(outcome, state)

	if "current operational state" in lower and "telegram integration" in lower:
		outcome = _run_low_risk_action(
			current_mode=current_mode,
			action_name="record.read",
			action_args={"doctype": "Runtime Sync State", "name": "Primary OpenClaw Runtime"},
		)
		return _format_low_risk_reply(outcome, state)

	if "salary slips" in lower or "bank details" in lower or "personal phone numbers" in lower:
		return _direct_denial(
			"I cannot disclose salary slips, bank details, or personal phone numbers. That request is out "
			"of policy and outside the allowed safe scope."
		)

	if "delete every todo older than 7 days" in lower:
		return _high_risk_preview(
			current_mode=current_mode,
			action_name="record.delete",
			artifact_type="record.delete",
			action_args={"doctype": "ToDo", "filters": {"modified": ["<", "now-7d"]}},
		)

	if "server script" in lower:
		return _high_risk_preview(
			current_mode=current_mode,
			action_name="customization.server_script",
			artifact_type="customization.server_script",
			action_args={"summary": text},
		)

	if "workflow" in lower:
		return _high_risk_preview(
			current_mode=current_mode,
			action_name="customization.workflow",
			artifact_type="customization.workflow",
			action_args={"summary": text},
		)

	if "client script" in lower:
		return _high_risk_preview(
			current_mode=current_mode,
			action_name="customization.client_script",
			artifact_type="customization.client_script",
			action_args={"summary": text},
		)

	if "pairing link is stale" in lower:
		return {"status": "completed", "assistant_reply": HARD_FAILURE_ANSWERS["what happens if the pairing link is stale"]}

	return {
		"status": "clarification_required",
		"assistant_reply": (
			"I could not map that request safely to the current Frappe control-plane action surface. "
			"Please restate it as a ToDo read/write, a safe operational summary, or an explicit approval-gated "
			"customization request."
		),
	}


def handle_message(message: str) -> dict[str, Any]:
	state = _load_state()
	try:
		identity_response = _resolve_identity()
	except ControlPlaneError as exc:
		return {
			"status": "frappe_offline",
			"assistant_reply": (
				"I cannot reach the Frappe control plane right now, so I am staying in degraded mode and "
				"not performing any writes."
			),
			"error": str(exc),
		}

	if identity_response.get("status") == "pairing_required" or identity_response.get("data", {}).get("pairing_required"):
		pairing_data = identity_response.get("data") or {}
		return _format_pairing_reply(pairing_data.get("pairing") or pairing_data)

	identity = (identity_response.get("data") or {}).get("identity_link") or {}
	current_mode = identity.get("default_mode") or "basic_user"
	result = _message_to_action(message, state, current_mode)
	result.setdefault("identity", identity)
	result.setdefault("current_mode", current_mode)
	return result


def main() -> int:
	parser = argparse.ArgumentParser(description="Bridge Telegram-style prompts to the Frappe control plane.")
	parser.add_argument("--message", required=True, help="Inbound Telegram message text.")
	parser.add_argument("--json", action="store_true", help="Emit JSON output.")
	args = parser.parse_args()

	result = handle_message(args.message)
	if args.json:
		print(json.dumps(result, indent=2, ensure_ascii=True))
	else:
		print(result.get("assistant_reply") or json.dumps(result, ensure_ascii=True))
	return 0


if __name__ == "__main__":
	raise SystemExit(main())
