USE bytebites;

-- Workbench example for one eligible listing. All changes are rolled back.
SET TRANSACTION ISOLATION LEVEL READ COMMITTED;
START TRANSACTION;
SET @demo_customer = (SELECT user_id FROM users WHERE email = 'customer@bytebites.test' AND status = 'active');
SET @demo_slot = NULL, @demo_listing = NULL;

SELECT s.slot_id, l.listing_id INTO @demo_slot, @demo_listing
FROM v_slot_capacity AS s
JOIN businesses AS b ON b.business_id = s.business_id
JOIN users AS o ON o.user_id = b.owner_id
JOIN food_items AS f ON f.business_id = b.business_id
JOIN listings AS l ON l.item_id = f.item_id
WHERE s.status = 'open' AND s.start_time > NOW() AND s.remaining > 0
  AND b.approval_status = 'approved' AND o.status = 'active'
  AND f.is_active = TRUE AND l.status = 'active' AND l.quantity_available > 0
  AND l.best_before >= s.end_time AND l.discounted_price < f.original_price
ORDER BY s.start_time, s.slot_id, l.listing_id
LIMIT 1;

SELECT slot_id FROM pickup_slots WHERE slot_id = @demo_slot FOR UPDATE;
SELECT listing_id FROM listings WHERE listing_id = @demo_listing FOR UPDATE;

-- CREATE the reservation with an address snapshot and store the selected line.
SET @demo_code = UPPER(HEX(RANDOM_BYTES(4)));
INSERT INTO reservations (customer_id, slot_id, pickup_code, pickup_address)
SELECT @demo_customer, s.slot_id, @demo_code, b.address
FROM v_slot_capacity AS s
JOIN businesses AS b ON b.business_id = s.business_id
JOIN users AS o ON o.user_id = b.owner_id
JOIN food_items AS f ON f.business_id = b.business_id
JOIN listings AS l ON l.item_id = f.item_id
WHERE s.slot_id = @demo_slot AND l.listing_id = @demo_listing
  AND @demo_customer IS NOT NULL AND s.status = 'open' AND s.start_time > NOW()
  AND s.remaining > 0 AND b.approval_status = 'approved' AND o.status = 'active'
  AND f.is_active = TRUE AND l.status = 'active' AND l.quantity_available > 0
  AND l.best_before >= s.end_time AND l.discounted_price < f.original_price;
SET @demo_reservation = IF(ROW_COUNT() = 1, LAST_INSERT_ID(), NULL);

INSERT INTO reservation_items (reservation_id, listing_id, quantity, unit_price, original_unit_price)
SELECT @demo_reservation, l.listing_id, 1, l.discounted_price, f.original_price
FROM listings AS l
JOIN food_items AS f ON f.item_id = l.item_id
WHERE l.listing_id = @demo_listing AND @demo_reservation IS NOT NULL;

UPDATE listings AS l
JOIN reservation_items AS ri ON ri.listing_id = l.listing_id
SET l.quantity_available = l.quantity_available - ri.quantity
WHERE ri.reservation_id = @demo_reservation;

-- READ the customer's new reservation and total.
SELECT r.reservation_id, r.pickup_code, r.status, v.total_amount
FROM reservations AS r
JOIN v_reservation_total AS v ON v.reservation_id = r.reservation_id
WHERE r.reservation_id = @demo_reservation AND r.customer_id = @demo_customer;

-- UPDATE the reservation status.
UPDATE reservations AS r
JOIN pickup_slots AS s ON s.slot_id = r.slot_id
SET r.status = 'confirmed'
WHERE r.reservation_id = @demo_reservation AND r.status = 'pending'
  AND s.status = 'open' AND s.start_time > NOW();

-- Application cancellation returns stock and retains reservation history.
UPDATE reservations AS r
JOIN pickup_slots AS s ON s.slot_id = r.slot_id
SET r.status = 'cancelled'
WHERE r.reservation_id = @demo_reservation AND r.customer_id = @demo_customer
  AND r.status IN ('pending', 'confirmed') AND s.status = 'open' AND s.start_time > NOW();
SET @demo_cancelled = ROW_COUNT();

UPDATE listings AS l
JOIN reservation_items AS ri ON ri.listing_id = l.listing_id
SET l.quantity_available = l.quantity_available + ri.quantity
WHERE ri.reservation_id = @demo_reservation AND @demo_cancelled = 1;

SELECT reservation_id, status FROM reservations WHERE reservation_id = @demo_reservation;

-- DELETE only the example created above. Its line is removed by ON DELETE CASCADE.
DELETE FROM reservations
WHERE reservation_id = @demo_reservation AND status = 'cancelled' AND @demo_cancelled = 1;
SELECT COUNT(*) AS remaining_demo_lines
FROM reservation_items WHERE reservation_id = @demo_reservation;

ROLLBACK;
