// Copyright (c) 2022, Havenir Solutions and contributors
// For license information, please see license.txt

frappe.ui.form.on('Recreate QR Code', {
	refresh: function(frm) {
		frm.disable_save()
		frm.add_custom_button('Update', () => {
			frm.call('recreate_qr_code')
		})
	}
});
