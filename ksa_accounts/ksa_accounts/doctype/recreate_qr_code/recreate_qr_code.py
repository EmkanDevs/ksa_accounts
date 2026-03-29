# Copyright (c) 2022, Havenir Solutions and contributors
# For license information, please see license.txt

import frappe
from frappe.model.document import Document


def _get_create_qr_code():
    """Resolve create_qr_code from whichever KSA app is installed."""
    for module_path in (
        "erpnext.regional.saudi_arabia.utils",
        "ksa.saudi_arabia.utils",
    ):
        try:
            return frappe.get_attr(f"{module_path}.create_qr_code")
        except (ImportError, AttributeError):
            continue
    frappe.throw(
        "No KSA QR-code provider found. Install ERPNext KSA regional or the KSA app."
    )


class RecreateQRCode(Document):
    @frappe.whitelist()
    def recreate_qr_code(self):
        self._validate_mandatory()
        create_qr_code = _get_create_qr_code()

        """Delete existing QR code and add new ones for Sales Invoices"""
        sales_invoices = frappe.get_all(
            "Sales Invoice",
            {
                "docstatus": 1,
                "company": self.company,
                "posting_date": ["between", [self.from_date, self.to_date]],
            },
        )

        total_invoices = len(sales_invoices)
        if total_invoices:
            progress = 0
            step = 100 / total_invoices
            frappe.publish_progress(1, f"Updating {total_invoices} Sales Invoices")
            for invoice in sales_invoices:
                file_name = frappe.get_value(
                    "File",
                    {
                        "attached_to_doctype": "Sales Invoice",
                        "attached_to_name": invoice.name,
                        "attached_to_field": "ksa_einv_qr",
                    },
                    "name",
                )

                # Delete file if it exists
                if file_name:
                    file_doc = frappe.get_doc("File", file_name)
                    file_doc.delete()

                # Create fresh QR Code
                create_qr_code(frappe.get_doc("Sales Invoice", invoice.name))

                progress += step
                frappe.publish_progress(
                    progress, f"Updating {total_invoices} Sales Invoices"
                )

            frappe.publish_progress(100, f"Updating {total_invoices} Sales Invoices")
