USE bytebites;

DROP TRIGGER IF EXISTS trg_reviews_update;

DELIMITER //

-- The rules of trg_reviews_insert also hold when a review is changed or removed.
CREATE TRIGGER trg_reviews_update
BEFORE UPDATE ON reviews
FOR EACH ROW
BEGIN
  IF NEW.reservation_id <> OLD.reservation_id
     AND (SELECT status FROM reservations WHERE reservation_id = NEW.reservation_id) <> 'picked_up' THEN
    SIGNAL SQLSTATE '45000'
      SET MESSAGE_TEXT = 'only a picked-up reservation can be reviewed';
  END IF;

  IF NEW.removed_by IS NOT NULL
     AND (SELECT role FROM users WHERE user_id = NEW.removed_by) <> 'admin' THEN
    SIGNAL SQLSTATE '45000'
      SET MESSAGE_TEXT = 'reviews.removed_by must reference a user with role admin';
  END IF;
END//

DELIMITER ;
