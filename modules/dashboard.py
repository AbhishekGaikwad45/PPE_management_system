from flask import Blueprint, render_template, session, redirect, url_for
from database.db import get_db, fetchall
from datetime import date, timedelta
import threading
import time


dashboard_bp = Blueprint('dashboard', __name__)

_CACHE_TTL_SECONDS = 60
_dashboard_cache = {}
_dashboard_cache_lock = threading.Lock()


@dashboard_bp.route('/dashboard')
def index():
    if 'user' not in session:
        return redirect(url_for('auth.login'))

    today_dt = date.today()
    today = today_dt.strftime('%Y-%m-%d')
    month = today_dt.strftime('%Y-%m')
    month_start = f"{month}-01"
    month_end = f"{month}-31"
    twelve_months_ago = (today_dt - timedelta(days=365)).strftime('%Y-%m-01')

    role = session.get("role")
    dept = session.get("department")

    is_admin = role in ["Admin", "Super Admin"]

    if not is_admin:
        dept_variants = []
        if dept:
            dept_variants.append(dept.lower())
        assigned = session.get("assigned_departments") or []
        for d in assigned:
            if d and d.lower() not in dept_variants:
                dept_variants.append(d.lower())
    else:
        dept_variants = []

    cache_key = (is_admin, tuple(sorted(dept_variants)), today)
    now_mono = time.monotonic()
    with _dashboard_cache_lock:
        cached = _dashboard_cache.get(cache_key)
        if cached and (now_mono - cached[0]) < _CACHE_TTL_SECONDS:
            return render_template("dashboard.html", **cached[1])

    conn = get_db()
    c = conn.cursor()

    # ==========================
    # Employees
    # ==========================
    if is_admin:
        c.execute("SELECT COUNT(*) FROM employees WHERE status='Active'")
    else:
        c.execute(
            "SELECT COUNT(*) FROM employees WHERE status='Active' AND LOWER(department) = ANY(%s)",
            (dept_variants,)
        )
    total_employees = c.fetchone()[0]

    # ==========================
    # # Total Stock
    # # ==========================
    # if is_admin:
    #    
    #     c.execute("""
    #         SELECT COALESCE(SUM(qty),0)
    #         FROM stock_receipts
    #     """)
    # else:
    #     
    #     c.execute("""
    #         SELECT COALESCE(SUM(qty),0)
    #         FROM stock_receipts
    #         WHERE LOWER(department) = ANY(%s)
    #     """, (dept_variants,))

    # total_stock = c.fetchone()[0]

    # ==========================
    # Issued Today
    # ==========================
    if is_admin:
        c.execute(
            "SELECT COALESCE(SUM(qty),0) FROM issue_register WHERE issue_date=%s",
            (today,)
        )
    else:
        c.execute("""
            SELECT COALESCE(SUM(ir.qty),0)
            FROM issue_register ir
            JOIN employees e ON ir.employee_id=e.id
            WHERE ir.issue_date=%s
            AND LOWER(e.department) = ANY(%s)
        """, (today, dept_variants))

    issued_today = c.fetchone()[0]

    # ==========================
    # Issued Today by Department (admin hover on "Issued Today" KPI)
    # ==========================
    if is_admin:
        c.execute("""
            SELECT e.department, COALESCE(SUM(ir.qty),0) AS total
            FROM issue_register ir
            JOIN employees e ON ir.employee_id=e.id
            WHERE ir.issue_date=%s
            AND e.department IS NOT NULL AND TRIM(e.department) <> ''
            GROUP BY e.department
        """, (today,))
        _raw = fetchall(c)
        _m = {}
        for row in _raw:
            d = row["department"] or ""
            _m[d] = _m.get(d, 0) + (row["total"] or 0)
        issued_today_by_dept = sorted(
            [{"department": k, "total": v} for k, v in _m.items()],
            key=lambda x: -x["total"]
        )
    else:
        issued_today_by_dept = []

    # ==========================
    # Issued This Month
    # ==========================
    if is_admin:
        c.execute(
            "SELECT COALESCE(SUM(qty),0) FROM issue_register WHERE issue_date >= %s AND issue_date <= %s",
            (month_start, month_end)
        )
    else:
        c.execute("""
            SELECT COALESCE(SUM(ir.qty),0)
            FROM issue_register ir
            JOIN employees e ON ir.employee_id=e.id
            WHERE ir.issue_date >= %s AND ir.issue_date <= %s
            AND LOWER(e.department) = ANY(%s)
        """, (month_start, month_end, dept_variants))

    issued_month = c.fetchone()[0]

    # ==========================
    # Issued This Month by Department (admin hover on "This Month" KPI)
    # ==========================
    if is_admin:
        c.execute("""
            SELECT e.department, COALESCE(SUM(ir.qty),0) AS total
            FROM issue_register ir
            JOIN employees e ON ir.employee_id=e.id
            WHERE ir.issue_date >= %s AND ir.issue_date <= %s
            AND e.department IS NOT NULL AND TRIM(e.department) <> ''
            GROUP BY e.department
        """, (month_start, month_end))
        _raw = fetchall(c)
        _m = {}
        for row in _raw:
            d = row["department"] or ""
            _m[d] = _m.get(d, 0) + (row["total"] or 0)
        issued_month_by_dept = sorted(
            [{"department": k, "total": v} for k, v in _m.items()],
            key=lambda x: -x["total"]
        )
    else:
        issued_month_by_dept = []

    # ==========================
    # Low Stock
    # ==========================
    if is_admin:
        c.execute("""
            SELECT item_name,
                   stock,
                   min_stock,
                   'All' AS departments
            FROM items
            WHERE stock <= min_stock
            AND min_stock > 0
            ORDER BY stock ASC
        """)
    else:
        c.execute("""
            SELECT DISTINCT
                i.item_name,
                i.stock,
                i.min_stock
            FROM items i
            JOIN issue_register ir
                ON i.id = ir.item_id
            JOIN employees e
                ON ir.employee_id = e.id
            WHERE LOWER(e.department) = ANY(%s)
            AND i.stock <= i.min_stock
            AND i.min_stock > 0
            ORDER BY i.stock ASC
        """, (dept_variants,))

    low_stock = fetchall(c)

    # ==========================
    # Low Stock by Department (admin hover on "Low Stock" KPI)
    # ==========================
    if is_admin:
        c.execute("""
            SELECT e.department, COUNT(DISTINCT i.id) AS total
            FROM items i
            JOIN issue_register ir ON ir.item_id = i.id
            JOIN employees e ON ir.employee_id = e.id
            WHERE i.stock <= i.min_stock
            AND i.min_stock > 0
            AND e.department IS NOT NULL AND TRIM(e.department) <> ''
            GROUP BY e.department
        """)
        _raw = fetchall(c)
        _m = {}
        for row in _raw:
            d = row["department"] or ""
            _m[d] = _m.get(d, 0) + (row["total"] or 0)
        low_stock_by_dept = sorted(
            [{"department": k, "total": v} for k, v in _m.items()],
            key=lambda x: -x["total"]
        )
    else:
        low_stock_by_dept = []

    # ==========================
    # Department-wise Stock (Issued - Returned)
    # ==========================
    if is_admin:
        c.execute("""
            SELECT e.department,
                   i.item_name,
                   SUM(CASE WHEN ir.status='Issued' THEN ir.qty ELSE 0 END)
                   - SUM(CASE WHEN ir.status='Returned' THEN ir.qty ELSE 0 END) AS net_stock
            FROM issue_register ir
            JOIN employees e ON ir.employee_id=e.id
            JOIN items i ON ir.item_id=i.id
            WHERE e.department IS NOT NULL
            GROUP BY e.department, i.item_name
            HAVING SUM(CASE WHEN ir.status='Issued' THEN ir.qty ELSE 0 END)
                   - SUM(CASE WHEN ir.status='Returned' THEN ir.qty ELSE 0 END) > 0
            ORDER BY e.department, i.item_name
        """)
    else:
        c.execute("""
            SELECT e.department,
                   i.item_name,
                   SUM(CASE WHEN ir.status='Issued' THEN ir.qty ELSE 0 END)
                   - SUM(CASE WHEN ir.status='Returned' THEN ir.qty ELSE 0 END) AS net_stock
            FROM issue_register ir
            JOIN employees e ON ir.employee_id=e.id
            JOIN items i ON ir.item_id=i.id
            WHERE LOWER(e.department) = ANY(%s)
            GROUP BY e.department, i.item_name
            HAVING SUM(CASE WHEN ir.status='Issued' THEN ir.qty ELSE 0 END)
                   - SUM(CASE WHEN ir.status='Returned' THEN ir.qty ELSE 0 END) > 0
            ORDER BY i.item_name
        """, (dept_variants,))

    dept_stock = fetchall(c)

    # ==========================
    # Employees by Department (admin hover tooltip on "Employees" KPI)
    # ==========================
    if is_admin:
        c.execute("""
            SELECT TRIM(department) AS department, COUNT(*) AS total
            FROM employees
            WHERE status='Active'
            AND department IS NOT NULL
            AND TRIM(department) <> ''
            AND LOWER(TRIM(department)) NOT IN (
                'shipping & logistics',
                'shipping and logistics',
                'shipping',
                'logistics'
            )
            GROUP BY TRIM(department)
            ORDER BY total DESC, department ASC
        """)
        emp_by_dept = fetchall(c)

    else:
        emp_by_dept = []

    if is_admin:
        c.execute("""
            SELECT
                d.department,

                COALESCE(r.received_qty,0)
                - COALESCE(i.issued_qty,0)
                + COALESCE(rt.returned_qty,0) AS net_stock

            FROM
            (
                SELECT DISTINCT department
                FROM stock_receipts
                WHERE department IS NOT NULL

                UNION

                SELECT DISTINCT department
                FROM issue_register
                WHERE department IS NOT NULL
            ) d

            LEFT JOIN
            (
                SELECT department,
                    SUM(qty) AS received_qty
                FROM stock_receipts
                GROUP BY department
            ) r
            ON LOWER(r.department)=LOWER(d.department)

            LEFT JOIN
            (
                SELECT department,
                    SUM(qty) AS issued_qty
                FROM issue_register
                WHERE status='Issued'
                GROUP BY department
            ) i
            ON LOWER(i.department)=LOWER(d.department)

            LEFT JOIN
            (
                SELECT department,
                    SUM(qty) AS returned_qty
                FROM issue_register
                WHERE status='Returned'
                GROUP BY department
            ) rt
            ON LOWER(rt.department)=LOWER(d.department)

            ORDER BY d.department
        """)

        raw_stock_by_dept = fetchall(c)

        # ── Merge combined-group variants ──────────────────────────────────
        # Raw department names in the DB (e.g. "Marine", "Operations", "HR",
        # "Admin") must be collapsed into their canonical display names
        # (e.g. "Marine / Operations", "Administration / HR Admin") before
        # we compute totals or show per-department stock on the dashboard.
        # Without this step, receipts added under "Operations" are NOT
        # deducted from issues under "Marine", causing negative net-stock
        # for individual variant rows.
        _merged = {}
        for row in raw_stock_by_dept:
            raw = row["department"] or ""
            display = raw
            _merged[display] = _merged.get(display, 0) + (row["net_stock"] or 0)

        stock_by_dept = [
            {"department": dept, "net_stock": net}
            for dept, net in sorted(_merged.items())
        ]

    else:
        stock_by_dept = []

    # ==========================
    # Total Stock from Department Stock
    # ==========================

    if is_admin:

        total_stock = sum(
            row["net_stock"] or 0
            for row in stock_by_dept
        )

    else:

        c.execute("""
            SELECT
                COALESCE(SUM(qty),0)
            FROM stock_receipts
            WHERE LOWER(department)=ANY(%s)
        """, (dept_variants,))

        received = c.fetchone()[0]

        c.execute("""
            SELECT
                COALESCE(SUM(qty),0)
            FROM issue_register
            WHERE status='Issued'
            AND LOWER(department)=ANY(%s)
        """, (dept_variants,))

        issued = c.fetchone()[0]

        c.execute("""
            SELECT
                COALESCE(SUM(qty),0)
            FROM issue_register
            WHERE status='Returned'
            AND LOWER(department)=ANY(%s)
        """, (dept_variants,))

        returned = c.fetchone()[0]

        total_stock = received - issued + returned

    # ==========================
    # Items
    # ==========================
    if is_admin:
        c.execute("SELECT COUNT(*) FROM items")
        total_items = c.fetchone()[0]
    else:
        c.execute("""
            SELECT COUNT(DISTINCT ir.item_id)
            FROM issue_register ir
            JOIN employees e ON ir.employee_id=e.id
            WHERE LOWER(e.department) = ANY(%s)
        """, (dept_variants,))
        total_items = c.fetchone()[0]

    # ==========================
    # Top Items
    # ==========================
    if is_admin:
        c.execute("""
            SELECT i.item_name,
                SUM(ir.qty) AS total_issued
            FROM issue_register ir
            JOIN items i ON ir.item_id=i.id
            GROUP BY i.item_name
            ORDER BY total_issued DESC
            LIMIT 10
        """)
    else:
        c.execute("""
            SELECT i.item_name,
                SUM(ir.qty) AS total_issued
            FROM issue_register ir
            JOIN items i ON ir.item_id=i.id
            JOIN employees e ON ir.employee_id=e.id
            WHERE LOWER(e.department) = ANY(%s)
            GROUP BY i.item_name
            ORDER BY total_issued DESC
            LIMIT 10
        """, (dept_variants,))

    top_items = fetchall(c)

    # ==========================
    # Department Consumption
    # ==========================
    if is_admin:
        c.execute("""
            SELECT e.department,
                   SUM(ir.qty) AS total
            FROM issue_register ir
            JOIN employees e ON ir.employee_id=e.id
            WHERE e.department IS NOT NULL
            GROUP BY e.department
        """)
        _raw = fetchall(c)
        _m = {}
        for row in _raw:
            d = row["department"] or ""
            _m[d] = _m.get(d, 0) + (row["total"] or 0)
        dept_consumption = sorted(
            [{"department": k, "total": v} for k, v in _m.items()],
            key=lambda x: -x["total"]
        )
    else:
        c.execute("""
            SELECT e.department,
                   SUM(ir.qty) AS total
            FROM issue_register ir
            JOIN employees e ON ir.employee_id=e.id
            WHERE LOWER(e.department) = ANY(%s)
            GROUP BY e.department
        """, (dept_variants,))
        dept_consumption = fetchall(c)

    # ==========================
    # Monthly Trend
    # ==========================
    if is_admin:
        c.execute("""
            SELECT SUBSTRING(issue_date, 1, 7) AS month,
                   SUM(qty) AS total
            FROM issue_register
            WHERE issue_date >= %s
            GROUP BY month
            ORDER BY month DESC
            LIMIT 12
        """, (twelve_months_ago,))
    else:
        c.execute("""
            SELECT SUBSTRING(ir.issue_date, 1, 7) AS month,
                   SUM(ir.qty) AS total
            FROM issue_register ir
            JOIN employees e ON ir.employee_id=e.id
            WHERE ir.issue_date >= %s
            AND LOWER(e.department) = ANY(%s)
            GROUP BY month
            ORDER BY month DESC
            LIMIT 12
        """, (twelve_months_ago, dept_variants))

    monthly_trend = fetchall(c)

    # ==========================
    # Overdue Returns
    # ==========================
    if is_admin:
        c.execute("""
            SELECT ir.id,
                   e.name,
                   e.emp_code,
                   i.item_name,
                   ir.qty,
                   ir.return_due_date
            FROM issue_register ir
            JOIN employees e ON ir.employee_id=e.id
            JOIN items i ON ir.item_id=i.id
            WHERE ir.returnable=1
            AND ir.status='Issued'
            AND ir.return_due_date < %s
            ORDER BY ir.return_due_date
        """, (today,))
    else:
        c.execute("""
            SELECT ir.id,
                   e.name,
                   e.emp_code,
                   i.item_name,
                   ir.qty,
                   ir.return_due_date
            FROM issue_register ir
            JOIN employees e ON ir.employee_id=e.id
            JOIN items i ON ir.item_id=i.id
            WHERE ir.returnable=1
            AND ir.status='Issued'
            AND ir.return_due_date < %s
            AND LOWER(e.department) = ANY(%s)
            ORDER BY ir.return_due_date
        """, (today, dept_variants))

    overdue_returns = fetchall(c)

    # ==========================
    # Expiry Alerts
    # ==========================
    c.execute("""
        SELECT i.item_name,
               e.expiry_date,
               e.qty,
               e.batch_no
        FROM expiry_tracking e
        JOIN items i ON e.item_id=i.id
        WHERE e.status='Active'
        AND TO_DATE(e.expiry_date,'YYYY-MM-DD')
        <= CURRENT_DATE + INTERVAL '30 days'
        ORDER BY e.expiry_date
    """)
    expiry_alerts = fetchall(c)

    # ==========================
    # Calibration Alerts
    # ==========================
    c.execute("""
        SELECT i.item_name,
               c.serial_no,
               c.next_calibration_date
        FROM calibration_tracking c
        JOIN items i ON c.item_id=i.id
        WHERE c.status='Valid'
        AND TO_DATE(c.next_calibration_date,'YYYY-MM-DD')
        <= CURRENT_DATE + INTERVAL '30 days'
        ORDER BY c.next_calibration_date
    """)
    calibration_alerts = fetchall(c)

    conn.close()

    ctx = dict(
        is_admin=is_admin,
        today=today,
        total_employees=total_employees,
        total_items=total_items,
        total_stock=total_stock,
        issued_today=issued_today,
        issued_today_by_dept=issued_today_by_dept,
        issued_month=issued_month,
        issued_month_by_dept=issued_month_by_dept,
        low_stock=low_stock,
        low_stock_by_dept=low_stock_by_dept,
        dept_stock=dept_stock,
        emp_by_dept=emp_by_dept,
        stock_by_dept=stock_by_dept,
        top_items=top_items,
        dept_consumption=dept_consumption,
        monthly_trend=monthly_trend,
        overdue_returns=overdue_returns,
        expiry_alerts=expiry_alerts,
        calibration_alerts=calibration_alerts,
    )
    with _dashboard_cache_lock:
        _dashboard_cache[cache_key] = (time.monotonic(), ctx)

    return render_template("dashboard.html", **ctx)