# ByteBites

Food rescue and surplus food marketplace, built with Flask and MySQL 8.0 (raw SQL, no ORM).

## How the database works in this team

Every member runs **their own local MySQL server**. The database itself is not shared; the **repository is the single source of truth**:

| File | What it does |
|---|---|
| `sql/schema.sql` | Drops and recreates the `bytebites` database: tables, keys, constraints and views |
| `sql/triggers/*.sql` | One trigger per file; run them after `seed.py` (see `sql/triggers/README.md`) |
| `sql/seed.py` | Fills the tables with realistic sample data (same data on every computer, fixed random seed) |

Anyone can rebuild an identical database from these files in about a minute.

## First-time setup

### 1. MySQL server

Either install **MySQL Server 8.0 + MySQL Workbench** from https://dev.mysql.com/downloads/installer/ (remember the root password you choose), or run it with Docker:

```
docker run -d --name bytebites-db -e MYSQL_ROOT_PASSWORD=password -p 127.0.0.1:3306:3306 mysql:8.0 --default-time-zone=+03:00
```

`--default-time-zone=+03:00` makes `NOW()` in MySQL match Istanbul time, the same clock `seed.py` uses; without it the container runs on UTC and time-based queries (e.g. Q-11) return the wrong rows. A native MySQL install already uses the computer's time zone, so it needs nothing extra.

### 2. Python environment

```
python -m venv .venv
.venv\Scripts\activate          (macOS/Linux: source .venv/bin/activate)
pip install -r requirements.txt
```

### 3. `.env`

Copy `.env.example` to `.env` and set `DB_PASSWORD` to your own MySQL root password. `.env` is in `.gitignore`: never commit it.

### 4. Create the database

**MySQL Workbench:** open the *Local instance 3306* connection → *File → Open SQL Script* → `sql/schema.sql` → click the lightning icon (Execute all) → refresh the *Schemas* panel; `bytebites` appears with 12 tables.

**Or from a terminal:**

```
mysql -u root -p < sql/schema.sql
```

### 5. Load the sample data

```
python sql/seed.py --size full --password YOUR_MYSQL_PASSWORD
```

Check in Workbench: `SELECT COUNT(*) FROM bytebites.listings;` should return about 11,000 rows.

### 6. Create the triggers

Run every file in `sql/triggers/` (Workbench: open each file and Execute all). From a terminal, one file at a time:

```
mysql -u root -p < sql/triggers/trg_listings_price_insert.sql
```

Check: `SHOW TRIGGERS FROM bytebites;` lists all 10 of them.

### 7. Run the app

```
flask run --debug
```

Open http://127.0.0.1:5000.

## Every time someone changes the schema

```
git pull
mysql -u root -p < sql/schema.sql                   (or run it in Workbench)
python sql/seed.py --size full --password YOUR_MYSQL_PASSWORD
(then run every file in sql/triggers/)
```

`schema.sql` drops the old database first, so this always gives a clean, up-to-date copy.

## Other SQL files

| File | What it does |
|---|---|
| `sql/schema_<name>.sql` | Each member's own tables (the same definitions as in `schema.sql`) |
| `sql/crud_<name>.sql` | Example INSERT / SELECT / UPDATE / DELETE operations on that member's tables |
| `sql/queries_<name>.sql` | That member's complex queries from Milestone 2 |
| `sql/queries_reviews.sql`, `sql/tests_reviews.sql` | Q-06, Q-07, Q-08 and the integrity tests of the reviews and favorites module, written by the team after Yusuf left |
| `sql/tests_<name>.sql` | Integrity constraint tests: each statement marked *Expected: ERROR* must fail. Runs in one transaction and rolls back, so it leaves no data. Run with `mysql -u root -p --force < sql/tests_<name>.sql`, or in Workbench turn off *Query → Stop Script Execution on Errors* first |

Run these only after `schema.sql`, `seed.py` and the triggers.

## Integration tests

`tests/` runs the real Flask routes against a **disposable** MySQL instance. Never point it at your own database: it leaves its rows there.

```
docker run -d --rm --name bytebites-test -e MYSQL_ROOT_PASSWORD=disposable -p 127.0.0.1:3307:3306 mysql:8.0 --default-time-zone=+03:00
```

Load `schema.sql` and every trigger there, then set `DB_HOST=127.0.0.1`, `DB_PORT=3307`, `DB_USER=root`, `DB_PASSWORD=disposable`, `DB_NAME=bytebites`, `SECRET_KEY=test` and `BYTEBITES_TEST_DB=disposable` and run:

```
python -m unittest discover -s tests -p test_hussein.py -v                  (needs an empty database)
python -m unittest discover -s tests -p test_reservations_reviews.py -v     (concurrency, rollback, reviews, savings)
```

## Team rules

1. Change the database **only through `sql/schema.sql`** (each member edits their own tables) and commit the change. Changes made only in your local Workbench are lost on the next rebuild and do not reach the others.
2. After changing the schema, check that `seed.py` still runs, then tell the group: "schema changed, pull and rebuild".
3. The database name is always lowercase `bytebites`.
4. Commit only your own parts, from your own GitHub account, with clear messages.

## Account management update
See README_HUSSEIN.md for the new routes and tests (no schema changes).
