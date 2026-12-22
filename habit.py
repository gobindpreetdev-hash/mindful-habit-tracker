import os
import secrets
import sqlite3
from datetime import date, datetime, timedelta
from pathlib import Path

from flask import (
    Flask,
    abort,
    current_app,
    flash,
    g,
    redirect,
    render_template,
    request,
    session,
    url_for,
)


DEFAULT_HABITS = (
    ("Gym", 3),
    ("Coding", 2),
    ("Reading", 1),
    ("Meditation", 1),
    ("Deep cleaning", 3),
)
MAX_ENERGY = 6


def get_db():
    if "db" not in g:
        database_path = Path(current_app.config["DATABASE"])
        database_path.parent.mkdir(parents=True, exist_ok=True)
        g.db = sqlite3.connect(database_path)
        g.db.row_factory = sqlite3.Row
        g.db.execute("PRAGMA foreign_keys = ON")
    return g.db


def close_db(_error=None):
    database = g.pop("db", None)
    if database is not None:
        database.close()


def init_db():
    database = get_db()
    schema_path = Path(__file__).with_name("schema.sql")
    database.executescript(schema_path.read_text(encoding="utf-8"))
    database.executemany(
        "INSERT OR IGNORE INTO habits (name, energy_cost) VALUES (?, ?)",
        DEFAULT_HABITS,
    )
    database.commit()


def current_streak(completed_dates, today):
    dates = {date.fromisoformat(completed_on) for completed_on in completed_dates}
    start = today if today in dates else today - timedelta(days=1)
    if start not in dates:
        return 0

    streak = 0
    while start in dates:
        streak += 1
        start -= timedelta(days=1)
    return streak


def create_app(test_config=None):
    app = Flask(__name__, instance_relative_config=True)
    app.config.from_mapping(
        DATABASE=os.environ.get(
            "HABIT_TRACKER_DATABASE",
            str(Path(app.instance_path) / "habits.sqlite3"),
        ),
        SECRET_KEY=os.environ.get("SECRET_KEY") or secrets.token_hex(32),
    )
    if test_config:
        app.config.update(test_config)
    Path(app.instance_path).mkdir(parents=True, exist_ok=True)

    app.teardown_appcontext(close_db)
    with app.app_context():
        init_db()

    @app.before_request
    def protect_forms():
        if request.method == "POST":
            submitted_token = request.form.get("csrf_token", "")
            if not submitted_token or not secrets.compare_digest(
                submitted_token, session.get("csrf_token", "")
            ):
                abort(400, description="Invalid form token. Reload the page and try again.")

    @app.context_processor
    def inject_csrf_token():
        if "csrf_token" not in session:
            session["csrf_token"] = secrets.token_urlsafe(32)
        return {"csrf_token": session["csrf_token"]}

    @app.get("/")
    def index():
        today = date.today()
        today_iso = today.isoformat()
        database = get_db()
        habits = database.execute(
            """
            SELECT h.id, h.name, h.energy_cost, c.id AS completion_id
            FROM habits AS h
            LEFT JOIN completions AS c
                ON c.habit_id = h.id AND c.completed_on = ?
            WHERE h.active = 1
            ORDER BY h.created_at, h.name COLLATE NOCASE
            """,
            (today_iso,),
        ).fetchall()
        completion_dates = {}
        for completion in database.execute(
            "SELECT habit_id, completed_on FROM completions ORDER BY completed_on DESC"
        ):
            completion_dates.setdefault(completion["habit_id"], []).append(
                completion["completed_on"]
            )
        habits = [
            {
                **dict(habit),
                "streak": current_streak(completion_dates.get(habit["id"], ()), today),
            }
            for habit in habits
        ]

        completed_count = sum(habit["completion_id"] is not None for habit in habits)
        energy_spent = sum(
            habit["energy_cost"]
            for habit in habits
            if habit["completion_id"] is not None
        )
        total_habits = len(habits)
        progress = round(completed_count / total_habits * 100) if total_habits else 0
        if energy_spent >= 5:
            energy_status = "Take a mindful pause"
        elif energy_spent >= 3:
            energy_status = "A balanced pace"
        else:
            energy_status = "Plenty of room to recharge"

        week_start = today - timedelta(days=6)
        weekly_rows = database.execute(
            """
            SELECT completed_on, COUNT(*) AS total
            FROM completions
            WHERE completed_on BETWEEN ? AND ?
            GROUP BY completed_on
            """,
            (week_start.isoformat(), today_iso),
        ).fetchall()
        weekly_counts = {row["completed_on"]: row["total"] for row in weekly_rows}
        week = [
            {
                "label": (week_start + timedelta(days=offset)).strftime("%a"),
                "count": weekly_counts.get(
                    (week_start + timedelta(days=offset)).isoformat(), 0
                ),
            }
            for offset in range(7)
        ]
        max_weekly_count = max((day["count"] for day in week), default=0)

        recent_completions = database.execute(
            """
            SELECT h.name, c.completed_on,
                   strftime('%H:%M', c.completed_at) AS completed_time
            FROM completions AS c
            JOIN habits AS h ON h.id = c.habit_id
            ORDER BY c.completed_on DESC, c.completed_at DESC
            LIMIT 8
            """
        ).fetchall()

        return render_template(
            "index.html",
            habits=habits,
            today=today,
            completed_count=completed_count,
            total_habits=total_habits,
            energy_spent=energy_spent,
            energy_status=energy_status,
            progress=progress,
            week=week,
            max_weekly_count=max_weekly_count,
            recent_completions=recent_completions,
        )

    @app.post("/habits")
    def add_habit():
        name = " ".join(request.form.get("name", "").split())
        raw_cost = request.form.get("energy_cost", "")
        if not name or len(name) > 50:
            flash("Habit names must be between 1 and 50 characters.", "error")
            return redirect(url_for("index"))
        try:
            energy_cost = int(raw_cost)
        except ValueError:
            energy_cost = 0
        if not 1 <= energy_cost <= MAX_ENERGY:
            flash(f"Choose an energy cost between 1 and {MAX_ENERGY}.", "error")
            return redirect(url_for("index"))

        try:
            database = get_db()
            database.execute(
                "INSERT INTO habits (name, energy_cost) VALUES (?, ?)",
                (name, energy_cost),
            )
            database.commit()
        except sqlite3.IntegrityError:
            flash("A habit with that name already exists.", "error")
        else:
            flash(f"{name} was added to your habits.", "success")
        return redirect(url_for("index"))

    @app.post("/habits/<int:habit_id>/complete")
    def toggle_completion(habit_id):
        database = get_db()
        habit = database.execute(
            "SELECT id, name FROM habits WHERE id = ? AND active = 1",
            (habit_id,),
        ).fetchone()
        if habit is None:
            abort(404)

        today_iso = date.today().isoformat()
        completion = database.execute(
            "SELECT id FROM completions WHERE habit_id = ? AND completed_on = ?",
            (habit_id, today_iso),
        ).fetchone()
        if completion:
            database.execute("DELETE FROM completions WHERE id = ?", (completion["id"],))
            flash(f"{habit['name']} was removed from today's log.", "success")
        else:
            database.execute(
                """
                INSERT INTO completions (habit_id, completed_on, completed_at)
                VALUES (?, ?, ?)
                """,
                (habit_id, today_iso, datetime.now().isoformat(timespec="seconds")),
            )
            flash(f"{habit['name']} completed. Nice work!", "success")
        database.commit()
        return redirect(url_for("index"))

    @app.post("/habits/<int:habit_id>/archive")
    def archive_habit(habit_id):
        database = get_db()
        cursor = database.execute(
            "UPDATE habits SET active = 0 WHERE id = ? AND active = 1",
            (habit_id,),
        )
        if cursor.rowcount == 0:
            abort(404)
        database.commit()
        flash("Habit archived. Its completion history has been kept.", "success")
        return redirect(url_for("index"))

    return app


app = create_app()


if __name__ == "__main__":
    app.run(debug=os.environ.get("FLASK_DEBUG") == "1")
