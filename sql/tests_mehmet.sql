USE bytebites;

-- Mehmet: integrity tests for reservations and reservation_items.
-- Requires seed.py and both reservation triggers.
-- The expected errors are intentional. Use mysql --force or disable
-- Query > Stop Script Execution on Errors in MySQL Workbench.
-- All fixture changes are rolled back.

START TRANSACTION;

SET @test_customer = (SELECT user_id FROM users WHERE email = 'customer@bytebites.test');
SET @test_owner = (SELECT user_id FROM users WHERE email = 'owner@bytebites.test');
SET @test_admin = (SELECT user_id FROM users WHERE email = 'admin@bytebites.test');
SET @test_category = (SELECT MIN(category_id) FROM categories);
SET @test_future_start = TIMESTAMP(CURDATE() + INTERVAL 7 DAY, '10:00:00');
SET @test_past_start = TIMESTAMP(CURDATE() - INTERVAL 1 DAY, '10:00:00');

INSERT INTO businesses (owner_id, reviewed_by, name, business_type, address, district, phone,
                        opening_time, closing_time, approval_status, reviewed_at)
VALUES (@test_owner, @test_admin, 'Reservation Test Bakery', 'bakery', 'Test address', 'Test district',
        '5550101001', '08:00:00', '20:00:00', 'approved', NOW());
SET @test_business = LAST_INSERT_ID();
INSERT INTO businesses (owner_id, reviewed_by, name, business_type, address, district, phone,
                        opening_time, closing_time, approval_status, reviewed_at)
VALUES (@test_owner, @test_admin, 'Other Reservation Test Bakery', 'bakery', 'Other address', 'Test district',
        '5550101002', '08:00:00', '20:00:00', 'approved', NOW());
SET @test_other_business = LAST_INSERT_ID();

INSERT INTO pickup_slots (business_id, start_time, end_time, capacity)
VALUES (@test_business, @test_future_start, @test_future_start + INTERVAL 1 HOUR, 5);
SET @test_slot = LAST_INSERT_ID();
INSERT INTO pickup_slots (business_id, start_time, end_time, capacity)
VALUES (@test_business, @test_past_start, @test_past_start + INTERVAL 1 HOUR, 5);
SET @test_past_slot = LAST_INSERT_ID();

INSERT INTO food_items (business_id, category_id, name, original_price)
VALUES (@test_business, @test_category, 'Reservation Test Bread', 40.00);
SET @test_item = LAST_INSERT_ID();
INSERT INTO food_items (business_id, category_id, name, original_price)
VALUES (@test_other_business, @test_category, 'Reservation Test Roll', 40.00);
SET @test_other_item = LAST_INSERT_ID();

INSERT INTO listings (item_id, discounted_price, quantity_total, quantity_available, best_before)
VALUES (@test_item, 18.00, 5, 5, @test_future_start + INTERVAL 1 HOUR);
SET @test_listing = LAST_INSERT_ID();
INSERT INTO listings (item_id, discounted_price, quantity_total, quantity_available, best_before)
VALUES (@test_item, 18.00, 5, 5, @test_future_start + INTERVAL 30 MINUTE);
SET @test_early_listing = LAST_INSERT_ID();
INSERT INTO listings (item_id, discounted_price, quantity_total, quantity_available, best_before)
VALUES (@test_other_item, 18.00, 5, 5, @test_future_start + INTERVAL 1 HOUR);
SET @test_other_listing = LAST_INSERT_ID();

SET @test_code = UPPER(HEX(RANDOM_BYTES(4)));
INSERT INTO reservations (customer_id, slot_id, pickup_code, pickup_address)
VALUES (@test_customer, @test_slot, @test_code, 'Test address');
SET @test_reservation = LAST_INSERT_ID();
INSERT INTO reservation_items (reservation_id, listing_id, quantity, unit_price, original_unit_price)
VALUES (@test_reservation, @test_listing, 1, 18.00, 40.00);

-- T1 A reservation cannot be created for a slot that started. Expected: ERROR 1644
INSERT INTO reservations (customer_id, slot_id, pickup_code, pickup_address)
VALUES (@test_customer, @test_past_slot, UPPER(HEX(RANDOM_BYTES(4))), 'Test address');

-- T2 Only a customer can make a reservation. Expected: ERROR 1644
INSERT INTO reservations (customer_id, slot_id, pickup_code, pickup_address)
VALUES (@test_owner, @test_slot, UPPER(HEX(RANDOM_BYTES(4))), 'Test address');

-- T3 A line must belong to the slot's business. Expected: ERROR 1644
INSERT INTO reservation_items (reservation_id, listing_id, quantity, unit_price, original_unit_price)
VALUES (@test_reservation, @test_other_listing, 1, 18.00, 40.00);

-- T4 A line must stay valid through the end of the slot. Expected: ERROR 1644
INSERT INTO reservation_items (reservation_id, listing_id, quantity, unit_price, original_unit_price)
VALUES (@test_reservation, @test_early_listing, 1, 18.00, 40.00);

-- T5 Recording pickup requires picked_up_at. Expected: ERROR 3819
UPDATE reservations SET status = 'picked_up' WHERE reservation_id = @test_reservation;

-- T6 The original price must exceed the booked price. Expected: ERROR 3819
UPDATE reservation_items SET original_unit_price = unit_price
WHERE reservation_id = @test_reservation AND listing_id = @test_listing;

-- T7 Pickup codes are unique. Expected: ERROR 1062
INSERT INTO reservations (customer_id, slot_id, pickup_code, pickup_address)
VALUES (@test_customer, @test_slot, @test_code, 'Test address');

-- T8 The quantity must be positive. Expected: ERROR 3819
UPDATE reservation_items SET quantity = 0
WHERE reservation_id = @test_reservation AND listing_id = @test_listing;

-- T9 Listing history is protected by the foreign key. Expected: ERROR 1451
DELETE FROM listings WHERE listing_id = @test_listing;

ROLLBACK;
