USE bytebites;
-- reviews and favorites, the same definitions as in schema.sql

CREATE TABLE reviews (
  review_id INT AUTO_INCREMENT PRIMARY KEY,
  reservation_id INT NOT NULL UNIQUE,
  removed_by INT NULL,
  rating TINYINT UNSIGNED NOT NULL CHECK (rating BETWEEN 1 AND 5),
  comment TEXT NULL,
  owner_reply TEXT NULL,
  replied_at DATETIME NULL,
  status ENUM('visible','removed') NOT NULL DEFAULT 'visible',
  created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_at DATETIME NULL ON UPDATE CURRENT_TIMESTAMP,
  FOREIGN KEY (reservation_id) REFERENCES reservations(reservation_id) ON DELETE CASCADE,
  FOREIGN KEY (removed_by) REFERENCES users(user_id) ON DELETE RESTRICT,
  CHECK ((owner_reply IS NULL) = (replied_at IS NULL)),
  CHECK ((status = 'removed') = (removed_by IS NOT NULL))
) ENGINE=InnoDB;

CREATE TABLE favorites (
  customer_id INT NOT NULL,
  business_id INT NOT NULL,
  created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (customer_id, business_id),
  FOREIGN KEY (customer_id) REFERENCES users(user_id) ON DELETE CASCADE,
  FOREIGN KEY (business_id) REFERENCES businesses(business_id) ON DELETE CASCADE
) ENGINE=InnoDB;
