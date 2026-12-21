"""Pickup slots (Ali): FR-07. An owner manages the pickup slots of their businesses."""
from datetime import datetime

import pymysql
from flask import Blueprint, abort, flash, redirect, render_template, request, session, url_for

from auth import check_csrf, role_required
from db import get_connection
from routes.businesses import own_business_or_404

bp = Blueprint("slots", __name__)


def own_slot_or_404(cursor, slot_id, lock=False):
    """Return the slot only if its business belongs to the logged-in owner, otherwise 404.

    lock=True adds FOR UPDATE OF s: the slot row stays locked until commit/rollback.
    """
    cursor.execute("""
        SELECT s.*, b.name AS business_name, b.opening_time, b.closing_time
        FROM pickup_slots s
        JOIN businesses b ON b.business_id = s.business_id
        WHERE s.slot_id = %s AND b.owner_id = %s
    """ + (" FOR UPDATE OF s" if lock else ""), (slot_id, session["user_id"]))
    slot = cursor.fetchone()
    if slot is None:
        abort(404)
    return slot


def read_slot_form(business):
    """Read the slot form (one date, two times) and check it (NFR-09). Returns (data, errors).

    business must have opening_time and closing_time (a slot must be inside them).
    """
    form = request.form
    data = {"start_time": None, "end_time": None,
            "capacity": form.get("capacity", type=int)}
    errors = []
    try:
        day = form.get("date", "")
        data["start_time"] = datetime.strptime(day + " " + form.get("start", ""), "%Y-%m-%d %H:%M")
        data["end_time"] = datetime.strptime(day + " " + form.get("end", ""), "%Y-%m-%d %H:%M")
    except ValueError:
        errors.append("Enter a valid date, start time and end time.")
    if not errors:
        # One date field for both times, so the slot is always on one day.
        if data["end_time"] <= data["start_time"]:
            errors.append("End time must be later than start time.")
        if data["start_time"] <= datetime.now():
            errors.append("The slot must start in the future.")
        # MySQL TIME comes as a timedelta ("9:30:00"); turn it into "09:30" to compare.
        opening = str(business["opening_time"]).zfill(8)[:5]
        closing = str(business["closing_time"]).zfill(8)[:5]
        if data["start_time"].strftime("%H:%M") < opening or \
                data["end_time"].strftime("%H:%M") > closing:
            errors.append(f"The slot must be within opening hours ({opening}-{closing}).")
    if data["capacity"] is None or not 1 <= data["capacity"] <= 200:
        errors.append("Capacity must be a whole number between 1 and 200.")
    return data, errors


@bp.route("/owner/businesses/<int:business_id>/slots")
@role_required("owner")
def list_slots(business_id):
    connection = get_connection()
    try:
        with connection.cursor() as cursor:
            business = own_business_or_404(cursor, business_id)
            # v_slot_capacity: remaining = capacity - non-cancelled reservations.
            # Newest first: upcoming slots come before past ones.
            cursor.execute("""
                SELECT slot_id, start_time, end_time, capacity, status,
                       capacity - remaining AS used, remaining,
                       start_time > NOW() AS upcoming
                FROM v_slot_capacity
                WHERE business_id = %s
                ORDER BY start_time DESC
            """, (business_id,))
            slots = cursor.fetchall()
    finally:
        connection.close()
    return render_template("slots/list.html", business=business, slots=slots)


@bp.route("/owner/businesses/<int:business_id>/slots/new", methods=["GET", "POST"])
@role_required("owner")
def new_slot(business_id):
    if request.method == "POST":
        check_csrf()
    connection = get_connection()
    try:
        with connection.cursor() as cursor:
            business = own_business_or_404(cursor, business_id)
            if request.method == "POST":
                data, errors = read_slot_form(business)
                if not errors:
                    try:
                        cursor.execute("""
                            INSERT INTO pickup_slots (business_id, start_time, end_time, capacity)
                            VALUES (%s, %s, %s, %s)
                        """, (business_id, data["start_time"], data["end_time"], data["capacity"]))
                        connection.commit()
                        flash("The slot was added.")
                        return redirect(url_for("slots.list_slots", business_id=business_id))
                    except pymysql.MySQLError as e:
                        connection.rollback()
                        if e.args[0] == 1062:    # UNIQUE (business_id, start_time)
                            errors.append("This business already has a slot starting at this time.")
                        elif e.args[0] == 3819:  # CHECK constraint (times or capacity)
                            errors.append("The slot breaks a rule for times or capacity.")
                        else:
                            errors.append(f"The slot could not be saved (database error {e.args[0]}).")
                for message in errors:
                    flash(message)
    finally:
        connection.close()
    return render_template("slots/form.html", business=business, slot=None,
                           form=request.form, locked=False)


@bp.route("/owner/slots/<int:slot_id>/edit", methods=["GET", "POST"])
@role_required("owner")
def edit_slot(slot_id):
    if request.method == "POST":
        check_csrf()
    connection = get_connection()
    try:
        with connection.cursor() as cursor:
            # On POST the slot row is locked (FOR UPDATE) until commit/rollback, so no
            # new reservation can be made for it while we check and change the capacity.
            slot = own_slot_or_404(cursor, slot_id, lock=request.method == "POST")
            business = {"business_id": slot["business_id"], "name": slot["business_name"]}
            if slot["status"] != "open" or slot["start_time"] <= datetime.now():
                flash("Only open slots that have not started yet can be edited.")
                return redirect(url_for("slots.list_slots", business_id=slot["business_id"]))

            # Every reservation that is not cancelled uses one place in the slot.
            cursor.execute("""
                SELECT COUNT(*) AS used FROM reservations
                WHERE slot_id = %s AND status <> 'cancelled'
            """, (slot_id,))
            used = cursor.fetchone()["used"]
            locked = used > 0  # with reservations, only the capacity can change

            if request.method == "GET":
                form = {
                    "date": slot["start_time"].strftime("%Y-%m-%d"),
                    "start": slot["start_time"].strftime("%H:%M"),
                    "end": slot["end_time"].strftime("%H:%M"),
                    "capacity": slot["capacity"],
                }
                return render_template("slots/form.html", business=business, slot=slot,
                                       form=form, locked=locked)

            if locked:
                # Keep the old times; read only the capacity.
                data = {"start_time": slot["start_time"], "end_time": slot["end_time"],
                        "capacity": request.form.get("capacity", type=int)}
                errors = []
                if data["capacity"] is None or not 1 <= data["capacity"] <= 200:
                    errors.append("Capacity must be a whole number between 1 and 200.")
            else:
                data, errors = read_slot_form(slot)
            if not errors and data["capacity"] < used:
                errors.append(f"Capacity cannot be lower than the {used} reservations already made.")

            if not errors:
                try:
                    cursor.execute("""
                        UPDATE pickup_slots
                        SET start_time = %s, end_time = %s, capacity = %s
                        WHERE slot_id = %s
                    """, (data["start_time"], data["end_time"], data["capacity"], slot_id))
                    connection.commit()  # also releases the lock
                    flash("The slot was updated.")
                    return redirect(url_for("slots.list_slots", business_id=slot["business_id"]))
                except pymysql.MySQLError as e:
                    connection.rollback()
                    if e.args[0] == 1062:    # UNIQUE (business_id, start_time)
                        errors.append("This business already has a slot starting at this time.")
                    elif e.args[0] == 3819:  # CHECK constraint (times or capacity)
                        errors.append("The slot breaks a rule for times or capacity.")
                    else:
                        errors.append(f"The slot could not be saved (database error {e.args[0]}).")
            for message in errors:
                flash(message)
    finally:
        connection.close()
    return render_template("slots/form.html", business=business, slot=slot,
                           form=request.form, locked=locked)

@bp.route("/owner/slots/<int:slot_id>/cancel", methods=["POST"])
@role_required("owner")
def cancel_slot(slot_id):
    check_csrf()
    connection = get_connection()
    try:
        connection.begin()
        with connection.cursor() as cursor:
            # 1) Lock the slot first (same lock order as reservations.py: slot, then listings).
            slot = own_slot_or_404(cursor, slot_id, lock=True)
            back = url_for("slots.list_slots", business_id=slot["business_id"])
            if slot["status"] != "open" or slot["start_time"] <= datetime.now():
                flash("Only open slots that have not started yet can be cancelled.")
                return redirect(back)
            try:
                # 2) How many items of each listing are in the active reservations of this slot?
                #    This must run BEFORE step 4, while the reservations are still pending/confirmed.
                cursor.execute("""
                    SELECT ri.listing_id, SUM(ri.quantity) AS quantity
                    FROM reservation_items ri
                    JOIN reservations r ON r.reservation_id = ri.reservation_id
                    WHERE r.slot_id = %s AND r.status IN ('pending', 'confirmed')
                    GROUP BY ri.listing_id
                    ORDER BY ri.listing_id
                """, (slot_id,))
                # 3) Give the items back to stock (each UPDATE also locks that listing row).
                for row in cursor.fetchall():
                    cursor.execute("""
                        UPDATE listings SET quantity_available = quantity_available + %s
                        WHERE listing_id = %s
                    """, (row["quantity"], row["listing_id"]))
                # 4) Cancel the active reservations (picked_up and no_show are not touched).
                cursor.execute("""
                    UPDATE reservations SET status = 'cancelled'
                    WHERE slot_id = %s AND status IN ('pending', 'confirmed')
                """, (slot_id,))
                cancelled = cursor.rowcount
                # 5) Cancel the slot itself.
                cursor.execute("""
                    UPDATE pickup_slots SET status = 'cancelled'
                    WHERE slot_id = %s AND status = 'open'
                """, (slot_id,))
                connection.commit()
                flash(f"The slot was cancelled. {cancelled} reservation(s) were cancelled "
                      f"and their items were returned to stock.")
            except pymysql.MySQLError:
                # Any error: undo everything, so stock and reservations never get out of step.
                connection.rollback()
                flash("The slot could not be cancelled. Nothing was changed.")
    finally:
        connection.close()
    return redirect(back)