import frappe
from frappe import _
from frappe.utils.data import getdate


def execute(filters=None):
    columns, data = get_columns(), get_data(filters)
    return columns, data


def get_data(filters):
    data = []
    # Sales Heading
    grand_total_sales_amount = 0
    grand_total_sales_adjustment_amount = 0
    grand_total_sales_vat = 0

    append_data(data, "VAT on Sales", "", "", "")

    # Getting Sales
    sales_accounts = get_accounts("Sales")
    sales_data = {}

    for account in sales_accounts:
        acc_doc = frappe.get_doc("Account", account.name)
        result = get_account_value(filters, account.name, acc_doc.custom_voucher_type)  # noqa

        if account.ksa_account_title in sales_data:
            sales_data[account.ksa_account_title]["amount"] += result["credit"]
            sales_data[account.ksa_account_title]["adjustment"] += result["debit"]  # noqa
        else:
            sales_data[account.ksa_account_title] = {
                "amount": result["credit"],
                "adjustment": result["debit"],
                "vat": 0,
            }

    # Getting International Sales
    interantion_sales = get_accounts("International Sales")
    for account in interantion_sales:
        acc_doc = frappe.get_doc("Account", account.name)
        result = get_account_value(filters, account.name, acc_doc.custom_voucher_type)  # noqa

        if account.ksa_account_title in sales_data:
            sales_data[account.ksa_account_title]["amount"] += result["debit"]
            sales_data[account.ksa_account_title]["adjustment"] += result["credit"]  # noqa
        else:
            sales_data[account.ksa_account_title] = {
                "amount": result["debit"],
                "adjustment": result["credit"],
                "vat": 0,
            }

    # Getting VAT on Sales
    vat_sales_accounts = get_accounts("VAT on Sales")
    for account in vat_sales_accounts:
        acc_doc = frappe.get_doc("Account", account.name)
        result = get_account_value(filters, account.name, acc_doc.custom_voucher_type)  # noqa

        if account.ksa_account_title in sales_data:
            sales_data[account.ksa_account_title]["vat"] += (
                result["credit"] - result["debit"]
            )  # noqa
        else:
            sales_data[account.ksa_account_title] = {
                "amount": 0,
                "adjustment": 0,
                "vat": result["credit"] - result["debit"],
            }

    for key, value in sales_data.items():
        value["amount"] = value.get("amount", 0)
        value["adjustment"] = value.get("adjustment", 0)
        value["vat"] = value.get("vat", 0)

        append_data(data, key, value["amount"], value["adjustment"], value["vat"])  # noqa
        grand_total_sales_amount += value["amount"]
        grand_total_sales_adjustment_amount += value["adjustment"]
        grand_total_sales_vat += value["vat"]

    # Sales Grand Total
    append_data(
        data,
        "Grand Total",
        grand_total_sales_amount,
        grand_total_sales_adjustment_amount,
        grand_total_sales_vat,
    )

    # Blank Line
    append_data(data, "", "", "", "")

    # Purchase Heading
    grand_total_purchase_amount = 0
    grand_total_purchase_adjustment_amount = 0
    grand_total_purchase_vat = 0

    append_data(data, "VAT on Purchases", "", "", "")

    # Getting Purchases
    purchases_accounts = get_accounts("Purchases")
    purchases_data = {}

    for account in purchases_accounts:
        acc_doc = frappe.get_doc("Account", account.name)

        if acc_doc.custom_include_vat == 1:
            result = get_purchase_account_value(
                filters, account.name, acc_doc.custom_voucher_type
            )  # noqa
        else:
            result = get_account_value(
                filters, account.name, acc_doc.custom_voucher_type
            )  # noqa
        if account.ksa_account_title in purchases_data:
            purchases_data[account.ksa_account_title]["amount"] += result["debit"]  # noqa
            purchases_data[account.ksa_account_title]["adjustment"] += result["credit"]  # noqa
        else:
            purchases_data[account.ksa_account_title] = {
                "amount": result["debit"],
                "adjustment": result["credit"],
                "vat": 0,
            }

    int_pur = get_accounts("International Purchase")
    for account in int_pur:
        acc_doc = frappe.get_doc("Account", account.name)
        result = get_account_value(filters, account.name, acc_doc.custom_voucher_type)  # noqa

        if account.ksa_account_title in purchases_data:
            purchases_data[account.ksa_account_title]["amount"] += result["credit"]  # noqa
        else:
            purchases_data[account.ksa_account_title] = {
                "amount": result["credit"],
                "adjustment": 0,
                "vat": 0,
            }

    # Getting VAT on Expense
    vat_expense_accounts = get_accounts("VAT on Expense")
    for account in vat_expense_accounts:
        acc_doc = frappe.get_doc("Account", account.name)
        result = get_vat_on_expense_account_value(
            filters, account.name, acc_doc.custom_voucher_type
        )  # noqa

        if account.ksa_account_title in purchases_data:
            purchases_data[account.ksa_account_title]["vat"] += (
                result["debit"] - result["credit"]
            )  # noqa
            if acc_doc.custom_reverse_calculate_purchase_amount:
                vat_percentage = acc_doc.custom_vat_percentage
                purchases_data[account.ksa_account_title]["amount"] += (
                    result["debit"] - result["credit"]
                ) / (vat_percentage / 100)  # noqa
        else:
            purchases_data[account.ksa_account_title] = {
                "amount": 0,
                "adjustment": 0,
                "vat": result["debit"] - result["credit"],
            }
            if acc_doc.custom_reverse_calculate_purchase_amount:
                vat_percentage = acc_doc.custom_vat_percentage
                purchases_data[account.ksa_account_title]["amount"] += (
                    result["debit"] - result["credit"]
                ) / (vat_percentage / 100)  # noqa

    # Getting VAT on Purchases
    vat_purchases_accounts = get_accounts("VAT on Purchases")
    for account in vat_purchases_accounts:
        acc_doc = frappe.get_doc("Account", account.name)
        result = get_account_value(filters, account.name, acc_doc.custom_voucher_type)  # noqa

        if account.ksa_account_title in purchases_data:
            purchases_data[account.ksa_account_title]["vat"] += (
                result["debit"] - result["credit"]
            )  # noqa
        else:
            purchases_data[account.ksa_account_title] = {
                "amount": 0,
                "adjustment": 0,
                "vat": result["debit"] - result["credit"],
            }

    for key, value in purchases_data.items():
        value["amount"] = value.get("amount", 0)
        value["adjustment"] = value.get("adjustment", 0)
        value["vat"] = value.get("vat", 0)

        append_data(data, key, value["amount"], value["adjustment"], value["vat"])  # noqa
        grand_total_purchase_amount += value["amount"]
        grand_total_purchase_adjustment_amount += value["adjustment"]
        grand_total_purchase_vat += value["vat"]

    # Purchase Grand Total
    append_data(
        data,
        "Grand Total",
        grand_total_purchase_amount,
        grand_total_purchase_adjustment_amount,
        grand_total_purchase_vat,
    )

    # Calculate VAT Difference
    total_tax_difference = grand_total_sales_vat - grand_total_purchase_vat

    append_data(
        data,
        "Difference Amount",
        0,
        0,
        total_tax_difference,
    )

    return data


def get_columns():
    return [
        {"fieldname": "title", "label": _("Title"), "fieldtype": "Data", "width": 300},  # noqa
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

    Get sum of debit and credit between the given date range,
    filtered by voucher type if provided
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
            "voucher_type_values": voucher_type_values if voucher_types else None,  # noqa
        },
        as_dict=1,
    )

    return {
        "debit": result[0]["debit"] if result[0]["debit"] is not None else 0,
        "credit": result[0]["credit"] if result[0]["credit"] is not None else 0,
    }


def get_purchase_account_value(filters, account_name, voucher_types):
    """(dict, string, list) => dict

    Get sum of debit and credit between the given date range,
    filtered by voucher type if provided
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
    # Extract voucher_nos
    voucher_nos = [row["voucher_no"] for row in initial_result]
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

    result = frappe.db.sql(
        query,
        {
            "company": filters["company"],
            "from_date": from_date,
            "to_date": to_date,
            "account": account_name,
            "voucher_nos": tuple(voucher_nos),  # Use tuple for IN clause
            "voucher_type_values": voucher_type_values if voucher_types else None,  # noqa
        },
        as_dict=1,
    )

    # Debug: Print the result

    return {
        "debit": result[0]["debit"] if result[0]["debit"] is not None else 0,
        "credit": result[0]["credit"] if result[0]["credit"] is not None else 0,  # noqa
    }


def get_vat_on_expense_account_value(filters, account_name, voucher_types):
    """
    Get sum of debit and credit between the given date range,
    filtered by voucher type if provided, and exclude certain entries
    based on Journal Entry's voucher_type.
    """
    from_date = getdate(filters["from_date"])
    to_date = getdate(filters["to_date"])
    # Retrieve voucher types from the child table if provided
    voucher_type_filter = ""
    if voucher_types:
        voucher_type_values = [v.voucher_name for v in voucher_types]
        voucher_type_filter = "AND gl.voucher_type IN %(voucher_type_values)s"

    # Build the base query with placeholders for conditions
    query = f"""
    SELECT
        SUM(gl.debit_in_account_currency) as debit,
        SUM(gl.credit_in_account_currency) as credit
    FROM
        `tabGL Entry` gl
    LEFT JOIN
        `tabJournal Entry` je ON gl.voucher_no = je.name
        AND gl.voucher_type = 'Journal Entry'
    WHERE
        gl.company = %(company)s AND
        gl.is_cancelled = 0 AND
        gl.posting_date BETWEEN %(from_date)s AND %(to_date)s AND
        gl.account = %(account)s
        {voucher_type_filter}
        AND (gl.voucher_type != 'Journal Entry' OR je.voucher_type != 'Vat Payable')  # noqa
    """

    # Execute the query
    result = frappe.db.sql(
        query,
        {
            "company": filters["company"],
            "from_date": from_date,
            "to_date": to_date,
            "account": account_name,
            "voucher_type_values": voucher_type_values if voucher_types else None,  # noqa
        },
        as_dict=1,
    )

    # Return the calculated debit and credit values
    return {
        "debit": result[0]["debit"] if result[0]["debit"] is not None else 0,
        "credit": result[0]["credit"] if result[0]["credit"] is not None else 0,  # noqa
    }
