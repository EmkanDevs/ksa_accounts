import frappe
from frappe import _
from frappe.utils.data import getdate


def execute(filters=None):
    columns, data = get_columns(), get_data(filters)
    return columns, data


# ---------------------------------------------------------------------------
# Optimised get_data.
# Old version: one frappe.get_doc("Account") + one GL Entry query per account
# (plus two extra GL queries per "Purchases" account that includes VAT).
# New version: account fields are read in 2 bulk queries, and GL totals are read
# with one grouped query per (account type, distinct voucher-type filter).
# The SQL still does the SUM, so results are identical to the old code.
# The old get_data is kept below as comments, and the old helper functions
# (get_account_value, get_purchase_account_value, get_vat_on_expense_account_value)
# are left in the file unchanged but are no longer called.
# ---------------------------------------------------------------------------

KSA_GROUPS = [
    "Sales",
    "International Sales",
    "VAT on Sales",
    "Purchases",
    "International Purchase",
    "VAT on Expense",
    "VAT on Purchases",
]


def _load_account_info(names):
    """Bulk replacement for frappe.get_doc("Account", name) in the loops.

    Returns {account: _dict(custom_include_vat, custom_reverse_calculate_purchase_amount,
    custom_vat_percentage, custom_voucher_type=[_dict(voucher_name=...)])}
    """
    if not names:
        return {}

    rows = frappe.get_all(
        "Account",
        filters={"name": ["in", list(names)]},
        fields=[
            "name",
            "custom_include_vat",
            "custom_reverse_calculate_purchase_amount",
            "custom_vat_percentage",
        ],
    )
    info = {r.name: frappe._dict(r, custom_voucher_type=[]) for r in rows}

    voucher_rows = frappe.get_all(
        "Voucher Type",
        filters={
            "parent": ["in", list(names)],
            "parenttype": "Account",
            "parentfield": "custom_voucher_type",
        },
        fields=["parent", "voucher_name"],
        order_by="idx asc",
    )
    for v in voucher_rows:
        if v.parent in info:
            info[v.parent].custom_voucher_type.append(frappe._dict(voucher_name=v.voucher_name))

    return info


def _gl_totals(filters, accounts, info, joins="", extra_where=""):
    """Debit/credit totals for many accounts at once.

    Same filters as the old per-account queries (company, not cancelled, date range,
    account, optional voucher types). Accounts that share the same voucher-type
    filter are summed together in one grouped query. Returns {account: {"debit", "credit"}}
    with 0 where there are no entries, like the old code.
    """
    from_date = getdate(filters["from_date"])
    to_date = getdate(filters["to_date"])

    by_filter = {}
    for account in accounts:
        voucher_types = info[account].custom_voucher_type
        # Skip blank rows: voucher_name is not mandatory, and sorting None with str fails
        key = tuple(sorted({v.voucher_name for v in voucher_types if v.voucher_name}))
        by_filter.setdefault(key, []).append(account)

    totals = {account: {"debit": 0, "credit": 0} for account in accounts}

    for voucher_names, names in by_filter.items():
        voucher_filter = "AND gl.voucher_type IN %(voucher_type_values)s" if voucher_names else ""
        rows = frappe.db.sql(
            f"""
            SELECT
                gl.account,
                SUM(gl.debit_in_account_currency) AS debit,
                SUM(gl.credit_in_account_currency) AS credit
            FROM `tabGL Entry` gl
            {joins}
            WHERE
                gl.company = %(company)s AND
                gl.is_cancelled = 0 AND
                gl.posting_date BETWEEN %(from_date)s AND %(to_date)s AND
                gl.account IN %(accounts)s
                {voucher_filter}
                {extra_where}
            GROUP BY gl.account
            """,
            {
                "company": filters["company"],
                "from_date": from_date,
                "to_date": to_date,
                "accounts": tuple(names),
                "voucher_type_values": voucher_names if voucher_names else None,
            },
            as_dict=1,
        )
        for r in rows:
            totals[r["account"]] = {
                "debit": r["debit"] if r["debit"] is not None else 0,
                "credit": r["credit"] if r["credit"] is not None else 0,
            }

    return totals


# Same condition as the old get_purchase_account_value, as a subquery that runs once
# instead of a separate DISTINCT query + a huge IN (...) list for every account.
_PURCHASE_VOUCHER_SUBQUERY = """
    AND gl.voucher_no IN (
        SELECT g2.voucher_no
        FROM `tabGL Entry` g2
        INNER JOIN `tabAccount` a2 ON g2.account = a2.name
        WHERE g2.company = %(company)s
            AND g2.is_cancelled = 0
            AND g2.posting_date BETWEEN %(from_date)s AND %(to_date)s
            AND a2.ksa_account_type IN ('VAT on Purchase', 'VAT on Expense')
    )
"""

# Same as the old get_vat_on_expense_account_value: ignore Vat Payable journal entries.
_EXPENSE_JOIN = """
    LEFT JOIN `tabJournal Entry` je
        ON gl.voucher_no = je.name AND gl.voucher_type = 'Journal Entry'
"""
_EXPENSE_WHERE = "AND (gl.voucher_type != 'Journal Entry' OR je.voucher_type != 'Vat Payable')"


def get_data(filters):
    data = []

    # Same get_accounts() calls as before (7 small queries)
    accounts = {group: get_accounts(group) for group in KSA_GROUPS}
    all_names = [a.name for group in KSA_GROUPS for a in accounts[group]]
    info = _load_account_info(all_names)

    # Split the accounts by which of the three old value functions applied to them
    purchase_vat_names = [
        a.name for a in accounts["Purchases"] if info[a.name].custom_include_vat == 1
    ]
    expense_names = [a.name for a in accounts["VAT on Expense"]]
    plain_names = [n for n in all_names if n not in set(purchase_vat_names) | set(expense_names)]

    value_of = {}
    value_of.update(_gl_totals(filters, plain_names, info))
    value_of.update(
        _gl_totals(filters, purchase_vat_names, info, extra_where=_PURCHASE_VOUCHER_SUBQUERY)
    )
    value_of.update(
        _gl_totals(filters, expense_names, info, joins=_EXPENSE_JOIN, extra_where=_EXPENSE_WHERE)
    )

    # Sales Heading
    grand_total_sales_amount = 0
    grand_total_sales_adjustment_amount = 0
    grand_total_sales_vat = 0

    append_data(data, "VAT on Sales", "", "", "")

    # Getting Sales
    sales_data = {}

    for account in accounts["Sales"]:
        result = value_of[account.name]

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
    for account in accounts["International Sales"]:
        result = value_of[account.name]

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
    for account in accounts["VAT on Sales"]:
        result = value_of[account.name]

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
    purchases_data = {}

    for account in accounts["Purchases"]:
        result = value_of[account.name]
        if account.ksa_account_title in purchases_data:
            purchases_data[account.ksa_account_title]["amount"] += result["debit"]  # noqa
            purchases_data[account.ksa_account_title]["adjustment"] += result["credit"]  # noqa
        else:
            purchases_data[account.ksa_account_title] = {
                "amount": result["debit"],
                "adjustment": result["credit"],
                "vat": 0,
            }

    for account in accounts["International Purchase"]:
        result = value_of[account.name]

        if account.ksa_account_title in purchases_data:
            purchases_data[account.ksa_account_title]["amount"] += result["credit"]  # noqa
        else:
            purchases_data[account.ksa_account_title] = {
                "amount": result["credit"],
                "adjustment": 0,
                "vat": 0,
            }

    # Getting VAT on Expense
    for account in accounts["VAT on Expense"]:
        acc_doc = info[account.name]
        result = value_of[account.name]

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
    for account in accounts["VAT on Purchases"]:
        result = value_of[account.name]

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


# ---- OLD get_data (kept for reference, commented out) ----
# def get_data(filters):
#     data = []
#     # Sales Heading
#     grand_total_sales_amount = 0
#     grand_total_sales_adjustment_amount = 0
#     grand_total_sales_vat = 0
#
#     append_data(data, "VAT on Sales", "", "", "")
#
#     # Getting Sales
#     sales_accounts = get_accounts("Sales")
#     sales_data = {}
#
#     for account in sales_accounts:
#         acc_doc = frappe.get_doc("Account", account.name)
#         result = get_account_value(filters, account.name, acc_doc.custom_voucher_type)  # noqa
#
#         if account.ksa_account_title in sales_data:
#             sales_data[account.ksa_account_title]["amount"] += result["credit"]
#             sales_data[account.ksa_account_title]["adjustment"] += result["debit"]  # noqa
#         else:
#             sales_data[account.ksa_account_title] = {
#                 "amount": result["credit"],
#                 "adjustment": result["debit"],
#                 "vat": 0,
#             }
#
#     # Getting International Sales
#     interantion_sales = get_accounts("International Sales")
#     for account in interantion_sales:
#         acc_doc = frappe.get_doc("Account", account.name)
#         result = get_account_value(filters, account.name, acc_doc.custom_voucher_type)  # noqa
#
#         if account.ksa_account_title in sales_data:
#             sales_data[account.ksa_account_title]["amount"] += result["debit"]
#             sales_data[account.ksa_account_title]["adjustment"] += result["credit"]  # noqa
#         else:
#             sales_data[account.ksa_account_title] = {
#                 "amount": result["debit"],
#                 "adjustment": result["credit"],
#                 "vat": 0,
#             }
#
#     # Getting VAT on Sales
#     vat_sales_accounts = get_accounts("VAT on Sales")
#     for account in vat_sales_accounts:
#         acc_doc = frappe.get_doc("Account", account.name)
#         result = get_account_value(filters, account.name, acc_doc.custom_voucher_type)  # noqa
#
#         if account.ksa_account_title in sales_data:
#             sales_data[account.ksa_account_title]["vat"] += (
#                 result["credit"] - result["debit"]
#             )  # noqa
#         else:
#             sales_data[account.ksa_account_title] = {
#                 "amount": 0,
#                 "adjustment": 0,
#                 "vat": result["credit"] - result["debit"],
#             }
#
#     for key, value in sales_data.items():
#         value["amount"] = value.get("amount", 0)
#         value["adjustment"] = value.get("adjustment", 0)
#         value["vat"] = value.get("vat", 0)
#
#         append_data(data, key, value["amount"], value["adjustment"], value["vat"])  # noqa
#         grand_total_sales_amount += value["amount"]
#         grand_total_sales_adjustment_amount += value["adjustment"]
#         grand_total_sales_vat += value["vat"]
#
#     # Sales Grand Total
#     append_data(
#         data,
#         "Grand Total",
#         grand_total_sales_amount,
#         grand_total_sales_adjustment_amount,
#         grand_total_sales_vat,
#     )
#
#     # Blank Line
#     append_data(data, "", "", "", "")
#
#     # Purchase Heading
#     grand_total_purchase_amount = 0
#     grand_total_purchase_adjustment_amount = 0
#     grand_total_purchase_vat = 0
#
#     append_data(data, "VAT on Purchases", "", "", "")
#
#     # Getting Purchases
#     purchases_accounts = get_accounts("Purchases")
#     purchases_data = {}
#
#     for account in purchases_accounts:
#         acc_doc = frappe.get_doc("Account", account.name)
#
#         if acc_doc.custom_include_vat == 1:
#             result = get_purchase_account_value(
#                 filters, account.name, acc_doc.custom_voucher_type
#             )  # noqa
#         else:
#             result = get_account_value(
#                 filters, account.name, acc_doc.custom_voucher_type
#             )  # noqa
#         if account.ksa_account_title in purchases_data:
#             purchases_data[account.ksa_account_title]["amount"] += result["debit"]  # noqa
#             purchases_data[account.ksa_account_title]["adjustment"] += result["credit"]  # noqa
#         else:
#             purchases_data[account.ksa_account_title] = {
#                 "amount": result["debit"],
#                 "adjustment": result["credit"],
#                 "vat": 0,
#             }
#
#     int_pur = get_accounts("International Purchase")
#     for account in int_pur:
#         acc_doc = frappe.get_doc("Account", account.name)
#         result = get_account_value(filters, account.name, acc_doc.custom_voucher_type)  # noqa
#
#         if account.ksa_account_title in purchases_data:
#             purchases_data[account.ksa_account_title]["amount"] += result["credit"]  # noqa
#         else:
#             purchases_data[account.ksa_account_title] = {
#                 "amount": result["credit"],
#                 "adjustment": 0,
#                 "vat": 0,
#             }
#
#     # Getting VAT on Expense
#     vat_expense_accounts = get_accounts("VAT on Expense")
#     for account in vat_expense_accounts:
#         acc_doc = frappe.get_doc("Account", account.name)
#         result = get_vat_on_expense_account_value(
#             filters, account.name, acc_doc.custom_voucher_type
#         )  # noqa
#
#         if account.ksa_account_title in purchases_data:
#             purchases_data[account.ksa_account_title]["vat"] += (
#                 result["debit"] - result["credit"]
#             )  # noqa
#             if acc_doc.custom_reverse_calculate_purchase_amount:
#                 vat_percentage = acc_doc.custom_vat_percentage
#                 purchases_data[account.ksa_account_title]["amount"] += (
#                     result["debit"] - result["credit"]
#                 ) / (vat_percentage / 100)  # noqa
#         else:
#             purchases_data[account.ksa_account_title] = {
#                 "amount": 0,
#                 "adjustment": 0,
#                 "vat": result["debit"] - result["credit"],
#             }
#             if acc_doc.custom_reverse_calculate_purchase_amount:
#                 vat_percentage = acc_doc.custom_vat_percentage
#                 purchases_data[account.ksa_account_title]["amount"] += (
#                     result["debit"] - result["credit"]
#                 ) / (vat_percentage / 100)  # noqa
#
#     # Getting VAT on Purchases
#     vat_purchases_accounts = get_accounts("VAT on Purchases")
#     for account in vat_purchases_accounts:
#         acc_doc = frappe.get_doc("Account", account.name)
#         result = get_account_value(filters, account.name, acc_doc.custom_voucher_type)  # noqa
#
#         if account.ksa_account_title in purchases_data:
#             purchases_data[account.ksa_account_title]["vat"] += (
#                 result["debit"] - result["credit"]
#             )  # noqa
#         else:
#             purchases_data[account.ksa_account_title] = {
#                 "amount": 0,
#                 "adjustment": 0,
#                 "vat": result["debit"] - result["credit"],
#             }
#
#     for key, value in purchases_data.items():
#         value["amount"] = value.get("amount", 0)
#         value["adjustment"] = value.get("adjustment", 0)
#         value["vat"] = value.get("vat", 0)
#
#         append_data(data, key, value["amount"], value["adjustment"], value["vat"])  # noqa
#         grand_total_purchase_amount += value["amount"]
#         grand_total_purchase_adjustment_amount += value["adjustment"]
#         grand_total_purchase_vat += value["vat"]
#
#     # Purchase Grand Total
#     append_data(
#         data,
#         "Grand Total",
#         grand_total_purchase_amount,
#         grand_total_purchase_adjustment_amount,
#         grand_total_purchase_vat,
#     )
#
#     # Calculate VAT Difference
#     total_tax_difference = grand_total_sales_vat - grand_total_purchase_vat
#
#     append_data(
#         data,
#         "Difference Amount",
#         0,
#         0,
#         total_tax_difference,
#     )
#
#     return data
#
#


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
