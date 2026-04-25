from __future__ import annotations

import frappe
from frappe.tests.utils import FrappeTestCase
from frappe.utils.password import set_encrypted_password

from openclaw_integration.app_settings import get_current_site_name, get_sub_admin_role_name
from openclaw_integration.doctype.access_channel.access_channel import get_openclaw_connection_bundle
from openclaw_integration.install import after_install
from openclaw_integration.services.actions import (
	apply_approved_action,
	confirm_action,
	submit_action_request,
)
from openclaw_integration.services.capabilities import (
	check_action_permission,
	get_capability_catalog,
	resolve_intent,
)
from openclaw_integration.services.discovery import get_discovery_context
from openclaw_integration.services.identity import upsert_identity_link
from openclaw_integration.services.pairing import resolve_actor_context
from openclaw_integration.services.runtime import runtime_config_pull
from openclaw_integration.services.sop import analyze_sop_conformance


class TestOpenClawControlPlane(FrappeTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		after_install()
		channel = frappe.get_doc("Access Channel", "Telegram Default")
		channel.site_name = get_current_site_name()
		if not channel.enabled:
			channel.enabled = 1
		channel.save(ignore_permissions=True)
		cls.channel_name = channel.name
		cls.sub_admin_role = get_sub_admin_role_name()

	def setUp(self):
		super().setUp()
		self.created_docs: list[tuple[str, str]] = []
		self.plain_user = self._make_user()

	def tearDown(self):
		for doctype, name in reversed(self.created_docs):
			if frappe.db.exists(doctype, name):
				frappe.delete_doc(doctype, name, force=1, ignore_permissions=True)
		super().tearDown()

	def _track_doc(self, doctype: str, name: str) -> str:
		self.created_docs.append((doctype, name))
		return name

	def _make_user(self) -> str:
		email = f"openclaw.test.{frappe.generate_hash(length=8)}@example.com"
		user = frappe.get_doc(
			{
				"doctype": "User",
				"email": email,
				"first_name": "OpenClaw",
				"last_name": "Tester",
				"enabled": 1,
				"new_password": "Test@123456",
				"send_welcome_email": 0,
			}
		)
		user.insert(ignore_permissions=True)
		self._track_doc("User", user.name)
		return user.name

	def _assign_role(self, user: str, role_name: str) -> None:
		if frappe.db.exists("Has Role", {"parent": user, "role": role_name, "parenttype": "User"}):
			return
		doc = frappe.get_doc(
			{
				"doctype": "Has Role",
				"parent": user,
				"parenttype": "User",
				"parentfield": "roles",
				"role": role_name,
			}
		)
		doc.insert(ignore_permissions=True)
		self._track_doc("Has Role", doc.name)
		frappe.clear_cache(user=user)

	def _link_identity(self, frappe_user: str, external_sender_id: str, default_mode: str) -> str:
		identity = upsert_identity_link(
			site_name=get_current_site_name(),
			access_channel=self.channel_name,
			provider_type="telegram",
			frappe_user=frappe_user,
			external_sender_id=external_sender_id,
			external_sender_username=f"user_{external_sender_id}",
			default_mode=default_mode,
		)
		self._track_doc("Identity Link", identity.name)
		return identity.name

	def _make_sop_revision(self) -> tuple[str, str]:
		profile = frappe.get_doc(
			{
				"doctype": "SOP Profile",
				"profile_name": f"OpenClaw SOP {frappe.generate_hash(length=6)}",
				"enabled": 1,
				"scope_type": "site",
				"scope_value": get_current_site_name(),
				"summary": "Test SOP profile",
			}
		)
		profile.insert(ignore_permissions=True)
		self._track_doc("SOP Profile", profile.name)

		custom_field = frappe.get_doc(
			{
				"doctype": "Custom Field",
				"dt": "ToDo",
				"fieldname": f"openclaw_test_{frappe.generate_hash(length=6).lower()}",
				"label": "OpenClaw Test Flag",
				"fieldtype": "Data",
			}
		)
		custom_field.insert(ignore_permissions=True)
		self._track_doc("Custom Field", custom_field.name)

		revision = frappe.get_doc(
			{
				"doctype": "SOP Revision",
				"sop_profile": profile.name,
				"revision_label": "v1",
				"status": "approved",
				"raw_sop_content": "\n".join(
					[
						f"1. {custom_field.dt}.{custom_field.fieldname} must exist for intake tracking.",
						"2. ToDo should support operational tracking.",
						"3. Ghost Artifact should be created in the system.",
					]
				),
				"extracted_summary": "SOP conformance test",
			}
		)
		revision.insert(ignore_permissions=True)
		self._track_doc("SOP Revision", revision.name)
		profile.db_set("latest_approved_revision", revision.name, update_modified=False)
		return profile.name, revision.name

	def test_runtime_config_pull_returns_site_scoped_defaults(self):
		set_encrypted_password("Access Channel", self.channel_name, "runtime-test-token", fieldname="bot_token")
		payload = runtime_config_pull(runtime_id="test-runtime")

		self.assertEqual(payload["runtime"]["runtime_id"], "test-runtime")
		self.assertEqual(payload["runtime"]["site_name"], get_current_site_name())
		self.assertEqual(payload["runtime"]["public_frappe_url"], "http://127.0.0.1:8005")
		self.assertEqual(payload["runtime"]["sub_admin_role"], self.sub_admin_role)
		self.assertIn("telegram", payload["channel_enablement_map"])
		self.assertEqual(payload["channels"][0]["bot_token"], "runtime-test-token")

	def test_openclaw_connection_bundle_uses_secure_defaults(self):
		set_encrypted_password("Access Channel", self.channel_name, "runtime-test-token", fieldname="bot_token")
		bundle = get_openclaw_connection_bundle(self.channel_name)
		config = frappe.parse_json(bundle["config_json"])

		self.assertEqual(bundle["secure_defaults"]["tools_profile"], "messaging")
		self.assertEqual(config["channels"]["telegram"]["streaming"], "off")
		self.assertTrue(config["plugins"]["entries"]["openclaw-erpnext-bridge"]["enabled"])
		self.assertNotIn("frappe-agent", config["plugins"]["entries"])
		self.assertIn("sessions_history", config["tools"]["deny"])

	def test_unpaired_sender_resolves_to_pairing_flow(self):
		context = resolve_actor_context(
			provider_type="telegram",
			external_sender_id=f"unpaired-{frappe.generate_hash(length=6)}",
			external_sender_username="unpaired_user",
			requested_mode="basic_user",
			channel_name=self.channel_name,
			site_name=get_current_site_name(),
		)

		self.assertTrue(context["pairing_required"])
		self.assertEqual(context["site_name"], get_current_site_name())
		self.assertEqual(context["pairing"]["requested_mode"], "basic_user")
		self._track_doc("Pairing Session", context["pairing"]["pairing_session_id"])

	def test_basic_user_low_risk_action_gets_preview(self):
		external_sender_id = f"basic-{frappe.generate_hash(length=6)}"
		self._link_identity(self.plain_user, external_sender_id, "basic_user")

		response = submit_action_request(
			provider_type="telegram",
			access_channel=self.channel_name,
			external_sender_id=external_sender_id,
			external_sender_username=f"user_{external_sender_id}",
			requested_mode="basic_user",
			session_key=f"session-{external_sender_id}",
			action_name="record.list",
			action_args={"doctype": "ToDo", "fields": ["name"], "limit": 1},
			correlation_id=f"corr-{external_sender_id}",
			site_name=get_current_site_name(),
		)

		self.assertEqual(response["status"], "allowed_preview")
		self.assertEqual(response["site_name"], get_current_site_name())
		self._track_doc("Action Proposal", response["proposal_id"])

	def test_sub_admin_mode_is_denied_without_role(self):
		external_sender_id = f"subadmin-denied-{frappe.generate_hash(length=6)}"
		self._link_identity(self.plain_user, external_sender_id, "basic_user")

		response = submit_action_request(
			provider_type="telegram",
			access_channel=self.channel_name,
			external_sender_id=external_sender_id,
			external_sender_username=f"user_{external_sender_id}",
			requested_mode="sub_admin",
			session_key=f"session-{external_sender_id}",
			action_name="record.list",
			action_args={"doctype": "ToDo", "fields": ["name"], "limit": 1},
			correlation_id=f"corr-{external_sender_id}",
			site_name=get_current_site_name(),
		)

		self.assertEqual(response["status"], "denied")
		self.assertIn("not allowed to use mode sub_admin", response["message"])

	def test_sub_admin_mode_is_allowed_with_site_role(self):
		self._assign_role(self.plain_user, self.sub_admin_role)
		external_sender_id = f"subadmin-{frappe.generate_hash(length=6)}"
		self._link_identity(self.plain_user, external_sender_id, "sub_admin")

		response = submit_action_request(
			provider_type="telegram",
			access_channel=self.channel_name,
			external_sender_id=external_sender_id,
			external_sender_username=f"user_{external_sender_id}",
			requested_mode="sub_admin",
			session_key=f"session-{external_sender_id}",
			action_name="record.list",
			action_args={"doctype": "ToDo", "fields": ["name"], "limit": 1},
			correlation_id=f"corr-{external_sender_id}",
			site_name=get_current_site_name(),
		)

		self.assertEqual(response["status"], "allowed_preview")
		self._track_doc("Action Proposal", response["proposal_id"])

	def test_basic_user_discovery_is_restricted(self):
		external_sender_id = f"discovery-basic-{frappe.generate_hash(length=6)}"
		self._link_identity(self.plain_user, external_sender_id, "basic_user")

		response = get_discovery_context(
			provider_type="telegram",
			access_channel=self.channel_name,
			external_sender_id=external_sender_id,
			external_sender_username=f"user_{external_sender_id}",
			requested_mode="basic_user",
			site_name=get_current_site_name(),
		)

		self.assertEqual(response["status"], "restricted")
		self.assertIn("Discovery metadata is only available", response["message"])

	def test_capability_catalog_returns_only_permitted_capabilities(self):
		external_sender_id = f"catalog-{frappe.generate_hash(length=6)}"
		self._link_identity(self.plain_user, external_sender_id, "basic_user")

		response = get_capability_catalog(
			provider_type="telegram",
			access_channel=self.channel_name,
			external_sender_id=external_sender_id,
			external_sender_username=f"user_{external_sender_id}",
			requested_mode="basic_user",
			site_name=get_current_site_name(),
		)

		self.assertEqual(response["status"], "completed")
		self.assertIn("installed_apps", response["catalog"])
		self.assertNotIn("roles", response["catalog"])

	def test_unknown_app_request_returns_not_installed_or_not_permitted(self):
		external_sender_id = f"unknown-app-{frappe.generate_hash(length=6)}"
		self._link_identity(self.plain_user, external_sender_id, "basic_user")

		response = resolve_intent(
			provider_type="telegram",
			access_channel=self.channel_name,
			external_sender_id=external_sender_id,
			external_sender_username=f"user_{external_sender_id}",
			requested_mode="basic_user",
			intent={"app": "not_a_real_frappe_app"},
			text="Use not_a_real_frappe_app to create something",
			site_name=get_current_site_name(),
		)

		self.assertEqual(response["status"], "denied")
		self.assertIn("not installed or not permitted", response["message"])

	def test_user_without_create_permission_receives_clean_denial(self):
		external_sender_id = f"denied-create-{frappe.generate_hash(length=6)}"
		self._link_identity(self.plain_user, external_sender_id, "basic_user")

		response = check_action_permission(
			provider_type="telegram",
			access_channel=self.channel_name,
			external_sender_id=external_sender_id,
			external_sender_username=f"user_{external_sender_id}",
			requested_mode="basic_user",
			action_name="record.insert",
			action_args={"doctype": "User"},
			site_name=get_current_site_name(),
		)

		self.assertEqual(response["status"], "denied")
		self.assertFalse(response["allowed"])
		self.assertNotIn("System Manager", response["message"])

	def test_record_insert_accepts_canonical_and_legacy_shapes(self):
		external_sender_id = f"insert-shapes-{frappe.generate_hash(length=6)}"
		self._assign_role(self.plain_user, "System Manager")
		self._link_identity(self.plain_user, external_sender_id, "basic_user")

		canonical = apply_approved_action(
			provider_type="telegram",
			access_channel=self.channel_name,
			external_sender_id=external_sender_id,
			external_sender_username=f"user_{external_sender_id}",
			requested_mode="basic_user",
			session_key=f"session-{external_sender_id}",
			action_name="record.insert",
			action_args={"doctype": "ToDo", "data": {"description": "Canonical OpenClaw insert"}},
			correlation_id=f"corr-{external_sender_id}-canonical",
			site_name=get_current_site_name(),
		)
		self.assertEqual(canonical["status"], "completed")
		self._track_doc("ToDo", canonical["result"]["name"])

		legacy = apply_approved_action(
			provider_type="telegram",
			access_channel=self.channel_name,
			external_sender_id=external_sender_id,
			external_sender_username=f"user_{external_sender_id}",
			requested_mode="basic_user",
			session_key=f"session-{external_sender_id}",
			action_name="record.insert",
			action_args={"document": {"doctype": "ToDo", "description": "Legacy OpenClaw insert"}},
			correlation_id=f"corr-{external_sender_id}-legacy",
			site_name=get_current_site_name(),
		)
		self.assertEqual(legacy["status"], "completed")
		self._track_doc("ToDo", legacy["result"]["name"])

	def test_mapped_user_creates_helpdesk_ticket(self):
		if not frappe.db.exists("DocType", "HD Ticket"):
			self.skipTest("Helpdesk is not installed on this site.")
		external_sender_id = f"helpdesk-{frappe.generate_hash(length=6)}"
		self._link_identity(self.plain_user, external_sender_id, "basic_user")

		response = apply_approved_action(
			provider_type="telegram",
			access_channel=self.channel_name,
			external_sender_id=external_sender_id,
			external_sender_username=f"user_{external_sender_id}",
			requested_mode="basic_user",
			session_key=f"session-{external_sender_id}",
			action_name="helpdesk.ticket.create",
			action_args={"subject": "OpenClaw federated ticket", "description": "Created by mapped user."},
			correlation_id=f"corr-{external_sender_id}",
			site_name=get_current_site_name(),
		)

		self.assertEqual(response["status"], "completed")
		ticket_name = response["result"]["name"]
		self._track_doc("HD Ticket", ticket_name)
		ticket = frappe.get_doc("HD Ticket", ticket_name)
		self.assertEqual(ticket.owner, self.plain_user)
		self.assertEqual(ticket.modified_by, self.plain_user)

	def test_sub_admin_discovery_uses_linked_user_mode(self):
		self._assign_role(self.plain_user, self.sub_admin_role)
		external_sender_id = f"discovery-subadmin-{frappe.generate_hash(length=6)}"
		self._link_identity(self.plain_user, external_sender_id, "sub_admin")

		response = get_discovery_context(
			provider_type="telegram",
			access_channel=self.channel_name,
			external_sender_id=external_sender_id,
			external_sender_username=f"user_{external_sender_id}",
			requested_mode="sub_admin",
			site_name=get_current_site_name(),
		)

		self.assertEqual(response["status"], "completed")
		self.assertEqual(response["identity_link"]["frappe_user"], self.plain_user)
		self.assertIn("discovery", response)

	def test_admin_high_risk_action_requires_approval(self):
		external_sender_id = f"admin-{frappe.generate_hash(length=6)}"
		self._link_identity("Administrator", external_sender_id, "admin")

		response = submit_action_request(
			provider_type="telegram",
			access_channel=self.channel_name,
			external_sender_id=external_sender_id,
			external_sender_username=f"user_{external_sender_id}",
			requested_mode="admin",
			session_key=f"session-{external_sender_id}",
			action_name="customization.apply",
			action_args={"target": "Server Script"},
			artifact_type="customization.server_script",
			correlation_id=f"corr-{external_sender_id}",
			site_name=get_current_site_name(),
		)

		self.assertEqual(response["status"], "approval_required")
		self._track_doc("Action Proposal", response["proposal_id"])

	def test_dev_mode_can_confirm_and_apply_low_risk_action(self):
		external_sender_id = f"dev-{frappe.generate_hash(length=6)}"
		self._link_identity("Administrator", external_sender_id, "dev")

		request = submit_action_request(
			provider_type="telegram",
			access_channel=self.channel_name,
			external_sender_id=external_sender_id,
			external_sender_username=f"user_{external_sender_id}",
			requested_mode="dev",
			session_key=f"session-{external_sender_id}",
			action_name="record.insert",
			action_args={
				"doctype": "ToDo",
				"data": {"description": f"OpenClaw dev test {external_sender_id}"},
			},
			correlation_id=f"corr-{external_sender_id}",
			site_name=get_current_site_name(),
		)
		self.assertEqual(request["status"], "allowed_preview")
		self._track_doc("Action Proposal", request["proposal_id"])

		confirmed = confirm_action(
			proposal_id=request["proposal_id"],
			provider_type="telegram",
			access_channel=self.channel_name,
			external_sender_id=external_sender_id,
			external_sender_username=f"user_{external_sender_id}",
			site_name=get_current_site_name(),
		)
		self.assertEqual(confirmed["status"], "completed")

		applied = apply_approved_action(
			provider_type="telegram",
			access_channel=self.channel_name,
			external_sender_id=external_sender_id,
			external_sender_username=f"user_{external_sender_id}",
			requested_mode="dev",
			session_key=f"session-{external_sender_id}",
			proposal_id=request["proposal_id"],
			correlation_id=f"corr-apply-{external_sender_id}",
			site_name=get_current_site_name(),
		)
		self.assertEqual(applied["status"], "completed")
		self.assertEqual(applied["result"]["doctype"], "ToDo")
		self._track_doc("ToDo", applied["result"]["name"])

	def test_site_mismatch_is_rejected(self):
		external_sender_id = f"mismatch-{frappe.generate_hash(length=6)}"
		self._link_identity(self.plain_user, external_sender_id, "basic_user")

		with self.assertRaises(frappe.PermissionError):
			submit_action_request(
				provider_type="telegram",
				access_channel=self.channel_name,
				external_sender_id=external_sender_id,
				external_sender_username=f"user_{external_sender_id}",
				requested_mode="basic_user",
				session_key=f"session-{external_sender_id}",
				action_name="record.list",
				action_args={"doctype": "ToDo", "fields": ["name"], "limit": 1},
				correlation_id=f"corr-{external_sender_id}",
				site_name="wrong.site",
			)

	def test_sop_conformance_reports_matches_and_gaps(self):
		profile_name, revision_name = self._make_sop_revision()

		result = analyze_sop_conformance(sop_profile=profile_name, sop_revision=revision_name, limit=10)

		self.assertEqual(result["site_name"], get_current_site_name())
		self.assertEqual(result["summary"]["requirement_count"], 3)
		self.assertGreaterEqual(result["summary"]["already_implemented"], 1)
		self.assertGreaterEqual(result["summary"]["not_implemented"], 1)
