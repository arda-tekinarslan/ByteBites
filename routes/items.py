"""Owner's food items (Arda): FR-09.

GET       /owner/items                  the owner's catalog with allergens and active listing count
GET, POST /owner/items/new              add an item and its allergens in one transaction
GET, POST /owner/items/<id>/edit        change an item and replace its allergens in one transaction
POST      /owner/items/<id>/delete      DELETE if never reserved, otherwise soft delete (is_active = FALSE)
POST      /owner/items/<id>/activate    undo of the soft delete (is_active = TRUE)
"""
import pymysql
from flask import Blueprint, abort, flash, redirect, render_template, request, session, url_for
# abort(404) stops the request at once with an HTTP error page (used for items
# that do not exist or belong to another owner). MultiDict is the type of
# request.form: one key can hold several values (e.g. several allergens).
from werkzeug.datastructures import MultiDict

from auth import check_csrf, role_required
from db import get_connection

bp = Blueprint("items", __name__)


def owner_businesses(cursor):
    """All businesses of the logged-in owner (owner -> business is 1:N)."""
    cursor.execute("SELECT business_id, name FROM businesses WHERE owner_id = %s ORDER BY name",
                   (session["user_id"],))
    return cursor.fetchall()


def own_item_or_404(cursor, item_id):
    """The item, but only if it belongs to the logged-in owner's business.

    Without this check an owner could change another business's item just by
    typing its id in the URL (broken access control / IDOR). 404 instead of 403:
    we do not even reveal that the id exists.
    """
    cursor.execute("""
        SELECT f.* FROM food_items f
        JOIN businesses b ON b.business_id = f.business_id
        WHERE f.item_id = %s AND b.owner_id = %s
    """, (item_id, session["user_id"]))
    item = cursor.fetchone()
    if item is None:
        abort(404)
    return item


def load_choices(cursor):
    """Categories and allergens for the form (read from the DB, never hard-coded)."""
    cursor.execute("SELECT category_id, name FROM categories ORDER BY name")
    categories = cursor.fetchall()
    cursor.execute("SELECT allergen_id, name FROM allergens ORDER BY name")
    allergens = cursor.fetchall()
    return categories, allergens


def read_item_form(categories, allergens):
    """Read and validate the item form (NFR-09: never trust the browser).

    Shared by 'new' and 'edit', so both follow exactly the same rules.
    Returns (data, errors); data is only used when errors is empty.
    """
    form = request.form
    chosen = form.getlist("allergen", type=int)
    known_answer = form.get("allergens_known")  # "yes" or "no"
    data = {
        "name": form.get("name", "").strip(),
        "description": form.get("description", "").strip() or None,  # empty -> NULL
        "category_id": form.get("category_id", type=int),
        "price": form.get("original_price", type=float),
        "allergens": chosen,
        # Only an explicit "yes" sets allergens_known = TRUE, so the allergen
        # filter (NOT EXISTS) never trusts a partial or missing list (fail-safe).
        "allergens_known": known_answer == "yes",
    }
    errors = []
    if not data["name"] or len(data["name"]) > 120:
        errors.append("Name is required (at most 120 characters).")
    if data["category_id"] not in {c["category_id"] for c in categories}:
        errors.append("Choose a category.")
    # 'not (0 < x <= max)' also rejects nan and inf; max fits DECIMAL(8,2)
    if data["price"] is None or not (0 < data["price"] <= 999999.99):
        errors.append("Original price must be between 0.01 and 999999.99.")
    # getlist(type=int) silently drops values like "abc": compare the counts
    if len(chosen) != len(form.getlist("allergen")) or \
            not set(chosen) <= {a["allergen_id"] for a in allergens}:
        errors.append("Unknown allergen.")
    if known_answer not in ("yes", "no"):  # same rule as 'required' in the form
        errors.append("Say whether the allergen list is complete.")
    return data, errors


def save_allergens(cursor, item_id, allergen_ids):
    """Write the allergen rows of one item (junction table food_item_allergens)."""
    cursor.executemany(
        "INSERT INTO food_item_allergens (item_id, allergen_id) VALUES (%s, %s)",
        [(item_id, a) for a in allergen_ids])


@bp.route("/owner/items")
@role_required("owner")
def list_items():
    connection = get_connection()
    try:
        with connection.cursor() as cursor:
            # LEFT JOIN: an item without allergen rows must still be listed.
            # GROUP_CONCAT turns the allergen rows of one item into one text cell.
            cursor.execute("""
                SELECT f.item_id, f.name, b.name AS business, c.name AS category, f.original_price,
                       f.is_active, f.allergens_known,
                       GROUP_CONCAT(a.name ORDER BY a.name SEPARATOR ', ') AS allergens,
                       (SELECT COUNT(*) FROM listings l
                         WHERE l.item_id = f.item_id AND l.status = 'active'
                           AND l.best_before > NOW()) AS active_listings
                FROM food_items f
                JOIN businesses b ON b.business_id = f.business_id
                JOIN categories c ON c.category_id = f.category_id
                LEFT JOIN food_item_allergens fa ON fa.item_id = f.item_id
                LEFT JOIN allergens a ON a.allergen_id = fa.allergen_id
                WHERE b.owner_id = %s
                GROUP BY f.item_id
                ORDER BY f.is_active DESC, b.name, f.name
            """, (session["user_id"],))
            items = cursor.fetchall()
    finally:
        connection.close()
    return render_template("items/list.html", items=items)


@bp.route("/owner/items/new", methods=["GET", "POST"])
@role_required("owner")
def new_item():
    if request.method == "POST":
        check_csrf()
    connection = get_connection()
    try:
        with connection.cursor() as cursor:
            categories, allergens = load_choices(cursor)
            businesses = owner_businesses(cursor)
            if request.method == "POST":
                data, errors = read_item_form(categories, allergens)
                # The business must be one of the owner's own (never trust the id
                # sent by the browser). With one business it is chosen automatically.
                business_id = request.form.get("business_id", type=int)
                if len(businesses) == 1:
                    business_id = businesses[0]["business_id"]
                if not businesses:
                    errors.append("You have no business yet.")
                elif business_id not in {b["business_id"] for b in businesses}:
                    errors.append("Choose one of your businesses.")
                if not errors:
                    try:
                        # One transaction: the item and its allergen rows are saved
                        # together or not at all (atomicity).
                        cursor.execute("""
                            INSERT INTO food_items (business_id, category_id, name,
                                                    description, original_price, allergens_known)
                            VALUES (%s, %s, %s, %s, %s, %s)
                        """, (business_id, data["category_id"], data["name"],
                              data["description"], data["price"], data["allergens_known"]))
                        item_id = cursor.lastrowid  # the new AUTO_INCREMENT id
                        save_allergens(cursor, item_id, data["allergens"])
                        connection.commit()
                        flash(f"'{data['name']}' was added.", "success")
                        return redirect(url_for("items.list_items"))
                    except pymysql.err.IntegrityError as e:
                        connection.rollback()
                        if e.args[0] == 1062:  # UNIQUE (business_id, name)
                            errors.append("You already have an item with this name.")
                        else:
                            raise
                for message in errors:
                    flash(message, "error")
    finally:
        connection.close()
    return render_template("items/form.html", categories=categories, allergens=allergens,
                           businesses=businesses, form=request.form, item=None)


@bp.route("/owner/items/<int:item_id>/edit", methods=["GET", "POST"])
@role_required("owner")
def edit_item(item_id):
    if request.method == "POST":
        check_csrf()
    connection = get_connection()
    try:
        with connection.cursor() as cursor:
            item = own_item_or_404(cursor, item_id)
            categories, allergens = load_choices(cursor)

            if request.method == "GET":
                # Fill the form with the stored values. MultiDict has the same
                # get()/getlist() as request.form, so form.html works unchanged.
                cursor.execute("SELECT allergen_id FROM food_item_allergens WHERE item_id = %s",
                               (item_id,))
                form = MultiDict([
                    ("name", item["name"]),
                    ("category_id", str(item["category_id"])),
                    ("original_price", str(item["original_price"])),
                    ("description", item["description"] or ""),
                    ("allergens_known", "yes" if item["allergens_known"] else "no"),
                ] + [("allergen", str(r["allergen_id"])) for r in cursor.fetchall()])
                return render_template("items/form.html", categories=categories,
                                       allergens=allergens, form=form, item=item)

            data, errors = read_item_form(categories, allergens)
            if not errors:
                try:
                    # One transaction: update the item, then replace its allergen
                    # rows (delete all + insert the new set). If anything fails,
                    # rollback restores the old item and the old allergens.
                    cursor.execute("""
                        UPDATE food_items
                        SET name = %s, category_id = %s, description = %s,
                            original_price = %s, allergens_known = %s
                        WHERE item_id = %s
                    """, (data["name"], data["category_id"], data["description"],
                          data["price"], data["allergens_known"], item_id))
                    cursor.execute("DELETE FROM food_item_allergens WHERE item_id = %s", (item_id,))
                    save_allergens(cursor, item_id, data["allergens"])
                    connection.commit()
                    flash(f"'{data['name']}' was updated.", "success")
                    return redirect(url_for("items.list_items"))
                except pymysql.err.IntegrityError as e:
                    connection.rollback()
                    if e.args[0] == 1062:  # UNIQUE (business_id, name)
                        errors.append("You already have an item with this name.")
                    else:
                        raise
                except pymysql.err.OperationalError as e:
                    connection.rollback()
                    if e.args[0] == 1644:  # SIGNAL from trg_food_items_price_update (NFR-03)
                        errors.append("The original price must stay above the discounted "
                                      "price of this item's active listings.")
                    else:
                        raise
            for message in errors:
                flash(message, "error")
    finally:
        connection.close()
    return render_template("items/form.html", categories=categories,
                           allergens=allergens, form=request.form, item=item)


@bp.route("/owner/items/<int:item_id>/delete", methods=["POST"])
@role_required("owner")
def delete_item(item_id):
    check_csrf()
    connection = get_connection()
    try:
        with connection.cursor() as cursor:
            item = own_item_or_404(cursor, item_id)
            # Has any listing of this item ever been reserved?
            cursor.execute("""
                SELECT EXISTS (
                    SELECT 1 FROM reservation_items ri
                    JOIN listings l ON l.listing_id = ri.listing_id
                    WHERE l.item_id = %s
                ) AS reserved
            """, (item_id,))
            if cursor.fetchone()["reserved"]:
                # Soft delete: reservation history (and statistics) must stay,
                # and reservation_items -> listings is ON DELETE RESTRICT anyway.
                # is_active = FALSE hides the item and its listings from search (Q-01).
                cursor.execute("UPDATE food_items SET is_active = FALSE WHERE item_id = %s",
                               (item_id,))
                message = f"'{item['name']}' has reservation history, so it was deactivated."
            else:
                # Hard delete: its allergen rows and listings go with it (ON DELETE CASCADE).
                cursor.execute("DELETE FROM food_items WHERE item_id = %s", (item_id,))
                message = f"'{item['name']}' was deleted."
            connection.commit()
            flash(message, "success")
    finally:
        connection.close()
    return redirect(url_for("items.list_items"))

@bp.route("/owner/items/<int:item_id>/activate", methods=["POST"])
@role_required("owner")
def activate_item(item_id):
    check_csrf()
    connection = get_connection()
    try:
        with connection.cursor() as cursor:
            item = own_item_or_404(cursor, item_id)
            # Undo of the soft delete. Its listings that are still active and not
            # expired are in search again (Q-01 checks is_active).
            cursor.execute("UPDATE food_items SET is_active = TRUE WHERE item_id = %s",
                           (item_id,))
            connection.commit()
            flash(f"'{item['name']}' is active again.", "success")
    finally:
        connection.close()
    return redirect(url_for("items.list_items"))
