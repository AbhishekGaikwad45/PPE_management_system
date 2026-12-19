"""Add performance indexes for 1M+ row tables

Revision ID: 013_performance_indexes
Revises: 012_dept_documents
Create Date: 2026-12-19
"""
from typing import Sequence, Union
from alembic import op

revision: str = '013_performance_indexes'
down_revision: Union[str, None] = '012_dept_documents'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


INDEXES = [
    ("idx_issue_reg_date", "issue_register (issue_date DESC)"),
    ("idx_issue_reg_emp", "issue_register (employee_id)"),
    ("idx_issue_reg_item", "issue_register (item_id)"),
    ("idx_issue_reg_status_due", "issue_register (status, returnable, return_due_date)"),
    ("idx_issue_reg_dept_lower", "issue_register (LOWER(department))"),
    ("idx_stock_rec_item_dept", "stock_receipts (item_id, LOWER(department))"),
    ("idx_stock_rec_date", "stock_receipts (receipt_date DESC)"),
    ("idx_return_reg_issue", "return_register (issue_id)"),
    ("idx_return_reg_item", "return_register (item_id)"),
    ("idx_employees_status_dept_lower", "employees (status, LOWER(department))"),
    ("idx_expiry_status_date", "expiry_tracking (status, expiry_date)"),
    ("idx_calib_status_date", "calibration_tracking (status, next_calibration_date)"),
]


def upgrade() -> None:
    for name, target in INDEXES:
        op.execute(f"CREATE INDEX IF NOT EXISTS {name} ON {target};")


def downgrade() -> None:
    for name, _ in INDEXES:
        op.execute(f"DROP INDEX IF EXISTS {name};")
