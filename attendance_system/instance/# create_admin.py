# create_admin.py - run once
import mysql.connector
from werkzeug.security import generate_password_hash

DB_HOST = "localhost"
DB_USER = "root"
DB_PASSWORD = ""
DB_NAME = "attendance_system"
DB_PORT = 3306

conn = mysql.connector.connect(host=DB_HOST, user=DB_USER, password=DB_PASSWORD, database=DB_NAME, port=DB_PORT)
cur = conn.cursor()

username = "admin"
password_plain = "12345678"
pw_hash = generate_password_hash(password_plain)

# Insert admin if not exists
cur.execute("SELECT id FROM committees WHERE username=%s", (username,))
if cur.fetchone():
    print("Admin already exists.")
else:
    cur.execute("INSERT INTO committees (username, password_hash, is_admin) VALUES (%s, %s, %s)", (username, pw_hash, 1))
    conn.commit()
    print("Admin created.")

cur.close()
conn.close()
