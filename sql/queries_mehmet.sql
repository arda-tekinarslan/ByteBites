USE bytebites;

-- Q-04: Available upcoming slots for a bookable listing.
-- Choose one listing from the same conditions used by the reservation form.
SET @listing_id = (
    SELECT l.listing_id
    FROM listings AS l
    JOIN food_items AS f ON f.item_id = l.item_id
    JOIN businesses AS b ON b.business_id = f.business_id
    JOIN users AS o ON o.user_id = b.owner_id
    WHERE l.status = 'active' AND l.quantity_available > 0
      AND l.best_before > NOW() AND f.is_active = TRUE
      AND b.approval_status = 'approved' AND o.status = 'active'
      AND l.discounted_price < f.original_price
      AND EXISTS (
          SELECT 1 FROM v_slot_capacity AS s
          WHERE s.business_id = b.business_id AND s.status = 'open'
            AND s.start_time > NOW() AND s.remaining > 0
            AND s.end_time <= l.best_before
      )
    ORDER BY l.best_before, l.listing_id
    LIMIT 1
);

SELECT s.slot_id, s.business_id, s.start_time, s.end_time, s.remaining
FROM v_slot_capacity AS s
JOIN food_items AS f ON f.business_id = s.business_id
JOIN listings AS l ON l.item_id = f.item_id
JOIN businesses AS b ON b.business_id = s.business_id
JOIN users AS o ON o.user_id = b.owner_id
WHERE l.listing_id = @listing_id AND s.status = 'open'
  AND s.start_time > NOW() AND s.remaining > 0
  AND s.end_time <= l.best_before
  AND l.status = 'active' AND l.quantity_available > 0
  AND f.is_active = TRUE AND l.discounted_price < f.original_price
  AND b.approval_status = 'approved' AND o.status = 'active'
ORDER BY s.start_time, s.slot_id;

-- Q-05: One row per incoming reservation across the owner's businesses.
SET @owner_id = (SELECT user_id FROM users WHERE email = 'owner@bytebites.test');

SELECT r.reservation_id, r.status, r.picked_up_at,
       b.name AS business_name, c.full_name AS customer_name,
       s.start_time, s.end_time,
       SUM(ri.quantity) AS item_count,
       SUM(ri.quantity * ri.unit_price) AS total_amount
FROM reservations AS r
JOIN pickup_slots AS s ON s.slot_id = r.slot_id
JOIN businesses AS b ON b.business_id = s.business_id
JOIN users AS c ON c.user_id = r.customer_id
LEFT JOIN reservation_items AS ri ON ri.reservation_id = r.reservation_id
WHERE b.owner_id = @owner_id
GROUP BY r.reservation_id, b.business_id, c.user_id, s.slot_id
ORDER BY (r.status IN ('pending', 'confirmed')) DESC,
         s.start_time DESC, r.reservation_id DESC
LIMIT 25;
