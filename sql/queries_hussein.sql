USE bytebites;
-- Q09
SELECT u.user_id,
       u.full_name,
       u.email,
       COUNT(*) AS total_reservations,
       SUM(CASE WHEN r.status = 'no_show' THEN 1 ELSE 0 END) AS no_show_count,
       ROUND(SUM(CASE WHEN r.status = 'no_show' THEN 1 ELSE 0 END) / COUNT(*), 2) AS no_show_rate
FROM users u
JOIN reservations r ON r.customer_id = u.user_id
WHERE u.role = 'customer'
  AND r.status IN ('picked_up', 'no_show')
GROUP BY u.user_id, u.full_name, u.email
HAVING SUM(CASE WHEN r.status = 'no_show' THEN 1 ELSE 0 END) / COUNT(*) > 0.3
ORDER BY no_show_rate DESC, no_show_count DESC;
-- Q10
SELECT c.category_id,
       c.name AS category_name,
       COUNT(DISTINCT fi.item_id) AS item_count,
       COUNT(DISTINCT l.listing_id) AS listing_count,
       COALESCE(SUM(CASE WHEN r.status = 'picked_up' THEN ri.quantity END), 0) AS rescued_quantity
FROM categories c
LEFT JOIN food_items fi ON fi.category_id = c.category_id
LEFT JOIN listings l ON l.item_id = fi.item_id
LEFT JOIN reservation_items ri ON ri.listing_id = l.listing_id
LEFT JOIN reservations r ON r.reservation_id = ri.reservation_id
GROUP BY c.category_id, c.name
ORDER BY rescued_quantity DESC, c.name;
-- Q12
SELECT u.user_id,
       u.full_name,
       u.email,
       u.district,
       u.created_at,
       u.last_login_at
FROM users u
JOIN (
    SELECT user_id
    FROM users
    WHERE role = 'customer' AND status = 'active'
      AND created_at < NOW() - INTERVAL 30 DAY
    EXCEPT
    SELECT active_id
    FROM (
        SELECT customer_id AS active_id FROM reservations
        UNION
        SELECT customer_id FROM favorites
    ) AS activity
) AS inactive ON inactive.user_id = u.user_id
ORDER BY u.created_at;
