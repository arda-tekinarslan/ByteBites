# Hussein — Milestone 4 completion package

Base: ByteBites commit 855a7a7. Copy the included relative paths into the
current repository, review diffs, merge if there are newer changes, and commit
only after testing. No secrets or local database files are included.

## Database setup

No database schema changes or migration are required. Keep your current schema,
triggers, seed and existing data. Existing sessions must sign in again after
deployment. The app checks account status on every request, fingerprints the
stored password hash so a password change revokes old sessions, invalidates
sessions after 30 minutes of inactivity, and revokes sessions on suspend or
reactivation in the running Flask process. Server restarts invalidate old
sessions. This is for the project's single-process Flask development server;
a multi-worker production deployment would need a shared session store.

## Routes
- /register — GET/POST (customer or owner).
- /login — GET/POST; /logout — POST.
- /profile — GET/POST.
- /profile/password — GET/POST; /profile/delete — POST (customer/owner).
- /admin/users — GET; /admin/users/<id>/status — POST.
- /admin/categories — GET/POST; /admin/categories/<id>/edit and /delete — POST.
- /admin/reports — GET (Q-09, Q-10, Q-12).

Owner account deletion locks slots/reservations, restores stock once for affected
pending/confirmed reservations, cancels slots/listings, and keeps history if any.
A customer with history is soft-deleted (existing history is retained). Customers
or owners without reservation history are physically deleted, including relevant
cascade-dependent data. Admin self-deletion is not offered. Existing reservation,
business, listing, favorites, and review route files are unchanged.

## Test
Run the integration test only on an isolated, freshly created EMPTY bytebites
database (not the normal seed/demo database). Set DB_* environment variables
to the disposable instance, SECRET_KEY to a test secret, and
BYTEBITES_TEST_DB=disposable. Run from the project root:
python -m unittest discover -s tests -p test_hussein.py -v

The test creates fixtures and leaves records in the disposable database. Do not
point it at shared data. The Q12 query needs MySQL 8.0.31+ for EXCEPT (same
requirement as the existing project query). For manual demo, register customer
and owner, log in, update profile, change password, delete a test account,
then use seeded admin to search/suspend/reactivate users, manage categories
and open Reports. Verify stock/history for owner soft deletion in disposable DB.
