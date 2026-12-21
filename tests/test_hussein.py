"""Integration tests for an EMPTY disposable MySQL database (see README_HUSSEIN.md).
Never run against a shared or personal ByteBites database.
"""
import os
import unittest
import time
from werkzeug.security import generate_password_hash

if os.environ.get("BYTEBITES_TEST_DB") != "disposable":
    raise RuntimeError("Use a disposable MySQL instance and set BYTEBITES_TEST_DB=disposable.")
from app import app
from db import execute, query

PW = "Sample!12345"


def token(c):
    with c.session_transaction() as s:
        return s["_csrf_token"]


def post(c, url, **data):
    with c.session_transaction() as s:
        missing = not s.get('_csrf_token')
    if missing:
        c.get('/profile')
    return c.post(url, data=dict(data, csrf_token=token(c)))


def register(c, email, role="customer"):
    c.get("/register")
    return post(c, "/register", full_name="Test Account", email=email, phone="05001112233",
                district="Kadikoy", role=role, password=PW, confirm_password=PW)


def login(c, email, password=PW):
    c.get("/login")
    return post(c, "/login", email=email, password=password)


def uid(email):
    return query("SELECT user_id FROM users WHERE email=%s", (email,), one=True)["user_id"]


class HusseinIntegration(unittest.TestCase):
    def test_all(self):
        app.config.update(TESTING=True)
        self.assertEqual(query("SELECT COUNT(*) n FROM users", one=True)["n"], 0,
                         "Tests require a fresh, empty disposable database.")
        admin_id = execute("INSERT INTO users (full_name,email,password_hash,role) VALUES (%s,%s,%s,'admin')",
                           ("Test Admin","admin@test.local",generate_password_hash(PW)))
        a, c, o, other = (app.test_client() for _ in range(4))

        self.assertEqual(c.get("/admin/users").status_code, 302)
        self.assertEqual(c.post("/register").status_code, 403)
        self.assertEqual(register(c,"  Customer@Test.Local  ").status_code, 302)
        customer_id = uid("customer@test.local")
        user = query("SELECT * FROM users WHERE user_id=%s",(customer_id,),one=True)
        self.assertNotEqual(user["password_hash"], PW)
        self.assertEqual(register(other,"CUSTOMER@TEST.LOCAL").status_code, 200)
        self.assertEqual(register(other,"fakeadmin@test.local","admin").status_code, 200)
        self.assertEqual(query("SELECT COUNT(*) n FROM users WHERE email='fakeadmin@test.local'",one=True)["n"],0)
        self.assertEqual(login(c,"customer@test.local").status_code,302)
        self.assertEqual(c.get("/profile").status_code,200)
        self.assertEqual(c.get("/admin/users").status_code,403)
        self.assertEqual(post(c,"/profile",full_name="Updated Name",phone="05001112233",district="Besiktas").status_code,302)
        self.assertEqual(query("SELECT full_name FROM users WHERE user_id=%s",(customer_id,),one=True)["full_name"],"Updated Name")
        self.assertEqual(login(other,"customer@test.local").status_code,302)
        self.assertEqual(post(c,"/profile/password",current_password=PW,password="NewPass!1234",confirm_password="NewPass!1234").status_code,302)
        self.assertEqual(other.get("/profile").status_code,302)
        self.assertEqual(login(c,"customer@test.local","NewPass!1234").status_code,302)
        self.assertEqual(login(a,"admin@test.local").status_code,302)
        self.assertEqual(a.get("/admin/users?q=Updated").status_code,200)
        self.assertEqual(login(other,"customer@test.local","NewPass!1234").status_code,302)
        self.assertEqual(post(a,f"/admin/users/{customer_id}/status",status="suspended").status_code,302)
        self.assertEqual(c.get("/profile").status_code,302)
        self.assertEqual(post(a,f"/admin/users/{customer_id}/status",status="active").status_code,302)
        self.assertEqual(other.get("/profile").status_code,302)
        self.assertEqual(login(c,"customer@test.local","NewPass!1234").status_code,302)
        with c.session_transaction() as s: s["last_activity"]=time.time()-1801
        self.assertEqual(c.get("/profile").status_code,302)
        self.assertEqual(a.get("/admin/categories").status_code,200)
        self.assertEqual(post(a,"/admin/categories",name="Test Category",description="test").status_code,302)
        category_id=query("SELECT category_id FROM categories WHERE name='Test Category'",one=True)["category_id"]
        self.assertEqual(post(a,f"/admin/categories/{category_id}/edit",name="Edited Category",description="updated").status_code,302)

        self.assertEqual(register(o,"owner@test.local","owner").status_code,302)
        owner_id=uid("owner@test.local")
        self.assertEqual(login(o,"owner@test.local").status_code,302)
        self.assertEqual(o.get("/profile").status_code,200)
        business=execute("""INSERT INTO businesses (owner_id,reviewed_by,name,business_type,address,district,phone,
                           opening_time,closing_time,approval_status,reviewed_at)
                           VALUES (%s,%s,'Test Bakery','bakery','Test Address','Kadikoy','05001112233','08:00','20:00','approved',NOW())""",(owner_id,admin_id))
        slot=execute("""INSERT INTO pickup_slots (business_id,start_time,end_time,capacity)
                        VALUES (%s,DATE_ADD(CURRENT_DATE,INTERVAL 1 DAY)+INTERVAL 10 HOUR,
                        DATE_ADD(CURRENT_DATE,INTERVAL 1 DAY)+INTERVAL 11 HOUR,10)""",(business,))
        item=execute("INSERT INTO food_items (business_id,category_id,name,original_price) VALUES (%s,%s,'Bread',20)",(business,category_id))
        listing=execute("""INSERT INTO listings (item_id,discounted_price,quantity_total,quantity_available,best_before)
                           VALUES (%s,10,5,3,DATE_ADD(NOW(),INTERVAL 3 DAY))""",(item,))
        reservation=execute("""INSERT INTO reservations (customer_id,slot_id,pickup_code,pickup_address)
                               VALUES (%s,%s,'TST00001','Test Address')""",(customer_id,slot))
        execute("INSERT INTO reservation_items (reservation_id,listing_id,quantity,unit_price,original_unit_price) VALUES (%s,%s,2,10,20)",(reservation,listing))
        self.assertEqual(post(a,f"/admin/categories/{category_id}/delete").status_code,302)
        self.assertIsNotNone(query("SELECT category_id FROM categories WHERE category_id=%s",(category_id,),one=True))
        self.assertEqual(a.get("/admin/reports").status_code,200)
        self.assertEqual(post(o,"/profile/delete",current_password=PW,confirm="yes").status_code,302)
        self.assertEqual(query("SELECT status FROM users WHERE user_id=%s",(owner_id,),one=True)["status"],"deleted")
        self.assertEqual(query("SELECT status FROM reservations WHERE reservation_id=%s",(reservation,),one=True)["status"],"cancelled")
        self.assertEqual(query("SELECT status FROM pickup_slots WHERE slot_id=%s",(slot,),one=True)["status"],"cancelled")
        self.assertEqual(query("SELECT status,quantity_available FROM listings WHERE listing_id=%s",(listing,),one=True),{"status":"cancelled","quantity_available":5})
        self.assertEqual(login(c,"customer@test.local","NewPass!1234").status_code,302)
        self.assertEqual(post(c,"/profile/delete",current_password="NewPass!1234",confirm="yes").status_code,302)
        self.assertEqual(query("SELECT status FROM users WHERE user_id=%s",(customer_id,),one=True)["status"],"deleted")
        self.assertEqual(register(other,"fresh@test.local").status_code,302)
        self.assertEqual(login(other,"fresh@test.local").status_code,302)
        self.assertEqual(post(other,"/profile/delete",current_password=PW,confirm="yes").status_code,302)
        self.assertIsNone(query("SELECT user_id FROM users WHERE email='fresh@test.local'",one=True))
        self.assertEqual(post(a,"/admin/categories",name="Unused Test",description="unused").status_code,302)
        unused=query("SELECT category_id FROM categories WHERE name='Unused Test'",one=True)["category_id"]
        self.assertEqual(post(a,f"/admin/categories/{unused}/delete").status_code,302)
        self.assertIsNone(query("SELECT category_id FROM categories WHERE category_id=%s",(unused,),one=True))
        # Owner with no reservation history: businesses and child data hard-delete.
        self.assertEqual(register(other,"fresh-owner@test.local","owner").status_code,302)
        self.assertEqual(login(other,"fresh-owner@test.local").status_code,302)
        fresh_owner=uid("fresh-owner@test.local")
        fresh_business=execute("""INSERT INTO businesses (owner_id,name,business_type,address,district,phone,opening_time,closing_time)
            VALUES (%s,'Unused Bakery','bakery','Test Address','Kadikoy','05001112233','08:00','20:00')""",(fresh_owner,))
        self.assertEqual(post(other,"/profile/delete",current_password=PW,confirm="yes").status_code,302)
        self.assertIsNone(query("SELECT user_id FROM users WHERE user_id=%s",(fresh_owner,),one=True))
        self.assertIsNone(query("SELECT business_id FROM businesses WHERE business_id=%s",(fresh_business,),one=True))
        self.assertEqual(post(a,"/logout").status_code,302)
        self.assertEqual(a.get("/admin/reports").status_code,302)


if __name__ == "__main__":
    unittest.main()
