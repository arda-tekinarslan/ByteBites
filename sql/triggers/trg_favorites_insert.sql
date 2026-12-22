USE bytebites;

DROP TRIGGER IF EXISTS trg_favorites_insert;

DELIMITER //

-- Role rule: only customers have favorites. A CHECK cannot read users.
CREATE TRIGGER trg_favorites_insert
BEFORE INSERT ON favorites
FOR EACH ROW
BEGIN
  IF (SELECT role FROM users WHERE user_id = NEW.customer_id) <> 'customer' THEN
    SIGNAL SQLSTATE '45000'
      SET MESSAGE_TEXT = 'favorites.customer_id must reference a user with role customer';
  END IF;
END//

DELIMITER ;
