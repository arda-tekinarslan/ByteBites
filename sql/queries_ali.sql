USE bytebites;
-- Ali: complex queries Q-02 and Q-03 (M2 Section 9).
-- The SET lines are example inputs found from the demo data (no fixed IDs);
-- in Flask they are %s parameters.

-- =====================================================
-- Q-02: Business profile summary (FR-08)
-- Owner: Ali
-- Purpose: public profile page of one business: its details plus the number
--          of active listings (in stock, not expired, and with an open future
--          slot that has room and ends before best_before), the average
--          rating and the review count.
--          Active listings: correlated subquery with EXISTS over v_slot_capacity.
--          Rating and review count: LEFT JOIN v_business_rating (visible
--          reviews only), so a business without reviews still appears, with
--          NULL rating and review_count 0.
--          The page is shown only for approved businesses whose owner is active.
-- Parameters: @business_id (Flask: /businesses/<id>)
-- =====================================================
-- Example input: the approved business with the most visible reviews.
SET @business_id := (SELECT b.business_id
                     FROM businesses b
                     JOIN users o ON o.user_id = b.owner_id
                     JOIN v_business_rating vr ON vr.business_id = b.business_id
                     WHERE b.approval_status = 'approved'
                       AND o.status = 'active'
                     ORDER BY vr.review_count DESC, b.business_id
                     LIMIT 1);

SELECT b.business_id,
       b.name,
       b.business_type,
       b.description,
       b.address,
       b.district,
       b.phone,
       b.email,
       b.opening_time,
       b.closing_time,
       (SELECT COUNT(*)                              -- listings a customer can reserve now
        FROM listings l
        JOIN food_items f ON f.item_id = l.item_id
        WHERE f.business_id = b.business_id
          AND f.is_active = TRUE
          AND l.status = 'active'
          AND l.quantity_available > 0
          AND l.best_before > NOW()
          AND EXISTS (SELECT 1                       -- a bookable pickup slot exists
                      FROM v_slot_capacity sc
                      WHERE sc.business_id = b.business_id
                        AND sc.status = 'open'
                        AND sc.start_time > NOW()
                        AND sc.end_time <= l.best_before
                        AND sc.remaining > 0))  AS active_listings,
       vr.avg_rating,                                -- NULL when there are no reviews
       COALESCE(vr.review_count, 0)             AS review_count
FROM businesses b
JOIN users o ON o.user_id = b.owner_id
LEFT JOIN v_business_rating vr ON vr.business_id = b.business_id
WHERE b.business_id = @business_id
  AND b.approval_status = 'approved'            -- customer-facing visibility
  AND o.status = 'active';                      -- owner not suspended or deleted


-- =====================================================
-- Q-03: Owner monthly revenue and rating trend (FR-20)
-- Owner: Ali
-- Purpose: owner dashboard: for each of the owner's businesses and each month,
--          the revenue, items rescued and pickup count from picked-up
--          reservations (by picked_up_at month), next to the average visible
--          rating of those reservations (also by picked_up_at month, so a
--          review written later still counts for the month of the pickup).
--          Two CTEs joined with LEFT JOIN, so a month with revenue but no
--          reviews still appears, with NULL rating and review_count 0.
-- Parameters: @owner_id (Flask: session['user_id'])
-- =====================================================
-- Example input: the demo owner account.
SET @owner_id = (SELECT user_id FROM users WHERE email = 'owner@bytebites.test');

WITH revenue AS (
    SELECT ps.business_id,
           DATE_FORMAT(r.picked_up_at, '%Y-%m') AS month,
           SUM(ri.quantity * ri.unit_price)     AS revenue,
           SUM(ri.quantity)                     AS items_rescued,
           COUNT(DISTINCT r.reservation_id)     AS pickups
      FROM reservations r
      JOIN reservation_items ri ON ri.reservation_id = r.reservation_id
      JOIN pickup_slots ps      ON ps.slot_id = r.slot_id
      JOIN businesses b         ON b.business_id = ps.business_id
     WHERE b.owner_id = @owner_id
       AND r.status = 'picked_up'
     GROUP BY ps.business_id, month
),
ratings AS (
    SELECT ps.business_id,
           DATE_FORMAT(r.picked_up_at, '%Y-%m') AS month,
           ROUND(AVG(rv.rating), 2)             AS avg_rating,
           COUNT(*)                             AS review_count
      FROM reviews rv
      JOIN reservations r  ON r.reservation_id = rv.reservation_id
      JOIN pickup_slots ps ON ps.slot_id = r.slot_id
      JOIN businesses b    ON b.business_id = ps.business_id
     WHERE b.owner_id = @owner_id 
       AND rv.status = 'visible'
     GROUP BY ps.business_id, month
)
SELECT b.business_id, 
       b.name AS business_name, 
       rev.month,
       rev.revenue, 
       rev.items_rescued, 
       rev.pickups,
       rat.avg_rating, 
       COALESCE(rat.review_count, 0) AS review_count
  FROM revenue rev
  JOIN businesses b     ON b.business_id = rev.business_id
  LEFT JOIN ratings rat ON rat.business_id = rev.business_id
                       AND rat.month = rev.month
 ORDER BY b.name, b.business_id, rev.month DESC;
