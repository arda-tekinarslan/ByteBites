"""Integration tests through the real Flask routes: concurrent reservations, rollback,
review eligibility, savings and the favorites feed.

Needs a DISPOSABLE MySQL instance with schema.sql and every trigger (seed data optional).
Never run it against a personal or shared ByteBites database: it leaves its rows there.
    BYTEBITES_TEST_DB=disposable, DB_* and SECRET_KEY set to the test instance, then
    python -m unittest discover -s tests -p test_reservations_reviews.py -v
"""
import os
import secrets
import threading
import unittest
from decimal import Decimal

from werkzeug.security import generate_password_hash

if os.environ.get("BYTEBITES_TEST_DB") != "disposable":
    raise RuntimeError("Use a disposable MySQL instance and set BYTEBITES_TEST_DB=disposable.")
from app import app
from db import execute, query

PASSWORD = "Sample!12345"


def one(sql, *params):
    return list(query(sql, params, one=True).values())[0]


class ReservationsReviews(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        app.config.update(TESTING=True)
        cls.tag = secrets.token_hex(4)
        cls.admin = cls.user("admin")
        cls.owner = cls.user("owner")
        cls.category = execute("INSERT INTO categories (name) VALUES (%s)", (f"Test {cls.tag}",))
        cls.business = cls.new_business()

    @classmethod
    def user(cls, role):
        email = f"{role}-{secrets.token_hex(4)}@test.local"
        user_id = execute("INSERT INTO users (full_name, email, password_hash, role) VALUES (%s, %s, %s, %s)",
                          ("Test Account", email, generate_password_hash(PASSWORD), role))
        return user_id, email

    @classmethod
    def new_business(cls):
        return execute("""
            INSERT INTO businesses (owner_id, reviewed_by, name, business_type, address, district, phone,
                                    opening_time, closing_time, approval_status, reviewed_at)
            VALUES (%s, %s, %s, 'bakery', 'Test address', 'Test district', '05001112233',
                    '08:00', '20:00', 'approved', NOW())
        """, (cls.owner[0], cls.admin[0], f"Bakery {secrets.token_hex(4)}"))

    def slot(self, day, capacity=5, business=None):
        return execute("""
            INSERT INTO pickup_slots (business_id, start_time, end_time, capacity)
            VALUES (%s, CURDATE() + INTERVAL %s DAY + INTERVAL 10 HOUR,
                        CURDATE() + INTERVAL %s DAY + INTERVAL 11 HOUR, %s)
        """, (business or self.business, day, day, capacity))

    def listing(self, stock, business=None):
        item = execute("INSERT INTO food_items (business_id, category_id, name, original_price) VALUES (%s, %s, %s, 40)",
                       (business or self.business, self.category, f"Bread {secrets.token_hex(4)}"))
        return execute("""
            INSERT INTO listings (item_id, discounted_price, quantity_total, quantity_available, best_before)
            VALUES (%s, 18, %s, %s, NOW() + INTERVAL 60 DAY)
        """, (item, stock, stock))

    def client(self, account):
        c = app.test_client()
        c.get("/login")
        self.assertEqual(self.post(c, "/login", email=account[1], password=PASSWORD).status_code, 302)
        c.get("/profile")
        return c

    def post(self, c, url, **data):
        with c.session_transaction() as s:
            data["csrf_token"] = s["_csrf_token"]
        return c.post(url, data=data)

    def reserve(self, c, slot, **quantities):
        return self.post(c, "/reservations/new", slot_id=slot, **quantities)

    def race(self, requests):
        """Send the requests at the same moment from separate threads."""
        barrier, errors = threading.Barrier(len(requests)), []

        def run(request):
            try:
                barrier.wait()
                request()
            except Exception as error:  # a thread must not hide its error
                errors.append(error)
        threads = [threading.Thread(target=run, args=(r,)) for r in requests]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(errors, [])

    def test_1_last_unit_is_sold_once(self):
        clients = [self.client(self.user("customer")) for _ in range(5)]
        for day in range(20, 30):  # 10 rounds: 5 customers want the last unit
            listing, slot = self.listing(1), self.slot(day, capacity=50)
            self.race([lambda c=c: self.reserve(c, slot, **{f"quantity_{listing}": 1}) for c in clients])
            self.assertEqual(one("SELECT COUNT(*) FROM reservations WHERE slot_id = %s", slot), 1)
            self.assertEqual(one("SELECT quantity_available FROM listings WHERE listing_id = %s", listing), 0)

    def test_2_last_place_of_a_slot_is_given_once(self):
        clients = [self.client(self.user("customer")) for _ in range(5)]
        listing = self.listing(50)
        for day in range(30, 40):
            slot = self.slot(day, capacity=1)
            self.race([lambda c=c: self.reserve(c, slot, **{f"quantity_{listing}": 1}) for c in clients])
            self.assertEqual(one("SELECT COUNT(*) FROM reservations WHERE slot_id = %s", slot), 1)
        self.assertEqual(one("SELECT quantity_available FROM listings WHERE listing_id = %s", listing), 40)

    def test_3_rollback_leaves_nothing(self):
        # The first listing has stock, the second has not: the whole reservation is undone.
        first, second, slot = self.listing(5), self.listing(1), self.slot(41)
        c = self.client(self.user("customer"))
        self.reserve(c, slot, **{f"quantity_{first}": 2, f"quantity_{second}": 3})
        self.assertIn(b"unavailable", c.get("/my/reservations").data)
        self.assertEqual(one("SELECT COUNT(*) FROM reservations WHERE slot_id = %s", slot), 0)
        self.assertEqual(one("SELECT COUNT(*) FROM reservation_items WHERE listing_id = %s", first), 0)
        self.assertEqual(one("SELECT quantity_available FROM listings WHERE listing_id = %s", first), 5)

    def test_4_review_and_savings(self):
        customer = self.user("customer")
        c, other, owner = self.client(customer), self.client(self.user("customer")), self.client(self.owner)
        self.assertIn(b"No savings yet", c.get("/my/savings").data)
        listing, slot = self.listing(5), self.slot(42)
        self.reserve(c, slot, **{f"quantity_{listing}": 2})
        r = query("SELECT reservation_id, pickup_code FROM reservations WHERE slot_id = %s", (slot,), one=True)
        review = f"/my/reservations/{r['reservation_id']}/review"

        # Not picked up yet: no review, no savings
        self.assertEqual(self.post(c, review, rating=5).status_code, 404)
        self.assertIn(b"No savings yet", c.get("/my/savings").data)
        self.post(owner, "/owner/reservations", action="pickup", reservation_id=r["reservation_id"],
                  pickup_code=r["pickup_code"])

        self.assertEqual(self.post(other, review, rating=5).status_code, 404)  # someone else's pickup
        self.post(c, review, rating=6)
        self.assertEqual(one("SELECT COUNT(*) FROM reviews WHERE reservation_id = %s", r["reservation_id"]), 0)
        self.post(c, review, rating=5, comment="Good")
        self.post(c, review, rating=1)  # second review of the same reservation
        self.assertEqual(one("SELECT rating FROM reviews WHERE reservation_id = %s", r["reservation_id"]), 5)

        # 2 x (40 - 18) = 44; new prices do not change it
        self.assertIn(b"You saved 44.00 TL", c.get("/my/savings").data)
        execute("UPDATE listings SET discounted_price = 5 WHERE listing_id = %s", (listing,))
        execute("UPDATE food_items f JOIN listings l ON l.item_id = f.item_id SET f.original_price = 90 "
                "WHERE l.listing_id = %s", (listing,))
        self.assertIn(b"You saved 44.00 TL", c.get("/my/savings").data)
        self.assertNotIn(b"44.00 TL", other.get("/my/savings").data)
        self.assertEqual(owner.get("/my/savings").status_code, 403)
        self.assertEqual(app.test_client().get("/my/savings").status_code, 302)

    def test_5_favorites_feed(self):
        shop, not_favorite = self.new_business(), self.new_business()
        for b in (shop, not_favorite):
            self.slot(43, business=b)
        mine, others, sold_out = self.listing(5, shop), self.listing(5, not_favorite), self.listing(1, shop)
        execute("UPDATE listings SET quantity_available = 0 WHERE listing_id = %s", (sold_out,))
        c = self.client(self.user("customer"))
        self.post(c, "/favorites", business_id=shop)
        page = c.get("/favorites").get_data(as_text=True)
        self.assertIn(f"listing_id={mine}", page)
        self.assertNotIn(f"listing_id={others}", page)
        self.assertNotIn(f"listing_id={sold_out}", page)
        execute("UPDATE businesses SET approval_status = 'pending', reviewed_by = NULL, reviewed_at = NULL "
                "WHERE business_id = %s", (shop,))
        self.assertNotIn(f"listing_id={mine}", c.get("/favorites").get_data(as_text=True))

    def test_6_top_rated_matches_python(self):
        """Q-08 against the same rule computed row by row in Python."""
        rows = query("""
            SELECT b.business_id, b.district, v.rating, b.approval_status, o.status
            FROM reviews v JOIN reservations r ON r.reservation_id = v.reservation_id
            JOIN pickup_slots s ON s.slot_id = r.slot_id JOIN businesses b ON b.business_id = s.business_id
            JOIN users o ON o.user_id = b.owner_id WHERE v.status = 'visible'""")
        if len(rows) < 100:
            self.skipTest("needs the seed data")
        platform = Decimal(sum(r["rating"] for r in rows)) / len(rows)
        shops = {}
        for r in rows:
            if r["approval_status"] == "approved" and r["status"] == "active":
                shops.setdefault((r["district"], r["business_id"]), []).append(r["rating"])
        rated = {k: (round(Decimal(sum(v)) / len(v), 2), len(v)) for k, v in shops.items()
                 if len(v) >= 5 and Decimal(sum(v)) / len(v) > platform}
        expected = {b for (d, b), score in rated.items()
                    if sum(1 for (d2, _), other in rated.items() if d2 == d and other > score) < 3}
        page = app.test_client().get("/reports/ratings").get_data(as_text=True)
        shown = {b for (_, b) in shops if f'/businesses/{b}"' in page}
        self.assertEqual(shown, expected)


if __name__ == "__main__":
    unittest.main()
