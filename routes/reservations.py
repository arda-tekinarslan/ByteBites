"""Customer and owner reservation flows (FR-13 through FR-16)."""
import secrets

import pymysql
from flask import Blueprint, abort, current_app, flash, redirect, render_template, request, session, url_for

from auth import check_csrf, role_required
from db import get_connection, query

bp = Blueprint("reservations", __name__)

BOOKABLE_LISTINGS = """
    SELECT l.listing_id, f.name AS item_name, b.name AS business_name,
           l.discounted_price, l.quantity_available
    FROM listings AS l
    JOIN food_items AS f ON f.item_id = l.item_id
    JOIN businesses AS b ON b.business_id = f.business_id
    JOIN users AS o ON o.user_id = b.owner_id
    WHERE l.status = 'active' AND l.quantity_available > 0
      AND l.best_before > NOW() AND f.is_active = TRUE
      AND b.approval_status = 'approved' AND o.status = 'active'
      AND l.discounted_price < f.original_price
"""

# Q-04: v_slot_capacity groups by slot and counts non-cancelled reservations.
AVAILABLE_SLOTS = """
    SELECT s.slot_id, s.business_id, s.start_time, s.end_time, s.remaining
    FROM v_slot_capacity AS s
    JOIN food_items AS f ON f.business_id = s.business_id
    JOIN listings AS l ON l.item_id = f.item_id
    WHERE l.listing_id = %s AND s.status = 'open'
      AND s.start_time > NOW() AND s.remaining > 0
      AND s.end_time <= l.best_before
    ORDER BY s.start_time, s.slot_id
"""

# Q-05: one row per incoming reservation across the owner's businesses.
INCOMING_RESERVATIONS = """
    SELECT r.reservation_id, r.status, r.picked_up_at, b.name AS business_name,
           c.full_name AS customer_name, s.start_time, s.end_time,
           SUM(ri.quantity) AS item_count,
           SUM(ri.quantity * ri.unit_price) AS total_amount,
           (r.status = 'pending' AND s.status = 'open'
               AND s.start_time > NOW()) AS can_confirm,
           (r.status IN ('pending', 'confirmed') AND s.status = 'open') AS can_pick_up,
           (r.status IN ('pending', 'confirmed') AND s.status = 'open'
               AND s.end_time < NOW()) AS can_mark_no_show
    FROM reservations AS r
    JOIN pickup_slots AS s ON s.slot_id = r.slot_id
    JOIN businesses AS b ON b.business_id = s.business_id
    JOIN users AS c ON c.user_id = r.customer_id
    LEFT JOIN reservation_items AS ri ON ri.reservation_id = r.reservation_id
    WHERE b.owner_id = %s
    GROUP BY r.reservation_id, b.business_id, c.user_id, s.slot_id
    ORDER BY (r.status IN ('pending', 'confirmed')) DESC,
             s.start_time DESC, r.reservation_id DESC
    LIMIT %s OFFSET %s
"""


@bp.get("/my/reservations")
@role_required("customer")
def my_reservations():
    reservations = query("""
        SELECT r.reservation_id, r.pickup_code, r.pickup_address,
               r.status, s.start_time, s.end_time, t.total_amount,
               (r.status IN ('pending', 'confirmed') AND s.status = 'open'
                   AND s.end_time >= NOW()) AS is_active,
               (r.status IN ('pending', 'confirmed') AND s.status = 'open'
                   AND s.start_time > NOW()) AS can_cancel
        FROM reservations AS r
        JOIN pickup_slots AS s ON s.slot_id = r.slot_id
        LEFT JOIN v_reservation_total AS t ON t.reservation_id = r.reservation_id
        WHERE r.customer_id = %s
        ORDER BY r.created_at DESC, r.reservation_id DESC
    """, (session["user_id"],))
    return render_template("reservations/my_reservations.html", reservations=reservations)


@bp.get("/my/reservations/<int:reservation_id>")
@role_required("customer")
def reservation_detail(reservation_id):
    with get_connection() as connection, connection.cursor() as cursor:
        cursor.execute("""
            SELECT r.reservation_id, r.status, r.pickup_code, r.pickup_address,
                   r.picked_up_at, b.name AS business_name, s.start_time, s.end_time,
                   t.total_amount
            FROM reservations AS r
            JOIN pickup_slots AS s ON s.slot_id = r.slot_id
            JOIN businesses AS b ON b.business_id = s.business_id
            LEFT JOIN v_reservation_total AS t ON t.reservation_id = r.reservation_id
            WHERE r.reservation_id = %s AND r.customer_id = %s
        """, (reservation_id, session["user_id"]))
        reservation = cursor.fetchone()
        if reservation is None:
            abort(404)
        cursor.execute("""
            SELECT f.name AS item_name, ri.quantity, ri.unit_price, ri.original_unit_price,
                   ri.quantity * ri.unit_price AS line_total
            FROM reservation_items AS ri
            JOIN listings AS l ON l.listing_id = ri.listing_id
            JOIN food_items AS f ON f.item_id = l.item_id
            WHERE ri.reservation_id = %s
            ORDER BY ri.listing_id
        """, (reservation_id,))
        items = cursor.fetchall()
    return render_template("reservations/detail.html", reservation=reservation, items=items)


@bp.get("/slots")
@bp.get("/reservations/new")
@role_required("customer")
def new_reservation():
    listing_id = request.args.get("listing_id", type=int)
    slot_id = request.args.get("slot_id", type=int)
    with get_connection() as connection, connection.cursor() as cursor:
        cursor.execute(BOOKABLE_LISTINGS + """
          AND EXISTS (
              SELECT 1 FROM v_slot_capacity AS s
              WHERE s.business_id = b.business_id AND s.status = 'open'
                AND s.start_time > NOW() AND s.remaining > 0
                AND s.end_time <= l.best_before
          )
        ORDER BY (l.listing_id <=> %s) DESC, l.best_before, l.listing_id
        LIMIT 50
        """, (listing_id,))
        listings = cursor.fetchall()
        selected = next((row for row in listings if row["listing_id"] == listing_id), None)
        slots = []
        if selected:
            cursor.execute(AVAILABLE_SLOTS, (listing_id,))
            slots = cursor.fetchall()

        slot = next((row for row in slots if row["slot_id"] == slot_id), None)
        offers = []
        if slot:
            cursor.execute(BOOKABLE_LISTINGS + """
              AND b.business_id = %s AND l.best_before >= %s
            ORDER BY (l.listing_id = %s) DESC, l.best_before, l.listing_id
            """, (slot["business_id"], slot["end_time"], listing_id))
            offers = cursor.fetchall()

    return render_template("reservations/new.html", listings=listings, selected=selected,
                           slots=slots, selected_slot=slot, offers=offers)


def read_reservation_items(form):
    """Read quantity fields from the basket and support the earlier single-item form."""
    lines = {}
    fields = [key for key in form if key.startswith("quantity_")]
    if not fields:
        listing_id = form.get("listing_id", type=int)
        quantity = form.get("quantity", type=int)
        if listing_id is None or quantity is None:
            raise ValueError("Choose at least one listing and enter a quantity.")
        fields = ["quantity_" + str(listing_id)]
        form = {fields[0]: str(quantity)}

    for key in fields:
        try:
            listing_id = int(key.removeprefix("quantity_"))
            quantity = int(form[key])
        except ValueError:
            raise ValueError("Enter valid whole-number quantities.") from None
        if not 1 <= listing_id <= 2147483647 or not 0 <= quantity <= 65535 or listing_id in lines:
            raise ValueError("Enter a valid quantity for each listing.")
        lines[listing_id] = quantity

    selected = [(listing_id, quantity) for listing_id, quantity in sorted(lines.items()) if quantity]
    if not selected:
        raise ValueError("Choose at least one listing and enter a quantity.")
    return selected


def insert_reservation(cursor, slot_id, address):
    # The pickup-code key is the only unique key supplied by this INSERT.
    for _ in range(3):
        try:
            cursor.execute("""
                INSERT INTO reservations (customer_id, slot_id, pickup_code, pickup_address)
                VALUES (%s, %s, %s, %s)
            """, (session["user_id"], slot_id, secrets.token_hex(4).upper(), address))
            return cursor.lastrowid
        except pymysql.err.IntegrityError as error:
            if error.args[0] != 1062:
                raise
    raise ValueError("A pickup code could not be assigned. Please try again.")


@bp.post("/reservations/new")
@role_required("customer")
def create_reservation():
    check_csrf()
    listing_id = request.form.get("listing_id", type=int)
    slot_id = request.form.get("slot_id", type=int)
    back = url_for("reservations.new_reservation", listing_id=listing_id, slot_id=slot_id)
    try:
        if slot_id is None or not 1 <= slot_id <= 2147483647:
            raise ValueError("Choose a pickup slot.")
        items = read_reservation_items(request.form)
    except ValueError as error:
        flash(str(error), "error")
        return redirect(back)

    with get_connection() as connection, connection.cursor() as cursor:
        try:
            # Slot first, then listings in ID order. Slot cancellation uses the same order.
            cursor.execute("""
                SELECT s.business_id, s.end_time, s.capacity, b.address
                FROM pickup_slots AS s
                JOIN businesses AS b ON b.business_id = s.business_id
                JOIN users AS o ON o.user_id = b.owner_id
                WHERE s.slot_id = %s AND s.status = 'open'
                  AND s.start_time > NOW() AND b.approval_status = 'approved'
                  AND o.status = 'active'
                FOR UPDATE OF s
            """, (slot_id,))
            slot = cursor.fetchone()
            if not slot:
                raise ValueError("This pickup slot is not available.")

            cursor.execute("""
                SELECT COUNT(*) AS used_capacity
                FROM reservations
                WHERE slot_id = %s AND status <> 'cancelled'
            """, (slot_id,))
            if cursor.fetchone()["used_capacity"] >= slot["capacity"]:
                raise ValueError("This pickup slot is full.")

            reservation_id = insert_reservation(cursor, slot_id, slot["address"])
            for item_listing_id, quantity in items:
                cursor.execute("""
                    SELECT l.quantity_available, l.discounted_price, f.original_price
                    FROM listings AS l
                    JOIN food_items AS f ON f.item_id = l.item_id
                    WHERE l.listing_id = %s AND f.business_id = %s
                      AND l.status = 'active' AND f.is_active = TRUE
                      AND l.best_before >= %s AND l.best_before > NOW()
                      AND l.discounted_price < f.original_price
                    FOR UPDATE
                """, (item_listing_id, slot["business_id"], slot["end_time"]))
                listing = cursor.fetchone()
                if not listing or listing["quantity_available"] < quantity:
                    raise ValueError(f"Listing #{item_listing_id} is unavailable for this slot or quantity.")

                cursor.execute("""
                    INSERT INTO reservation_items
                        (reservation_id, listing_id, quantity, unit_price, original_unit_price)
                    VALUES (%s, %s, %s, %s, %s)
                """, (reservation_id, item_listing_id, quantity,
                      listing["discounted_price"], listing["original_price"]))
                cursor.execute("""
                    UPDATE listings
                    SET quantity_available = quantity_available - %s
                    WHERE listing_id = %s
                """, (quantity, item_listing_id))
            connection.commit()
        except ValueError as error:
            connection.rollback()
            flash(str(error), "error")
            return redirect(back)
        except pymysql.MySQLError:
            connection.rollback()
            current_app.logger.exception("Reservation creation failed")
            flash("Reservation could not be created. No stock was changed.", "error")
            return redirect(back)

    flash("Reservation created successfully.", "success")
    return redirect(url_for("reservations.my_reservations"))


@bp.post("/my/reservations/<int:reservation_id>/cancel")
@role_required("customer")
def cancel_reservation(reservation_id):
    check_csrf()
    customer_id = session["user_id"]
    with get_connection() as connection, connection.cursor() as cursor:
        try:
            cursor.execute("""
                SELECT s.slot_id FROM reservations AS r
                JOIN pickup_slots AS s ON s.slot_id = r.slot_id
                WHERE r.reservation_id = %s AND r.customer_id = %s
                FOR UPDATE OF s
            """, (reservation_id, customer_id))
            if cursor.fetchone() is None:
                abort(404)

            cursor.execute("""
                UPDATE reservations AS r
                JOIN pickup_slots AS s ON s.slot_id = r.slot_id
                SET r.status = 'cancelled'
                WHERE r.reservation_id = %s AND r.customer_id = %s
                  AND r.status IN ('pending', 'confirmed')
                  AND s.status = 'open' AND s.start_time > NOW()
            """, (reservation_id, customer_id))
            if cursor.rowcount != 1:
                flash("This reservation can no longer be cancelled.", "error")
                return redirect(url_for("reservations.my_reservations"))

            cursor.execute("""
                SELECT listing_id, quantity FROM reservation_items
                WHERE reservation_id = %s ORDER BY listing_id
            """, (reservation_id,))
            for item in cursor.fetchall():
                cursor.execute("""
                    UPDATE listings SET quantity_available = quantity_available + %s
                    WHERE listing_id = %s
                """, (item["quantity"], item["listing_id"]))
            connection.commit()
            flash("Reservation cancelled. Items were returned to stock.", "success")
        except pymysql.MySQLError:
            connection.rollback()
            current_app.logger.exception("Reservation cancellation failed")
            flash("Reservation could not be cancelled. No stock was changed.", "error")
    return redirect(url_for("reservations.my_reservations"))


@bp.get("/owner/reservations")
@role_required("owner")
def owner_reservations():
    page = max(1, min(request.args.get("page", 1, type=int), 2147483647))
    page_size = 25
    reservations = query(INCOMING_RESERVATIONS, (session["user_id"], page_size + 1, (page - 1) * page_size))
    return render_template("reservations/owner.html", reservations=reservations[:page_size],
                           page=page, has_next=len(reservations) > page_size)


OWNER_TRANSITIONS = {
    "confirm": """
        SET r.status = 'confirmed'
        WHERE r.reservation_id = %s AND b.owner_id = %s
          AND s.status = 'open' AND r.status = 'pending' AND s.start_time > NOW()
    """,
    "pickup": """
        SET r.status = 'picked_up', r.picked_up_at = NOW()
        WHERE r.reservation_id = %s AND b.owner_id = %s
          AND s.status = 'open' AND r.status IN ('pending', 'confirmed')
          AND r.pickup_code = %s
    """,
    "no_show": """
        SET r.status = 'no_show'
        WHERE r.reservation_id = %s AND b.owner_id = %s
          AND s.status = 'open' AND r.status IN ('pending', 'confirmed') AND s.end_time < NOW()
    """,
}


@bp.post("/owner/reservations")
@role_required("owner")
def update_reservation():
    check_csrf()
    action = request.form.get("action")
    reservation_id = request.form.get("reservation_id", type=int)
    page = request.form.get("page", 1, type=int)
    back = url_for("reservations.owner_reservations", page=page)
    if action not in OWNER_TRANSITIONS or reservation_id is None or not 1 <= reservation_id <= 2147483647:
        abort(400)

    params = (reservation_id, session["user_id"])
    if action == "pickup":
        code = request.form.get("pickup_code", "").strip().upper()
        if len(code) != 8 or not code.isascii() or not code.isalnum():
            flash("Enter the customer's eight-character pickup code.", "error")
            return redirect(back)
        params += (code,)

    with get_connection() as connection, connection.cursor() as cursor:
        try:
            cursor.execute("""
                SELECT s.slot_id FROM reservations AS r
                JOIN pickup_slots AS s ON s.slot_id = r.slot_id
                JOIN businesses AS b ON b.business_id = s.business_id
                WHERE r.reservation_id = %s AND b.owner_id = %s
                FOR UPDATE OF s
            """, params[:2])
            if cursor.fetchone() is None:
                abort(404)

            cursor.execute("""
                UPDATE reservations AS r
                JOIN pickup_slots AS s ON s.slot_id = r.slot_id
                JOIN businesses AS b ON b.business_id = s.business_id
            """ + OWNER_TRANSITIONS[action], params)
            if cursor.rowcount == 1:
                connection.commit()
                flash("Reservation status updated.", "success")
            elif action == "pickup":
                flash("Pickup could not be recorded. Check the code and reservation status.", "error")
            else:
                flash("This status change is no longer available.", "error")
        except pymysql.MySQLError:
            connection.rollback()
            current_app.logger.exception("Owner reservation update failed")
            flash("Reservation status could not be updated.", "error")
    return redirect(back)
