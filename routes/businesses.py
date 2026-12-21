"""Businesses (Ali): FR-05 owner pages, FR-06 admin review, FR-08 public profile."""
from datetime import datetime

import pymysql
from flask import Blueprint, abort, flash, redirect, render_template, request, session, url_for

from auth import check_csrf, role_required
from db import get_connection

bp = Blueprint("businesses", __name__)

# Same values as the ENUM of businesses.business_type.
BUSINESS_TYPES = ["restaurant", "cafe", "bakery", "market"]

# Same list as in sql/seed.py, so every business uses the same spelling.
ISTANBUL_DISTRICTS = [
    "Adalar", "Arnavutköy", "Ataşehir", "Avcılar", "Bağcılar", "Bahçelievler",
    "Bakırköy", "Başakşehir", "Bayrampaşa", "Beşiktaş", "Beykoz", "Beylikdüzü",
    "Beyoğlu", "Büyükçekmece", "Çatalca", "Çekmeköy", "Esenler", "Esenyurt",
    "Eyüpsultan", "Fatih", "Gaziosmanpaşa", "Güngören", "Kadıköy", "Kağıthane",
    "Kartal", "Küçükçekmece", "Maltepe", "Pendik", "Sancaktepe", "Sarıyer",
    "Silivri", "Sultanbeyli", "Sultangazi", "Şile", "Şişli", "Tuzla",
    "Ümraniye", "Üsküdar", "Zeytinburnu",
]


def own_business_or_404(cursor, business_id):
    """Return the business only if it belongs to the logged-in owner, otherwise 404."""
    cursor.execute("SELECT * FROM businesses WHERE business_id = %s AND owner_id = %s",
                   (business_id, session["user_id"]))
    business = cursor.fetchone()
    if business is None:
        abort(404)
    return business


def read_business_form():
    """Read the business form and check it (NFR-09). Returns (data, errors)."""
    form = request.form
    data = {
        "name": form.get("name", "").strip(),
        "business_type": form.get("business_type", ""),
        "description": form.get("description", "").strip() or None,
        "address": form.get("address", "").strip(),
        "district": form.get("district", ""),
        "phone": form.get("phone", "").strip(),
        "email": form.get("email", "").strip() or None,
        "opening_time": form.get("opening_time", ""),
        "closing_time": form.get("closing_time", ""),
    }
    errors = []
    if len(data["name"].replace(" ", "")) < 2 or len(data["name"]) > 120:
        errors.append("Name must have at least 2 characters (at most 120).")
    if data["business_type"] not in BUSINESS_TYPES:
        errors.append("Choose a business type.")
    if not data["address"] or len(data["address"]) > 255:
        errors.append("Address is required (at most 255 characters).")
    if data["district"] not in ISTANBUL_DISTRICTS:
        errors.append("Choose a district.")
    if not 10 <= len(data["phone"]) <= 20:
        errors.append("Phone must be 10-20 characters.")
    if data["email"] and ("@" not in data["email"] or len(data["email"]) > 255):
        errors.append("Enter a valid e-mail address, or leave it empty.")
    try:
        opening = datetime.strptime(data["opening_time"], "%H:%M")
        closing = datetime.strptime(data["closing_time"], "%H:%M")
        if closing <= opening:
            errors.append("Closing time must be later than opening time.")
    except ValueError:
        errors.append("Enter valid opening and closing times.")
    return data, errors

@bp.route("/owner/businesses")
@role_required("owner")
def owner_list():
    connection = get_connection()
    try:
        with connection.cursor() as cursor:
            cursor.execute("""
                SELECT business_id, name, business_type, district,
                       approval_status, rejection_reason, created_at
                FROM businesses
                WHERE owner_id = %s
                ORDER BY created_at DESC
            """, (session["user_id"],))
            businesses = cursor.fetchall()
    finally:
        connection.close()
    return render_template("businesses/owner_list.html", businesses=businesses)


@bp.route("/owner/businesses/new", methods=["GET", "POST"])
@role_required("owner")
def new_business():
    if request.method == "POST":
        check_csrf()
        data, errors = read_business_form()
        if not errors:
            connection = get_connection()
            try:
                with connection.cursor() as cursor:
                    # approval_status is not given, so it gets its default value 'pending'.
                    cursor.execute("""
                        INSERT INTO businesses (owner_id, name, business_type, description,
                                                address, district, phone, email,
                                                opening_time, closing_time)
                        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                    """, (session["user_id"], data["name"], data["business_type"],
                          data["description"], data["address"], data["district"],
                          data["phone"], data["email"],
                          data["opening_time"], data["closing_time"]))
                connection.commit()
                flash(f"'{data['name']}' was added and is waiting for admin approval.")
                return redirect(url_for("businesses.owner_list"))
            except pymysql.MySQLError as e:
                # The database is the last check (CHECK, trigger, FK). Undo and explain.
                connection.rollback()
                errors.append(f"The business could not be saved (database error {e.args[0]}).")
            finally:
                connection.close()
        for message in errors:
            flash(message)
    return render_template("businesses/form.html", business=None, form=request.form, business_types=BUSINESS_TYPES, districts=ISTANBUL_DISTRICTS)

@bp.route("/owner/businesses/<int:business_id>/edit", methods=["GET", "POST"])
@role_required("owner")
def edit_business(business_id):
    if request.method == "POST":
        check_csrf()
    connection = get_connection()
    try:
        with connection.cursor() as cursor:
            business = own_business_or_404(cursor, business_id)

            if request.method == "GET":
                # Fill the form with the stored values.
                form = dict(business)
                # MySQL TIME comes as a timedelta ("9:30:00"); the time box needs "09:30".
                form["opening_time"] = str(business["opening_time"]).zfill(8)[:5]
                form["closing_time"] = str(business["closing_time"]).zfill(8)[:5]
                form["email"] = business["email"] or ""
                form["description"] = business["description"] or ""
                return render_template("businesses/form.html", business=business, form=form,
                                       business_types=BUSINESS_TYPES,
                                       districts=ISTANBUL_DISTRICTS)

            data, errors = read_business_form()
            if not errors:
                try:
                    cursor.execute("""
                        UPDATE businesses
                        SET name = %s, business_type = %s, description = %s, address = %s,
                            district = %s, phone = %s, email = %s,
                            opening_time = %s, closing_time = %s
                        WHERE business_id = %s
                    """, (data["name"], data["business_type"], data["description"],
                          data["address"], data["district"], data["phone"], data["email"],
                          data["opening_time"], data["closing_time"], business_id))
                    # A rejected business goes back to 'pending' after an edit, so the
                    # owner can fix it and apply again. An approved one stays approved.
                    if business["approval_status"] == "rejected":
                        cursor.execute("""
                            UPDATE businesses
                            SET approval_status = 'pending', reviewed_by = NULL,
                                reviewed_at = NULL, rejection_reason = NULL
                            WHERE business_id = %s
                        """, (business_id,))
                    connection.commit()
                    flash(f"'{data['name']}' was updated.")
                    return redirect(url_for("businesses.owner_list"))
                except pymysql.MySQLError as e:
                    connection.rollback()
                    errors.append(f"The business could not be saved (database error {e.args[0]}).")
            for message in errors:
                flash(message)
    finally:
        connection.close()
    return render_template("businesses/form.html", business=business, form=request.form, business_types=BUSINESS_TYPES, districts=ISTANBUL_DISTRICTS)


@bp.route("/owner/businesses/<int:business_id>/delete", methods=["POST"])
@role_required("owner")
def delete_business(business_id):
    check_csrf()
    connection = get_connection()
    try:
        with connection.cursor() as cursor:
            business = own_business_or_404(cursor, business_id)
            # Reservations are linked to the business through its pickup slots.
            cursor.execute("""
                SELECT EXISTS (
                    SELECT 1 FROM reservations r
                    JOIN pickup_slots s ON s.slot_id = r.slot_id
                    WHERE s.business_id = %s
                ) AS has_reservations
            """, (business_id,))
            if cursor.fetchone()["has_reservations"]:
                flash(f"'{business['name']}' has reservations, so it cannot be deleted.")
            else:
                try:
                    # Its slots, food items and listings are deleted too (ON DELETE CASCADE).
                    cursor.execute("DELETE FROM businesses WHERE business_id = %s", (business_id,))
                    connection.commit()
                    flash(f"'{business['name']}' was deleted.")
                except pymysql.MySQLError as e:
                    # A reservation made after the check above still blocks the delete:
                    # reservations -> pickup_slots is ON DELETE RESTRICT (error 1451).
                    connection.rollback()
                    flash(f"'{business['name']}' could not be deleted (database error {e.args[0]}).")
    finally:
        connection.close()
    return redirect(url_for("businesses.owner_list"))


@bp.route("/admin/businesses/pending")
@role_required("admin")
def admin_pending():
    connection = get_connection()
    try:
        with connection.cursor() as cursor:
            # JOIN users: the admin also sees who the owner is.
            cursor.execute("""
                SELECT b.business_id, b.name, b.business_type, b.district, b.address,
                       b.phone, b.created_at,
                       u.full_name AS owner_name, u.email AS owner_email
                FROM businesses b
                JOIN users u ON u.user_id = b.owner_id
                WHERE b.approval_status = 'pending'
                ORDER BY b.created_at
            """)
            businesses = cursor.fetchall()
    finally:
        connection.close()
    return render_template("businesses/admin_pending.html", businesses=businesses)


@bp.route("/admin/businesses/<int:business_id>/approve", methods=["POST"])
@role_required("admin")
def approve_business(business_id):
    check_csrf()
    connection = get_connection()
    try:
        with connection.cursor() as cursor:
            # "AND approval_status = 'pending'": a business can be decided only once.
            cursor.execute("""
                UPDATE businesses
                SET approval_status = 'approved', reviewed_by = %s, reviewed_at = NOW()
                WHERE business_id = %s AND approval_status = 'pending'
            """, (session["user_id"], business_id))
            connection.commit()
            if cursor.rowcount == 0:
                flash("This business does not exist or was already reviewed.")
            else:
                flash("The business was approved.")
    finally:
        connection.close()
    return redirect(url_for("businesses.admin_pending"))


@bp.route("/admin/businesses/<int:business_id>/reject", methods=["POST"])
@role_required("admin")
def reject_business(business_id):
    check_csrf()
    reason = request.form.get("rejection_reason", "").strip()
    if not reason or len(reason) > 255:
        flash("A rejection reason is required (at most 255 characters).")
        return redirect(url_for("businesses.admin_pending"))
    connection = get_connection()
    try:
        with connection.cursor() as cursor:
            cursor.execute("""
                UPDATE businesses
                SET approval_status = 'rejected', reviewed_by = %s, reviewed_at = NOW(),
                    rejection_reason = %s
                WHERE business_id = %s AND approval_status = 'pending'
            """, (session["user_id"], reason, business_id))
            connection.commit()
            if cursor.rowcount == 0:
                flash("This business does not exist or was already reviewed.")
            else:
                flash("The business was rejected.")
    finally:
        connection.close()
    return redirect(url_for("businesses.admin_pending"))

@bp.route("/businesses/<int:business_id>")
def profile(business_id):
    # Q-02 (FR-08) from sql/queries_ali.sql; only @business_id is replaced by %s.
    connection = get_connection()
    try:
        with connection.cursor() as cursor:
            cursor.execute("""
                SELECT b.business_id,
                       b.name,
                       b.business_type,
                       b.description,
                       b.address,
                       b.district,
                       b.phone,
                       b.email,
                       b.opening_time,
                       b.closing_time,
                       (SELECT COUNT(*)                              -- listings a customer can reserve now
                        FROM listings l
                        JOIN food_items f ON f.item_id = l.item_id
                        WHERE f.business_id = b.business_id
                          AND f.is_active = TRUE
                          AND l.status = 'active'
                          AND l.quantity_available > 0
                          AND l.best_before > NOW()
                          AND EXISTS (SELECT 1                       -- a bookable pickup slot exists
                                      FROM v_slot_capacity sc
                                      WHERE sc.business_id = b.business_id
                                        AND sc.status = 'open'
                                        AND sc.start_time > NOW()
                                        AND sc.end_time <= l.best_before
                                        AND sc.remaining > 0))  AS active_listings,
                       vr.avg_rating,                                -- NULL when there are no reviews
                       COALESCE(vr.review_count, 0)             AS review_count
                FROM businesses b
                JOIN users o ON o.user_id = b.owner_id
                LEFT JOIN v_business_rating vr ON vr.business_id = b.business_id
                WHERE b.business_id = %s
                  AND b.approval_status = 'approved'            -- customer-facing visibility
                  AND o.status = 'active'                       -- owner not suspended or deleted
            """, (business_id,))
            business = cursor.fetchone()
            if business is None:
                abort(404)  # not approved, owner not active, or no such business

            # FR-08: the active listings themselves, with the same rules as the
            # active_listings count in Q-02, so the list and the count always agree.
            cursor.execute("""
                SELECT l.listing_id,
                       f.name AS item,
                       c.name AS category,
                       f.original_price,
                       l.discounted_price,
                       ROUND(100 * (1 - l.discounted_price / f.original_price)) AS discount_pct,
                       l.quantity_available,
                       l.best_before
                FROM listings l
                JOIN food_items f ON f.item_id = l.item_id
                JOIN categories c ON c.category_id = f.category_id
                WHERE f.business_id = %s
                  AND f.is_active = TRUE
                  AND l.status = 'active'
                  AND l.quantity_available > 0
                  AND l.best_before > NOW()
                  AND EXISTS (SELECT 1                       -- a bookable pickup slot exists
                              FROM v_slot_capacity sc
                              WHERE sc.business_id = f.business_id
                                AND sc.status = 'open'
                                AND sc.start_time > NOW()
                                AND sc.end_time <= l.best_before
                                AND sc.remaining > 0)
                ORDER BY l.best_before, l.listing_id
            """, (business_id,))
            listings = cursor.fetchall()
    finally:
        connection.close()
    return render_template("businesses/profile.html", b=business, listings=listings)

@bp.route("/owner/dashboard")
@role_required("owner")
def dashboard():
    # Q-03 from sql/queries_ali.sql; @owner_id is replaced by %s (once in each CTE).
    # With parameters, PyMySQL needs %% for a literal % (DATE_FORMAT '%%Y-%%m').
    connection = get_connection()
    try:
        with connection.cursor() as cursor:
            cursor.execute("""
                WITH revenue AS (
                    SELECT ps.business_id,
                        DATE_FORMAT(r.picked_up_at, '%%Y-%%m') AS month,
                        SUM(ri.quantity * ri.unit_price)     AS revenue,
                        SUM(ri.quantity)                     AS items_rescued,
                        COUNT(DISTINCT r.reservation_id)     AS pickups
                    FROM reservations r
                    JOIN reservation_items ri ON ri.reservation_id = r.reservation_id
                    JOIN pickup_slots ps      ON ps.slot_id = r.slot_id
                    JOIN businesses b         ON b.business_id = ps.business_id
                    WHERE b.owner_id = %s
                    AND r.status = 'picked_up'
                    GROUP BY ps.business_id, month
                ),
                ratings AS (
                    SELECT ps.business_id,
                        DATE_FORMAT(r.picked_up_at, '%%Y-%%m') AS month,
                        ROUND(AVG(rv.rating), 2)             AS avg_rating,
                        COUNT(*)                             AS review_count
                    FROM reviews rv
                    JOIN reservations r  ON r.reservation_id = rv.reservation_id
                    JOIN pickup_slots ps ON ps.slot_id = r.slot_id
                    JOIN businesses b    ON b.business_id = ps.business_id
                    WHERE b.owner_id = %s
                    AND rv.status = 'visible'
                    GROUP BY ps.business_id, month
                )
                SELECT b.business_id, 
                    b.name AS business_name, 
                    rev.month,
                    rev.revenue, 
                    rev.items_rescued, 
                    rev.pickups,
                    rat.avg_rating, 
                    COALESCE(rat.review_count, 0) AS review_count
                FROM revenue rev
                JOIN businesses b     ON b.business_id = rev.business_id
                LEFT JOIN ratings rat ON rat.business_id = rev.business_id
                                    AND rat.month = rev.month
                ORDER BY b.name, b.business_id, rev.month DESC
            """, (session["user_id"], session["user_id"]))
            rows = cursor.fetchall()
    finally:
        connection.close()
    return render_template("businesses/dashboard.html", rows=rows)