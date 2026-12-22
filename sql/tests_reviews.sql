USE bytebites;

-- Integrity tests for reviews and favorites, and the savings check of Q-06.
-- Requires seed.py and all triggers. The expected errors are intentional: use
-- mysql --force, or turn off Query > Stop Script Execution on Errors in Workbench.
-- Everything runs in one transaction that is rolled back, so no test data stays.

START TRANSACTION;

SET @customer := (SELECT user_id FROM users WHERE email = 'customer@bytebites.test');
SET @owner    := (SELECT user_id FROM users WHERE email = 'owner@bytebites.test');
SET @admin    := (SELECT user_id FROM users WHERE email = 'admin@bytebites.test');
-- a picked-up reservation without a review, one that has a review, and a cancelled one
SET @free := (SELECT MIN(r.reservation_id) FROM reservations r
              LEFT JOIN reviews v ON v.reservation_id = r.reservation_id
              WHERE r.status = 'picked_up' AND v.review_id IS NULL);
SET @review      := (SELECT MIN(review_id) FROM reviews WHERE status = 'visible' AND owner_reply IS NULL);
SET @reviewed    := (SELECT reservation_id FROM reviews WHERE review_id = @review);
SET @cancelled   := (SELECT MIN(reservation_id) FROM reservations WHERE status = 'cancelled');
SET @favorite    := (SELECT MIN(business_id) FROM favorites WHERE customer_id = @customer);

-- T1 A reservation has at most one review. Expected: ERROR 1062
INSERT INTO reviews (reservation_id, rating) VALUES (@reviewed, 5);

-- T2 The rating is at most 5. Expected: ERROR 3819
INSERT INTO reviews (reservation_id, rating) VALUES (@free, 6);

-- T3 The rating is at least 1. Expected: ERROR 3819
INSERT INTO reviews (reservation_id, rating) VALUES (@free, 0);

-- T4 Only a picked-up reservation can be reviewed. Expected: ERROR 1644
INSERT INTO reviews (reservation_id, rating) VALUES (@cancelled, 5);

-- T5 A review cannot be moved to a reservation that was not picked up. Expected: ERROR 1644
UPDATE reviews SET reservation_id = @cancelled WHERE review_id = @review;

-- T6 A reply needs its time. Expected: ERROR 3819
UPDATE reviews SET owner_reply = 'Thank you!' WHERE review_id = @review;

-- T7 A removed review needs the admin who removed it. Expected: ERROR 3819
UPDATE reviews SET status = 'removed' WHERE review_id = @review;

-- T8 Only an admin can be stored as removed_by. Expected: ERROR 1644
UPDATE reviews SET status = 'removed', removed_by = @owner WHERE review_id = @review;

-- T9 A business is a favorite only once. Expected: ERROR 1062
INSERT INTO favorites (customer_id, business_id) VALUES (@customer, @favorite);

-- T10 Only a customer has favorites. Expected: ERROR 1644
INSERT INTO favorites (customer_id, business_id) VALUES (@owner, @favorite);

-- T11 A valid review, reply and removal are allowed. Expected: OK, one row 'removed'
INSERT INTO reviews (reservation_id, rating, comment) VALUES (@free, 5, 'Test review');
SET @new := LAST_INSERT_ID();
UPDATE reviews SET owner_reply = 'Thank you!', replied_at = NOW() WHERE review_id = @new;
UPDATE reviews SET status = 'removed', removed_by = @admin WHERE review_id = @new;
SELECT 'T11' AS test, status, removed_by = @admin AS removed_by_admin FROM reviews WHERE review_id = @new;

-- T12 Later price changes do not alter past savings (Q-06). Expected: unchanged = 1
SET @before := (SELECT SUM(ri.quantity * (ri.original_unit_price - ri.unit_price))
                FROM reservations r JOIN reservation_items ri ON ri.reservation_id = r.reservation_id
                WHERE r.customer_id = @customer AND r.status = 'picked_up');
UPDATE food_items f JOIN listings l ON l.item_id = f.item_id
                    JOIN reservation_items ri ON ri.listing_id = l.listing_id
                    JOIN reservations r ON r.reservation_id = ri.reservation_id
SET f.original_price = f.original_price + 50
WHERE r.customer_id = @customer AND r.status = 'picked_up';
SELECT 'T12' AS test, ROW_COUNT() > 0 AS prices_changed, @before AS savings_before,
       SUM(ri.quantity * (ri.original_unit_price - ri.unit_price)) AS savings_after,
       SUM(ri.quantity * (ri.original_unit_price - ri.unit_price)) = @before AS unchanged
FROM reservations r JOIN reservation_items ri ON ri.reservation_id = r.reservation_id
WHERE r.customer_id = @customer AND r.status = 'picked_up';

ROLLBACK;

-- Consistency of the stored data. Expected: 0 in every row
SELECT 'review of a reservation that was not picked up' AS rule_checked, COUNT(*) AS violations
FROM reviews v JOIN reservations r ON r.reservation_id = v.reservation_id WHERE r.status <> 'picked_up'
UNION ALL
SELECT 'review written before the pickup', COUNT(*)
FROM reviews v JOIN reservations r ON r.reservation_id = v.reservation_id WHERE v.created_at < r.picked_up_at
UNION ALL
SELECT 'removed_by is not an admin', COUNT(*)
FROM reviews v JOIN users u ON u.user_id = v.removed_by WHERE u.role <> 'admin'
UNION ALL
SELECT 'favorite of an account that is not a customer', COUNT(*)
FROM favorites f JOIN users u ON u.user_id = f.customer_id WHERE u.role <> 'customer';
