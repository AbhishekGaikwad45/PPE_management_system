from flask import Blueprint, render_template, request, redirect, url_for, session, flash ,Response
from database.db import get_db, fetchall, fetchone
from datetime import date
from modules.user_admin import has_permission 
import io
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
from openpyxl.utils import get_column_letter
stock_bp = Blueprint('stock', __name__)
_thin = Side(style='thin', color='C7CDD4')
_border = Border(left=_thin, right=_thin, top=_thin, bottom=_thin)
_ctr = Alignment(horizontal='center', vertical='center', wrap_text=True)
_left = Alignment(horizontal='left', vertical='center', wrap_text=True)




# ── index() route — permission flags pass kele ─────────────────
@stock_bp.route('/stock')
def index():
    if 'user' not in session:
        return redirect(url_for('auth.login'))
    conn = get_db(); c = conn.cursor()
    c.execute("SELECT * FROM items ORDER BY item_name")
    items = fetchall(c)

    from_date = request.args.get('from_date', '')
    to_date = request.args.get('to_date', '')
    role = session.get("role")
    department = session.get("department")
    is_admin = role in ["Admin", "Super Admin"]

    query = """
        SELECT r.*, i.item_name, i.item_code
        FROM stock_receipts r
        JOIN items i ON r.item_id = i.id
        WHERE 1=1
    """

    params = []

    # Department filter only for department users
    if not is_admin:
        dept_variants = []
        if department:
            dept_variants.append(department.lower())
        assigned = session.get("assigned_departments") or []
        for d in assigned:
            if d and d.lower() not in dept_variants:
                dept_variants.append(d.lower())
        if dept_variants:
            query += " AND LOWER(r.department) = ANY(%s)"
            params.append(dept_variants)

    if from_date:
        query += " AND r.receipt_date >= %s"
        params.append(from_date)

    if to_date:
        query += " AND r.receipt_date <= %s"
        params.append(to_date)

    query += " ORDER BY r.receipt_date DESC, r.id DESC LIMIT 200"

    c.execute(query, tuple(params))
    receipts = fetchall(c)
    conn.close()

    can_create = has_permission('can_create')
    can_edit = has_permission('can_edit')
    can_delete = has_permission('can_delete')

    departments_list = []
    if is_admin:
        try:
            from modules.user_admin import get_departments
            departments_list = get_departments()
        except Exception:
            c.execute("SELECT DISTINCT department FROM stock_receipts WHERE department IS NOT NULL AND TRIM(department) != ''")
            departments_list = [r["department"] for r in fetchall(c)]
    else:
        dept = session.get("department")
        if dept:
            departments_list.append(dept)
        assigned = session.get("assigned_departments") or []
        for d in assigned:
            if d and not any(x.lower() == d.lower() for x in departments_list):
                departments_list.append(d)

    return render_template('stock.html', items=items, receipts=receipts, today=date.today(),
                            can_create=can_create, can_edit=can_edit, can_delete=can_delete,
                            from_date=from_date, to_date=to_date, departments_list=departments_list)


# ── receive() route — can_create check add kela ─────────────────
@stock_bp.route('/stock/receive', methods=['POST'])
def receive():
    if 'user' not in session:
        return redirect(url_for('auth.login'))
    if not has_permission('can_create'):                       # ← ADD
        flash('You do not have permission to receive stock.', 'danger')
        return redirect(url_for('stock.index'))
    conn = get_db(); c = conn.cursor()

    item_id = request.form.get('item_id')
    receipt_date = request.form.get('receipt_date')
    grn_no = request.form.get('grn_no')
    qty = int(request.form.get('qty', 0))
    remarks = request.form.get('remarks')
    received_by = session.get('user')
    role = session.get("role")
    is_admin = role in ["Admin", "Super Admin"]

    req_dept = request.form.get("department")
    if is_admin:
        department = req_dept.strip() if req_dept and req_dept.strip() else session.get("department")
    else:
        allowed_depts = []
        user_dept = session.get("department")
        if user_dept:
            allowed_depts.append(user_dept)
        assigned = session.get("assigned_departments") or []
        for d in assigned:
            if d and not any(x.lower() == d.lower() for x in allowed_depts):
                allowed_depts.append(d)

        if req_dept and req_dept.strip() and any(x.lower() == req_dept.strip().lower() for x in allowed_depts):
            department = req_dept.strip()
        else:
            department = user_dept

    c.execute("""INSERT INTO stock_receipts (receipt_date, item_id, qty, grn_no, received_by, remarks,department)
                 VALUES (%s,%s,%s,%s,%s,%s,%s)""",
              (receipt_date, item_id, qty, grn_no, received_by, remarks,department))
    c.execute("UPDATE items SET stock = stock + %s WHERE id=%s", (qty, item_id))

    conn.commit()
    conn.close()
    flash('Stock received successfully.', 'success')
    return redirect(url_for('stock.index'))


# ── edit() route — can_edit check add kela ──────────────────────
@stock_bp.route('/stock/edit/<int:id>', methods=['POST'])
def edit(id):
    if 'user' not in session:
        return redirect(url_for('auth.login'))
    if not has_permission('can_edit'):                         # ← ADD
        flash('You do not have permission to edit receipts.', 'danger')
        return redirect(url_for('stock.index'))
    conn = get_db(); c = conn.cursor()

    c.execute("SELECT * FROM stock_receipts WHERE id=%s", (id,))
    old = fetchone(c)
    if not old:
        conn.close()
        flash('Receipt not found.', 'danger')
        return redirect(url_for('stock.index'))

    is_admin = session.get('role') in ('Admin', 'Super Admin')
    if not is_admin:
        from modules.user_admin import get_user_dept_variants
        dept_variants = get_user_dept_variants() or []
        rec_dept = (old.get('department') or '').strip().lower()
        if rec_dept not in dept_variants:
            conn.close()
            flash('Access denied: You cannot edit receipts belonging to another department.', 'danger')
            return redirect(url_for('stock.index'))

    receipt_date = request.form.get('receipt_date')
    grn_no = request.form.get('grn_no')
    qty = int(request.form.get('qty', 0))
    remarks = request.form.get('remarks')
    req_dept = request.form.get('department')
    qty_diff = qty - old['qty']

    if req_dept and req_dept.strip():
        c.execute("""UPDATE stock_receipts SET receipt_date=%s, grn_no=%s, qty=%s, remarks=%s, department=%s
                     WHERE id=%s""", (receipt_date, grn_no, qty, remarks, req_dept.strip(), id))
    else:
        c.execute("""UPDATE stock_receipts SET receipt_date=%s, grn_no=%s, qty=%s, remarks=%s
                     WHERE id=%s""", (receipt_date, grn_no, qty, remarks, id))
    c.execute("UPDATE items SET stock = stock + %s WHERE id=%s", (qty_diff, old['item_id']))

    conn.commit()
    conn.close()
    flash('Receipt updated successfully.', 'success')
    return redirect(url_for('stock.index'))


# ── delete() route — can_delete check add kela ──────────────────
@stock_bp.route('/stock/delete/<int:id>', methods=['POST'])
def delete(id):
    if 'user' not in session:
        return redirect(url_for('auth.login'))
    if not has_permission('can_delete'):                       # ← ADD
        flash('You do not have permission to delete receipts.', 'danger')
        return redirect(url_for('stock.index'))
    conn = get_db(); c = conn.cursor()

    c.execute("SELECT * FROM stock_receipts WHERE id=%s", (id,))
    rec = fetchone(c)
    if not rec:
        conn.close()
        flash('Receipt not found.', 'danger')
        return redirect(url_for('stock.index'))

    is_admin = session.get('role') in ('Admin', 'Super Admin')
    if not is_admin:
        from modules.user_admin import get_user_dept_variants
        dept_variants = get_user_dept_variants() or []
        rec_dept = (rec.get('department') or '').strip().lower()
        if rec_dept not in dept_variants:
            conn.close()
            flash('Access denied: You cannot delete receipts belonging to another department.', 'danger')
            return redirect(url_for('stock.index'))

    c.execute("DELETE FROM stock_receipts WHERE id=%s", (id,))
    c.execute("UPDATE items SET stock = stock - %s WHERE id=%s", (rec['qty'], rec['item_id']))

    conn.commit()
    conn.close()
    flash('Receipt deleted successfully.', 'success')
    return redirect(url_for('stock.index'))

@stock_bp.route('/stock/ledger')
def ledger():
    if 'user' not in session:
        return redirect(url_for('auth.login'))

    conn = get_db()
    c = conn.cursor()

    item_id = request.args.get('item_id')

    role = session.get("role")
    department = session.get("department")
    is_admin = role in ["Admin", "Super Admin"]

    # ----------------------------
    # Load Items
    # ----------------------------
    if is_admin:
        c.execute("""
            SELECT *
            FROM items
            ORDER BY item_name
        """)
    else:
        c.execute("""
            SELECT i.id, i.item_name, i.unit,
                   COALESCE((SELECT SUM(qty) FROM stock_receipts WHERE item_id=i.id AND department=%s), 0) -
                   COALESCE((SELECT SUM(qty) FROM issue_register WHERE item_id=i.id AND department=%s), 0) AS stock
            FROM items i
            WHERE i.id IN (SELECT item_id FROM stock_receipts WHERE department=%s)
            ORDER BY i.item_name
        """, (department, department, department))

    items = fetchall(c)

    ledger_data = []
    selected_item = None

    # ----------------------------
    # Load Ledger
    # ----------------------------
    if item_id:

        # Validate selected item
        if is_admin:
            c.execute(
                "SELECT * FROM items WHERE id=%s",
                (item_id,)
            )
        else:
            c.execute("""
                SELECT i.id, i.item_name, i.unit,
                       COALESCE((SELECT SUM(qty) FROM stock_receipts WHERE item_id=i.id AND department=%s), 0) -
                       COALESCE((SELECT SUM(qty) FROM issue_register WHERE item_id=i.id AND department=%s), 0) AS stock
                FROM items i
                WHERE i.id=%s
            """, (department, department, item_id))

        selected_item = fetchone(c)

        if selected_item:

            # ----------------------------
            # Receipts
            # ----------------------------
            if is_admin:
                c.execute("""
                    SELECT
                        receipt_date AS txn_date,
                        qty,
                        'Receipt' AS type,
                        grn_no AS ref
                    FROM stock_receipts
                    WHERE item_id=%s
                """, (item_id,))
            else:
                c.execute("""
                    SELECT
                        receipt_date AS txn_date,
                        qty,
                        'Receipt' AS type,
                        grn_no AS ref
                    FROM stock_receipts
                    WHERE item_id=%s
                      AND department=%s
                """, (item_id, department))

            receipts = fetchall(c)

            # ----------------------------
            # Issues
            # ----------------------------
            if is_admin:
                c.execute("""
                    SELECT
                        i.issue_date AS txn_date,
                        i.qty,
                        'Issue' AS type,
                        e.name AS ref
                    FROM issue_register i
                    JOIN employees e
                        ON i.employee_id = e.id
                    WHERE i.item_id=%s
                """, (item_id,))
            else:
                c.execute("""
                    SELECT
                        i.issue_date AS txn_date,
                        i.qty,
                        'Issue' AS type,
                        e.name AS ref
                    FROM issue_register i
                    JOIN employees e
                        ON i.employee_id = e.id
                    WHERE i.item_id=%s
                      AND i.department=%s
                """, (item_id, department))

            issues = fetchall(c)

            # ----------------------------
            # Merge & Balance
            # ----------------------------
            ledger_data = sorted(
                receipts + issues,
                key=lambda x: x["txn_date"]
            )

            running_balance = 0

            for row in ledger_data:
                if row["type"] == "Receipt":
                    running_balance += row["qty"]
                    row["in_qty"] = row["qty"]
                    row["out_qty"] = ""
                else:
                    running_balance -= row["qty"]
                    row["in_qty"] = ""
                    row["out_qty"] = row["qty"]

                row["balance"] = running_balance

    conn.close()

    return render_template(
        "ledger.html",
        items=items,
        ledger_data=ledger_data,
        selected_item=selected_item,
        item_id=item_id
    )

@stock_bp.route('/stock/download')
def download():
    if 'user' not in session:
        return redirect(url_for('auth.login'))

    conn = get_db(); c = conn.cursor()

    from_date = request.args.get('from_date', '')
    to_date = request.args.get('to_date', '')
    role = session.get("role")
    department = session.get("department")
    is_admin = role in ["Admin", "Super Admin"]

    query = """
        SELECT r.receipt_date,
            r.grn_no,
            r.department,
            i.item_name,
            i.item_code,
            r.qty,
            i.unit,
            r.received_by,
            r.remarks
        FROM stock_receipts r
        JOIN items i ON r.item_id = i.id
        WHERE 1=1
        """

    params = []

    if not is_admin:
        dept_variants = []
        if department:
            dept_variants.append(department.lower())
        assigned = session.get("assigned_departments") or []
        for d in assigned:
            if d and d.lower() not in dept_variants:
                dept_variants.append(d.lower())
        if dept_variants:
            query += " AND LOWER(r.department) = ANY(%s)"
            params.append(dept_variants)

    if from_date:
        query += " AND r.receipt_date >= %s"
        params.append(from_date)

    if to_date:
        query += " AND r.receipt_date <= %s"
        params.append(to_date)

    query += " ORDER BY r.receipt_date DESC, r.id DESC LIMIT 200"

    c.execute(query, tuple(params))
    rows = fetchall(c)
    conn.close()

    wb = Workbook()
    ws = wb.active
    ws.title = 'Stock Receipts'

    headers = ['Date', 'GRN No', 'Department', 'Item Name', 'Item Code', 'Qty', 'Unit', 'Received By', 'Remarks']

    ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=len(headers))
    title_cell = ws.cell(1, 1, f'Stock Receipt Report ({from_date or "All"} to {to_date or "All"})')
    title_cell.font = Font(bold=True, size=13, color='2C3E50')
    title_cell.alignment = _ctr
    title_cell.fill = PatternFill('solid', fgColor='F6F8FB')
    for col in range(2, len(headers) + 1):
        ws.cell(1, col).fill = PatternFill('solid', fgColor='F6F8FB')

    for idx, h in enumerate(headers, start=1):
        cell = ws.cell(2, idx, h)
        cell.font = Font(bold=True, color='FFFFFF')
        cell.fill = PatternFill('solid', fgColor='2C3E50')
        cell.alignment = _ctr
        cell.border = _border

    row_idx = 3
    for r in rows:
        values = [
            r['receipt_date'], r['grn_no'] or '', r['department'] or '', r['item_name'], r['item_code'] or '',
            r['qty'], r.get('unit', '') or '', r['received_by'] or '', r['remarks'] or '',
        ]
        for col_idx, val in enumerate(values, start=1):
            cell = ws.cell(row_idx, col_idx, val)
            cell.border = _border
            cell.alignment = _left if col_idx in (4, 9) else _ctr
        row_idx += 1

    for col in range(1, len(headers) + 1):
        ws.column_dimensions[get_column_letter(col)].width = 16
    ws.column_dimensions['D'].width = 24
    ws.column_dimensions['I'].width = 28
    ws.freeze_panes = 'A3'

    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)

    fname = f'Stock_Receipt_Report_{from_date or "all"}_to_{to_date or "all"}.xlsx'
    return Response(
        buf.getvalue(),
        mimetype='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
        headers={'Content-Disposition': f'attachment; filename="{fname}"'},
    )