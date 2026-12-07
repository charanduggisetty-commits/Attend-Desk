# AttendDesk — Student Attendance Management System

A deploy-ready Python Flask + SQLite + Bootstrap 5 + Jinja2 web application for digitising student attendance across departments, years, and sections, with automatic percentage calculation, CSV export, student self-service, and per-department HOD WhatsApp reporting.

## Features

- **Role-based authentication (Faculty & Student)**: Single `/login` screen with a Faculty | Student toggle, Werkzeug password hashing, and session-based authorization. Students see only their own attendance via `/me` and are redirected away from all faculty routes.
- **Fixed academic structure**:
  - **Departments (7)**: `AIML`, `AI&DS`, `ECE`, `EEE`, `MECH`, `CIVIL`, `CSE-CORE`
  - **Years (4)**: `1`, `2`, `3`, `4`
  - **Sections (6)**: `A`, `B`, `C`, `D`, `E`, `F`
- **Student management**: Register, search, filter, edit, delete, and reset/set student passwords. Registering a student automatically creates their login (`username = roll_no`, initial `password = roll_no`).
- **Attendance entry**: Load any class for a date, mark Present/Absent (with **All Present** / **All Absent** shortcuts), and save via SQLite upsert (`UNIQUE(student_id, date)`) so re-saving updates without duplicating records.
- **Dashboard**: Registered student count, today's Present/Absent totals, overall percentage, recent attendance entries with one-click **Open** links, today's absentee list with mobile numbers, and students below 75%.
- **Reports & CSV export**: Student-wise and monthly attendance tables, automatic `<75%` highlighting, filters by department/year/section/month, and CSV download including mobile numbers.
- **Single consolidated outcomes page (`/outcomes`)**: View class outcomes, student outcomes, below-75% alerts, recent entries, monthly summary, and all 7 department HOD WhatsApp messages from one URL.
- **HOD WhatsApp reports**: Manage one HOD per department (`/hods`, 10-digit numbers automatically prefixed with `DEFAULT_COUNTRY_CODE` defaulting to `91`), and generate per-department WhatsApp messages with `https://wa.me/...` links and Copy buttons (`/hod-report`).
- **Password change**: Self-service password updates for both Faculty and Students (`/password`).

## Project Structure

```text
attendance/
├── app.py
├── requirements.txt
├── vercel.json
├── .gitignore
├── .vercelignore
├── README.md
└── templates/
    ├── base.html
    ├── login.html
    ├── dashboard.html
    ├── outcomes.html
    ├── students.html
    ├── student_form.html
    ├── student_detail.html
    ├── attendance.html
    ├── reports.html
    ├── hod_report.html
    ├── hods.html
    ├── password.html
    ├── _dept_charts.html
    └── _filters.html
```

## Environment Variables

| Variable | Required | Default | Description |
| --- | --- | --- | --- |
| `SECRET_KEY` | Yes (prod) | `dev-change-this-secret-key-in-production` | Flask session signing secret. |
| `ADMIN_USER` | Optional | `admin` | Initial seeded faculty username. |
| `ADMIN_PASSWORD` | Optional | `admin123` | Initial seeded faculty password. |
| `DEFAULT_COUNTRY_CODE` | Optional | `91` | Country code prepended to 10-digit WhatsApp/mobile numbers. |
| `DB_PATH` | Optional | Auto-resolved | Explicit SQLite database file path. |

## Local Setup & Run

```bash
python -m venv .venv
# Windows PowerShell:
.venv\Scripts\Activate.ps1
# macOS / Linux:
# source .venv/bin/activate

pip install -r requirements.txt
python app.py
```

Open `http://127.0.0.1:5000` in your browser.

- **Default Faculty login**: `admin` / `admin123` (or your `ADMIN_USER` / `ADMIN_PASSWORD`)
- **Sample Student logins**: `21CS001` / `21CS001`, `21CS002` / `21CS002`, `22EC001` / `22EC001`

## Deploying to Vercel

> **Important SQLite Caveat on Vercel:**
> Vercel's serverless filesystem is read-only everywhere except `/tmp`. When the `VERCEL` environment variable is set, this app stores the SQLite file at `/tmp/attendance.db`. **`/tmp` storage is ephemeral and temporary** — data stored there resets whenever serverless instances recycle, cold-start, or redeploy. For persistent production use on Vercel, migrate storage to a hosted database such as **Vercel Postgres / Neon**, **Turso (libSQL)**, or **Supabase**.

### Deploy Steps

1. Push this project to a GitHub repository.
2. Go to [vercel.com/new](https://vercel.com/new) and import the repository.
3. Add environment variables in **Project Settings → Environment Variables**:
   - `SECRET_KEY` (strong random string)
   - `ADMIN_USER` (your faculty username)
   - `ADMIN_PASSWORD` (strong faculty password)
   - `DEFAULT_COUNTRY_CODE` (optional, defaults to `91`)
4. Click **Deploy** (or run `vercel` / `vercel --prod` from the CLI).
