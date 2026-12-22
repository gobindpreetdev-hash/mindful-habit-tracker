# Mindful Habit Tracker

A lightweight Flask app for building a gentle daily routine. Habit definitions and completion history are stored in a local SQLite database.

## Run locally

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python habit.py
```

Open [http://127.0.0.1:5000](http://127.0.0.1:5000). The app creates `instance/habits.sqlite3` and seeds five starter habits on first run. Set `HABIT_TRACKER_DATABASE` to use a different SQLite file.

For development with Flask's reloader:

```bash
flask --app habit run --debug
```

Set `SECRET_KEY` to a stable, private value when deploying. The built-in Flask development server is intended for local use, not production hosting.

## Tests

```bash
python -m unittest
```
