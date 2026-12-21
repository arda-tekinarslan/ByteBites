USE bytebites;
-- CRUD examples only; application generates real salted hashes and validates role.
START TRANSACTION;
SET @mail = CONCAT('crud-', UUID(), '@example.test');
INSERT INTO users (full_name,email,password_hash,role,phone)
VALUES ('Demo CRUD',@mail,'placeholder-not-a-login-hash','customer','05001112233');
SET @uid=LAST_INSERT_ID();
SELECT user_id,full_name,email,role,status FROM users WHERE user_id=@uid;
UPDATE users SET full_name='Demo Updated',district='Kadikoy' WHERE user_id=@uid;
UPDATE users SET status='suspended' WHERE user_id=@uid;
UPDATE users SET status='active' WHERE user_id=@uid;
DELETE FROM users WHERE user_id=@uid;
INSERT INTO categories(name,description) VALUES (CONCAT('CRUD-',LEFT(UUID(),8)),'Temporary example');
SET @cid=LAST_INSERT_ID();
SELECT * FROM categories WHERE category_id=@cid;
UPDATE categories SET description='Updated example' WHERE category_id=@cid;
DELETE FROM categories WHERE category_id=@cid;
ROLLBACK;
-- For accounts with reservation history, use the app's transactional soft-delete.
