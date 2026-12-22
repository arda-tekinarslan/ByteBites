USE bytebites;
-- Ali: CRUD of businesses and pickup_slots (FR-05 – FR-07).
-- Same SQL as routes/businesses.py and routes/slots.py (the @variables are %s there).
-- Runs in one transaction that is rolled back, so no test data stays.

START TRANSACTION;
SET @owner := (SELECT user_id FROM users WHERE email = 'owner@bytebites.test');
SET @admin := (SELECT user_id FROM users WHERE email = 'admin@bytebites.test');
SET @start := TIMESTAMP(CURDATE() + INTERVAL 7 DAY, '18:00:00');

-- C: the owner adds a business (pending by default) and a pickup slot
INSERT INTO businesses (owner_id, name, business_type, address, district, phone,
                        opening_time, closing_time)
VALUES (@owner, 'Köşe Kafe', 'cafe', 'Bahariye Cad. No: 5, Kadıköy/Istanbul', 'Kadıköy',
        '0533 111 22 33', '09:00:00', '21:00:00');
SET @biz := LAST_INSERT_ID();
INSERT INTO pickup_slots (business_id, start_time, end_time, capacity)
VALUES (@biz, @start, @start + INTERVAL 1 HOUR, 15);
SET @slot := LAST_INSERT_ID();

-- R: the owner's businesses; the slots with places left
SELECT business_id, name, approval_status FROM businesses WHERE owner_id = @owner;
SELECT slot_id, start_time, capacity, remaining FROM v_slot_capacity WHERE business_id = @biz;

-- U: the admin approves; the owner changes the capacity, then cancels the slot (soft delete)
UPDATE businesses SET approval_status = 'approved', reviewed_by = @admin, reviewed_at = NOW()
WHERE business_id = @biz AND approval_status = 'pending';
UPDATE pickup_slots SET capacity = 20 WHERE slot_id = @slot;
UPDATE pickup_slots SET status = 'cancelled' WHERE slot_id = @slot AND status = 'open';

-- D: a business without reservations is deleted; its slots go with it (ON DELETE CASCADE)
DELETE FROM businesses WHERE business_id = @biz AND owner_id = @owner;

ROLLBACK;