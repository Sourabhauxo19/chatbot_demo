# db_setup.py
import sqlite3

conn = sqlite3.connect("support.db")
c = conn.cursor()

# --- Create tickets table ---
c.execute("""
CREATE TABLE IF NOT EXISTS tickets (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    customer TEXT,
    issue TEXT,
    status TEXT
)
""")

# --- Create remarks table ---
c.execute("""
CREATE TABLE IF NOT EXISTS remarks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    customer TEXT,
    remark TEXT,
    rating INTEGER CHECK(rating >= 1 AND rating <= 5),
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
)
""")

# --- Seed tickets data (if empty) ---
c.execute("SELECT COUNT(*) FROM tickets")
if c.fetchone()[0] == 0:
    c.execute("INSERT INTO tickets (customer, issue, status) VALUES (?, ?, ?)", ("Alice", "Login not working", "open"))
    c.execute("INSERT INTO tickets (customer, issue, status) VALUES (?, ?, ?)", ("Bob", "Payment issue", "in_progress"))

# --- Seed remarks data (if empty) ---
c.execute("SELECT COUNT(*) FROM remarks")
if c.fetchone()[0] == 0:
    c.execute("INSERT INTO remarks (customer, remark, rating) VALUES (?, ?, ?)", ("Alice", "Great support!", 5))
    c.execute("INSERT INTO remarks (customer, remark, rating) VALUES (?, ?, ?)", ("Bob", "Need faster response", 3))

# --- Print tickets table ---
print("\n📋 Tickets in database:")
c.execute("SELECT * FROM tickets")
for row in c.fetchall():
    ticket_id, customer, issue, status = row
    print(f"ID: {ticket_id} | Customer: {customer} | Issue: {issue} | Status: {status}")

# --- Print remarks table ---
print("\n💬 Remarks in database:")
c.execute("SELECT * FROM remarks")
for row in c.fetchall():
    remark_id, customer, remark, rating, created_at = row
    print(f"ID: {remark_id} | Customer: {customer} | Remark: {remark} | Rating: {rating} | Created At: {created_at}")

conn.commit()
conn.close()
print("\n✅ Database initialized with sample tickets & remarks")
