USE bytebites;
-- Complex queries of the reviews, favorites and savings module: Q-06, Q-07 and Q-08 (M2 Section 9).
-- Planned by Yusuf in M2; written by the team after he left.
-- These are the same queries the Flask routes run. The SET line is an example input
-- (%s parameter in Flask).
SET @customer_id := (SELECT user_id FROM users WHERE email = 'customer@bytebites.test');

-- =====================================================
-- Q-06: Customer savings dashboard (FR-20)
-- Route: GET /my/savings (routes/savings.py)
-- Savings per month of pickup plus a total row. Only the price snapshots in
-- reservation_items are used, so later price changes cannot alter past savings.
-- =====================================================
WITH monthly AS (
    SELECT DATE_FORMAT(r.picked_up_at, '%Y-%m') AS month,
           COUNT(DISTINCT r.reservation_id) AS pickups,
           SUM(ri.quantity) AS items,
           SUM(ri.quantity * ri.original_unit_price) AS original_total,
           SUM(ri.quantity * ri.unit_price) AS paid,
           SUM(ri.quantity * (ri.original_unit_price - ri.unit_price)) AS savings
    FROM reservations r
    JOIN reservation_items ri ON ri.reservation_id = r.reservation_id
    WHERE r.customer_id = @customer_id
      AND r.status = 'picked_up'
    GROUP BY month
)
SELECT month, pickups, items, original_total, paid, savings, 0 AS is_total
FROM monthly
UNION ALL
SELECT 'Total', SUM(pickups), SUM(items), SUM(original_total), SUM(paid), SUM(savings), 1
FROM monthly
HAVING COUNT(*) > 0                 -- no total row for a customer without pickups
ORDER BY is_total, month DESC;


-- =====================================================
-- Q-07: Favorites feed (FR-19)
-- Route: GET /favorites (routes/favorites.py)
-- Bookable offers of the customer's favorite businesses, soonest to expire first.
-- The route builds it from the Q-01 text (listings_sql), so both use the same rules.
-- =====================================================
WITH page AS (
    SELECT l.listing_id, f.item_id, f.business_id, f.allergens_known,
           f.name AS item, c.name AS category,
           b.name AS business, b.district,
           f.original_price, l.discounted_price,
           ROUND(100 * (1 - l.discounted_price / f.original_price)) AS discount_pct,
           l.quantity_available, l.best_before
    FROM listings l
    JOIN food_items f ON f.item_id     = l.item_id
    JOIN businesses b ON b.business_id = f.business_id
    JOIN categories c ON c.category_id = f.category_id
    JOIN users o      ON o.user_id     = b.owner_id
    WHERE b.approval_status = 'approved'
      AND o.status = 'active'
      AND f.is_active = TRUE
      AND l.status = 'active'
      AND l.quantity_available > 0
      AND l.best_before > NOW()
      AND b.business_id IN (SELECT fv.business_id
                            FROM favorites fv
                            WHERE fv.customer_id = @customer_id)
      AND EXISTS (SELECT 1
                  FROM v_slot_capacity s
                  WHERE s.business_id = b.business_id
                    AND s.status = 'open'
                    AND s.start_time > NOW()
                    AND s.end_time <= l.best_before
                    AND s.remaining > 0)
    ORDER BY l.best_before, l.listing_id
    LIMIT 12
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
              ORDER BY s.start_time
              LIMIT 1) AS slot
ORDER BY l.best_before, l.listing_id;


-- =====================================================
-- Q-08: Top-rated businesses per district (FR-08, FR-20)
-- Route: GET /reports/ratings (routes/reviews.py)
-- At least 5 visible reviews and an average above the platform average (the average of
-- all visible reviews); the best 3 of each district. RANK gives equal shops the same place.
-- =====================================================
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
ORDER BY district, district_rank, business_id;
