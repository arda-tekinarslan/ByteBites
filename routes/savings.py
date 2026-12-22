"""Customer savings dashboard: Q-06 (FR-20).

GET /my/savings   what the customer saved per month, with a total row

The savings come only from the prices stored in reservation_items when the reservation
was made. listings.discounted_price and food_items.original_price are never read here,
so a later price change cannot alter past savings.
"""
from flask import Blueprint, render_template, session

from auth import role_required
from db import query

bp = Blueprint("savings", __name__)


@bp.get("/my/savings")
@role_required("customer")
def dashboard():
    # The CTE has one row per month; UNION ALL adds the total row, computed from the
    # same rows. HAVING keeps the total away when the customer has no pickups yet.
    # %% is a literal % for PyMySQL (DATE_FORMAT needs %Y-%m).
    rows = query("""
        WITH monthly AS (
            SELECT DATE_FORMAT(r.picked_up_at, '%%Y-%%m') AS month,
                   COUNT(DISTINCT r.reservation_id) AS pickups,
                   SUM(ri.quantity) AS items,
                   SUM(ri.quantity * ri.original_unit_price) AS original_total,
                   SUM(ri.quantity * ri.unit_price) AS paid,
                   SUM(ri.quantity * (ri.original_unit_price - ri.unit_price)) AS savings
            FROM reservations r
            JOIN reservation_items ri ON ri.reservation_id = r.reservation_id
            WHERE r.customer_id = %s
              AND r.status = 'picked_up'
            GROUP BY month
        )
        SELECT month, pickups, items, original_total, paid, savings, 0 AS is_total
        FROM monthly
        UNION ALL
        SELECT 'Total', SUM(pickups), SUM(items), SUM(original_total), SUM(paid), SUM(savings), 1
        FROM monthly
        HAVING COUNT(*) > 0
        ORDER BY is_total, month DESC
    """, (session["user_id"],))
    months = [r for r in rows if not r["is_total"]]
    total = next((r for r in rows if r["is_total"]), None)
    return render_template("savings/dashboard.html", months=months, total=total)
