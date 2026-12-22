import pymysql
from flask import Blueprint, abort, flash, redirect, render_template, request, session, url_for

from auth import check_csrf, role_required
from db import get_connection

bp = Blueprint("reviews", __name__)


@bp.get("/businesses/<int:business_id>/reviews")
def business_reviews(business_id):
    with get_connection() as connection, connection.cursor() as cursor:
        cursor.execute("""
            SELECT b.business_id, b.name
            FROM businesses AS b
            JOIN users AS o ON o.user_id = b.owner_id
            WHERE b.business_id = %s AND b.approval_status = 'approved' AND o.status = 'active'
        """, (business_id,))
        business = cursor.fetchone()
        if business is None:
            abort(404)
        cursor.execute("""
            SELECT v.rating, v.comment, v.owner_reply, v.created_at, u.full_name AS customer_name
            FROM reviews AS v
            JOIN reservations AS r ON r.reservation_id = v.reservation_id
            JOIN users AS u ON u.user_id = r.customer_id
            JOIN pickup_slots AS s ON s.slot_id = r.slot_id
            WHERE s.business_id = %s AND v.status = 'visible'
            ORDER BY v.created_at DESC, v.review_id DESC
        """, (business_id,))
        reviews = cursor.fetchall()
    return render_template("reviews/business.html", business=business, reviews=reviews)


@bp.get("/my/reviews")
@role_required("customer")
def my_reviews():
    with get_connection() as connection, connection.cursor() as cursor:
        cursor.execute("""
            SELECT r.reservation_id, r.picked_up_at, b.name AS business_name,
                   v.review_id, v.rating, v.comment, v.owner_reply, v.status AS review_status
            FROM reservations AS r
            JOIN pickup_slots AS s ON s.slot_id = r.slot_id
            JOIN businesses AS b ON b.business_id = s.business_id
            LEFT JOIN reviews AS v ON v.reservation_id = r.reservation_id
            WHERE r.customer_id = %s AND r.status = 'picked_up'
            ORDER BY r.picked_up_at DESC, r.reservation_id DESC
        """, (session["user_id"],))
        reservations = cursor.fetchall()
    return render_template("reviews/my_reviews.html", reservations=reservations)


@bp.post("/my/reservations/<int:reservation_id>/review")
@role_required("customer")
def create_review(reservation_id):
    check_csrf()
    rating = request.form.get("rating", type=int)
    comment = request.form.get("comment", "").strip()
    if rating not in range(1, 6) or len(comment) > 2000:
        flash("Choose a rating from 1 to 5 and use at most 2,000 characters.", "error")
        return redirect(url_for("reviews.my_reviews"))

    with get_connection() as connection, connection.cursor() as cursor:
        try:
            cursor.execute("""
                INSERT INTO reviews (reservation_id, rating, comment)
                SELECT r.reservation_id, %s, %s
                FROM reservations AS r
                WHERE r.reservation_id = %s AND r.customer_id = %s AND r.status = 'picked_up'
            """, (rating, comment or None, reservation_id, session["user_id"]))
            if cursor.rowcount != 1:
                abort(404)
            connection.commit()
            flash("Review submitted.", "success")
        except pymysql.err.IntegrityError as error:
            connection.rollback()
            if error.args[0] != 1062:
                raise
            flash("This reservation already has a review.", "error")
    return redirect(url_for("reviews.my_reviews"))


@bp.post("/my/reviews/<int:review_id>/edit")
@role_required("customer")
def edit_review(review_id):
    check_csrf()
    rating = request.form.get("rating", type=int)
    comment = request.form.get("comment", "").strip()
    if rating not in range(1, 6) or len(comment) > 2000:
        flash("Choose a rating from 1 to 5 and use at most 2,000 characters.", "error")
        return redirect(url_for("reviews.my_reviews"))

    with get_connection() as connection, connection.cursor() as cursor:
        cursor.execute("""
            SELECT v.review_id FROM reviews AS v
            JOIN reservations AS r ON r.reservation_id = v.reservation_id
            WHERE v.review_id = %s AND r.customer_id = %s
              AND r.status = 'picked_up' AND v.status = 'visible'
            FOR UPDATE
        """, (review_id, session["user_id"]))
        if cursor.fetchone() is None:
            abort(404)
        cursor.execute("UPDATE reviews SET rating = %s, comment = %s WHERE review_id = %s",
                       (rating, comment or None, review_id))
        connection.commit()
    flash("Review updated.", "success")
    return redirect(url_for("reviews.my_reviews"))


@bp.post("/my/reviews/<int:review_id>/delete")
@role_required("customer")
def delete_review(review_id):
    check_csrf()
    with get_connection() as connection, connection.cursor() as cursor:
        cursor.execute("""
            DELETE v FROM reviews AS v
            JOIN reservations AS r ON r.reservation_id = v.reservation_id
            WHERE v.review_id = %s AND r.customer_id = %s
              AND r.status = 'picked_up' AND v.status = 'visible'
        """, (review_id, session["user_id"]))
        if cursor.rowcount != 1:
            abort(404)
        connection.commit()
    flash("Review deleted.", "success")
    return redirect(url_for("reviews.my_reviews"))


@bp.get("/owner/reviews")
@role_required("owner")
def owner_reviews():
    with get_connection() as connection, connection.cursor() as cursor:
        cursor.execute("""
            SELECT v.review_id, v.rating, v.comment, v.owner_reply, v.created_at,
                   b.name AS business_name
            FROM reviews AS v
            JOIN reservations AS r ON r.reservation_id = v.reservation_id
            JOIN pickup_slots AS s ON s.slot_id = r.slot_id
            JOIN businesses AS b ON b.business_id = s.business_id
            WHERE b.owner_id = %s AND v.status = 'visible'
            ORDER BY v.created_at DESC, v.review_id DESC
        """, (session["user_id"],))
        reviews = cursor.fetchall()
    return render_template("reviews/manage.html", reviews=reviews, moderation=False)


@bp.post("/owner/reviews/<int:review_id>/reply")
@role_required("owner")
def reply(review_id):
    check_csrf()
    message = request.form.get("reply", "").strip()
    if not 1 <= len(message) <= 2000:
        flash("Enter a reply of up to 2,000 characters.", "error")
        return redirect(url_for("reviews.owner_reviews"))
    with get_connection() as connection, connection.cursor() as cursor:
        cursor.execute("""
            UPDATE reviews AS v
            JOIN reservations AS r ON r.reservation_id = v.reservation_id
            JOIN pickup_slots AS s ON s.slot_id = r.slot_id
            JOIN businesses AS b ON b.business_id = s.business_id
            SET v.owner_reply = %s, v.replied_at = NOW()
            WHERE v.review_id = %s AND b.owner_id = %s AND v.status = 'visible'
        """, (message, review_id, session["user_id"]))
        if cursor.rowcount == 0:
            cursor.execute("""
                SELECT 1 FROM reviews AS v
                JOIN reservations AS r ON r.reservation_id = v.reservation_id
                JOIN pickup_slots AS s ON s.slot_id = r.slot_id
                JOIN businesses AS b ON b.business_id = s.business_id
                WHERE v.review_id = %s AND b.owner_id = %s AND v.status = 'visible'
            """, (review_id, session["user_id"]))
            if cursor.fetchone() is None:
                abort(404)
        connection.commit()
    flash("Reply saved.", "success")
    return redirect(url_for("reviews.owner_reviews"))


@bp.get("/admin/reviews")
@role_required("admin")
def admin_reviews():
    page = max(1, request.args.get("page", 1, type=int))
    with get_connection() as connection, connection.cursor() as cursor:
        cursor.execute("""
            SELECT v.review_id, v.rating, v.comment, v.owner_reply, v.created_at,
                   b.name AS business_name
            FROM reviews AS v
            JOIN reservations AS r ON r.reservation_id = v.reservation_id
            JOIN pickup_slots AS s ON s.slot_id = r.slot_id
            JOIN businesses AS b ON b.business_id = s.business_id
            WHERE v.status = 'visible'
            ORDER BY v.created_at DESC, v.review_id DESC
            LIMIT 51 OFFSET %s
        """, ((page - 1) * 50,))
        reviews = cursor.fetchall()
    return render_template("reviews/manage.html", reviews=reviews[:50], moderation=True,
                           page=page, has_next=len(reviews) > 50)


@bp.post("/admin/reviews/<int:review_id>/remove")
@role_required("admin")
def remove_review(review_id):
    check_csrf()
    with get_connection() as connection, connection.cursor() as cursor:
        cursor.execute("""
            UPDATE reviews SET status = 'removed', removed_by = %s
            WHERE review_id = %s AND status = 'visible'
        """, (session["user_id"], review_id))
        if cursor.rowcount != 1:
            abort(404)
        connection.commit()
    flash("Review removed from public listings.", "success")
    return redirect(url_for("reviews.admin_reviews"))


@bp.get("/reports/ratings")
def ratings_report():
    # Q-08: the best 3 shops of each district with at least 5 visible reviews and an
    # average above the platform average (all visible reviews).
    with get_connection() as connection, connection.cursor() as cursor:
        cursor.execute("""
            WITH rated AS (
                SELECT b.business_id, b.name, b.district,
                       ROUND(AVG(v.rating), 2) AS avg_rating,
                       COUNT(*) AS review_count
                FROM reviews v
                JOIN reservations r ON r.reservation_id = v.reservation_id
                JOIN pickup_slots s ON s.slot_id = r.slot_id
                JOIN businesses b   ON b.business_id = s.business_id
                JOIN users o        ON o.user_id = b.owner_id
                WHERE v.status = 'visible'
                  AND b.approval_status = 'approved'
                  AND o.status = 'active'
                GROUP BY b.business_id, b.name, b.district
                HAVING COUNT(*) >= 5
                   AND AVG(v.rating) > (SELECT AVG(rating) FROM reviews WHERE status = 'visible')
            ), ranked AS (
                SELECT rated.*,
                       RANK() OVER (PARTITION BY district
                                    ORDER BY avg_rating DESC, review_count DESC) AS district_rank
                FROM rated
            )
            SELECT district, district_rank, business_id, name, avg_rating, review_count
            FROM ranked
            WHERE district_rank <= 3
            ORDER BY district, district_rank, business_id
        """)
        ratings = cursor.fetchall()
    return render_template("reviews/ratings.html", ratings=ratings)
