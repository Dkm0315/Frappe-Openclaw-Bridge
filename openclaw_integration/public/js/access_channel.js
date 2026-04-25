frappe.ui.form.on("Access Channel", {
	refresh(frm) {
		if (frm.is_new()) {
			return;
		}

		frm.add_custom_button(__("Connect OpenClaw"), async () => {
			const response = await frappe.call({
				method: "openclaw_integration.doctype.access_channel.access_channel.get_openclaw_connection_bundle",
				args: { name: frm.doc.name },
			});
			const bundle = response.message || {};
			const missing = (bundle.missing_requirements || [])
				.map((item) => `<li>${frappe.utils.escape_html(item)}</li>`)
				.join("");
			const steps = (bundle.setup_steps || [])
				.map((item) => `<li>${frappe.utils.escape_html(item)}</li>`)
				.join("");

			const dialog = new frappe.ui.Dialog({
				title: __("Connect OpenClaw"),
				size: "extra-large",
				fields: [
					{
						fieldtype: "HTML",
						fieldname: "summary",
					},
					{
						fieldtype: "Code",
						fieldname: "config_json",
						label: __("OpenClaw Profile Config"),
						options: "JSON",
						read_only: 1,
					},
				],
				primary_action_label: __("Copy Config"),
				primary_action() {
					navigator.clipboard.writeText(bundle.config_json || "");
					frappe.show_alert({ message: __("OpenClaw config copied"), indicator: "green" });
				},
			});

			dialog.fields_dict.summary.$wrapper.html(`
				<div class="mb-4">
					<p><strong>${frappe.utils.escape_html(bundle.channel_name || frm.doc.name)}</strong></p>
					<p>${__("This profile is generated with secure defaults for federated end-user access.")}</p>
					<ul>
						<li>${__("Tools profile")}: ${frappe.utils.escape_html(bundle.secure_defaults?.tools_profile || "unknown")}</li>
						<li>${__("Telegram streaming")}: ${frappe.utils.escape_html(bundle.secure_defaults?.telegram_streaming || "unknown")}</li>
						<li>${__("Frappe Agent bundle enabled")}: ${bundle.secure_defaults?.frappe_agent_enabled ? __("Yes") : __("No")}</li>
					</ul>
					${missing ? `<p><strong>${__("Missing requirements")}</strong></p><ul>${missing}</ul>` : ""}
					<p><strong>${__("Setup steps")}</strong></p>
					<ol>${steps}</ol>
				</div>
			`);
			dialog.set_value("config_json", bundle.config_json || "");
			dialog.show();
		});
	},
});
