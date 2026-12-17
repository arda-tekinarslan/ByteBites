"""Owner's surplus listings (Arda): FR-10.

GET       /owner/listings                 the owner's listings with a derived state
GET, POST /owner/listings/new             publish a listing for one of the owner's active items
GET, POST /owner/listings/<id>/edit       change price, quantity or best-before time
POST      /owner/listings/<id>/cancel     status = 'cancelled' (reservations already made stay valid)
"""
from datetime import datetime

import pymysql
from flask import Blueprint, abort, flash, redirect, render_template, request, session, url_for
from werkzeug.datastructures import MultiDict

from auth import check_csrf, role_required
from db import get_connection

bp = Blueprint("owner_listings", __name__)

DATETIME_FORMAT = "%Y-%m-%dT%H:%M"  # the format of <input type="datetime-local">
MAX_QUANTITY = 999                 # quantity_total is SMALLINT UNSIGNED; 999 is a sane upper limit

# Messages for the SIGNAL errors (1644) of trg_listings_price_insert / trg_listings_update.
# Both triggers use the same error code, so the trigger's message text tells them apart.
TRIGGER_MESSAGES = {
    "discounted_price": "The discounted price must be lower than the item's original price.",
    "best_before": "Best before cannot be earlier than the end of a pickup slot that "
                   "already has a reservation for this listing.",
}


def own_listing_or_404(cursor, listing_id, lock=False):
    """The listing, but only if its item belongs to one of the owner's businesses.

    Same idea as own_item_or_404 in items.py: the id comes from the URL, so we
    must check ownership (IDOR), and we answer 404 so the id is not revealed.
    lock=True adds FOR UPDATE: the listing row stays locked until commit/rollback,
    so no reservation can change its quantities while we check and update them.
    """
    cursor.execute("""
        SELECT l.*, f.name AS item_name, f.original_price
        FROM listings l
        JOIN food_items f ON f.item_id = l.item_id
        JOIN businesses b ON b.business_id = f.business_id
        WHERE l.listing_id = %s AND b.owner_id = %s
    """ + (" FOR UPDATE OF l" if lock else ""), (listing_id, session["user_id"]))
    listing = cursor.fetchone()
    if listing is None:
        abort(404)
    return listing


def read_listing_form():
    """Read and validate price, quantity and best-before (NFR-09). Returns (data, errors)."""
    form = request.form
    data = {
        "price": form.get("discounted_price", type=float),
        "quantity": form.get("quantity_total", type=int),
        "best_before": None,
    }
    errors = []
    # 'not (0 < x <= max)' also rejects nan and inf; max fits DECIMAL(8,2)
    if data["price"] is None or not (0 < data["price"] <= 999999.99):
        errors.append("Discounted price must be between 0.01 and 999999.99.")
    if data["quantity"] is None or not (1 <= data["quantity"] <= MAX_QUANTITY):
        errors.append(f"Quantity must be a whole number between 1 and {MAX_QUANTITY}.")
    try:
        data["best_before"] = datetime.strptime(form.get("best_before", ""), DATETIME_FORMAT)
        if data["best_before"] <= datetime.now():
            errors.append("Best before must be in the future.")
    except ValueError:  # empty or not a date
        errors.append("Enter a valid best-before date and time.")
    return data, errors


def trigger_message(error):
    """Turn a trigger's SIGNAL (1644) into a message for the owner; None if it is not ours."""
    if error.args[0] == 1644:
        for word, message in TRIGGER_MESSAGES.items():
            if word in error.args[1]:
                return message
    return None


@bp.route("/owner/listings")
@role_required("owner")
def list_listings():
    connection = get_connection()
    try:
        with connection.cursor() as cursor:
            # Sold out and expired are not stored; they are derived here (M2 v4 DR-08).
            # reserved = quantity_total - quantity_available (also derived).
            cursor.execute("""
                SELECT l.listing_id, f.name AS item, b.name AS business,
                       f.original_price, l.discounted_price,
                       l.quantity_total, l.quantity_available,
                       l.quantity_total - l.quantity_available AS reserved,
                       l.best_before,
                       CASE
                           WHEN l.status = 'cancelled'      THEN 'cancelled'
                           WHEN l.best_before <= NOW()       THEN 'expired'
                           WHEN l.quantity_available = 0     THEN 'sold out'
                           ELSE 'active'
                       END AS state
                FROM listings l
                JOIN food_items f ON f.item_id = l.item_id
                JOIN businesses b ON b.business_id = f.business_id
                WHERE b.owner_id = %s
                ORDER BY (l.status = 'active' AND l.best_before > NOW()) DESC,
                         l.best_before DESC, l.listing_id DESC
            """, (session["user_id"],))
            listings = cursor.fetchall()
    finally:
        connection.close()
    return render_template("owner_listings/list.html", listings=listings)


@bp.route("/owner/listings/new", methods=["GET", "POST"])
@role_required("owner")
def new_listing():
    if request.method == "POST":
        check_csrf()
    connection = get_connection()
    try:
        with connection.cursor() as cursor:
            # Only the owner's own, active items can get a new listing.
            cursor.execute("""
                SELECT f.item_id, f.name, f.original_price, b.name AS business
                FROM food_items f
                JOIN businesses b ON b.business_id = f.business_id
                WHERE b.owner_id = %s AND f.is_active = TRUE
                ORDER BY b.name, f.name
            """, (session["user_id"],))
            items = cursor.fetchall()

            if request.method == "POST":
                data, errors = read_listing_form()
                item_id = request.form.get("item_id", type=int)
                # The item id comes from the browser: it must be one of ours (IDOR)
                if item_id not in {i["item_id"] for i in items}:
                    errors.append("Choose one of your active items.")
                if not errors:
                    try:
                        # A new listing starts with everything available.
                        # trg_listings_price_insert checks price < original_price (NFR-03).
                        cursor.execute("""
                            INSERT INTO listings (item_id, discounted_price, quantity_total,
                                                  quantity_available, best_before)
                            VALUES (%s, %s, %s, %s, %s)
                        """, (item_id, data["price"], data["quantity"], data["quantity"],
                              data["best_before"]))
                        connection.commit()
                        flash("The listing was published.", "success")
                        return redirect(url_for("owner_listings.list_listings"))
                    except pymysql.err.OperationalError as e:
                        connection.rollback()
                        message = trigger_message(e)
                        if message is None:
                            raise  # not our trigger: do not hide the error
                        errors.append(message)
                for message in errors:
                    flash(message, "error")
                form = request.form
            else:
                # "Publish" link on the items page pre-selects the item: ?item_id=57
                form = MultiDict([("item_id", request.args.get("item_id", ""))])
    finally:
        connection.close()
    return render_template("owner_listings/form.html", items=items, form=form, listing=None)


@bp.route("/owner/listings/<int:listing_id>/edit", methods=["GET", "POST"])
@role_required("owner")
def edit_listing(listing_id):
    if request.method == "POST":
        check_csrf()
    connection = get_connection()
    try:
        with connection.cursor() as cursor:
            # On POST the row is locked (FOR UPDATE) for the whole check + update
            listing = own_listing_or_404(cursor, listing_id, lock=request.method == "POST")
            if listing["status"] != "active":
                flash("A cancelled listing cannot be edited.", "error")
                return redirect(url_for("owner_listings.list_listings"))
            reserved = listing["quantity_total"] - listing["quantity_available"]

            if request.method == "GET":
                form = MultiDict([
                    ("discounted_price", str(listing["discounted_price"])),
                    ("quantity_total", str(listing["quantity_total"])),
                    ("best_before", listing["best_before"].strftime(DATETIME_FORMAT)),
                ])
                return render_template("owner_listings/form.html", form=form,
                                       listing=listing, reserved=reserved)

            data, errors = read_listing_form()
            if not errors and data["quantity"] < reserved:
                errors.append(f"Quantity cannot be lower than the {reserved} already reserved.")
            if not errors:
                try:
                    # M2 v4 FR-10: quantity_available changes by the same difference as
                    # quantity_total, in ONE statement. MySQL evaluates SET from left to
                    # right, so quantity_available is computed with the OLD quantity_total.
                    # Example: total 10, available 4 (6 reserved), new total 8
                    #          -> available = 4 + 8 - 10 = 2, total = 8 (still 6 reserved).
                    # The columns are UNSIGNED: "8 - 10" alone would be negative and MySQL
                    # stops with error 1690 (out of range). Adding first (4 + 8 = 12) and
                    # subtracting after keeps every step >= 0, because new total >= reserved.
                    cursor.execute("""
                        UPDATE listings
                        SET quantity_available = quantity_available + %s - quantity_total,
                            quantity_total = %s,
                            discounted_price = %s,
                            best_before = %s
                        WHERE listing_id = %s
                    """, (data["quantity"], data["quantity"], data["price"],
                          data["best_before"], listing_id))
                    connection.commit()  # also releases the FOR UPDATE lock
                    flash("The listing was updated.", "success")
                    return redirect(url_for("owner_listings.list_listings"))
                except pymysql.err.OperationalError as e:
                    connection.rollback()
                    message = trigger_message(e)
                    if message is None:
                        raise
                    errors.append(message)
            for message in errors:
                flash(message, "error")
    finally:
        connection.close()
    return render_template("owner_listings/form.html", form=request.form,
                           listing=listing, reserved=reserved)


@bp.route("/owner/listings/<int:listing_id>/cancel", methods=["POST"])
@role_required("owner")
def cancel_listing(listing_id):
    check_csrf()
    connection = get_connection()
    try:
        with connection.cursor() as cursor:
            own_listing_or_404(cursor, listing_id)
            # Cancel = status 'cancelled' (M2 v4 FR-10). The listing leaves search and
            # cannot be reserved any more, but reservations that already contain it
            # stay valid: the business still hands those items over.
            cursor.execute("""
                UPDATE listings SET status = 'cancelled'
                WHERE listing_id = %s AND status = 'active'
            """, (listing_id,))
            connection.commit()
            if cursor.rowcount:
                flash("The listing was cancelled.", "success")
            else:
                flash("The listing was already cancelled.")
    finally:
        connection.close()
    return redirect(url_for("owner_listings.list_listings"))
