from __future__ import annotations

from typing import Any

import frappe

from openclaw_integration.app_settings import get_sub_admin_role_name
from openclaw_integration.constants import (
	HIGH_RISK_ACTIONS,
	LOW_RISK_ACTIONS,
	MODE_ALIASES,
	MODE_KEYS,
	MODE_STORAGE_KEYS,
	SYSTEM_MANAGER_ROLE,
)


def normalize_mode(requested_mode: str | None) -> str:
	mode_key = (requested_mode or "basic_user").strip().lower().replace(" ", "_")
	mode_key = MODE_ALIASES.get(mode_key, mode_key)
	return mode_key if mode_key in MODE_KEYS else "basic_user"


def to_storage_mode(requested_mode: str | None) -> str:
	return MODE_STORAGE_KEYS[normalize_mode(requested_mode)]


def ensure_default_mode_policy_bundles() -> None:
	# Legacy no-op kept for install compatibility. Authority is now derived from live Frappe roles.
	return None


def _build_mode_policy(mode_key: str) -> dict[str, Any]:
	sub_admin_role = get_sub_admin_role_name()
	descriptions = {
		"basic_user": (
			"Default site-bound mode for business CRUD, reports, uploads, and guided execution under the "
			"user's actual Frappe permissions."
		),
		"sub_admin": (
			"Derived from the dedicated site role used for trusted operational administration short of "
			"System Manager authority."
		),
		"admin": "Derived from the System Manager role on this site.",
		"dev": (
			"Also derived from System Manager, but intended for developer-oriented planning and validation "
			"against code, metadata, and SOP conformance."
		),
	}
	allowed_roles = {
		"basic_user": [],
		"sub_admin": [sub_admin_role, SYSTEM_MANAGER_ROLE],
		"admin": [SYSTEM_MANAGER_ROLE],
		"dev": [SYSTEM_MANAGER_ROLE],
	}[mode_key]
	return {
		"mode_key": mode_key,
		"enabled": True,
		"description": descriptions[mode_key],
		"authority_source": "frappe_roles_and_permissions",
		"allowed_roles": allowed_roles,
		"allowed_low_risk_actions": list(LOW_RISK_ACTIONS),
		"approval_required_artifacts": list(HIGH_RISK_ACTIONS),
		"blocked_actions": [],
	}


def get_mode_policy_bundle(mode_key: str) -> dict[str, Any]:
	mode_key = normalize_mode(mode_key)
	return _build_mode_policy(mode_key)


def summarize_mode_policies() -> dict[str, dict[str, Any]]:
	return {mode_key: get_mode_policy_bundle(mode_key) for mode_key in MODE_KEYS}


def is_mode_allowed_for_user(user: str, requested_mode: str) -> bool:
	mode_key = normalize_mode(requested_mode)
	if mode_key == "basic_user":
		return True

	user_roles = set(frappe.get_roles(user))
	sub_admin_role = get_sub_admin_role_name()
	if mode_key == "sub_admin":
		return bool({sub_admin_role, SYSTEM_MANAGER_ROLE}.intersection(user_roles))
	return SYSTEM_MANAGER_ROLE in user_roles


def classify_action_risk(action_name: str, artifact_type: str | None = None) -> str:
	action_name = (action_name or "").strip().lower()
	artifact_type = (artifact_type or action_name).strip().lower()
	return "high" if artifact_type in HIGH_RISK_ACTIONS or action_name in HIGH_RISK_ACTIONS else "low"


def requires_approval(requested_mode: str, action_name: str, artifact_type: str | None = None) -> bool:
	policy = get_mode_policy_bundle(requested_mode)
	artifact_key = (artifact_type or action_name or "").strip().lower()
	if action_name in policy["blocked_actions"] or artifact_key in policy["blocked_actions"]:
		return True
	return artifact_key in policy["approval_required_artifacts"] or action_name == "record.delete"
