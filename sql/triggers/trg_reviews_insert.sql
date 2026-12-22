USE bytebites;

DROP TRIGGER IF EXISTS trg_reviews_insert;

DELIMITER //

-- FR-17: only a picked-up reservation can be reviewed. A CHECK cannot read reservations.
-- Role rule: removed_by must reference an admin.
CREATE TRIGGER trg_reviews_insert
BEFORE INSERT ON reviews
FOR EACH ROW
BEGIN
  IF (SELECT status FROM reservations WHERE reservation_id = NEW.reservation_id) <> 'picked_up' THEN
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
