from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import frappe
from frappe.utils import get_bench_path

from openclaw_integration.services.discovery import build_discovery_payload
from openclaw_integration.services.site_security import current_site


def _extract_requirements(raw_content: str | None, limit: int) -> list[str]:
	requirements: list[str] = []
	for raw_line in (raw_content or "").splitlines():
		line = raw_line.strip(" -\t")
		if len(line) < 6:
			continue
		line = re.sub(r"^(\d+[\.\)]|[a-zA-Z][\.\)])\s+", "", line).strip()
		if not line:
			continue
		requirements.append(line)
		if len(requirements) >= limit:
			break
	return requirements


def _artifact_index() -> dict[str, list[str]]:
	discovery = build_discovery_payload(site_name=current_site())
	bench_apps = Path(get_bench_path()) / "apps"
	hook_files = []
	for app_name in discovery["installed_apps"]:
		hooks_path = bench_apps / app_name / app_name / "hooks.py"
		if hooks_path.exists():
			hook_files.append(f"{app_name}/{app_name}/hooks.py")
	return {
		"doctypes": [row["name"] for row in discovery["doctypes"]],
		"custom_fields": [f"{row['dt']}.{row['fieldname']}" for row in discovery["custom_fields"]],
		"workflows": [row["name"] for row in discovery["workflows"]],
		"workflow_doctypes": [row["document_type"] for row in discovery["workflows"] if row.get("document_type")],
		"reports": [row["name"] for row in discovery["reports"]],
		"workspaces": [row["name"] for row in discovery["workspaces"]],
		"server_scripts": [row["name"] for row in discovery["server_scripts"]],
		"client_scripts": [row["name"] for row in discovery["client_scripts"]],
		"installed_apps": list(discovery["installed_apps"]),
		"hook_files": hook_files,
	}


def analyze_sop_conformance(
	sop_profile: str | None = None,
	sop_revision: str | None = None,
	raw_sop_content: str | None = None,
	limit: int | None = None,
) -> dict[str, Any]:
	limit = int(limit or 25)
	profile_doc = frappe.get_doc("SOP Profile", sop_profile) if sop_profile else None
	revision_doc = frappe.get_doc("SOP Revision", sop_revision) if sop_revision else None
	if not revision_doc and profile_doc and profile_doc.latest_approved_revision:
		revision_doc = frappe.get_doc("SOP Revision", profile_doc.latest_approved_revision)

	raw_content = raw_sop_content
	if not raw_content and revision_doc:
		raw_content = revision_doc.raw_sop_content or revision_doc.extracted_summary

	artifact_index = _artifact_index()
	requirements = _extract_requirements(raw_content, limit)
	assessments = []
	for requirement in requirements:
		lower = requirement.lower()
		matches: dict[str, list[str]] = {}
		for category, artifacts in artifact_index.items():
			found = [artifact for artifact in artifacts if artifact and artifact.lower() in lower]
			if found:
				matches[category] = found[:5]

		if matches.get("custom_fields") or matches.get("workflows") or matches.get("reports"):
			status = "already_implemented"
		elif matches:
			status = "partially_implemented"
		else:
			status = "not_implemented"

		assessments.append(
			{
				"requirement": requirement,
				"status": status,
				"matched_artifacts": matches,
				"assessment_basis": (
					"inference_from_site_metadata_and_code_index"
					if matches
					else "no_direct_artifact_match_found"
				),
			}
		)

	summary = {
		"site_name": current_site(),
		"requirement_count": len(requirements),
		"already_implemented": sum(item["status"] == "already_implemented" for item in assessments),
		"partially_implemented": sum(item["status"] == "partially_implemented" for item in assessments),
		"not_implemented": sum(item["status"] == "not_implemented" for item in assessments),
	}
	return {
		"site_name": current_site(),
		"sop_profile": profile_doc.name if profile_doc else None,
		"sop_revision": revision_doc.name if revision_doc else None,
		"summary": summary,
		"assessments": assessments,
	}


def get_sop_context_payload(
	sop_profile: str | None = None, mode_policy_bundle: str | None = None, limit: int | None = None
) -> dict[str, Any]:
	filters = {"enabled": 1}
	if sop_profile:
		filters["name"] = sop_profile
	if mode_policy_bundle:
		filters["linked_mode_policy_bundle"] = mode_policy_bundle

	profiles = frappe.get_all(
		"SOP Profile",
		filters=filters,
		fields=[
			"name",
			"profile_name",
			"scope_type",
			"scope_value",
			"summary",
			"latest_approved_revision",
			"linked_mode_policy_bundle",
		],
		limit=int(limit or 20),
		order_by="modified desc",
	)
	revisions = []
	if profiles:
		profile_names = [profile["name"] for profile in profiles]
		revisions = frappe.get_all(
			"SOP Revision",
			filters={"sop_profile": ("in", profile_names), "status": "approved"},
			fields=["name", "sop_profile", "revision_label", "approved_on", "approved_by", "extracted_summary"],
			limit=int(limit or 20),
			order_by="approved_on desc, creation desc",
		)

	return {
		"site_name": current_site(),
		"profiles": profiles,
		"approved_revisions": revisions,
	}
