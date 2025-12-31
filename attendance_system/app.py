from flask import Flask, render_template, request, redirect, url_for, session, flash, jsonify
import uuid
import secrets
import smtplib
import time
import os
from email.mime.text import MIMEText
import mysql.connector
from werkzeug.security import generate_password_hash, check_password_hash
from datetime import date

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "secret-key")

# Expose Python's builtins to Jinja where templates expect them
app.jinja_env.globals['enumerate'] = enumerate

# ================= MYSQL CONFIG =================
db = mysql.connector.connect(
    host="localhost",
    user="root",
    password="",        # XAMPP default
    database="attendance_system",
    port=3306
)

# dictionary=True so fetched rows are dicts (JSON-friendly)
cursor = db.cursor(dictionary=True)

# ================= COMMITTEE DEFAULT (fallback) =================
COMMITTEE_USERNAME = os.environ.get("COMMITTEE_USERNAME", "admin")
COMMITTEE_PASSWORD = os.environ.get("COMMITTEE_PASSWORD", "12345678")

# ================= EMAIL (OTP) =================
SMTP_EMAIL = os.environ.get("SMTP_EMAIL", "")
SMTP_PASSWORD = os.environ.get("SMTP_PASSWORD", "")
SMTP_HOST = os.environ.get("SMTP_HOST", "smtp.gmail.com")
SMTP_PORT = int(os.environ.get("SMTP_PORT", 465))

email_otps = {}
OTP_EXPIRY_SECONDS = 300  # 5 minutes

def send_otp_email(email):
    """
    Helper to generate OTP, store it in memory, and send it via SMTP.
    Returns (True, None) on success, (False, error_message) on failure.
    """
    if not email:
        return False, "Email required"

    otp = str(secrets.SystemRandom().randint(100000, 999999))
    email_otps[email] = {
        "otp": otp,
        "expires": time.time() + OTP_EXPIRY_SECONDS
    }

    msg = MIMEText(f"""
Good day,

Your One-Time Password (OTP) for accessing the Attendance System is:

{otp}

This code is valid for 5 minutes only.
Please do not share this code with anyone.

If you did not request this login, please ignore this message.

Best regards,
Attendance Management System
""")

    msg["Subject"] = "Attendance System Login Verification Code"
    msg["From"] = SMTP_EMAIL
    msg["To"] = email

    try:
        # use SMTP_SSL by default (Gmail app passwords)
        with smtplib.SMTP_SSL(SMTP_HOST, SMTP_PORT, timeout=10) as server:
            server.login(SMTP_EMAIL, SMTP_PASSWORD)
            server.send_message(msg)
    except Exception as e:
        app.logger.error("Failed to send OTP: %s", e)
        return False, str(e)

    return True, None

# ================= MAIN =================
@app.route("/")
def main():
    return render_template("main.html")

# ================= STUDENT =================
@app.route("/student")
def student_access():
    return render_template("student_access.html")

# ---------- REGISTER ----------
@app.route("/student/register", methods=["GET", "POST"])
def student_register():
    if request.method == "POST":
        cursor.execute("""
            INSERT INTO students
            (student_id, first_name, last_name, email)
            VALUES (%s, %s, %s, %s)
        """, (
            request.form["student_id"],
            request.form["first_name"],
            request.form["last_name"],
            request.form["email"]
        ))
        db.commit()

        flash("Registration successful.", "success")
        return redirect(url_for("student_access"))

    return render_template("student_register.html")



# ---------- SEND OTP (API) ----------
@app.route("/student/send-otp", methods=["POST"])
def send_otp():
    email = request.form.get("email") or (request.get_json() or {}).get("email")
    ok, err = send_otp_email(email)
    if not ok:
        return f"Failed to send OTP: {err}", 500
    return "OTP sent successfully"


# ---------- OTP Request page (template) ----------
@app.route("/student/otp-request", methods=["GET", "POST"])
def student_otp_request():
    if request.method == "POST":
        email = request.form.get("email")
        ok, err = send_otp_email(email)
        if not ok:
            flash("Failed to send OTP: " + (err or "unknown"), "danger")
            return render_template("student_otp_request.html")
        flash("OTP sent. Check your email.", "success")
        return redirect(url_for("student_otp_verify", email=email))
    return render_template("student_otp_request.html")


# ---------- OTP Verify page (template) ----------
@app.route("/student/otp-verify/<path:email>", methods=["GET", "POST"])
def student_otp_verify(email):
    if request.method == "POST":
        otp = request.form.get("otp")
        entry = email_otps.get(email)
        if entry and entry.get("otp") == otp and time.time() <= entry.get("expires", 0):
            cursor.execute("SELECT * FROM students WHERE email=%s LIMIT 1", (email,))
            student = cursor.fetchone()
            if student:
                session["student_id"] = student.get("id")
                email_otps.pop(email, None)
                return redirect(url_for("student_history", student_id=session["student_id"]))
            flash("No student record found for that email.", "danger")
        else:
            flash("Invalid or expired OTP.", "danger")
    return render_template("student_otp_verify.html", email=email)


# ---------- LOGIN (legacy single-page entry) ----------
@app.route("/student/login", methods=["GET", "POST"])
def student_login():
    if request.method == "POST":
        email = request.form.get("email")
        otp = request.form.get("otp")

        entry = email_otps.get(email)
        if entry and entry.get("otp") == otp and time.time() <= entry.get("expires", 0):
            cursor.execute("SELECT * FROM students WHERE email=%s LIMIT 1", (email,))
            student = cursor.fetchone()
            if student:
                session["student_id"] = student.get("id")
                email_otps.pop(email, None)
                return redirect(url_for("student_history", student_id=session["student_id"]))
        flash("Invalid or expired OTP.")
    return render_template("student_login.html")


# ---------- QR LOGIN ----------
@app.route("/student/qr/<student_id>")
def student_qr(student_id):
    cursor.execute(
        "SELECT * FROM students WHERE student_id=%s LIMIT 1",
        (student_id,)
    )
    student = cursor.fetchone()

    if not student:
        return redirect(url_for("student_login"))

    cursor.execute("SELECT * FROM events ORDER BY id DESC LIMIT 1")
    event = cursor.fetchone()

    return render_template("student_qr_confirm.html", student=student, event=event)



# ---------- STUDENT HISTORY ----------
@app.route('/student_history/<int:student_id>')
def student_history(student_id):
    cursor.execute("""
        SELECT e.event_name, a.marked_at
        FROM attendance a
        JOIN events e ON a.event_id = e.id
        WHERE a.student_id=%s
        ORDER BY a.marked_at DESC
    """, (student_id,))
    attendance_records = cursor.fetchall()

    cursor.execute("SELECT * FROM students WHERE id=%s", (student_id,))
    student_info = cursor.fetchone()

    return render_template(
        'student_history.html',
        history=attendance_records,
        student=student_info
    )



# ================= COMMITTEE AUTH =================
def get_committee_by_username(username):
    cursor.execute(
        "SELECT * FROM committees WHERE username=%s",
        (username,)
    )
    return cursor.fetchone()


@app.route("/committee/login", methods=["GET", "POST"])
def committee_login():
    if request.method == "POST":
        username = request.form["username"]
        password = request.form["password"]

        committee = get_committee_by_username(username)
        if committee and check_password_hash(committee["password"], password):
            session["committee"] = True
            session["committee_id"] = committee["id"]
            session["committee_username"] = committee["username"]
            return redirect(url_for("committee_dashboard"))

        flash("Invalid credentials", "error")

    return render_template("committee_login.html")


@app.route("/committee/logout")
def committee_logout():
    session.pop("committee", None)
    session.pop("committee_username", None)
    session.pop("committee_id", None)
    session.pop("committee_is_admin", None)
    return redirect(url_for("committee_login"))

# ---------- DASHBOARD ----------
@app.route("/committee/dashboard")
def committee_dashboard():
    if not session.get("committee"):
        return redirect(url_for("committee_login"))

    q = request.args.get("q", "")

    cursor.execute("""
        SELECT *, CONCAT(first_name, ' ', last_name) AS full_name
        FROM students
        WHERE first_name LIKE %s
           OR last_name LIKE %s
           OR email LIKE %s
        ORDER BY first_name ASC
    """, (f"%{q}%", f"%{q}%", f"%{q}%"))

    students = cursor.fetchall()

    cursor.execute("SELECT * FROM events ORDER BY id DESC")
    events = cursor.fetchall()

    return render_template(
        "committee_dashboard.html",
        students=students,
        events=events,
        query=q
    )


# ---------- CREATE EVENT (updated to accept date) ----------
@app.route("/committee/create-event", methods=["POST"])
def create_event():
    if not session.get("committee"):
        return redirect(url_for("committee_login"))

    cursor.execute(
        "INSERT INTO events (event_name, event_date) VALUES (%s, %s)",
        (request.form["event_name"], request.form["event_date"])
    )
    db.commit()

    return redirect(url_for("committee_dashboard"))


# ---------- CREATE COMMITTEE (admin-only) ----------
@app.route("/committee/create-committee", methods=["POST"])
def create_committee():
    if not session.get("committee"):
        return redirect(url_for("committee_login"))

    # Only admin can create another committee
    if not session.get("committee_is_admin"):
        flash("Only admin can create committees.", "error")
        return redirect(url_for("committee_dashboard"))

    username = request.form.get("username")
    password = request.form.get("password")
    is_admin = 1 if request.form.get("is_admin") == "1" else 0

    if not username or not password:
        flash("Username and password required.", "error")
        return redirect(url_for("committee_dashboard"))

    # check exists
    cursor.execute("SELECT id FROM committees WHERE username=%s", (username,))
    if cursor.fetchone():
        flash("Username already exists.", "error")
        return redirect(url_for("committee_dashboard"))

    pw_hash = generate_password_hash(password)
    cursor.execute("INSERT INTO committees (username, password_hash, is_admin) VALUES (%s, %s, %s)",
                   (username, pw_hash, is_admin))
    db.commit()

    flash("Committee account created.", "success")
    return redirect(url_for("committee_dashboard"))

# ================= API endpoints for event attendance =================

@app.route("/api/committee/event/<int:event_id>/attendance", methods=["GET"])
def api_event_attendance(event_id):
    # Returns list of present students for an event, always include student's code
    if not session.get("committee"):
        return jsonify({"error": "unauthorized"}), 401

    sort = request.args.get("sort", "recent")  # recent, department, course
    q = request.args.get("q", "")

    base_query = """
        SELECT s.id AS student_db_id, s.student_id, s.code, s.name, s.department, s.course, a.timestamp
        FROM attendance a
        JOIN students s ON a.student_id = s.id
        WHERE a.event_id = %s
    """
    params = [event_id]

    if q:
        base_query += " AND (s.name LIKE %s OR s.student_id LIKE %s OR s.department LIKE %s OR s.course LIKE %s)"
        params.extend([f"%{q}%"] * 4)

    if sort == "department":
        base_query += " ORDER BY s.department ASC, s.name ASC"
    elif sort == "course":
        base_query += " ORDER BY s.course ASC, s.name ASC"
    else:
        base_query += " ORDER BY a.timestamp DESC"

    cursor.execute(base_query, tuple(params))
    rows = cursor.fetchall()

    return jsonify(rows)

@app.route("/api/committee/event/<int:event_id>/scan", methods=["POST"])
def api_event_scan(event_id):
    if not session.get("committee"):
        return jsonify({"error": "unauthorized"}), 401

    code = request.json.get("student_id")

    cursor.execute(
        "SELECT * FROM students WHERE student_id=%s",
        (code,)
    )
    student = cursor.fetchone()

    if not student:
        return jsonify({"error": "student not found"}), 404

    cursor.execute("""
        INSERT IGNORE INTO attendance (student_id, event_id, status)
        VALUES (%s, %s, 'present')
    """, (student["id"], event_id))
    db.commit()

    return jsonify({"status": "ok", "student": student})


@app.route("/api/committee/event/<int:event_id>/manual", methods=["POST"])
def api_event_manual(event_id):
    # Manual entry by student DB id or student_id
    if not session.get("committee"):
        return jsonify({"error": "unauthorized"}), 401

    student_id_value = request.form.get("student_id") or (request.get_json() or {}).get("student_id")
    if not student_id_value:
        return jsonify({"error": "student_id required"}), 400

    # Try to find student by student_id (school id) or by DB id numeric (LIMIT 1)
    cursor.execute("SELECT * FROM students WHERE student_id=%s OR id=%s LIMIT 1", (student_id_value, student_id_value))
    student = cursor.fetchone()
    if not student:
        return jsonify({"error": "student not found"}), 404

    # check duplicate
    cursor.execute("SELECT COUNT(*) AS cnt FROM attendance WHERE student_id=%s AND event_id=%s", (student["id"], event_id))
    dup = cursor.fetchone()
    if dup and dup.get("cnt", 0) > 0:
        return jsonify({"status": "already_marked", "student": student}), 200

    cursor.execute("INSERT INTO attendance (student_id, event_id) VALUES (%s, %s)", (student["id"], event_id))
    db.commit()
    return jsonify({"status": "ok", "student": student}), 201

@app.route('/committee/event/<int:event_id>')
def event_detail(event_id):
    # Ensure committee is logged in
    if not session.get("committee"):
        return redirect(url_for("committee_login"))

    # load event
    cursor.execute("SELECT * FROM events WHERE id=%s", (event_id,))
    event = cursor.fetchone()
    if not event:
        return "Event not found", 404

    # load attendance (join on students.id) - include s.code so QR uses the student's secret code
    cursor.execute("""
        SELECT s.name, s.department, s.course, s.student_id, s.code, a.timestamp
        FROM attendance a
        JOIN students s ON a.student_id = s.id
        WHERE a.event_id = %s
        ORDER BY a.timestamp DESC
    """, (event_id,))
    attendance = cursor.fetchall()

    # Render template with server-side attendance so the table shows immediately.
    return render_template('event_detail.html', event=event, attendance=attendance)


# ================= RUN =================
if __name__ == "__main__":
    app.run(debug=True)