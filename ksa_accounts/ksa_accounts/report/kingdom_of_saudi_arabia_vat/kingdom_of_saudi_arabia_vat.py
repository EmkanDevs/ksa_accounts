import frappe
from frappe import _
from frappe.utils.data import getdate


def execute(filters=None):
    columns, data = get_columns(), get_data(filters)
    return columns, data


def get_data(filters):
    data = []
    # Sales Heading
    grand_total_taxable_amount = 0
    grand_total_taxable_adjustment_amount = 0
    grand_total_tax = 0
    append_data(data, "VAT on Sales", "", "", "")

    # Getting Sales
    sales_accounts = get_accounts("Sales")
    sales_data = {}

    for account in sales_accounts:
        acc_doc = frappe.get_doc("Account", account.name)

        if account.ksa_account_title in sales_data:
            # Get Amounts and adjustments
            result = get_account_value(filters, account.name, acc_doc.custom_voucher_type)  # noqa
            sales_data[account.ksa_account_title]["amount"] += result["credit"]
            sales_data[account.ksa_account_title]["adjustment"] += result["debit"]
        else:
            # Get Amounts and adjustments
            result = get_account_value(filters, account.name, acc_doc.custom_voucher_type)  # noqa
            sales_data[account.ksa_account_title] = {
                "amount": result["credit"],
                "adjustment": result["debit"],
                "vat": 0,
            }

    # Getting VAT on Sales
    vat_sales_accounts = get_accounts("VAT on Sales")
    for account in vat_sales_accounts:
        acc_doc = frappe.get_doc("Account", account.name)

        if account.ksa_account_title in sales_data:
            # Get VAT
            result = get_account_value(filters, account.name, acc_doc.custom_voucher_type)  # noqa
            sales_data[account.ksa_account_title]["vat"] += result["credit"]
            sales_data[account.ksa_account_title]["vat"] -= result["debit"]
        else:
            # Get VAT
            result = get_account_value(filters, account.name, acc_doc.custom_voucher_type)  # noqa
            sales_data[account.ksa_account_title] = {"vat": result["credit"]}
            sales_data[account.ksa_account_title]["vat"] -= result["debit"]

    for key, value in sales_data.items():
        if "amount" not in value:
            value["amount"] = 0
        if "adjustment" not in value:
            value["adjustment"] = 0
        if "vat" not in value:
            value["vat"] = 0

        append_data(data, key, value["amount"], value["adjustment"], value["vat"])  # noqa
        grand_total_taxable_amount += value["amount"]
        grand_total_taxable_adjustment_amount += value["adjustment"]
        grand_total_tax += value["vat"]

    # Sales Grand Total
    append_data(
        data,
        "Grand Total",
        grand_total_taxable_amount,
        grand_total_taxable_adjustment_amount,
        grand_total_tax,
    )

    # Blank Line
    append_data(data, "", "", "", "")

    # Purchase Heading
    grand_total_taxable_amount = 0
    grand_total_taxable_adjustment_amount = 0
    grand_total_tax = 0
    append_data(data, "VAT on Purchases", "", "", "")

    # Getting Purchases
    purchases_accounts = get_accounts("Purchases")
    purchases_data = {}

    for account in purchases_accounts:
        acc_doc = frappe.get_doc("Account", account.name)
        
        if account.ksa_account_title in purchases_data:
            # Get Amounts and adjustments
            if acc_doc.custom_include_vat == 1:
                result = get_purchase_account_value(filters, account.name, acc_doc.custom_voucher_type)  # noqa
            else:
                result = get_account_value(filters, account.name, acc_doc.custom_voucher_type)  # noqa
            purchases_data[account.ksa_account_title]["amount"] += result["debit"]
            purchases_data[account.ksa_account_title]["adjustment"] += result["credit"]
        else:
            if acc_doc.custom_include_vat == 1:
                result = get_purchase_account_value(filters, account.name, acc_doc.custom_voucher_type)
            else:
                result = get_account_value(filters, account.name, acc_doc.custom_voucher_type)            
            purchases_data[account.ksa_account_title] = {
                "amount": result["debit"],
                "adjustment": result["credit"],
                "vat": 0,
            }


    # Getting VAT on Expense
    vat_expense_accounts = get_accounts("VAT on Expense")
    for account in vat_expense_accounts:
        acc_doc = frappe.get_doc("Account", account.name)
        
        if account.ksa_account_title in purchases_data:
            # Get Amounts and adjustments
            result = get_account_value(filters, account.name, acc_doc.custom_voucher_type)
            purchases_data[account.ksa_account_title]["vat"] += result["debit"]
            purchases_data[account.ksa_account_title]["vat"] -= result["credit"]
        else:
            # Get Amounts and adjustments
            result = get_account_value(filters, account.name, acc_doc.custom_voucher_type)
            purchases_data[account.ksa_account_title] = {
                "amount": 0,
                "adjustment": 0,
                "vat": result["debit"],
            }

    for key, value in purchases_data.items():
        if "amount" not in value:
            value["amount"] = 0
        if "adjustment" not in value:
            value["adjustment"] = 0
        if "vat" not in value:
            value["vat"] = 0

        append_data(data, key, value["amount"], value["adjustment"], value["vat"])
        grand_total_taxable_amount += value["amount"]
        grand_total_taxable_adjustment_amount += value["adjustment"]
        grand_total_tax += value["vat"]

    # Purchase Grand Total
    append_data(
        data,
        "Grand Total",
        grand_total_taxable_amount,
        grand_total_taxable_adjustment_amount,
        grand_total_tax,
    )

    return data

def get_columns():
    return [
        {"fieldname": "title", "label": _("Title"), "fieldtype": "Data", "width": 300},
        {
            "fieldname": "amount",
            "label": _("Amount (SAR)"),
            "fieldtype": "Currency",
            "width": 150,
        },
        {
            "fieldname": "adjustment_amount",
            "label": _("Adjustment (SAR)"),
            "fieldtype": "Currency",
            "width": 150,
        },
        {
            "fieldname": "vat_amount",
            "label": _("VAT Amount (SAR)"),
            "fieldtype": "Currency",
            "width": 150,
        },
    ]

def append_data(data, title, amount, adjustment_amount, vat_amount):
    """Returns data with appended value."""
    data.append(
        {
            "title": _(title),
            "amount": amount,
            "adjustment_amount": adjustment_amount,
            "vat_amount": vat_amount,
        }
    )

def get_accounts(type):
    """Get KSA Accounts of the given type"""
    return frappe.get_list(
        "Account",
        {
            "ksa_account_type": type,
        },
        ["name", "ksa_account_title"],
        order_by="ksa_account_position asc",
    )

def get_account_value(filters, account_name, voucher_types):

    """(dict, string, list) => dict

    Get sum of debit and credit between the given date range, filtered by voucher type if provided
    """
    from_date = getdate(filters["from_date"])
    to_date = getdate(filters["to_date"])

    # Retrieve voucher types from the child table
    voucher_type_filter = ""

    if voucher_types:
        voucher_type_values = [v.voucher_name for v in voucher_types]
        voucher_type_filter = "AND voucher_type IN %(voucher_type_values)s"

    query = f"""
    SELECT
        SUM(debit_in_account_currency) as debit,
        SUM(credit_in_account_currency) as credit
    FROM
        `tabGL Entry`
    WHERE
        company = %(company)s AND
        is_cancelled = 0 AND
        posting_date BETWEEN %(from_date)s and %(to_date)s AND
        account = %(account)s 
        {voucher_type_filter}
    """

    result = frappe.db.sql(
        query,
        {
            "company": filters["company"],
            "from_date": from_date,
            "to_date": to_date,
            "account": account_name,
            "voucher_type_values": voucher_type_values if voucher_types else None,
        },
        as_dict=1,
    )

    return {
        "debit": result[0]["debit"] if result[0]["debit"] is not None else 0,
        "credit": result[0]["credit"] if result[0]["credit"] is not None else 0,
    }


def get_purchase_account_value(filters, account_name, voucher_types):
    """(dict, string, list) => dict

    Get sum of debit and credit between the given date range, filtered by voucher type if provided
    """
    from_date = getdate(filters["from_date"])
    to_date = getdate(filters["to_date"])

    # Retrieve voucher types from the child table
    voucher_type_filter = ""
    voucher_type_values = []

    if voucher_types:
        voucher_type_values = [v.voucher_name for v in voucher_types]
        voucher_type_filter = "AND gl.voucher_type IN %(voucher_type_values)s"

    # First query: Get voucher_no from GL Entry
    initial_query = f"""
    SELECT DISTINCT gl.voucher_no
    FROM `tabGL Entry` gl
    LEFT JOIN `tabAccount` acc ON gl.account = acc.name
    WHERE gl.company = %(company)s
    AND gl.is_cancelled = 0
    AND gl.posting_date BETWEEN %(from_date)s and %(to_date)s
    AND acc.ksa_account_type IN ('VAT on Purchase', 'VAT on Expense')
    """

    initial_result = frappe.db.sql(
        initial_query,
        {
            "company": filters["company"],
            "from_date": from_date,
            "to_date": to_date,
        },
        as_dict=1,
    )
    frappe.msgprint(str(initial_result))
    # Extract voucher_nos
    voucher_nos = [row['voucher_no'] for row in initial_result]
    if not voucher_nos:
        return {"debit": 0, "credit": 0}

    # Second query: Get sum of debit and credit for the filtered voucher_nos
    query = f"""
    SELECT
        SUM(gl.debit_in_account_currency) as debit,
        SUM(gl.credit_in_account_currency) as credit
    FROM
        `tabGL Entry` gl
    WHERE
        gl.company = %(company)s AND
        gl.is_cancelled = 0 AND
        gl.posting_date BETWEEN %(from_date)s and %(to_date)s AND
        gl.account = %(account)s AND
        gl.voucher_no IN %(voucher_nos)s
        {voucher_type_filter}
    """

    # Debug: Print the query
    frappe.msgprint(query)

    result = frappe.db.sql(
        query,
        {
            "company": filters["company"],
            "from_date": from_date,
            "to_date": to_date,
            "account": account_name,
            "voucher_nos": tuple(voucher_nos),  # Use tuple for IN clause
            "voucher_type_values": voucher_type_values if voucher_types else None,
        },
        as_dict=1,
    )

    # Debug: Print the result
    frappe.msgprint(str(result))

    return {
        "debit": result[0]["debit"] if result[0]["debit"] is not None else 0,
        "credit": result[0]["credit"] if result[0]["credit"] is not None else 0,
    }


    """(dict, string, list) => dict

    Get sum of debit and credit between the given date range, filtered by voucher type if provided
    """
    from_date = getdate(filters["from_date"])
    to_date = getdate(filters["to_date"])

    # Retrieve voucher types from the child table
    voucher_type_filter = ""
    voucher_type_values = []

    if voucher_types:
        voucher_type_values = [v.voucher_name for v in voucher_types]
        voucher_type_filter = "AND gl.voucher_type IN %(voucher_type_values)s"

    # Build the base query
    query = f"""
    SELECT
        SUM(gl.debit_in_account_currency) as debit,
        SUM(gl.credit_in_account_currency) as credit
    FROM
        `tabGL Entry` gl
    """

    # Add conditional joins based on voucher type
    if "Journal Entry" in voucher_type_values:
        query += """
        LEFT JOIN
            `tabJournal Entry Account` jea ON gl.voucher_type = 'Journal Entry' 
            AND jea.parent = gl.voucher_no 
            AND jea.account = gl.account
            AND jea.account IN (SELECT name FROM `tabAccount` WHERE ksa_account_type IN ('VAT on Purchase', 'VAT on Expense'))
        """
    if "Sales Invoice" in voucher_type_values:
        query += """
        LEFT JOIN
            `tabSales Taxes and Charges` stc ON gl.voucher_type = 'Sales Invoice' 
            AND stc.parent = gl.voucher_no 
            AND stc.account_head = gl.account
            AND stc.account_head IN (SELECT name FROM `tabAccount` WHERE ksa_account_type IN ('VAT on Purchase', 'VAT on Expense'))
        """
    if "Purchase Invoice" in voucher_type_values:
        query += """
        LEFT JOIN
            `tabPurchase Taxes and Charges` ptc ON gl.voucher_type = 'Purchase Invoice' 
            AND ptc.parent = gl.voucher_no 
            AND ptc.account_head = gl.account
            AND ptc.account_head IN (SELECT name FROM `tabAccount` WHERE ksa_account_type IN ('VAT on Purchase', 'VAT on Expense'))
        """

    # Add the WHERE clause
    query += f"""
    WHERE
        gl.company = %(company)s AND
        gl.is_cancelled = 0 AND
        gl.posting_date BETWEEN %(from_date)s and %(to_date)s AND
        gl.account = %(account)s 
        {voucher_type_filter}
    """

    # Debug: Print the query
    frappe.msgprint(query)

    result = frappe.db.sql(
        query,
        {
            "company": filters["company"],
            "from_date": from_date,
            "to_date": to_date,
            "account": account_name,
            "voucher_type_values": voucher_type_values if voucher_types else None,
        },
        as_dict=1,
    )

    # Debug: Print the result
    frappe.msgprint(str(result))

    return {
        "debit": result[0]["debit"] if result[0]["debit"] is not None else 0,
        "credit": result[0]["credit"] if result[0]["credit"] is not None else 0,
    }