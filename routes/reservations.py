"""Mehmet - Reservation module (Milestone 3).

Working endpoints: list personal reservations and create a single-listing reservation.
Cancellation and owner management are defined for Milestone 4.
"""
import secrets

import pymysql
from flask import Blueprint, abort, flash, redirect, render_template, request, session, url_for

from auth import role_required
from db import get_connection

bp = Blueprint("reservations", __name__)


@bp.get("/my/reservations")
@role_required("customer")
def my_reservations():
    """FR-16: Show the logged-in customer's reservations."""
    connection = get_connection()
    try:
        with connection.cursor() as cursor:
            cursor.execute("""
                SELECT r.reservation_id, r.pickup_code, r.pickup_address,
                       r.status, s.start_time, s.end_time, t.total_amount
                FROM reservations AS r
                JOIN pickup_slots AS s ON s.slot_id = r.slot_id
                LEFT JOIN v_reservation_total AS t
                    ON t.reservation_id = r.reservation_id
                WHERE r.customer_id = %s
                ORDER BY r.created_at DESC, r.reservation_id DESC
            """, (session["user_id"],))
            reservations = cursor.fetchall()
    finally:
        connection.close()

    return render_template("reservations/my_reservations.html",
                           reservations=reservations)


@bp.get("/slots")
@bp.get("/reservations/new")
@role_required("customer")
def new_reservation():
    """Display listings and the pickup slots for the selected listing."""
    listing_id = request.args.get("listing_id", type=int)
    connection = get_connection()
    try:
        with connection.cursor() as cursor:
            # Listings that can be reserved now; the list and the selected one use it.
            available = """
                SELECT l.listing_id, f.name AS item_name, b.name AS business_name,
                       l.discounted_price, l.quantity_available
                FROM listings AS l
                JOIN food_items AS f ON f.item_id = l.item_id
                JOIN businesses AS b ON b.business_id = f.business_id
                JOIN users AS o ON o.user_id = b.owner_id
                WHERE l.status = 'active' AND l.quantity_available > 0
                  AND l.best_before > NOW() AND f.is_active = TRUE
                  AND b.approval_status = 'approved' AND o.status = 'active'
                  AND EXISTS (
                      SELECT 1 FROM v_slot_capacity AS s
                      WHERE s.business_id = b.business_id AND s.status = 'open'
                        AND s.start_time > NOW() AND s.remaining > 0
                        AND s.end_time <= l.best_before
                  )
            """
            cursor.execute(available + " ORDER BY l.best_before, l.listing_id LIMIT 50")
            listings = cursor.fetchall()

            # By id, not from the list above: ?listing_id= may be outside the first 50.
            selected = None
            if listing_id:
                cursor.execute(available + " AND l.listing_id = %s", (listing_id,))
                selected = cursor.fetchone()
            slots = []
            if selected:
                cursor.execute("""
                    SELECT s.slot_id, s.start_time, s.end_time, s.remaining
                    FROM v_slot_capacity AS s
                    JOIN food_items AS f ON f.business_id = s.business_id
                    JOIN listings AS l ON l.item_id = f.item_id
                    WHERE l.listing_id = %s AND s.status = 'open'
                      AND s.start_time > NOW() AND s.remaining > 0
                      AND s.end_time <= l.best_before
                    ORDER BY s.start_time
                """, (listing_id,))
                slots = cursor.fetchall()
    finally:
        connection.close()

    # Protect the POST form from forged cross-site requests.
    if "reservation_csrf" not in session:
        session["reservation_csrf"] = secrets.token_urlsafe(32)

    return render_template("reservations/new.html", listings=listings,
                           selected=selected, slots=slots,
                           csrf_token=session["reservation_csrf"])


@bp.post("/reservations/new")
@role_required("customer")
def create_reservation():
    """FR-13: Create a reservation for one listing and decrease its stock."""
    token = request.form.get("csrf_token", "")
    if not token or not secrets.compare_digest(token.encode(), session.get("reservation_csrf", "").encode()):
        abort(400)

    listing_id = request.form.get("listing_id", type=int)
    slot_id = request.form.get("slot_id", type=int)
    quantity = request.form.get("quantity", type=int)
    if not listing_id or not slot_id or not quantity or not 1 <= quantity <= 65535:
        flash("Please select a listing, a pickup slot and a valid quantity.", "error")
        return redirect(url_for("reservations.new_reservation", listing_id=listing_id))

    connection = get_connection()
    try:
        connection.begin()
        with connection.cursor() as cursor:
            # Lock the slot before checking its capacity.
            cursor.execute("""
                SELECT s.business_id, s.end_time, s.capacity, b.address
                FROM pickup_slots AS s
                JOIN businesses AS b ON b.business_id = s.business_id
                JOIN users AS o ON o.user_id = b.owner_id
                WHERE s.slot_id = %s AND s.status = 'open'
                  AND s.start_time > NOW() AND b.approval_status = 'approved'
                  AND o.status = 'active'
                FOR UPDATE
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

            # Lock the listing and check the stock and business.
            cursor.execute("""
                SELECT l.quantity_available, l.discounted_price, f.original_price
                FROM listings AS l
                JOIN food_items AS f ON f.item_id = l.item_id
                WHERE l.listing_id = %s AND f.business_id = %s
                  AND l.status = 'active' AND f.is_active = TRUE
                  AND l.best_before >= %s
                  AND l.discounted_price < f.original_price
                FOR UPDATE
            """, (listing_id, slot["business_id"], slot["end_time"]))
            listing = cursor.fetchone()
            if not listing or listing["quantity_available"] < quantity:
                raise ValueError("This listing is not available in the requested quantity.")

            # Store the pickup address and price snapshots.
            pickup_code = secrets.token_hex(4).upper()
            cursor.execute("""
                INSERT INTO reservations
                    (customer_id, slot_id, pickup_code, pickup_address)
                VALUES (%s, %s, %s, %s)
            """, (session["user_id"], slot_id, pickup_code, slot["address"]))
            reservation_id = cursor.lastrowid

            cursor.execute("""
                INSERT INTO reservation_items
                    (reservation_id, listing_id, quantity, unit_price, original_unit_price)
                VALUES (%s, %s, %s, %s, %s)
            """, (reservation_id, listing_id, quantity,
                  listing["discounted_price"], listing["original_price"]))

            cursor.execute("""
                UPDATE listings
                SET quantity_available = quantity_available - %s
                WHERE listing_id = %s AND quantity_available >= %s
            """, (quantity, listing_id, quantity))
            if cursor.rowcount != 1:
                raise ValueError("The listing no longer has enough stock.")

        connection.commit()
    except ValueError as error:
        connection.rollback()
        flash(str(error), "error")
        return redirect(url_for("reservations.new_reservation", listing_id=listing_id))
    except pymysql.MySQLError:
        connection.rollback()
        flash("Reservation could not be created. Please try again.", "error")
        return redirect(url_for("reservations.new_reservation", listing_id=listing_id))
    finally:
        connection.close()

    flash("Reservation created successfully.", "success")
    return redirect(url_for("reservations.my_reservations"))


# Planned endpoints: full functionality will be implemented in Milestone 4.
@bp.post("/my/reservations/<int:reservation_id>/cancel")
@role_required("customer")
def cancel_reservation(reservation_id):
    return "Reservation cancellation is planned for Milestone 4.", 501


@bp.route("/owner/reservations", methods=["GET", "POST"])
@role_required("owner")
def owner_reservations():
    return "Owner reservation management is planned for Milestone 4.", 501
