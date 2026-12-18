USE bytebites;
-- Arda: complex queries Q-01 and Q-11 (M2 Section 9).
-- These are the same queries the Flask routes run (routes/listings.py).
-- The SET lines are example inputs; in Flask they are %s parameters, and a filter
-- the user leaves empty is simply not added to the WHERE clause.
-- Bookable slot = open, in the future, ends before best_before and has free
-- capacity; the remaining capacity comes from Mehmet's view v_slot_capacity.

-- =====================================================
-- Q-01: Listing search with filters (FR-12, NFR-05, NFR-06)
-- Route: GET /listings, and without filters the deals on the home page (GET /)
-- Example: cafés in Sarıyer, category Pastry & Dessert, 20-150 TL,
-- without gluten or nuts (e.g. milk desserts stay, brownies go), with a pickup slot in the next 24 hours;
-- best discount first, first page (20 rows).
-- =====================================================
SET @district      := 'Sarıyer';
SET @category_id   := (SELECT category_id FROM categories WHERE name = 'Pastry & Dessert');
SET @business_type := 'cafe';
SET @min_price     := 20.00;
SET @max_price     := 150.00;
SET @allergen_1    := (SELECT allergen_id FROM allergens WHERE name = 'gluten');
SET @allergen_2    := (SELECT allergen_id FROM allergens WHERE name = 'nuts');
SET @hours         := 24;    -- pickup window: 3, 6, 24 or 48 hours

-- The CTE "page" finds the 20 rows of one page. The outer SELECT then adds what a
-- card shows, for these rows only: the first bookable slot (LATERAL = a subquery
-- that may use the columns of the row on its left) and the allergen names.
WITH page AS (
    SELECT l.listing_id,
           f.item_id,
           f.business_id,
           f.allergens_known,
           f.name  AS item,
           c.name  AS category,
           b.name  AS business,
           b.district,
           f.original_price,
           l.discounted_price,
           ROUND(100 * (1 - l.discounted_price / f.original_price)) AS discount_pct,
           l.quantity_available,
           l.best_before
    FROM listings l
    JOIN food_items f ON f.item_id     = l.item_id
    JOIN businesses b ON b.business_id = f.business_id
    JOIN categories c ON c.category_id = f.category_id
    JOIN users o      ON o.user_id     = b.owner_id
    WHERE b.approval_status = 'approved'          -- customer-facing visibility
      AND o.status = 'active'                     -- owner not suspended or deleted
      AND f.is_active = TRUE                      -- item not soft-deleted
      AND l.status = 'active'                     -- listing not cancelled
      AND l.quantity_available > 0                -- derived: not sold out
      AND l.best_before > NOW()                   -- derived: not expired
      -- optional filters (only the ones the user fills in are added)
      AND b.district = @district
      AND f.category_id = @category_id
      AND b.business_type = @business_type
      AND l.discounted_price >= @min_price
      AND l.discounted_price <= @max_price
      -- allergen filter: an item whose allergen list is not complete is never
      -- shown, then NOT EXISTS drops items that contain a chosen allergen
      AND f.allergens_known = TRUE
      AND NOT EXISTS (SELECT 1
                      FROM food_item_allergens fa
                      WHERE fa.item_id = f.item_id
                        AND fa.allergen_id IN (@allergen_1, @allergen_2))
      -- bookable: an open future slot with free capacity that ends before best_before
      AND EXISTS (SELECT 1
                  FROM v_slot_capacity s
                  WHERE s.business_id = b.business_id
                    AND s.status = 'open'
                    AND s.start_time > NOW()
                    AND s.end_time <= l.best_before
                    AND s.remaining > 0
                    AND s.start_time <= NOW() + INTERVAL @hours HOUR)
    -- sort options: discount (default) / price / expiry; listing_id is unique, so
    -- the order is total and LIMIT/OFFSET pages never repeat or skip a row
    ORDER BY discount_pct DESC, l.best_before, l.listing_id
    LIMIT 20 OFFSET 0                         -- page 2: OFFSET 20
)
SELECT l.*,
       slot.start_time AS pickup_start,
       slot.end_time   AS pickup_end,
       DATEDIFF(slot.start_time, NOW()) AS pickup_in_days,
       (SELECT GROUP_CONCAT(a.name ORDER BY a.name SEPARATOR ', ')
        FROM food_item_allergens fa
        JOIN allergens a ON a.allergen_id = fa.allergen_id
        WHERE fa.item_id = l.item_id) AS allergens
FROM page l
JOIN LATERAL (SELECT s.start_time, s.end_time
              FROM v_slot_capacity s
              WHERE s.business_id = l.business_id
                AND s.status = 'open'
                AND s.start_time > NOW()
                AND s.end_time <= l.best_before
                AND s.remaining > 0
                AND s.start_time <= NOW() + INTERVAL @hours HOUR
              ORDER BY s.start_time
              LIMIT 1) AS slot
ORDER BY discount_pct DESC, l.best_before, l.listing_id;


-- =====================================================
-- Q-11: Listings expiring soon with stock (FR-11, FR-12)
-- Route: GET /listings/expiring
-- Last-chance offers: best_before within the next 2 hours, soonest first.
-- Same visibility and bookable-slot rules as Q-01, so every offer shown can
-- really be reserved. No user input.
-- =====================================================
SELECT l.listing_id,
       f.name AS item,
       b.name AS business,
       b.district,
       f.original_price,
       l.discounted_price,
       ROUND(100 * (1 - l.discounted_price / f.original_price)) AS discount_pct,
       l.quantity_available,
       l.best_before,
       TIMESTAMPDIFF(MINUTE, NOW(), l.best_before) AS minutes_left,
       f.allergens_known,
       (SELECT GROUP_CONCAT(a.name ORDER BY a.name SEPARATOR ', ')
        FROM food_item_allergens fa
        JOIN allergens a ON a.allergen_id = fa.allergen_id
        WHERE fa.item_id = f.item_id) AS allergens
FROM listings l
JOIN food_items f ON f.item_id     = l.item_id
JOIN businesses b ON b.business_id = f.business_id
JOIN users o      ON o.user_id     = b.owner_id
WHERE b.approval_status = 'approved'
  AND o.status = 'active'
  AND f.is_active = TRUE
  AND l.status = 'active'
  AND l.quantity_available > 0
  AND l.best_before > NOW()
  AND l.best_before <= NOW() + INTERVAL 2 HOUR  -- expires within the next 2 hours
  AND EXISTS (SELECT 1
              FROM v_slot_capacity s
              WHERE s.business_id = b.business_id
                AND s.status = 'open'
                AND s.start_time > NOW()
                AND s.end_time <= l.best_before
                AND s.remaining > 0)
ORDER BY l.best_before, l.listing_id           -- listing_id makes the order total
LIMIT 20;
