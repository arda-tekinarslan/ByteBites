"""Customer-facing listing pages (Arda).

GET /listings           Q-01  search with filters, sorting and pagination (FR-12, NFR-05, NFR-06)
GET /listings/expiring  Q-11  last-chance offers that expire within 2 hours (FR-11)

Raw SQL only (no ORM). Every value that comes from the user is sent as a %s
parameter; PyMySQL escapes it, so it can never change the SQL itself (NFR-09).
"""
from flask import Blueprint, render_template, request

from db import get_connection

bp = Blueprint("listings", __name__)

PAGE_SIZE = 20  # rows per page (NFR-06)

# Same values as the ENUM of businesses.business_type, so the list is fixed in code.
BUSINESS_TYPES = ["restaurant", "cafe", "bakery", "market"]

# Whitelist for ORDER BY: the user only chooses a key, never writes SQL.
# A column name cannot be a %s parameter, so a fixed dictionary is the safe way.
# l.listing_id is the last column of every option: it is unique, so rows with an
# equal discount and best_before always come in the same order and LIMIT/OFFSET
# pages never repeat or skip a row (found by testing all pages).
SORTS = {
    "discount": "discount_pct DESC, l.best_before, l.listing_id",
    "price": "l.discounted_price ASC, l.best_before, l.listing_id",
    "expiry": "l.best_before ASC, l.listing_id",
}


# When can a listing be picked up? The business has an open future slot with free
# capacity that ends before the food expires (remaining comes from the view).
# Q-01 uses this text twice: in EXISTS (is there such a slot?) and to read the first
# one for the card, so the time on a card always follows the same rules as the search.
BOOKABLE_SLOT = """s.status = 'open'
                        AND s.start_time > NOW()
                        AND s.end_time <= l.best_before
                        AND s.remaining > 0"""


def listings_sql(order_by, extra_where="", slot_window=""):
    """Q-01 as text. Used by GET /listings and by the deals on the home page (app.py).

    The f-string only inserts SQL text written in our code (order_by, extra_where,
    slot_window); all user values are still %s parameters of the caller.
    The CTE "page" finds the rows of one page. The outer SELECT then adds what the card
    shows, for these rows only: the first bookable slot (LATERAL = a subquery that may
    use the columns of the row on its left) and the allergen names.
    """
    return f"""
        WITH page AS (
        SELECT l.listing_id, f.item_id, f.business_id, f.allergens_known,
               f.name AS item, c.name AS category,
               b.name AS business, b.district,
               f.original_price, l.discounted_price,
               ROUND(100 * (1 - l.discounted_price / f.original_price)) AS discount_pct,
               l.quantity_available, l.best_before
        FROM listings l
        JOIN food_items f ON f.item_id = l.item_id
        JOIN businesses b ON b.business_id = f.business_id
        JOIN categories c ON c.category_id = f.category_id
        JOIN users o ON o.user_id = b.owner_id
        -- customer-facing visibility
        WHERE b.approval_status = 'approved'
          AND o.status = 'active'
          AND f.is_active = TRUE
          AND l.status = 'active'
          -- derived states (FR-11): not sold out, not expired; they are not stored
          AND l.quantity_available > 0
          AND l.best_before > NOW(){extra_where}
          -- bookable (see BOOKABLE_SLOT)
          AND EXISTS (SELECT 1 FROM v_slot_capacity s
                      WHERE s.business_id = b.business_id
                        AND {BOOKABLE_SLOT}
                        {slot_window})
        ORDER BY {order_by}
        LIMIT %s OFFSET %s
        )
        SELECT l.*, slot.start_time AS pickup_start, slot.end_time AS pickup_end,
               DATEDIFF(slot.start_time, NOW()) AS pickup_in_days,
               (SELECT GROUP_CONCAT(a.name ORDER BY a.name SEPARATOR ', ')
                FROM food_item_allergens fa
                JOIN allergens a ON a.allergen_id = fa.allergen_id
                WHERE fa.item_id = l.item_id) AS allergens
        FROM page l
        JOIN LATERAL (SELECT s.start_time, s.end_time FROM v_slot_capacity s
                      WHERE s.business_id = l.business_id
                        AND {BOOKABLE_SLOT}
                        {slot_window}
                      ORDER BY s.start_time LIMIT 1) AS slot
        ORDER BY {order_by}
    """


def to_number(text):
    """Server-side validation of a price box: '150' -> 150.0, '' or 'abc' -> None."""
    try:
        return float(text)
    except (TypeError, ValueError):
        return None


@bp.route("/listings")  # GET /listings runs this function
def search():
    # 1) Read the filters from the URL (?district=...&max_price=...).
    #    type=int returns None for a missing or invalid value, so bad input is ignored.
    district = request.args.get("district", "")
    category_id = request.args.get("category_id", type=int)
    business_type = request.args.get("business_type", "")
    min_price = to_number(request.args.get("min_price"))
    max_price = to_number(request.args.get("max_price"))
    hours = request.args.get("hours", type=int)
    excluded = request.args.getlist("allergen", type=int)  # several checkboxes -> list
    sort = request.args.get("sort", "discount")
    page = max(request.args.get("page", 1, type=int), 1)  # page 0 or -5 -> page 1

    # 2) Build the WHERE clause: a filter the user leaves empty is simply not added.
    #    conditions holds only SQL text that we wrote; the user's values go to params.
    conditions = []
    params = []
    if district:
        conditions.append("b.district = %s")
        params.append(district)
    if category_id:
        conditions.append("f.category_id = %s")
        params.append(category_id)
    if business_type in BUSINESS_TYPES:
        conditions.append("b.business_type = %s")
        params.append(business_type)
    if min_price is not None:
        conditions.append("l.discounted_price >= %s")
        params.append(min_price)
    if max_price is not None:
        conditions.append("l.discounted_price <= %s")
        params.append(max_price)
    if excluded:
        # One %s per chosen allergen: "%s, %s". Only placeholders are joined, never values.
        placeholders = ", ".join(["%s"] * len(excluded))
        # allergens_known = TRUE: an item whose allergen list was never entered has no
        # rows in food_item_allergens, so without this check it would look allergen-free.
        # NOT EXISTS: drop the item if it has at least one of the excluded allergens.
        conditions.append(
            "f.allergens_known = TRUE AND NOT EXISTS ("
            " SELECT 1 FROM food_item_allergens fa"
            " WHERE fa.item_id = f.item_id"
            f" AND fa.allergen_id IN ({placeholders}))"
        )
        params.extend(excluded)
    slot_window = ""
    if hours in (3, 6, 24, 48):  # only the choices offered in the form
        slot_window = "AND s.start_time <= NOW() + INTERVAL %s HOUR"
        params.append(hours)
    extra_where = "".join(f"\n  AND {c}" for c in conditions)
    order_by = SORTS.get(sort, SORTS["discount"])  # unknown key -> default sort

    # 3) Q-01
    sql = listings_sql(order_by, extra_where, slot_window)
    # The order of params follows the %s signs: filters, hours (EXISTS), LIMIT, OFFSET,
    # hours again (first slot).
    params += [PAGE_SIZE, (page - 1) * PAGE_SIZE]  # page 2 -> skip the first 20 rows
    if slot_window:
        params.append(hours)

    connection = get_connection()
    try:
        with connection.cursor() as cursor:
            cursor.execute(sql, params)
            listings = cursor.fetchall()  # list of dicts, one per row
            # Options for the filter form come from the database, so a category the
            # admin adds or renames appears here without changing the code.
            cursor.execute("SELECT DISTINCT district FROM businesses"
                           " WHERE approval_status = 'approved' ORDER BY district")
            districts = [row["district"] for row in cursor.fetchall()]
            cursor.execute("SELECT category_id, name FROM categories ORDER BY name")
            categories = cursor.fetchall()
            cursor.execute("SELECT allergen_id, name FROM allergens ORDER BY name")
            allergens = cursor.fetchall()
    finally:
        connection.close()  # always closed, even after an error

    # args and excluded are sent back so the form keeps the user's choices.
    return render_template(
        "listings/search.html",
        listings=listings, districts=districts, categories=categories,
        allergens=allergens, business_types=BUSINESS_TYPES,
        args=request.args, excluded=excluded, page=page, page_size=PAGE_SIZE,
    )


@bp.route("/listings/expiring")  # Q-11: last-chance offers (FR-11)
def expiring():
    # Same visibility and bookable-slot rules as Q-01, so an offer shown here can
    # really be reserved. No user input, so the query has no parameters.
    sql = """
        SELECT l.listing_id, f.name AS item, b.name AS business, b.district,
               f.original_price, l.discounted_price,
               ROUND(100 * (1 - l.discounted_price / f.original_price)) AS discount_pct,
               l.quantity_available, l.best_before,
               TIMESTAMPDIFF(MINUTE, NOW(), l.best_before) AS minutes_left,
               f.allergens_known,
               (SELECT GROUP_CONCAT(a.name ORDER BY a.name SEPARATOR ', ')
                FROM food_item_allergens fa
                JOIN allergens a ON a.allergen_id = fa.allergen_id
                WHERE fa.item_id = f.item_id) AS allergens
        FROM listings l
        JOIN food_items f ON f.item_id = l.item_id
        JOIN businesses b ON b.business_id = f.business_id
        JOIN users o ON o.user_id = b.owner_id
        WHERE b.approval_status = 'approved'
          AND o.status = 'active'
          AND f.is_active = TRUE
          AND l.status = 'active'
          AND l.quantity_available > 0
          AND l.best_before > NOW()
          AND l.best_before <= NOW() + INTERVAL 2 HOUR  -- expires within the next 2 hours
          AND EXISTS (SELECT 1 FROM v_slot_capacity s
                      WHERE s.business_id = b.business_id
                        AND s.status = 'open'
                        AND s.start_time > NOW()
                        AND s.end_time <= l.best_before
                        AND s.remaining > 0)
        ORDER BY l.best_before, l.listing_id  -- soonest first; listing_id fixes the order
        LIMIT 20
    """
    connection = get_connection()
    try:
        with connection.cursor() as cursor:
            cursor.execute(sql)
            listings = cursor.fetchall()
    finally:
        connection.close()
    return render_template("listings/expiring.html", listings=listings)
