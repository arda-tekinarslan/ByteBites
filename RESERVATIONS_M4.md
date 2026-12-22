# ByteBites Milestone 4 ÔÇö Reservations

Mehmet Selim ├ûz├╝tok ┬À FR-13ÔÇô16, NFR-07ÔÇô08 ┬À Q-04ÔÇô05

## ER mapping and normalization

```mermaid
erDiagram
    USERS ||--o{ RESERVATIONS : places
    PICKUP_SLOTS ||--o{ RESERVATIONS : schedules
    RESERVATIONS ||--|{ RESERVATION_ITEMS : contains
    LISTINGS ||--o{ RESERVATION_ITEMS : appears_in
```

The primary key of `reservations` is `reservation_id`. Each reservation references one customer and one pickup slot. The slot identifies the business. The unique pickup code is the other candidate key. The pickup address records the address at booking time. `picked_up_at` is populated together with the `picked_up` status.

The composite primary key of `reservation_items` is `(reservation_id, listing_id)`. Its two foreign keys map the many-to-many relationship between reservations and listings. Quantity and both prices depend on the full key. The application inserts the header and at least one line in the same transaction. The prices record what the customer was offered when booking. Future changes to listing prices leave the historical total intact. The business remains linked through the slot and the total is derived by `v_reservation_total`. Every non-key field depends on the whole key with no transitive dependency between non-key fields, so both tables are in 3NF.

## Routes and SQL

| Route | Role | Database operation |
|---|---|---|
| GET `/reservations/new` or `/slots` | Customer | Read bookable listings, Q-04 pickup slots and the compatible listings for the selected slot. |
| POST `/reservations/new` | Customer | Lock the slot and check capacity. Create one reservation, lock chosen listings in ID order, write the items and decrement stock in one transaction. |
| GET `/my/reservations` | Customer | Show the current customer's active and past reservations, pickup code and total. |
| GET `/my/reservations/<id>` | Customer | Read the customer's reservation details, quantities, original and reserved prices, and total. |
| POST `/my/reservations/<id>/cancel` | Customer | Before the slot starts, cancel the customer's own pending or confirmed reservation and return every item to stock in one transaction. Repeating the request leaves stock alone. |
| GET `/owner/reservations` | Owner | Use Q-05 to show only the owner's incoming reservations, item counts and totals. |
| POST `/owner/reservations` | Owner | Confirm a pending reservation before the slot starts, record pickup with the correct code, or mark an uncollected reservation as a no-show after the slot ends. |

Q-04 uses the grouped capacity view to count non-cancelled reservations. Its final selection returns upcoming, open slots with remaining capacity whose end time fits the listing's best-before time. Q-05 joins reservations to slots, businesses, customers and item rows, grouping by reservation. Revenue per reservation uses the stored unit-price snapshot. Runnable Workbench examples are in [queries_mehmet.sql](sql/queries_mehmet.sql).

## Flask and MySQL

`app.py` registers the reservations blueprint from `routes/reservations.py`. Jinja renders the HTML under `templates/reservations/`. The blueprint uses parameterized SQL through the shared connection factory in `db.py`. The shared login puts the user ID and role in the session. Each route checks the role and scopes its SQL to the customer or business owner. Write forms include a session token.

Use the [project setup](README.md#first-time-setup) to load the seed data, install the triggers and start Flask. Run [crud_mehmet.sql](sql/crud_mehmet.sql) in Workbench to inspect the SQL for a reservation lifecycle in a transaction that rolls back. The script deletes its own cancelled example to demonstrate cascade deletion of its line.

Run [tests_mehmet.sql](sql/tests_mehmet.sql) after setup. Disable **Query ÔåÆ Stop Script Execution on Errors** in Workbench so the script reaches its final rollback. The nine expected errors are listed beside their statements.

## Demo

1. Sign in as a customer and open a listing with a future pickup slot. Select that slot, enter quantities for two compatible listings and submit. In My Reservations, verify the pending reservation, pickup code and total. Open its ID to show both lines and their stored prices.
2. Cancel before the slot begins. Check that both stock quantities and the slot's available capacity increase. Submit the same cancellation again and verify that stock stays at the restored quantities.
3. Reserve again. As the owner of that business, open Incoming Reservations and confirm. Enter an incorrect code and verify that the reservation remains confirmed. Enter the customer's code and verify that the status changes to picked up.
4. On a past pending or confirmed reservation, show the no-show action. Once marked no-show, the reservation is historical and the action buttons disappear.
5. To demonstrate rollback, open a form for two listings as one customer. In another session, reserve the remaining units of the higher-ID listing. Use a slot with capacity remaining after that booking. Submit the original form. Verify that the failed reservation leaves no header or item rows and that the lower-ID listing's stock is unchanged.

## Verification

The Flask test client ran against an isolated MySQL 8.0.46 instance loaded from the repository schema and triggers. Only the test connection used the MySQL Windows shared-memory client because the environment blocked local TCP. This exercised the real Flask routes, Jinja templates, SQL, transactions and row locks together.

| Scenario | Observed result |
|---|---|
| Two-item reservation | Two units at 18 TL and one at 25 TL produced a 61 TL total. The detail page kept the booking price and address after both source values changed. |
| Invalid or stale selection | Insufficient stock, a listing from another business, expiry before slot end and a past slot all left reservation counts and stock unchanged. |
| Cancellation | A successful cancellation restored stock and capacity. Repeating it left both at the restored values. |
| Owner and customer access | Another customer received 404 for the detail and cancellation. Another owner received 404 for the status update. Confirmation, valid pickup and no-show succeeded. An incorrect code left the status confirmed. |
| Concurrent requests | Only one client could reserve the same slot's final place. Only one client could reserve the final unit when choosing different slots. |
| Standalone SQL | Q-04 and Q-05 returned the expected slots and reservations. The CRUD script completed its create, read, confirm, cancel and cleanup example inside a rollback. |
| Database integrity | All nine statements in `tests_mehmet.sql` returned their expected MySQL error codes. The fixtures were rolled back. |
| Full seed | Loaded 10,000 reservations and 13,885 reservation lines. The customer reservation pages, Q-04, Q-05 and the CRUD example ran against the seeded database. |

## Integration with the redesigned frontend (21 December 2026)

The booking page retains the product image, pickup-time radio controls, quantity steppers and live price display; it now selects a slot before showing all compatible items from the same business. The customer reservation tickets and past-reservation table retain the redesigned layout, with cancellation and detail links added. The owner's navigation links to Incoming Reservations. The new owner and detail pages reuse the shared table and status styles.

Customer review editing and deletion use POST, CSRF protection, ownership checks and parameterized SQL. Reviews removed by moderators cannot be edited or deleted by customers to bypass moderation. The favorites and reviews success messages use the shared success flash style.

Re-tested with an isolated MySQL 8.0.46 instance using the real Flask routes and templates, through the MySQL shared-memory client adapter used only for testing. A listing outside the first 50 was selected; a two-item reservation totaled 61 TL; cancellation restored stock once; customer and owner authorization, confirmation, wrong and correct pickup codes, no-show, review creation/edit/delete, moderator protection and favorites succeeded. Q-04, Q-05 and the standalone CRUD transaction executed successfully. JavaScript tests also verified independent steppers and the live multi-item total. The redesigned pages were not visually inspected in a browser in this run.
