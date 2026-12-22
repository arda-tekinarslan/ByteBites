USE bytebites;
-- CRUD of reviews and favorites (FR-17 - FR-19); module taken over by the team.
-- Same rules as routes/reviews.py and routes/favorites.py (the @variables are %s there).
-- Runs in one transaction that is rolled back, so no test data stays.

START TRANSACTION;
SET @reservation := (SELECT MIN(r.reservation_id) FROM reservations r
                     LEFT JOIN reviews v ON v.reservation_id = r.reservation_id
                     WHERE r.status = 'picked_up' AND v.review_id IS NULL);
SET @customer := (SELECT customer_id FROM reservations WHERE reservation_id = @reservation);
SET @business := (SELECT MIN(b.business_id) FROM businesses b
                  WHERE b.approval_status = 'approved'
                    AND NOT EXISTS (SELECT 1 FROM favorites f
                                    WHERE f.business_id = b.business_id AND f.customer_id = @customer));

-- C: a review only for the customer's own picked-up reservation; a favorite
INSERT INTO reviews (reservation_id, rating, comment)
SELECT r.reservation_id, 5, 'Fresh and tasty.'
FROM reservations r
WHERE r.reservation_id = @reservation AND r.customer_id = @customer AND r.status = 'picked_up';
SET @review := LAST_INSERT_ID();
INSERT INTO favorites (customer_id, business_id) VALUES (@customer, @business);

-- R
SELECT review_id, rating, comment, status FROM reviews WHERE review_id = @review;
SELECT customer_id, business_id, created_at FROM favorites WHERE customer_id = @customer;

-- U: the customer edits the review, the owner replies
UPDATE reviews SET rating = 4, comment = 'Fresh, but a small portion.' WHERE review_id = @review;
UPDATE reviews SET owner_reply = 'Thank you for your visit!', replied_at = NOW() WHERE review_id = @review;
SELECT review_id, rating, comment, owner_reply FROM reviews WHERE review_id = @review;

-- D
DELETE FROM reviews WHERE review_id = @review;
DELETE FROM favorites WHERE customer_id = @customer AND business_id = @business;

ROLLBACK;
