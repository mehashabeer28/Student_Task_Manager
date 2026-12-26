from flask import Flask, render_template, request, redirect, session, flash
from werkzeug.security import generate_password_hash, check_password_hash
from functools import wraps
import sqlite3
import os

app = Flask(__name__)
app.secret_key = os.environ.get(
    "SECRET_KEY",
    "development-key-change-before-deployment"
)

DATABASE = "student_tasks.db"


def get_db_connection():
    conn = sqlite3.connect(DATABASE)
    conn.row_factory = sqlite3.Row
    return conn


def create_tables():
    conn = get_db_connection()

    conn.execute("""
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT NOT NULL,
            email TEXT UNIQUE NOT NULL,
            password TEXT NOT NULL
        )
    """)

    conn.execute("""
        CREATE TABLE IF NOT EXISTS tasks (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            task TEXT NOT NULL,
            priority TEXT DEFAULT 'Medium',
            due_date TEXT,
            completed INTEGER DEFAULT 0,
            daily_minutes INTEGER DEFAULT 30,
            FOREIGN KEY (user_id) REFERENCES users(id)
        )
    """)

    # Add daily_minutes to existing databases if missing
    columns = [
        row["name"]
        for row in conn.execute(
            "PRAGMA table_info(tasks)"
        ).fetchall()
    ]

    if "daily_minutes" not in columns:
        conn.execute("""
            ALTER TABLE tasks
            ADD COLUMN daily_minutes INTEGER DEFAULT 30
        """)

    conn.commit()
    conn.close()


def login_required(function):
    @wraps(function)
    def wrapper(*args, **kwargs):
        if "user_id" not in session:
            return redirect("/login")
        return function(*args, **kwargs)
    return wrapper


@app.route("/")
@login_required
def home():
    conn = get_db_connection()

    search = request.args.get("search", "").strip()
    status = request.args.get("status", "all")

    query = "SELECT * FROM tasks WHERE user_id = ?"
    params = [session["user_id"]]

    if search:
        query += " AND task LIKE ?"
        params.append(f"%{search}%")

    if status == "pending":
        query += " AND completed = 0"
    elif status == "completed":
        query += " AND completed = 1"

    query += " ORDER BY due_date IS NULL, due_date ASC, id DESC"

    tasks = conn.execute(query, params).fetchall()

    stats = conn.execute("""
        SELECT
            COUNT(*) AS total,
            SUM(CASE WHEN completed = 0 THEN 1 ELSE 0 END) AS pending,
            SUM(CASE WHEN completed = 1 THEN 1 ELSE 0 END) AS completed
        FROM tasks
        WHERE user_id = ?
    """, (session["user_id"],)).fetchone()

    conn.close()

    return render_template(
        "index.html",
        tasks=tasks,
        stats=stats,
        search=search,
        status=status
    )


@app.route("/register", methods=["GET", "POST"])
def register():
    if request.method == "POST":
        username = request.form["username"].strip()
        email = request.form["email"].strip().lower()
        password = request.form["password"]

        if not username or not email or not password:
            flash("Please fill all fields.")
            return redirect("/register")

        if len(password) < 8:
            flash("Password must contain at least 8 characters.")
            return redirect("/register")

        hashed_password = generate_password_hash(password)

        conn = get_db_connection()

        try:
            conn.execute(
                "INSERT INTO users (username, email, password) VALUES (?, ?, ?)",
                (username, email, hashed_password)
            )
            conn.commit()
            flash("Registration successful. Please login.")
            return redirect("/login")

        except sqlite3.IntegrityError:
            flash("This email is already registered.")
            return redirect("/register")

        finally:
            conn.close()

    return render_template("register.html")


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        email = request.form["email"].strip().lower()
        password = request.form["password"]

        conn = get_db_connection()
        user = conn.execute(
            "SELECT * FROM users WHERE email = ?", (email,)
        ).fetchone()
        conn.close()

        if user and check_password_hash(user["password"], password):
            session.clear()
            session["user_id"] = user["id"]
            session["username"] = user["username"]
            return redirect("/")

        flash("Invalid email or password.")

    return render_template("login.html")


@app.route("/logout", methods=["POST"])
@login_required
def logout():
    session.clear()
    return redirect("/login")


@app.route("/add", methods=["POST"])
@login_required
def add_task():
    task = request.form["task"].strip()
    priority = request.form.get("priority", "Medium")
    due_date = request.form.get("due_date") or None

    try:
        daily_minutes = int(request.form.get("daily_minutes", 30))
    except (ValueError, TypeError):
        daily_minutes = 30

    if not task:
        flash("Please enter a task.")
        return redirect("/")

    if priority not in ["High", "Medium", "Low"]:
        priority = "Medium"

    if not 1 <= daily_minutes <= 1440:
        daily_minutes = 30

    conn = get_db_connection()

    conn.execute("""
        INSERT INTO tasks
        (user_id, task, priority, due_date, daily_minutes)
        VALUES (?, ?, ?, ?, ?)
    """, (
        session["user_id"],
        task,
        priority,
        due_date,
        daily_minutes
    ))

    conn.commit()
    conn.close()

    return redirect("/")


@app.route("/edit/<int:task_id>", methods=["GET", "POST"])
@login_required
def edit_task(task_id):
    conn = get_db_connection()

    task = conn.execute(
        "SELECT * FROM tasks WHERE id = ? AND user_id = ?",
        (task_id, session["user_id"])
    ).fetchone()

    if task is None:
        conn.close()
        return "Task not found", 404

    if request.method == "POST":
        new_task = request.form["task"].strip()
        priority = request.form.get("priority", "Medium")
        due_date = request.form.get("due_date") or None

        try:
            daily_minutes = int(request.form.get("daily_minutes", 30))
        except (ValueError, TypeError):
            daily_minutes = 30

        if not new_task:
            flash("Task cannot be empty.")
            conn.close()
            return redirect(f"/edit/{task_id}")

        if priority not in ["High", "Medium", "Low"]:
            priority = "Medium"

        if not 1 <= daily_minutes <= 1440:
            daily_minutes = 30

        conn.execute("""
            UPDATE tasks
            SET task = ?, priority = ?, due_date = ?,
                daily_minutes = ?
            WHERE id = ? AND user_id = ?
        """, (
            new_task,
            priority,
            due_date,
            daily_minutes,
            task_id,
            session["user_id"]
        ))

        conn.commit()
        conn.close()
        return redirect("/")

    conn.close()
    return render_template("edit.html", task=task)


@app.route("/complete/<int:task_id>", methods=["POST"])
@login_required
def complete_task(task_id):
    conn = get_db_connection()

    conn.execute("""
        UPDATE tasks
        SET completed = CASE WHEN completed = 0 THEN 1 ELSE 0 END
        WHERE id = ? AND user_id = ?
    """, (task_id, session["user_id"]))

    conn.commit()
    conn.close()
    return redirect("/")


@app.route("/delete/<int:task_id>", methods=["POST"])
@login_required
def delete_task(task_id):
    conn = get_db_connection()

    conn.execute(
        "DELETE FROM tasks WHERE id = ? AND user_id = ?",
        (task_id, session["user_id"])
    )

    conn.commit()
    conn.close()
    return redirect("/")


if __name__ == "__main__":
    create_tables()
    app.run(debug=True)