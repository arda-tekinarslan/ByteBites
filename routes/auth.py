"""FR-01--03: account registration, authentication and self-service."""
import re
import time

import pymysql
from flask import Blueprint, abort, flash, redirect, render_template, request, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash

from auth import check_csrf, login_required, role_required, session_credentials
from db import execute, get_connection, query

bp = Blueprint("auth", __name__)
EMAIL = re.compile(r"[^\s@]+@[^\s@]+\.[^\s@]+")


def valid_password(password):
    return 8 <= len(password) <= 128


@bp.route("/register", methods=["GET", "POST"])
def register():
    if session.get("user_id"):
        return redirect(url_for("auth.profile"))
    if request.method == "POST":
        check_csrf()
        name = request.form.get("full_name", "").strip()
        email = request.form.get("email", "").strip().lower()
        phone = request.form.get("phone", "").strip()
        district = request.form.get("district", "").strip() or None
        role = request.form.get("role", "")
        password = request.form.get("password", "")
        errors = []
        if not 2 <= len(name) <= 100:
            errors.append("Enter a name of 2–100 characters.")
        if len(email) > 255 or not EMAIL.fullmatch(email):
            errors.append("Enter a valid e-mail.")
        if not 10 <= len(phone) <= 20 or not re.fullmatch(r"[+0-9 ()-]+", phone):
            errors.append("Enter a valid phone number (10–20 characters).")
        if district and len(district) > 50:
            errors.append("District must be at most 50 characters.")
        if role not in ("customer", "owner"):
            errors.append("Choose a customer or business owner account.")
        if not valid_password(password) or password != request.form.get("confirm_password"):
            errors.append("Use a matching password of 8–128 characters.")
        if not errors:
            try:
                execute("""INSERT INTO users (full_name,email,phone,password_hash,role,district)
                           VALUES (%s,%s,%s,%s,%s,%s)""",
                        (name,email,phone,generate_password_hash(password),role,district))
                flash("Account created. Please log in.", "success")
                return redirect(url_for("auth.login"))
            except pymysql.IntegrityError as exc:
                if exc.args[0] != 1062:
                    raise
                errors.append("This e-mail is already registered.")
        for error in errors:
            flash(error, "error")
    return render_template("auth/register.html", form=request.form)


@bp.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        check_csrf()
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")
        user = query("""SELECT user_id,full_name,password_hash,role,status
                        FROM users WHERE email=%s""", (email,), one=True)
        if user and user["status"] == "active" and len(password) <= 128 and check_password_hash(user["password_hash"], password):
            execute("""UPDATE users SET last_login_at=NOW()
                       WHERE user_id=%s AND status='active'""",
                    (user["user_id"],))
            session.clear()
            session.update(user_id=user["user_id"], role=user["role"], name=user["full_name"],
                           last_activity=time.time(), **session_credentials(user))
            return redirect(url_for("index"))
        flash("Invalid e-mail or password.", "error")
    return render_template("auth/login.html")


@bp.post("/logout")
def logout():
    check_csrf()
    session.clear()
    return redirect(url_for("index"))


@bp.route("/profile", methods=["GET", "POST"])
@login_required
def profile():
    user_id = session["user_id"]
    user = query("""SELECT full_name,email,phone,district,role,created_at,last_login_at
                    FROM users WHERE user_id=%s""", (user_id,), one=True)
    if not user:
        abort(404)
    if request.method == "POST":
        check_csrf()
        name = request.form.get("full_name", "").strip()
        phone = request.form.get("phone", "").strip() or None
        district = request.form.get("district", "").strip() or None
        if (not 2 <= len(name) <= 100 or
                (phone and (not 10 <= len(phone) <= 20 or not re.fullmatch(r"[+0-9 ()-]+", phone))) or
                (district and len(district) > 50)):
            flash("Enter valid name, phone and district values.", "error")
        else:
            execute("""UPDATE users SET full_name=%s,phone=%s,district=%s
                       WHERE user_id=%s AND status='active'""", (name,phone,district,user_id))
            session["name"] = name
            flash("Profile updated.", "success")
            return redirect(url_for("auth.profile"))
    return render_template("auth/profile.html", user=user)


@bp.route("/profile/password", methods=["GET", "POST"])
@login_required
def change_password():
    if request.method == "POST":
        check_csrf()
        old = request.form.get("current_password", "")
        new = request.form.get("password", "")
        with get_connection() as conn, conn.cursor() as cur:
            cur.execute("SELECT password_hash,status FROM users WHERE user_id=%s FOR UPDATE", (session["user_id"],))
            user = cur.fetchone()
            if (not user or user["status"] != "active" or len(old) > 128 or
                not check_password_hash(user["password_hash"], old)):
                flash("Current password is incorrect.", "error")
            elif not valid_password(new) or new != request.form.get("confirm_password"):
                flash("Use a matching password of 8–128 characters.", "error")
            else:
                cur.execute("""UPDATE users SET password_hash=%s
                               WHERE user_id=%s""", (generate_password_hash(new),session["user_id"]))
                conn.commit()
                session.clear()
                flash("Password changed. Please log in again.", "success")
                return redirect(url_for("auth.login"))
    return render_template("auth/change_password.html")


def cancel_owner_activity(cur, owner_id):
    """Caller holds user's row lock. Lock slots first, then reservations and listings."""
    cur.execute("""SELECT s.slot_id FROM pickup_slots s JOIN businesses b ON b.business_id=s.business_id
                   WHERE b.owner_id=%s ORDER BY s.slot_id FOR UPDATE OF s""", (owner_id,))
    slots = [row["slot_id"] for row in cur.fetchall()]
    if slots:
        marks = ",".join(["%s"] * len(slots))
        cur.execute(f"""SELECT reservation_id FROM reservations WHERE slot_id IN ({marks})
                        AND status IN ('pending','confirmed') ORDER BY reservation_id FOR UPDATE""", slots)
        ids = [row["reservation_id"] for row in cur.fetchall()]
        if ids:
            rm = ",".join(["%s"] * len(ids))
            cur.execute(f"""SELECT listing_id,SUM(quantity) AS quantity FROM reservation_items
                            WHERE reservation_id IN ({rm}) GROUP BY listing_id ORDER BY listing_id""", ids)
            for row in cur.fetchall():
                cur.execute("UPDATE listings SET quantity_available=quantity_available+%s WHERE listing_id=%s",
                            (row["quantity"], row["listing_id"]))
            cur.execute(f"UPDATE reservations SET status='cancelled' WHERE reservation_id IN ({rm}) AND status IN ('pending','confirmed')", ids)
        cur.execute(f"UPDATE pickup_slots SET status='cancelled' WHERE slot_id IN ({marks}) AND status='open'", slots)
    cur.execute("""UPDATE listings l JOIN food_items f ON f.item_id=l.item_id
                   JOIN businesses b ON b.business_id=f.business_id SET l.status='cancelled'
                   WHERE b.owner_id=%s AND l.status='active'""", (owner_id,))


@bp.post("/profile/delete")
@role_required("customer", "owner")
def delete_account():
    check_csrf()
    user_id = session["user_id"]
    password = request.form.get("current_password", "")
    if request.form.get("confirm") != "yes":
        flash("Confirm account deletion first.", "error")
        return redirect(url_for("auth.profile"))
    try:
        with get_connection() as conn, conn.cursor() as cur:
            cur.execute("SELECT role,status,password_hash FROM users WHERE user_id=%s FOR UPDATE", (user_id,))
            user = cur.fetchone()
            if (not user or user["status"] != "active" or len(password) > 128 or
                    not check_password_hash(user["password_hash"], password)):
                flash("Current password is incorrect.", "error")
                return redirect(url_for("auth.profile"))
            if user["role"] == "customer":
                cur.execute("SELECT EXISTS(SELECT 1 FROM reservations WHERE customer_id=%s) AS history", (user_id,))
                history = cur.fetchone()["history"]
            elif user["role"] == "owner":
                cur.execute("SELECT business_id FROM businesses WHERE owner_id=%s ORDER BY business_id FOR UPDATE", (user_id,))
                cur.fetchall()
                cur.execute("""SELECT EXISTS(SELECT 1 FROM reservations r JOIN pickup_slots s ON s.slot_id=r.slot_id
                               JOIN businesses b ON b.business_id=s.business_id WHERE b.owner_id=%s) AS history""", (user_id,))
                history = cur.fetchone()["history"]
                if history:
                    cancel_owner_activity(cur, user_id)
                else:
                    cur.execute("DELETE FROM businesses WHERE owner_id=%s", (user_id,))
            else:
                abort(403)
            if history:
                cur.execute("UPDATE users SET status='deleted' WHERE user_id=%s", (user_id,))
            else:
                cur.execute("DELETE FROM users WHERE user_id=%s", (user_id,))
            conn.commit()
    except pymysql.MySQLError:
        flash("Account could not be deleted. No changes were saved.", "error")
        return redirect(url_for("auth.profile"))
    session.clear()
    flash("Account deleted.", "success")
    return redirect(url_for("auth.login"))
