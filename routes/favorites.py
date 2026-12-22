from flask import Blueprint, abort, flash, redirect, render_template, request, session, url_for

from auth import check_csrf, role_required
from db import get_connection
from routes.listings import listings_sql

bp = Blueprint("favorites", __name__)

FEED_SIZE = 12

# Q-07: the Q-01 text, limited to the customer's favorite businesses. Sharing the text
# means an offer in the feed follows the same visibility and pickup rules as the search.
FEED_SQL = listings_sql(
    "l.best_before, l.listing_id",
    """
          AND b.business_id IN (SELECT fv.business_id FROM favorites fv
                                WHERE fv.customer_id = %s)""")


@bp.get("/favorites")
@role_required("customer")
def list_favorites():
    customer_id = session["user_id"]
    with get_connection() as connection, connection.cursor() as cursor:
        cursor.execute("""
            SELECT b.business_id, b.name, b.district, f.created_at,
                   (b.approval_status = 'approved' AND o.status = 'active') AS is_public
            FROM favorites AS f
            JOIN businesses AS b ON b.business_id = f.business_id
            JOIN users AS o ON o.user_id = b.owner_id
            WHERE f.customer_id = %s
            ORDER BY f.created_at DESC, b.business_id DESC
        """, (customer_id,))
        favorites = cursor.fetchall()
        cursor.execute("""
            SELECT b.business_id, b.name, b.district
            FROM businesses AS b
            JOIN users AS o ON o.user_id = b.owner_id
            WHERE b.approval_status = 'approved' AND o.status = 'active'
              AND NOT EXISTS (
                  SELECT 1 FROM favorites AS f
                  WHERE f.business_id = b.business_id AND f.customer_id = %s
              )
            ORDER BY b.name, b.business_id
        """, (customer_id,))
        businesses = cursor.fetchall()
        cursor.execute(FEED_SQL, (customer_id, FEED_SIZE, 0))
        feed = cursor.fetchall()
    return render_template("favorites/list.html", favorites=favorites, businesses=businesses,
                           feed=feed)


@bp.post("/favorites")
@role_required("customer")
def add_favorite():
    check_csrf()
    business_id = request.form.get("business_id", type=int)
    if not business_id or business_id < 1:
        abort(400)
    with get_connection() as connection, connection.cursor() as cursor:
        cursor.execute("""
            INSERT INTO favorites (customer_id, business_id)
            SELECT %s, b.business_id
            FROM businesses AS b
            JOIN users AS o ON o.user_id = b.owner_id
            WHERE b.business_id = %s AND b.approval_status = 'approved' AND o.status = 'active'
            ON DUPLICATE KEY UPDATE created_at = favorites.created_at
        """, (session["user_id"], business_id))
        added = cursor.rowcount == 1
        connection.commit()
    flash("Business added to favorites." if added else "No new favorite was added.",
          "success" if added else "message")
    return redirect(url_for("favorites.list_favorites"))


@bp.post("/favorites/<int:business_id>/remove")
@role_required("customer")
def remove_favorite(business_id):
    check_csrf()
    with get_connection() as connection, connection.cursor() as cursor:
        cursor.execute("DELETE FROM favorites WHERE customer_id = %s AND business_id = %s",
                       (session["user_id"], business_id))
        removed = cursor.rowcount == 1
        connection.commit()
    if removed:
        flash("Business removed from favorites.", "success")
    return redirect(url_for("favorites.list_favorites"))
