"""FR-04 and Q-09/Q-10/Q-12: admin-only management and reporting."""
import pymysql
from flask import Blueprint, abort, flash, redirect, render_template, request, session, url_for
from auth import check_csrf, role_required, revoke_user_sessions
from db import execute, get_connection, query

bp = Blueprint("admin", __name__, url_prefix="/admin")


@bp.get("/users")
@role_required("admin")
def users():
    term = request.args.get("q", "").strip()[:255]
    rows = query("""SELECT user_id,full_name,email,role,status,last_login_at FROM users
                    WHERE full_name LIKE %s OR email LIKE %s ORDER BY user_id""", (f"%{term}%", f"%{term}%"))
    return render_template("admin/users.html", users=rows, q=term)


@bp.post("/users/<int:user_id>/status")
@role_required("admin")
def user_status(user_id):
    check_csrf()
    target = request.form.get("status")
    if target not in ("active","suspended") or user_id == session["user_id"]:
        abort(400)
    previous = "suspended" if target == "active" else "active"
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute("""UPDATE users SET status=%s
                       WHERE user_id=%s AND status=%s""", (target,user_id,previous))
        changed = cur.rowcount
        conn.commit()
    if changed:
        revoke_user_sessions(user_id)
    flash("Account status updated." if changed else "No eligible account found.", "success" if changed else "error")
    return redirect(url_for("admin.users"))


@bp.route("/categories", methods=["GET","POST"])
@role_required("admin")
def categories():
    if request.method == "POST":
        check_csrf()
        name = request.form.get("name", "").strip()
        description = request.form.get("description", "").strip() or None
        if not 1 <= len(name) <= 50 or (description and len(description)>255):
            flash("Enter a valid category name and description.", "error")
        else:
            try:
                execute("INSERT INTO categories (name,description) VALUES (%s,%s)", (name,description))
                flash("Category created.", "success")
            except pymysql.IntegrityError as exc:
                if exc.args[0] != 1062: raise
                flash("Category name already exists.", "error")
        return redirect(url_for("admin.categories"))
    return render_template("admin/categories.html", categories=query("SELECT * FROM categories ORDER BY name"))


@bp.post("/categories/<int:category_id>/edit")
@role_required("admin")
def edit_category(category_id):
    check_csrf()
    name = request.form.get("name", "").strip()
    description = request.form.get("description", "").strip() or None
    if not 1 <= len(name) <= 50 or (description and len(description)>255):
        flash("Enter a valid category name and description.", "error")
    else:
        try:
            execute("UPDATE categories SET name=%s,description=%s WHERE category_id=%s", (name,description,category_id))
            flash("Category updated.", "success")
        except pymysql.IntegrityError as exc:
            if exc.args[0] != 1062: raise
            flash("Category name already exists.", "error")
    return redirect(url_for("admin.categories"))


@bp.post("/categories/<int:category_id>/delete")
@role_required("admin")
def delete_category(category_id):
    check_csrf()
    try:
        execute("DELETE FROM categories WHERE category_id=%s", (category_id,))
        flash("Category deleted.", "success")
    except pymysql.IntegrityError as exc:
        if exc.args[0] != 1451: raise
        flash("A category used by food items cannot be deleted.", "error")
    return redirect(url_for("admin.categories"))


@bp.get("/reports")
@role_required("admin")
def reports():
    # Same SQL as sql/queries_hussein.sql (Q09, Q10, Q12).
    q09 = query("""SELECT u.user_id,u.full_name,u.email,COUNT(*) AS total_reservations,
        SUM(CASE WHEN r.status='no_show' THEN 1 ELSE 0 END) AS no_show_count,
        ROUND(SUM(CASE WHEN r.status='no_show' THEN 1 ELSE 0 END)/COUNT(*),2) AS no_show_rate
        FROM users u JOIN reservations r ON r.customer_id=u.user_id
        WHERE u.role='customer' AND r.status IN ('picked_up','no_show')
        GROUP BY u.user_id,u.full_name,u.email
        HAVING SUM(CASE WHEN r.status = 'no_show' THEN 1 ELSE 0 END) / COUNT(*) > 0.3
        ORDER BY no_show_rate DESC,no_show_count DESC""")
    q10 = query("""SELECT c.category_id,c.name AS category_name,
        COUNT(DISTINCT fi.item_id) AS item_count,COUNT(DISTINCT l.listing_id) AS listing_count,
        COALESCE(SUM(CASE WHEN r.status='picked_up' THEN ri.quantity END),0) AS rescued_quantity
        FROM categories c LEFT JOIN food_items fi ON fi.category_id=c.category_id
        LEFT JOIN listings l ON l.item_id=fi.item_id LEFT JOIN reservation_items ri ON ri.listing_id=l.listing_id
        LEFT JOIN reservations r ON r.reservation_id=ri.reservation_id
        GROUP BY c.category_id,c.name ORDER BY rescued_quantity DESC,c.name""")
    q12 = query("""SELECT u.user_id,u.full_name,u.email,u.district,u.created_at,u.last_login_at
        FROM users u JOIN (SELECT user_id FROM users WHERE role='customer' AND status='active'
          AND created_at < NOW() - INTERVAL 30 DAY
        EXCEPT SELECT active_id FROM (SELECT customer_id AS active_id FROM reservations
        UNION SELECT customer_id FROM favorites) AS activity) AS inactive ON inactive.user_id=u.user_id
        ORDER BY u.created_at""")
    return render_template("admin/reports.html", reports=[
        ("Q-09 — Customers with high no-show rates", q09, ("user_id","full_name","email","total_reservations","no_show_count","no_show_rate")),
        ("Q-10 — Category performance", q10, ("category_id","category_name","item_count","listing_count","rescued_quantity")),
        ("Q-12 — Active customers with no reservations or favorites", q12, ("user_id","full_name","email","district","created_at","last_login_at"))])
