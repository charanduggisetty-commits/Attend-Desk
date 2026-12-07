"""Student Attendance Management System — Flask + SQLite + Bootstrap 5."""

from __future__ import annotations

import csv
import datetime
import io
import os
import re
import sqlite3
from functools import wraps
from urllib.parse import quote

from flask import (
    Flask,
    Response,
    flash,
    g,
    redirect,
    render_template,
    request,
    session,
    url_for,
)
from werkzeug.security import check_password_hash, generate_password_hash

# Fixed academic constants (Section 0)
DEPARTMENTS: tuple[str, ...] = (
    "AIML",
    "AI&DS",
    "ECE",
    "EEE",
    "MECH",
    "CIVIL",
    "CSE-CORE",
)
SECTIONS: tuple[str, ...] = ("A", "B", "C", "D", "E", "F")
YEARS: tuple[str, ...] = ("1", "2", "3", "4")
VALID_STATUSES: tuple[str, ...] = ("Present", "Absent")

BASE_DIR = os.path.dirname(os.path.abspath(__file__))


def resolve_db_path() -> str:
    """Determine SQLite path using DB_PATH, VERCEL (/tmp), or local project dir."""
    explicit = os.environ.get("DB_PATH", "").strip()
    if explicit:
        return explicit
    if os.environ.get("VERCEL"):
        return "/tmp/attendance.db"
    return os.path.join(BASE_DIR, "attendance.db")


def get_country_code() -> str:
    """Return numeric default country code (defaults to 91)."""
    digits = re.sub(r"\D", "", os.environ.get("DEFAULT_COUNTRY_CODE", "91"))
    return digits or "91"


app = Flask(__name__)
app.config["SECRET_KEY"] = os.environ.get(
    "SECRET_KEY", "dev-change-this-secret-key-in-production"
)
app.config["DB_PATH"] = resolve_db_path()
app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"


def open_connection(db_path: str | None = None) -> sqlite3.Connection:
    """Open a SQLite connection with Row factory and foreign keys enabled."""
    target = db_path or app.config["DB_PATH"]
    parent = os.path.dirname(os.path.abspath(target))
    if parent:
        os.makedirs(parent, exist_ok=True)
    conn = sqlite3.connect(target)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def get_db() -> sqlite3.Connection:
    """Return per-request database connection, initializing if needed."""
    if "db" not in g:
        db_path = app.config["DB_PATH"]
        needs_init = not os.path.exists(db_path)
        g.db = open_connection(db_path)
        if needs_init:
            _init_schema_and_seed(g.db)
    return g.db


@app.teardown_appcontext
def close_db(_exc: BaseException | None) -> None:
    """Close database connection at the end of request context."""
    db = g.pop("db", None)
    if db is not None:
        db.close()


def _ensure_columns(
    conn: sqlite3.Connection, table: str, column_defs: dict[str, str]
) -> None:
    """Add any missing columns to an existing SQLite table."""
    existing = {
        row["name"]
        for row in conn.execute(f"PRAGMA table_info({table})").fetchall()
    }
    for col_name, col_sql in column_defs.items():
        if col_name not in existing:
            conn.execute(f"ALTER TABLE {table} ADD COLUMN {col_name} {col_sql}")


def _init_schema_and_seed(conn: sqlite3.Connection) -> None:
    """Create tables, migrate missing columns, seed faculty & sample students."""
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS students(
            id INTEGER PRIMARY KEY,
            roll_no TEXT UNIQUE NOT NULL,
            name TEXT NOT NULL,
            email TEXT,
            mobile TEXT,
            department TEXT NOT NULL,
            year TEXT NOT NULL,
            section TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS users(
            id INTEGER PRIMARY KEY,
            username TEXT UNIQUE NOT NULL COLLATE NOCASE,
            password_hash TEXT NOT NULL,
            role TEXT NOT NULL DEFAULT 'faculty' CHECK(role IN ('faculty','student')),
            student_id INTEGER REFERENCES students(id) ON DELETE CASCADE
        );
        CREATE TABLE IF NOT EXISTS attendance(
            id INTEGER PRIMARY KEY,
            student_id INTEGER NOT NULL REFERENCES students(id) ON DELETE CASCADE,
            date TEXT NOT NULL,
            status TEXT NOT NULL CHECK(status IN ('Present','Absent')),
            UNIQUE(student_id, date)
        );
        CREATE TABLE IF NOT EXISTS hods(
            id INTEGER PRIMARY KEY,
            department TEXT UNIQUE NOT NULL,
            name TEXT NOT NULL,
            whatsapp TEXT NOT NULL
        );
        """
    )

    # Migrations for older databases
    _ensure_columns(
        conn,
        "students",
        {
            "email": "TEXT",
            "mobile": "TEXT",
            "department": "TEXT NOT NULL DEFAULT 'CSE-CORE'",
            "year": "TEXT NOT NULL DEFAULT '1'",
            "section": "TEXT NOT NULL DEFAULT 'A'",
        },
    )
    _ensure_columns(
        conn,
        "users",
        {
            "role": "TEXT NOT NULL DEFAULT 'faculty'",
            "student_id": "INTEGER REFERENCES students(id) ON DELETE CASCADE",
        },
    )
    _ensure_columns(
        conn,
        "attendance",
        {"status": "TEXT NOT NULL DEFAULT 'Present'"},
    )
    _ensure_columns(
        conn,
        "hods",
        {
            "department": "TEXT NOT NULL DEFAULT ''",
            "name": "TEXT NOT NULL DEFAULT ''",
            "whatsapp": "TEXT NOT NULL DEFAULT ''",
        },
    )

    # Seed default faculty account if not already present
    admin_user = os.environ.get("ADMIN_USER", "admin").strip() or "admin"
    admin_password = os.environ.get("ADMIN_PASSWORD", "admin123")
    existing_admin = conn.execute(
        "SELECT id FROM users WHERE LOWER(username) = LOWER(?)", (admin_user,)
    ).fetchone()
    if existing_admin is None:
        conn.execute(
            "INSERT INTO users (username, password_hash, role, student_id) VALUES (?, ?, 'faculty', NULL)",
            (admin_user, generate_password_hash(admin_password)),
        )

    # Seed sample students in CSE-CORE and ECE when the table is empty
    student_count = conn.execute("SELECT COUNT(*) FROM students").fetchone()[0]
    if student_count == 0:
        sample_students = [
            ("21CS001", "Aarav Sharma", "aarav.sharma@college.edu", "9876543210", "CSE-CORE", "3", "A"),
            ("21CS002", "Kiran Kumar", "kiran.kumar@college.edu", "9876543211", "CSE-CORE", "3", "A"),
            ("21CS003", "Meena Reddy", "", "", "CSE-CORE", "3", "A"),
            ("21CS004", "Divya Nair", "divya.nair@college.edu", "9876543213", "CSE-CORE", "3", "A"),
            ("22EC001", "Rohan Verma", "rohan.verma@college.edu", "9876501234", "ECE", "2", "A"),
            ("22EC002", "Sneha Iyer", "sneha.iyer@college.edu", "9876501235", "ECE", "2", "A"),
        ]
        conn.executemany(
            """
            INSERT INTO students (roll_no, name, email, mobile, department, year, section)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            sample_students,
        )

    # Ensure every student has a corresponding student login
    students_without_login = conn.execute(
        """
        SELECT s.id, s.roll_no
        FROM students s
        LEFT JOIN users u ON u.student_id = s.id
        WHERE u.id IS NULL
        """
    ).fetchall()
    for stu in students_without_login:
        conflict = conn.execute(
            "SELECT id FROM users WHERE LOWER(username) = LOWER(?)", (stu["roll_no"],)
        ).fetchone()
        if conflict is None:
            conn.execute(
                """
                INSERT INTO users (username, password_hash, role, student_id)
                VALUES (?, ?, 'student', ?)
                """,
                (stu["roll_no"], generate_password_hash(stu["roll_no"]), stu["id"]),
            )

    conn.commit()


def init_db(db_path: str | None = None) -> None:
    """Initialize database schema and seed initial data."""
    conn = open_connection(db_path)
    try:
        _init_schema_and_seed(conn)
    finally:
        conn.close()


# Run initialization on import as required
init_db()


# ---------------------------------------------------------------------------
# Validation & Formatting Helpers
# ---------------------------------------------------------------------------

def today_iso() -> str:
    """Return today's local date in YYYY-MM-DD format."""
    return datetime.date.today().isoformat()


def parse_iso_date(value: str | None) -> tuple[datetime.date | None, str | None]:
    """Validate YYYY-MM-DD date string."""
    raw = (value or "").strip()
    if not raw:
        return None, "Please choose a date."
    try:
        return datetime.date.fromisoformat(raw), None
    except ValueError:
        return None, "Invalid date format. Please pick a valid date (YYYY-MM-DD)."


def parse_month(value: str | None) -> tuple[str | None, str | None]:
    """Validate optional YYYY-MM month filter."""
    raw = (value or "").strip()
    if not raw:
        return "", None
    if not re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", raw):
        return None, "Invalid month format. Use YYYY-MM (for example 2026-12)."
    return raw, None


def validate_class_filters(
    department: str,
    year: str,
    section: str,
    require_all: bool = False,
) -> list[str]:
    """Validate department, year, and section against fixed constants."""
    errors: list[str] = []
    if require_all:
        if not department:
            errors.append("Please select a department.")
        if not year:
            errors.append("Please select a year.")
        if not section:
            errors.append("Please select a section.")

    if department and department not in DEPARTMENTS:
        errors.append(
            f"Unknown department '{department}'. Choose one of: {', '.join(DEPARTMENTS)}."
        )
    if year and year not in YEARS:
        errors.append(f"Invalid year '{year}'. Choose Year 1, 2, 3, or 4.")
    if section and section not in SECTIONS:
        errors.append(
            f"Invalid section '{section}'. Choose one of: {', '.join(SECTIONS)}."
        )
    return errors


def normalize_phone(
    raw: str | None, *, required: bool = False
) -> tuple[str | None, str | None]:
    """Validate and normalize phone/WhatsApp number to digits with country code."""
    text = (raw or "").strip()
    if not text:
        if required:
            return None, "Please enter a WhatsApp number (10 digits or with country code)."
        return None, None

    cleaned = re.sub(r"[\s\-().]+", "", text)
    if cleaned.startswith("+"):
        cleaned = cleaned[1:]

    if not cleaned.isdigit():
        return (
            None,
            "Phone number may contain only digits, spaces, dashes, or a leading +.",
        )

    if len(cleaned) == 10:
        cleaned = get_country_code() + cleaned

    if not (10 <= len(cleaned) <= 15):
        return (
            None,
            "Phone number must be 10 digits (for default country code) or 11–15 digits with country code.",
        )
    return cleaned, None


def format_mobile_display(raw: str | None) -> str:
    """Format stored mobile number for HOD WhatsApp message display."""
    text = (raw or "").strip()
    if not text:
        return "mobile not added"
    digits = re.sub(r"\D", "", text)
    if not digits:
        return "mobile not added"
    if len(digits) == 10:
        digits = get_country_code() + digits
    return f"+{digits}"


def validate_student_form(
    form: dict[str, str],
) -> tuple[dict[str, str | None], list[str]]:
    """Validate student registration/edit form fields."""
    roll_no = form.get("roll_no", "").strip()
    name = form.get("name", "").strip()
    email = form.get("email", "").strip()
    mobile_raw = form.get("mobile", "").strip()
    department = form.get("department", "").strip()
    year = form.get("year", "").strip()
    section = form.get("section", "").strip()

    errors: list[str] = []
    if not roll_no:
        errors.append("Roll number is required (students also use it to sign in).")
    elif not re.fullmatch(r"[A-Za-z0-9\-_/]{2,30}", roll_no):
        errors.append(
            "Roll number must be 2–30 characters using letters, numbers, '-', '_', or '/'."
        )

    if not name:
        errors.append("Student full name is required.")

    if email and not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email):
        errors.append("Email address looks invalid. Fix it or leave email blank.")

    mobile_norm, mobile_err = normalize_phone(mobile_raw, required=False)
    if mobile_err:
        errors.append(mobile_err)

    errors.extend(
        validate_class_filters(department, year, section, require_all=True)
    )

    cleaned = {
        "roll_no": roll_no,
        "name": name,
        "email": email or None,
        "mobile": mobile_norm,
        "department": department,
        "year": year,
        "section": section,
    }
    return cleaned, errors


# ---------------------------------------------------------------------------
# Auth & Context Setup
# ---------------------------------------------------------------------------

def get_current_user() -> sqlite3.Row | None:
    """Load the logged-in user row from the database."""
    if hasattr(g, "current_user"):
        return g.current_user
    user_id = session.get("user_id")
    if not user_id:
        g.current_user = None
        return None
    user = get_db().execute(
        "SELECT id, username, role, student_id FROM users WHERE id = ?",
        (user_id,),
    ).fetchone()
    if user is None:
        session.clear()
    g.current_user = user
    return user


def login_required(view):
    """Require any authenticated user."""
    @wraps(view)
    def wrapped(*args, **kwargs):
        user = get_current_user()
        if user is None:
            flash("Please sign in to access that page.", "warning")
            next_target = request.full_path if request.query_string else request.path
            return redirect(url_for("login", next=next_target))
        return view(*args, **kwargs)

    return wrapped


def faculty_required(view):
    """Require a faculty user; redirect students to /me."""
    @wraps(view)
    def wrapped(*args, **kwargs):
        user = get_current_user()
        if user is None:
            flash("Please sign in to access that page.", "warning")
            next_target = request.full_path if request.query_string else request.path
            return redirect(url_for("login", next=next_target))
        if user["role"] != "faculty":
            flash(
                "That page is for faculty only. You were redirected to your attendance summary.",
                "info",
            )
            return redirect(url_for("me"))
        return view(*args, **kwargs)

    return wrapped


@app.context_processor
def inject_globals() -> dict[str, object]:
    """Provide fixed academic constants and auth state to all templates."""
    return {
        "DEPARTMENTS": DEPARTMENTS,
        "YEARS": YEARS,
        "SECTIONS": SECTIONS,
        "current_user": get_current_user(),
        "today_str": today_iso(),
    }


@app.template_filter("urlencode_val")
def urlencode_val_filter(value: str) -> str:
    """Percent-encode a string safely for URLs and WhatsApp links."""
    return quote(str(value), safe="")


# ---------------------------------------------------------------------------
# Auth Routes
# ---------------------------------------------------------------------------

def _safe_next_url(raw_next: str | None) -> str | None:
    """Allow only local relative paths for post-login redirect."""
    if not raw_next:
        return None
    candidate = raw_next.strip()
    if candidate.startswith("/") and not candidate.startswith("//"):
        return candidate
    return None


@app.route("/login", methods=["GET", "POST"])
def login():
    """Single sign-in page with Faculty | Student switch."""
    user = get_current_user()
    if user is not None:
        return redirect(url_for("dashboard" if user["role"] == "faculty" else "me"))

    selected_role = request.values.get("login_role", "faculty")
    if selected_role not in ("faculty", "student"):
        selected_role = "faculty"
    entered_username = ""
    next_url = _safe_next_url(request.values.get("next"))

    if request.method == "POST":
        selected_role = request.form.get("login_role", "faculty").strip()
        entered_username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        if selected_role not in ("faculty", "student"):
            flash("Please choose either Faculty or Student sign-in.", "danger")
            return (
                render_template(
                    "login.html",
                    selected_role="faculty",
                    entered_username=entered_username,
                    next_url=next_url or "",
                ),
                400,
            )

        if not entered_username or not password:
            flash(
                "Enter both your username (or roll number) and password to sign in.",
                "danger",
            )
            return (
                render_template(
                    "login.html",
                    selected_role=selected_role,
                    entered_username=entered_username,
                    next_url=next_url or "",
                ),
                400,
            )

        db = get_db()
        account = db.execute(
            "SELECT id, username, password_hash, role, student_id FROM users WHERE LOWER(username) = LOWER(?)",
            (entered_username,),
        ).fetchone()

        if account is None or not check_password_hash(account["password_hash"], password):
            flash(
                "Invalid username or password. Students: your initial password is your roll number.",
                "danger",
            )
            return (
                render_template(
                    "login.html",
                    selected_role=selected_role,
                    entered_username=entered_username,
                    next_url=next_url or "",
                ),
                401,
            )

        if account["role"] != selected_role:
            correct_tab = "Faculty" if account["role"] == "faculty" else "Student"
            flash(
                f"This account belongs to a {correct_tab}. Switch the login toggle to '{correct_tab}' and try again.",
                "danger",
            )
            return (
                render_template(
                    "login.html",
                    selected_role=account["role"],
                    entered_username=entered_username,
                    next_url=next_url or "",
                ),
                403,
            )

        session.clear()
        session["user_id"] = account["id"]
        session["username"] = account["username"]
        session["role"] = account["role"]
        session["student_id"] = account["student_id"]
        flash(f"Signed in as {account['username']}.", "success")
        if account["role"] == "faculty" and next_url:
            return redirect(next_url)
        return redirect(url_for("dashboard" if account["role"] == "faculty" else "me"))

    return render_template(
        "login.html",
        selected_role=selected_role,
        entered_username=entered_username,
        next_url=next_url or "",
    )


@app.route("/logout", methods=["GET", "POST"])
def logout():
    """Sign out and return to login screen."""
    session.clear()
    flash("You have been signed out.", "info")
    return redirect(url_for("login"))


@app.route("/password", methods=["GET", "POST"])
@login_required
def change_password():
    """Allow faculty and students to change their own password."""
    user = get_current_user()
    assert user is not None

    if request.method == "POST":
        current_pw = request.form.get("current_password", "")
        new_pw = request.form.get("new_password", "")
        confirm_pw = request.form.get("confirm_password", "")

        db = get_db()
        row = db.execute(
            "SELECT password_hash FROM users WHERE id = ?", (user["id"],)
        ).fetchone()

        if row is None or not check_password_hash(row["password_hash"], current_pw):
            flash(
                "Your current password did not match. Re-enter it and try again.",
                "danger",
            )
            return render_template("password.html"), 400

        if len(new_pw) < 4:
            flash("New password must be at least 4 characters long.", "danger")
            return render_template("password.html"), 400

        if new_pw != confirm_pw:
            flash(
                "New password and confirmation do not match. Type both fields identically.",
                "danger",
            )
            return render_template("password.html"), 400

        db.execute(
            "UPDATE users SET password_hash = ? WHERE id = ?",
            (generate_password_hash(new_pw), user["id"]),
        )
        db.commit()
        flash("Password updated successfully.", "success")
        return redirect(url_for("dashboard" if user["role"] == "faculty" else "me"))

    return render_template("password.html")


# ---------------------------------------------------------------------------
# Student Self-Service Route
# ---------------------------------------------------------------------------

def _build_student_detail_context(
    student_id: int, month: str, *, is_self_view: bool
) -> tuple[dict[str, object] | None, list[str]]:
    """Query student profile, attendance totals, and dated history."""
    db = get_db()
    student = db.execute(
        "SELECT * FROM students WHERE id = ?", (student_id,)
    ).fetchone()
    if student is None:
        return None, ["Student record was not found."]

    parsed_month, month_err = parse_month(month)
    errors: list[str] = []
    if month_err:
        errors.append(month_err)
        parsed_month = ""

    params: list[object] = [student_id]
    month_clause = ""
    if parsed_month:
        month_clause = " AND substr(date, 1, 7) = ?"
        params.append(parsed_month)

    records = db.execute(
        f"""
        SELECT date, status
        FROM attendance
        WHERE student_id = ? {month_clause}
        ORDER BY date DESC
        """,
        params,
    ).fetchall()

    present_count = sum(1 for r in records if r["status"] == "Present")
    absent_count = sum(1 for r in records if r["status"] == "Absent")
    total_count = len(records)
    percentage = (
        round((present_count / total_count) * 100.0, 1) if total_count > 0 else None
    )

    available_months = [
        r["m"]
        for r in db.execute(
            """
            SELECT DISTINCT substr(date, 1, 7) AS m
            FROM attendance
            WHERE student_id = ?
            ORDER BY m DESC
            """,
            (student_id,),
        ).fetchall()
    ]

    return (
        {
            "student": student,
            "records": records,
            "present_count": present_count,
            "absent_count": absent_count,
            "total_count": total_count,
            "percentage": percentage,
            "below_75": percentage is not None and percentage < 75.0,
            "month": parsed_month or "",
            "available_months": available_months,
            "is_self_view": is_self_view,
        },
        errors,
    )


@app.route("/me")
@login_required
def me():
    """Student's own attendance page (student_id strictly from session)."""
    user = get_current_user()
    assert user is not None
    if user["role"] == "faculty":
        return redirect(url_for("dashboard"))

    student_id = session.get("student_id") or user["student_id"]
    if not student_id:
        session.clear()
        flash("No student profile is linked to this login. Contact faculty.", "danger")
        return redirect(url_for("login"))

    month = request.args.get("month", "").strip()
    ctx, errors = _build_student_detail_context(
        int(student_id), month, is_self_view=True
    )
    for err in errors:
        flash(err, "warning")
    if ctx is None:
        session.clear()
        flash("Your student record could not be found.", "danger")
        return redirect(url_for("login"))

    return render_template("student_detail.html", **ctx)


# ---------------------------------------------------------------------------
# Department Chart Aggregation Helper
# ---------------------------------------------------------------------------

def _build_chart_series(
    db: sqlite3.Connection,
    label: str,
    *,
    year: str = "",
    section: str = "",
    month: str = "",
    exact_date: str = "",
) -> dict[str, object]:
    """Return Present, Absent, and Attendance % arrays ordered by DEPARTMENTS."""
    join_clauses: list[str] = []
    join_params: list[object] = []
    if exact_date:
        join_clauses.append("a.date = ?")
        join_params.append(exact_date)
    elif month:
        join_clauses.append("substr(a.date, 1, 7) = ?")
        join_params.append(month)
    join_sql = (" AND " + " AND ".join(join_clauses)) if join_clauses else ""

    student_clauses: list[str] = []
    student_params: list[object] = []
    if year and year in YEARS:
        student_clauses.append("s.year = ?")
        student_params.append(year)
    if section and section in SECTIONS:
        student_clauses.append("s.section = ?")
        student_params.append(section)
    where_sql = f"WHERE {' AND '.join(student_clauses)}" if student_clauses else ""

    rows = db.execute(
        f"""
        SELECT
            s.department,
            COUNT(DISTINCT s.id) AS total_students,
            COALESCE(SUM(CASE WHEN a.status = 'Present' THEN 1 ELSE 0 END), 0) AS present_count,
            COALESCE(SUM(CASE WHEN a.status = 'Absent' THEN 1 ELSE 0 END), 0) AS absent_count
        FROM students s
        LEFT JOIN attendance a ON a.student_id = s.id {join_sql}
        {where_sql}
        GROUP BY s.department
        """,
        join_params + student_params,
    ).fetchall()

    by_dept = {r["department"]: r for r in rows}
    present_list: list[int] = []
    absent_list: list[int] = []
    pct_list: list[float] = []
    has_records_list: list[bool] = []
    students_list: list[int] = []

    for dept in DEPARTMENTS:
        row = by_dept.get(dept)
        p = int(row["present_count"]) if row else 0
        a = int(row["absent_count"]) if row else 0
        total_stu = int(row["total_students"]) if row else 0
        marked = p + a
        present_list.append(p)
        absent_list.append(a)
        students_list.append(total_stu)
        has_records_list.append(marked > 0)
        pct_list.append(round((p / marked) * 100.0, 1) if marked > 0 else 0.0)

    return {
        "label": label,
        "present": present_list,
        "absent": absent_list,
        "pct": pct_list,
        "has_records": has_records_list,
        "students": students_list,
        "total_marks": sum(present_list) + sum(absent_list),
    }


def build_department_chart_payload(
    db: sqlite3.Connection,
    *,
    primary_label: str,
    primary_date: str = "",
    primary_month: str = "",
    secondary_label: str = "",
    secondary_month: str = "",
    year: str = "",
    section: str = "",
) -> dict[str, object]:
    """Build department-wise Present/Absent chart payload for templates."""
    primary = _build_chart_series(
        db,
        primary_label,
        year=year,
        section=section,
        month=primary_month,
        exact_date=primary_date,
    )
    secondary = (
        _build_chart_series(
            db,
            secondary_label,
            year=year,
            section=section,
            month=secondary_month,
        )
        if secondary_label
        else None
    )
    default_view = (
        "secondary"
        if secondary is not None
        and primary["total_marks"] == 0
        and secondary["total_marks"] > 0
        else "primary"
    )
    return {
        "labels": list(DEPARTMENTS),
        "primary": primary,
        "secondary": secondary,
        "default_view": default_view,
    }


# ---------------------------------------------------------------------------
# Faculty Dashboard
# ---------------------------------------------------------------------------

@app.route("/")
@faculty_required
def dashboard():
    """Faculty attendance entries dashboard."""
    db = get_db()
    today = today_iso()

    total_students = db.execute("SELECT COUNT(*) FROM students").fetchone()[0]

    today_counts = db.execute(
        """
        SELECT
            COALESCE(SUM(CASE WHEN status = 'Present' THEN 1 ELSE 0 END), 0) AS present_today,
            COALESCE(SUM(CASE WHEN status = 'Absent' THEN 1 ELSE 0 END), 0) AS absent_today
        FROM attendance
        WHERE date = ?
        """,
        (today,),
    ).fetchone()

    overall_counts = db.execute(
        """
        SELECT
            COALESCE(SUM(CASE WHEN status = 'Present' THEN 1 ELSE 0 END), 0) AS total_present,
            COUNT(*) AS total_marked
        FROM attendance
        """
    ).fetchone()
    total_marked = overall_counts["total_marked"]
    overall_pct = (
        round((overall_counts["total_present"] / total_marked) * 100.0, 1)
        if total_marked > 0
        else None
    )

    recent_entries = db.execute(
        """
        SELECT
            a.date,
            s.department,
            s.year,
            s.section,
            SUM(CASE WHEN a.status = 'Present' THEN 1 ELSE 0 END) AS present_count,
            SUM(CASE WHEN a.status = 'Absent' THEN 1 ELSE 0 END) AS absent_count,
            (
                SELECT COUNT(*)
                FROM students s2
                WHERE s2.department = s.department
                  AND s2.year = s.year
                  AND s2.section = s.section
            ) AS class_total
        FROM attendance a
        JOIN students s ON s.id = a.student_id
        GROUP BY a.date, s.department, s.year, s.section
        ORDER BY a.date DESC, s.department, s.year, s.section
        LIMIT 12
        """
    ).fetchall()

    absent_today_list = db.execute(
        """
        SELECT s.id, s.roll_no, s.name, s.department, s.year, s.section, s.mobile
        FROM attendance a
        JOIN students s ON s.id = a.student_id
        WHERE a.date = ? AND a.status = 'Absent'
        ORDER BY s.department, s.year, s.section, s.roll_no
        """,
        (today,),
    ).fetchall()

    below_75_students = db.execute(
        """
        SELECT
            s.id,
            s.roll_no,
            s.name,
            s.department,
            s.year,
            s.section,
            s.mobile,
            SUM(CASE WHEN a.status = 'Present' THEN 1 ELSE 0 END) AS present_count,
            COUNT(a.id) AS total_count,
            ROUND(100.0 * SUM(CASE WHEN a.status = 'Present' THEN 1 ELSE 0 END) / COUNT(a.id), 1) AS pct
        FROM students s
        JOIN attendance a ON a.student_id = s.id
        GROUP BY s.id
        HAVING pct < 75.0
        ORDER BY pct ASC, s.roll_no ASC
        """
    ).fetchall()

    chart_data = build_department_chart_payload(
        db,
        primary_label=f"Today ({today})",
        primary_date=today,
        secondary_label="Overall (All Dates)",
    )

    return render_template(
        "dashboard.html",
        total_students=total_students,
        present_today=today_counts["present_today"],
        absent_today=today_counts["absent_today"],
        overall_pct=overall_pct,
        total_marked=total_marked,
        recent_entries=recent_entries,
        absent_today_list=absent_today_list,
        below_75_students=below_75_students,
        chart_data=chart_data,
    )


# ---------------------------------------------------------------------------
# Student Management (Faculty)
# ---------------------------------------------------------------------------

@app.route("/students")
@faculty_required
def students_list():
    """Search and filter registered students."""
    q = request.args.get("q", "").strip()
    department = request.args.get("department", "").strip()
    year = request.args.get("year", "").strip()
    section = request.args.get("section", "").strip()

    for err in validate_class_filters(department, year, section, require_all=False):
        flash(err, "warning")
        if department not in DEPARTMENTS:
            department = ""
        if year not in YEARS:
            year = ""
        if section not in SECTIONS:
            section = ""

    clauses: list[str] = []
    params: list[object] = []

    if q:
        like = f"%{q}%"
        clauses.append(
            "(s.roll_no LIKE ? OR s.name LIKE ? OR COALESCE(s.mobile, '') LIKE ? OR COALESCE(s.email, '') LIKE ?)"
        )
        params.extend([like, like, like, like])
    if department:
        clauses.append("s.department = ?")
        params.append(department)
    if year:
        clauses.append("s.year = ?")
        params.append(year)
    if section:
        clauses.append("s.section = ?")
        params.append(section)

    where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    db = get_db()
    rows = db.execute(
        f"""
        SELECT
            s.*,
            SUM(CASE WHEN a.status = 'Present' THEN 1 ELSE 0 END) AS present_count,
            COUNT(a.id) AS total_count
        FROM students s
        LEFT JOIN attendance a ON a.student_id = s.id
        {where_sql}
        GROUP BY s.id
        ORDER BY s.department, s.year, s.section, s.roll_no
        """,
        params,
    ).fetchall()

    return render_template(
        "students.html",
        students=rows,
        q=q,
        department=department,
        year=year,
        section=section,
    )


@app.route("/students/new", methods=["GET", "POST"])
@faculty_required
def new_student():
    """Register a new student and auto-create their login."""
    form_data = {
        "roll_no": "",
        "name": "",
        "mobile": "",
        "email": "",
        "department": request.args.get("department", ""),
        "year": request.args.get("year", ""),
        "section": request.args.get("section", ""),
    }

    if request.method == "POST":
        form_data = {
            "roll_no": request.form.get("roll_no", "").strip(),
            "name": request.form.get("name", "").strip(),
            "mobile": request.form.get("mobile", "").strip(),
            "email": request.form.get("email", "").strip(),
            "department": request.form.get("department", "").strip(),
            "year": request.form.get("year", "").strip(),
            "section": request.form.get("section", "").strip(),
        }
        cleaned, errors = validate_student_form(form_data)
        db = get_db()

        if not errors:
            dup_student = db.execute(
                "SELECT id FROM students WHERE LOWER(roll_no) = LOWER(?)",
                (cleaned["roll_no"],),
            ).fetchone()
            dup_user = db.execute(
                "SELECT id FROM users WHERE LOWER(username) = LOWER(?)",
                (cleaned["roll_no"],),
            ).fetchone()
            if dup_student is not None or dup_user is not None:
                errors.append(
                    f"Roll number '{cleaned['roll_no']}' is already registered. Use a unique roll number."
                )

        if errors:
            for err in errors:
                flash(err, "danger")
            return (
                render_template(
                    "student_form.html",
                    mode="create",
                    student=form_data,
                ),
                400,
            )

        cur = db.execute(
            """
            INSERT INTO students (roll_no, name, email, mobile, department, year, section)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                cleaned["roll_no"],
                cleaned["name"],
                cleaned["email"],
                cleaned["mobile"],
                cleaned["department"],
                cleaned["year"],
                cleaned["section"],
            ),
        )
        new_id = cur.lastrowid
        roll_no = str(cleaned["roll_no"])
        db.execute(
            """
            INSERT INTO users (username, password_hash, role, student_id)
            VALUES (?, ?, 'student', ?)
            """,
            (roll_no, generate_password_hash(roll_no), new_id),
        )
        db.commit()
        flash(
            f"Registered {cleaned['name']} ({roll_no}). Student login created with password '{roll_no}'.",
            "success",
        )
        return redirect(url_for("student_detail", student_id=new_id))

    return render_template("student_form.html", mode="create", student=form_data)


@app.route("/students/<int:student_id>")
@faculty_required
def student_detail(student_id: int):
    """View individual student profile and attendance history (faculty)."""
    month = request.args.get("month", "").strip()
    ctx, errors = _build_student_detail_context(
        student_id, month, is_self_view=False
    )
    if ctx is None:
        flash("Student not found.", "danger")
        return redirect(url_for("students_list"))
    for err in errors:
        flash(err, "warning")
    return render_template("student_detail.html", **ctx)


@app.route("/students/<int:student_id>/edit", methods=["GET", "POST"])
@faculty_required
def edit_student(student_id: int):
    """Edit student details and optionally set or reset student password."""
    db = get_db()
    existing = db.execute(
        "SELECT * FROM students WHERE id = ?", (student_id,)
    ).fetchone()
    if existing is None:
        flash("Student not found.", "danger")
        return redirect(url_for("students_list"))

    if request.method == "POST":
        form_data = {
            "id": student_id,
            "roll_no": request.form.get("roll_no", "").strip(),
            "name": request.form.get("name", "").strip(),
            "mobile": request.form.get("mobile", "").strip(),
            "email": request.form.get("email", "").strip(),
            "department": request.form.get("department", "").strip(),
            "year": request.form.get("year", "").strip(),
            "section": request.form.get("section", "").strip(),
        }
        new_pw = request.form.get("new_password", "")
        reset_pw = request.form.get("reset_password") == "1"

        cleaned, errors = validate_student_form(form_data)

        if not errors:
            dup_student = db.execute(
                "SELECT id FROM students WHERE LOWER(roll_no) = LOWER(?) AND id != ?",
                (cleaned["roll_no"], student_id),
            ).fetchone()
            dup_user = db.execute(
                "SELECT id FROM users WHERE LOWER(username) = LOWER(?) AND (student_id IS NULL OR student_id != ?)",
                (cleaned["roll_no"], student_id),
            ).fetchone()
            if dup_student is not None or dup_user is not None:
                errors.append(
                    f"Another record already uses roll number '{cleaned['roll_no']}'."
                )

        if new_pw and len(new_pw) < 4:
            errors.append("Custom student password must be at least 4 characters long.")

        if errors:
            for err in errors:
                flash(err, "danger")
            return (
                render_template(
                    "student_form.html",
                    mode="edit",
                    student=form_data,
                ),
                400,
            )

        roll_no = str(cleaned["roll_no"])
        db.execute(
            """
            UPDATE students
            SET roll_no = ?, name = ?, email = ?, mobile = ?, department = ?, year = ?, section = ?
            WHERE id = ?
            """,
            (
                roll_no,
                cleaned["name"],
                cleaned["email"],
                cleaned["mobile"],
                cleaned["department"],
                cleaned["year"],
                cleaned["section"],
                student_id,
            ),
        )

        # Ensure linked student login exists and stays synced
        user_row = db.execute(
            "SELECT id FROM users WHERE student_id = ?", (student_id,)
        ).fetchone()
        if user_row is None:
            pw_to_set = new_pw if new_pw else roll_no
            db.execute(
                "INSERT INTO users (username, password_hash, role, student_id) VALUES (?, ?, 'student', ?)",
                (roll_no, generate_password_hash(pw_to_set), student_id),
            )
        else:
            db.execute(
                "UPDATE users SET username = ? WHERE id = ?",
                (roll_no, user_row["id"]),
            )
            if new_pw:
                db.execute(
                    "UPDATE users SET password_hash = ? WHERE id = ?",
                    (generate_password_hash(new_pw), user_row["id"]),
                )
            elif reset_pw:
                db.execute(
                    "UPDATE users SET password_hash = ? WHERE id = ?",
                    (generate_password_hash(roll_no), user_row["id"]),
                )

        db.commit()
        if new_pw:
            flash("Student details and custom password updated.", "success")
        elif reset_pw:
            flash(f"Student details updated and password reset to '{roll_no}'.", "success")
        else:
            flash("Student details updated.", "success")
        return redirect(url_for("student_detail", student_id=student_id))

    return render_template("student_form.html", mode="edit", student=existing)


@app.route("/students/<int:student_id>/delete", methods=["POST"])
@faculty_required
def delete_student(student_id: int):
    """Delete a student along with cascaded login and attendance records."""
    db = get_db()
    student = db.execute(
        "SELECT id, roll_no, name FROM students WHERE id = ?", (student_id,)
    ).fetchone()
    if student is None:
        flash("Student was already removed or not found.", "warning")
        return redirect(url_for("students_list"))

    db.execute("DELETE FROM students WHERE id = ?", (student_id,))
    db.commit()
    flash(f"Deleted student {student['name']} ({student['roll_no']}).", "info")
    return redirect(url_for("students_list"))


# ---------------------------------------------------------------------------
# Attendance Entry (Faculty)
# ---------------------------------------------------------------------------

def _load_attendance_roster(
    department: str, year: str, section: str, date_str: str
) -> list[sqlite3.Row]:
    """Load students in the class along with existing status on date_str."""
    return get_db().execute(
        """
        SELECT
            s.id,
            s.roll_no,
            s.name,
            s.mobile,
            a.status AS existing_status
        FROM students s
        LEFT JOIN attendance a
            ON a.student_id = s.id AND a.date = ?
        WHERE s.department = ? AND s.year = ? AND s.section = ?
        ORDER BY s.roll_no ASC
        """,
        (date_str, department, year, section),
    ).fetchall()


@app.route("/attendance", methods=["GET", "POST"])
@faculty_required
def attendance_entry():
    """Load a class for a date and record/update Present or Absent."""
    if request.method == "POST":
        department = request.form.get("department", "").strip()
        year = request.form.get("year", "").strip()
        section = request.form.get("section", "").strip()
        date_str = request.form.get("date", "").strip()
    else:
        department = request.args.get("department", "").strip()
        year = request.args.get("year", "").strip()
        section = request.args.get("section", "").strip()
        date_str = request.args.get("date", today_iso()).strip()

    class_selected = bool(department or year or section)
    roster: list[sqlite3.Row] = []

    if request.method == "POST":
        errors = validate_class_filters(department, year, section, require_all=True)
        parsed_date, date_err = parse_iso_date(date_str)
        if date_err:
            errors.append(date_err)

        if errors:
            for err in errors:
                flash(err, "danger")
            return (
                render_template(
                    "attendance.html",
                    department=department,
                    year=year,
                    section=section,
                    date_str=date_str or today_iso(),
                    roster=[],
                    class_loaded=False,
                ),
                400,
            )

        assert parsed_date is not None
        iso_date = parsed_date.isoformat()
        roster = _load_attendance_roster(department, year, section, iso_date)
        valid_ids = {str(row["id"]): row["id"] for row in roster}

        updates: list[tuple[int, str, str]] = []
        for key, value in request.form.items():
            if not key.startswith("status_"):
                continue
            sid_str = key[len("status_") :]
            if sid_str not in valid_ids:
                flash(
                    "One or more student IDs do not belong to the selected class. Reload the class and try again.",
                    "danger",
                )
                return (
                    render_template(
                        "attendance.html",
                        department=department,
                        year=year,
                        section=section,
                        date_str=iso_date,
                        roster=roster,
                        class_loaded=True,
                    ),
                    400,
                )
            status_val = value.strip()
            if status_val not in VALID_STATUSES:
                flash(
                    f"Invalid attendance status '{status_val}'. Status must be Present or Absent.",
                    "danger",
                )
                return (
                    render_template(
                        "attendance.html",
                        department=department,
                        year=year,
                        section=section,
                        date_str=iso_date,
                        roster=roster,
                        class_loaded=True,
                    ),
                    400,
                )
            updates.append((valid_ids[sid_str], iso_date, status_val))

        if not updates:
            flash(
                "No attendance marks were selected. Mark at least one student Present or Absent before saving.",
                "warning",
            )
            return (
                render_template(
                    "attendance.html",
                    department=department,
                    year=year,
                    section=section,
                    date_str=iso_date,
                    roster=roster,
                    class_loaded=True,
                ),
                400,
            )

        db = get_db()
        db.executemany(
            """
            INSERT INTO attendance (student_id, date, status)
            VALUES (?, ?, ?)
            ON CONFLICT(student_id, date) DO UPDATE SET status = excluded.status
            """,
            updates,
        )
        db.commit()
        present_n = sum(1 for _, _, st in updates if st == "Present")
        absent_n = sum(1 for _, _, st in updates if st == "Absent")
        flash(
            f"Saved attendance for {department} · Year {year} · Section {section} on {iso_date} "
            f"({present_n} Present, {absent_n} Absent).",
            "success",
        )
        return redirect(
            url_for(
                "attendance_entry",
                department=department,
                year=year,
                section=section,
                date=iso_date,
            )
        )

    # GET flow
    class_loaded = False
    if class_selected:
        errors = validate_class_filters(department, year, section, require_all=True)
        parsed_date, date_err = parse_iso_date(date_str)
        if date_err:
            errors.append(date_err)
        if errors:
            for err in errors:
                flash(err, "warning")
        else:
            assert parsed_date is not None
            date_str = parsed_date.isoformat()
            roster = _load_attendance_roster(department, year, section, date_str)
            class_loaded = True

    return render_template(
        "attendance.html",
        department=department,
        year=year,
        section=section,
        date_str=date_str or today_iso(),
        roster=roster,
        class_loaded=class_loaded,
    )


# ---------------------------------------------------------------------------
# Reports & CSV Export (Faculty)
# ---------------------------------------------------------------------------

def _query_report_rows(
    department: str, year: str, section: str, month: str
) -> tuple[list[dict[str, object]], list[sqlite3.Row], list[str]]:
    """Query student-wise and monthly summary rows matching filters."""
    errors = validate_class_filters(department, year, section, require_all=False)
    parsed_month, month_err = parse_month(month)
    if month_err:
        errors.append(month_err)
        parsed_month = ""

    if department and department not in DEPARTMENTS:
        department = ""
    if year and year not in YEARS:
        year = ""
    if section and section not in SECTIONS:
        section = ""

    student_clauses: list[str] = []
    student_params: list[object] = []
    if department:
        student_clauses.append("s.department = ?")
        student_params.append(department)
    if year:
        student_clauses.append("s.year = ?")
        student_params.append(year)
    if section:
        student_clauses.append("s.section = ?")
        student_params.append(section)

    where_sql = f"WHERE {' AND '.join(student_clauses)}" if student_clauses else ""

    join_extra = ""
    join_params: list[object] = []
    if parsed_month:
        join_extra = " AND substr(a.date, 1, 7) = ?"
        join_params.append(parsed_month)

    db = get_db()
    raw_rows = db.execute(
        f"""
        SELECT
            s.id,
            s.roll_no,
            s.name,
            s.department,
            s.year,
            s.section,
            s.mobile,
            s.email,
            COALESCE(SUM(CASE WHEN a.status = 'Present' THEN 1 ELSE 0 END), 0) AS present_count,
            COALESCE(SUM(CASE WHEN a.status = 'Absent' THEN 1 ELSE 0 END), 0) AS absent_count,
            COUNT(a.id) AS total_marked
        FROM students s
        LEFT JOIN attendance a ON a.student_id = s.id {join_extra}
        {where_sql}
        GROUP BY s.id
        ORDER BY s.department, s.year, s.section, s.roll_no
        """,
        join_params + student_params,
    ).fetchall()

    report_rows: list[dict[str, object]] = []
    for r in raw_rows:
        total = int(r["total_marked"])
        present = int(r["present_count"])
        absent = int(r["absent_count"])
        pct = round((present / total) * 100.0, 1) if total > 0 else None
        report_rows.append(
            {
                "id": r["id"],
                "roll_no": r["roll_no"],
                "name": r["name"],
                "department": r["department"],
                "year": r["year"],
                "section": r["section"],
                "mobile": r["mobile"] or "",
                "email": r["email"] or "",
                "present_count": present,
                "absent_count": absent,
                "total_marked": total,
                "percentage": pct,
                "below_75": pct is not None and pct < 75.0,
            }
        )

    monthly_clauses = list(student_clauses)
    monthly_params = list(student_params)
    if parsed_month:
        monthly_clauses.append("substr(a.date, 1, 7) = ?")
        monthly_params.append(parsed_month)
    monthly_where = (
        f"WHERE {' AND '.join(monthly_clauses)}" if monthly_clauses else ""
    )
    monthly_summary = db.execute(
        f"""
        SELECT
            substr(a.date, 1, 7) AS month,
            COUNT(DISTINCT a.date) AS days_recorded,
            SUM(CASE WHEN a.status = 'Present' THEN 1 ELSE 0 END) AS present_count,
            SUM(CASE WHEN a.status = 'Absent' THEN 1 ELSE 0 END) AS absent_count,
            COUNT(a.id) AS total_marked,
            ROUND(100.0 * SUM(CASE WHEN a.status = 'Present' THEN 1 ELSE 0 END) / COUNT(a.id), 1) AS pct
        FROM attendance a
        JOIN students s ON s.id = a.student_id
        {monthly_where}
        GROUP BY substr(a.date, 1, 7)
        ORDER BY month DESC
        """,
        monthly_params,
    ).fetchall()

    return report_rows, monthly_summary, errors


@app.route("/reports")
@faculty_required
def reports():
    """Student-wise and monthly attendance reports."""
    department = request.args.get("department", "").strip()
    year = request.args.get("year", "").strip()
    section = request.args.get("section", "").strip()
    month = request.args.get("month", "").strip()

    rows, monthly_summary, errors = _query_report_rows(
        department, year, section, month
    )
    for err in errors:
        flash(err, "warning")

    total_present = sum(int(r["present_count"]) for r in rows)
    total_absent = sum(int(r["absent_count"]) for r in rows)
    total_marked = total_present + total_absent
    overall_pct = (
        round((total_present / total_marked) * 100.0, 1) if total_marked > 0 else None
    )
    below_75_count = sum(1 for r in rows if r["below_75"])
    clean_year = year if year in YEARS else ""
    clean_section = section if section in SECTIONS else ""
    clean_month = month if not errors else ""
    chart_data = build_department_chart_payload(
        get_db(),
        primary_label=clean_month if clean_month else "All Dates",
        primary_month=clean_month,
        year=clean_year,
        section=clean_section,
    )

    return render_template(
        "reports.html",
        rows=rows,
        monthly_summary=monthly_summary,
        department=department if department in DEPARTMENTS else "",
        year=clean_year,
        section=clean_section,
        month=clean_month,
        total_present=total_present,
        total_absent=total_absent,
        total_marked=total_marked,
        overall_pct=overall_pct,
        below_75_count=below_75_count,
        chart_data=chart_data,
    )


@app.route("/reports/export.csv")
@faculty_required
def export_reports_csv():
    """Export filtered attendance report as CSV including mobile numbers."""
    department = request.args.get("department", "").strip()
    year = request.args.get("year", "").strip()
    section = request.args.get("section", "").strip()
    month = request.args.get("month", "").strip()

    errors = validate_class_filters(department, year, section, require_all=False)
    parsed_month, month_err = parse_month(month)
    if month_err:
        errors.append(month_err)
    if errors:
        return Response("; ".join(errors), status=400, mimetype="text/plain")

    rows, _, _ = _query_report_rows(department, year, section, parsed_month or "")
    period_label = parsed_month if parsed_month else "All Dates"

    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(
        [
            "Roll No",
            "Name",
            "Department",
            "Year",
            "Section",
            "Mobile",
            "Email",
            "Period",
            "Present",
            "Absent",
            "Total Marked",
            "Attendance %",
        ]
    )
    for r in rows:
        pct_str = f"{r['percentage']}%" if r["percentage"] is not None else "N/A"
        writer.writerow(
            [
                r["roll_no"],
                r["name"],
                r["department"],
                r["year"],
                r["section"],
                r["mobile"],
                r["email"],
                period_label,
                r["present_count"],
                r["absent_count"],
                r["total_marked"],
                pct_str,
            ]
        )

    filename = f"attendance_report_{parsed_month or 'all'}.csv"
    return Response(
        buf.getvalue(),
        mimetype="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


# ---------------------------------------------------------------------------
# HOD Contacts & Per-Department WhatsApp Reports (Faculty)
# ---------------------------------------------------------------------------

def build_hod_report_for_department(
    db: sqlite3.Connection, department: str, iso_date: str
) -> dict[str, object]:
    """Build exact per-department WhatsApp attendance summary for iso_date."""
    hod = db.execute(
        "SELECT department, name, whatsapp FROM hods WHERE department = ?",
        (department,),
    ).fetchone()

    rows = db.execute(
        """
        SELECT
            s.id,
            s.roll_no,
            s.name,
            s.mobile,
            s.year,
            s.section,
            a.status
        FROM students s
        LEFT JOIN attendance a
            ON a.student_id = s.id AND a.date = ?
        WHERE s.department = ?
        ORDER BY CAST(s.year AS INTEGER), s.section, s.roll_no
        """,
        (iso_date, department),
    ).fetchall()

    # Group by (year, section) preserving order
    classes: dict[tuple[str, str], list[sqlite3.Row]] = {}
    for r in rows:
        classes.setdefault((r["year"], r["section"]), []).append(r)

    lines: list[str] = [
        f"Attendance Report - {department}",
        f"Date: {iso_date}",
        "",
    ]

    dept_total = len(rows)
    dept_present = 0
    dept_absent = 0
    dept_not_marked = 0

    if dept_total == 0:
        lines.append(f"No students registered in {department}.")
    else:
        for (yr, sec), stu_list in classes.items():
            total = len(stu_list)
            present = sum(1 for s in stu_list if s["status"] == "Present")
            absentees = [s for s in stu_list if s["status"] == "Absent"]
            absent = len(absentees)
            not_marked = total - present - absent

            dept_present += present
            dept_absent += absent
            dept_not_marked += not_marked

            if present == 0 and absent == 0:
                lines.append(f"Year {yr} Sec {sec}: not marked yet")
                lines.append("")
                continue

            suffix = f" (not marked: {not_marked})" if not_marked > 0 else ""
            lines.append(
                f"Year {yr} Sec {sec}: Present {present}/{total}, Absent {absent}/{total}{suffix}"
            )
            if absentees:
                lines.append("Absentees:")
                for ab in absentees:
                    lines.append(
                        f"- {ab['roll_no']} {ab['name']} - {format_mobile_display(ab['mobile'])}"
                    )
            lines.append("")

        total_suffix = (
            f" (not marked: {dept_not_marked})" if dept_not_marked > 0 else ""
        )
        lines.append(
            f"Total {department}: Present {dept_present}/{dept_total}, Absent {dept_absent}/{dept_total}{total_suffix}"
        )

    message = "\n".join(lines).strip()
    wa_url = (
        f"https://wa.me/{hod['whatsapp']}?text={quote(message)}"
        if hod is not None
        else None
    )

    return {
        "department": department,
        "hod": hod,
        "dept_total": dept_total,
        "dept_present": dept_present,
        "dept_absent": dept_absent,
        "dept_not_marked": dept_not_marked,
        "message": message,
        "wa_url": wa_url,
    }


@app.route("/hod-report")
@faculty_required
def hod_report():
    """Generate per-department WhatsApp attendance messages for a chosen date."""
    date_str = request.args.get("date", today_iso()).strip()
    parsed_date, date_err = parse_iso_date(date_str)
    if date_err:
        flash(date_err, "warning")
        iso_date = today_iso()
    else:
        assert parsed_date is not None
        iso_date = parsed_date.isoformat()

    db = get_db()
    reports_by_dept = [
        build_hod_report_for_department(db, dept, iso_date)
        for dept in DEPARTMENTS
    ]
    return render_template(
        "hod_report.html",
        date_str=iso_date,
        reports_by_dept=reports_by_dept,
    )


@app.route("/hods", methods=["GET", "POST"])
@faculty_required
def hods():
    """Manage one HOD contact per department (7 departments total)."""
    db = get_db()
    edit_dept = request.args.get("department", "").strip()
    if edit_dept and edit_dept not in DEPARTMENTS:
        edit_dept = ""

    form_data = {"department": edit_dept, "name": "", "whatsapp": ""}
    if edit_dept:
        existing_edit = db.execute(
            "SELECT department, name, whatsapp FROM hods WHERE department = ?",
            (edit_dept,),
        ).fetchone()
        if existing_edit is not None:
            form_data = {
                "department": existing_edit["department"],
                "name": existing_edit["name"],
                "whatsapp": existing_edit["whatsapp"],
            }

    if request.method == "POST":
        department = request.form.get("department", "").strip()
        name = request.form.get("name", "").strip()
        whatsapp_raw = request.form.get("whatsapp", "").strip()
        form_data = {"department": department, "name": name, "whatsapp": whatsapp_raw}

        errors: list[str] = []
        if department not in DEPARTMENTS:
            errors.append(
                f"Please select a valid department ({', '.join(DEPARTMENTS)})."
            )
        if not name:
            errors.append("HOD name is required.")
        whatsapp_norm, wa_err = normalize_phone(whatsapp_raw, required=True)
        if wa_err:
            errors.append(wa_err)

        if errors:
            for err in errors:
                flash(err, "danger")
            hod_rows = _fetch_hod_directory(db)
            return (
                render_template("hods.html", hod_rows=hod_rows, form_data=form_data),
                400,
            )

        db.execute(
            """
            INSERT INTO hods (department, name, whatsapp)
            VALUES (?, ?, ?)
            ON CONFLICT(department) DO UPDATE SET
                name = excluded.name,
                whatsapp = excluded.whatsapp
            """,
            (department, name, whatsapp_norm),
        )
        db.commit()
        flash(f"Saved HOD contact for {department} ({name}).", "success")
        return redirect(url_for("hods"))

    hod_rows = _fetch_hod_directory(db)
    return render_template("hods.html", hod_rows=hod_rows, form_data=form_data)


def _fetch_hod_directory(db: sqlite3.Connection) -> list[dict[str, object]]:
    """Return all 7 departments paired with their saved HOD record if any."""
    existing = {
        row["department"]: row
        for row in db.execute("SELECT department, name, whatsapp FROM hods").fetchall()
    }
    return [{"department": dept, "hod": existing.get(dept)} for dept in DEPARTMENTS]


@app.route("/hods/<dept>/delete", methods=["POST"])
@faculty_required
def delete_hod(dept: str):
    """Remove the HOD contact for a department."""
    if dept not in DEPARTMENTS:
        flash(f"Unknown department '{dept}'.", "danger")
        return redirect(url_for("hods"))

    db = get_db()
    cur = db.execute("DELETE FROM hods WHERE department = ?", (dept,))
    db.commit()
    if cur.rowcount > 0:
        flash(f"Removed HOD contact for {dept}.", "info")
    else:
        flash(f"No HOD was saved for {dept}.", "warning")
    return redirect(url_for("hods"))


@app.route("/outcomes")
@faculty_required
def all_outcomes():
    """Single consolidated URL showing all attendance, report, and HOD outcomes."""
    department = request.args.get("department", "").strip()
    year = request.args.get("year", "").strip()
    section = request.args.get("section", "").strip()
    month = request.args.get("month", "").strip()
    date_str = request.args.get("date", today_iso()).strip()

    parsed_date, date_err = parse_iso_date(date_str)
    if date_err:
        flash(date_err, "warning")
        iso_date = today_iso()
    else:
        assert parsed_date is not None
        iso_date = parsed_date.isoformat()

    report_rows, monthly_summary, errors = _query_report_rows(
        department, year, section, month
    )
    for err in errors:
        flash(err, "warning")

    clean_dept = department if department in DEPARTMENTS else ""
    clean_year = year if year in YEARS else ""
    clean_section = section if section in SECTIONS else ""
    clean_month = month if not errors else ""

    db = get_db()

    # Status on the selected date for each student
    day_status_map = {
        row["student_id"]: row["status"]
        for row in db.execute(
            "SELECT student_id, status FROM attendance WHERE date = ?",
            (iso_date,),
        ).fetchall()
    }
    for r in report_rows:
        r["day_status"] = day_status_map.get(r["id"])

    # Class-by-class breakdown for iso_date
    class_clauses: list[str] = []
    class_params: list[object] = [iso_date]
    if clean_dept:
        class_clauses.append("s.department = ?")
        class_params.append(clean_dept)
    if clean_year:
        class_clauses.append("s.year = ?")
        class_params.append(clean_year)
    if clean_section:
        class_clauses.append("s.section = ?")
        class_params.append(clean_section)
    class_where = f"WHERE {' AND '.join(class_clauses)}" if class_clauses else ""

    class_outcomes = db.execute(
        f"""
        SELECT
            s.department,
            s.year,
            s.section,
            COUNT(s.id) AS total_students,
            COALESCE(SUM(CASE WHEN a.status = 'Present' THEN 1 ELSE 0 END), 0) AS present_count,
            COALESCE(SUM(CASE WHEN a.status = 'Absent' THEN 1 ELSE 0 END), 0) AS absent_count
        FROM students s
        LEFT JOIN attendance a ON a.student_id = s.id AND a.date = ?
        {class_where}
        GROUP BY s.department, s.year, s.section
        ORDER BY s.department, CAST(s.year AS INTEGER), s.section
        """,
        class_params,
    ).fetchall()

    # Recent entries across the register
    recent_entries = db.execute(
        """
        SELECT
            a.date,
            s.department,
            s.year,
            s.section,
            SUM(CASE WHEN a.status = 'Present' THEN 1 ELSE 0 END) AS present_count,
            SUM(CASE WHEN a.status = 'Absent' THEN 1 ELSE 0 END) AS absent_count,
            (
                SELECT COUNT(*)
                FROM students s2
                WHERE s2.department = s.department
                  AND s2.year = s.year
                  AND s2.section = s.section
            ) AS class_total
        FROM attendance a
        JOIN students s ON s.id = a.student_id
        GROUP BY a.date, s.department, s.year, s.section
        ORDER BY a.date DESC, s.department, s.year, s.section
        LIMIT 10
        """
    ).fetchall()

    # All 7 department HOD WhatsApp reports for iso_date
    hod_reports = [
        build_hod_report_for_department(db, dept, iso_date)
        for dept in ( [clean_dept] if clean_dept else DEPARTMENTS )
    ]
    hod_assigned_count = sum(1 for item in hod_reports if item["hod"] is not None)

    day_present = sum(1 for r in report_rows if r["day_status"] == "Present")
    day_absent = sum(1 for r in report_rows if r["day_status"] == "Absent")
    day_not_marked = len(report_rows) - day_present - day_absent

    total_present = sum(int(r["present_count"]) for r in report_rows)
    total_absent = sum(int(r["absent_count"]) for r in report_rows)
    total_marked = total_present + total_absent
    overall_pct = (
        round((total_present / total_marked) * 100.0, 1) if total_marked > 0 else None
    )
    below_75_rows = [r for r in report_rows if r["below_75"]]
    chart_data = build_department_chart_payload(
        db,
        primary_label=f"Date: {iso_date}",
        primary_date=iso_date,
        secondary_label=f"Period: {clean_month}" if clean_month else "Overall (All Dates)",
        secondary_month=clean_month,
        year=clean_year,
        section=clean_section,
    )

    return render_template(
        "outcomes.html",
        department=clean_dept,
        year=clean_year,
        section=clean_section,
        month=clean_month,
        date_str=iso_date,
        rows=report_rows,
        below_75_rows=below_75_rows,
        class_outcomes=class_outcomes,
        recent_entries=recent_entries,
        monthly_summary=monthly_summary,
        hod_reports=hod_reports,
        hod_assigned_count=hod_assigned_count,
        day_present=day_present,
        day_absent=day_absent,
        day_not_marked=day_not_marked,
        overall_pct=overall_pct,
        total_marked=total_marked,
        chart_data=chart_data,
    )


if __name__ == "__main__":
    app.run(debug=True)
