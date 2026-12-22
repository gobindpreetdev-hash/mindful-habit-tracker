import os
import tempfile
import unittest
from datetime import date, timedelta

from habit import create_app, current_streak, get_db


class HabitTrackerTests(unittest.TestCase):
    def setUp(self):
        self.temporary_directory = tempfile.TemporaryDirectory()
        database_path = os.path.join(self.temporary_directory.name, "test.sqlite3")
        self.app = create_app(
            {
                "TESTING": True,
                "DATABASE": database_path,
                "SECRET_KEY": "test-secret",
            }
        )
        self.client = self.app.test_client()

    def tearDown(self):
        self.temporary_directory.cleanup()

    def csrf_token(self):
        response = self.client.get("/")
        self.assertEqual(response.status_code, 200)
        with self.client.session_transaction() as session:
            return session["csrf_token"]

    def post(self, url, data):
        return self.client.post(url, data={**data, "csrf_token": self.csrf_token()})

    def test_dashboard_seeds_habits_and_shows_progress(self):
        response = self.client.get("/")
        self.assertEqual(response.status_code, 200)
        self.assertIn(b"Today's habits", response.data)
        self.assertIn(b"Deep cleaning", response.data)
        self.assertIn(b"0 of 5 done", response.data)

    def test_add_and_complete_habit_once_per_day(self):
        response = self.post("/habits", {"name": "  Evening walk  ", "energy_cost": "2"})
        self.assertEqual(response.status_code, 302)

        with self.app.app_context():
            habit = get_db().execute(
                "SELECT id FROM habits WHERE name = ?", ("Evening walk",)
            ).fetchone()
            habit_id = habit["id"]

        response = self.post(f"/habits/{habit_id}/complete", {})
        self.assertEqual(response.status_code, 302)
        dashboard = self.client.get("/")
        self.assertIn(b"1 of 6 done", dashboard.data)

        response = self.post(f"/habits/{habit_id}/complete", {})
        self.assertEqual(response.status_code, 302)
        dashboard = self.client.get("/")
        self.assertIn(b"0 of 6 done", dashboard.data)

    def test_invalid_and_duplicate_habits_are_rejected(self):
        token = self.csrf_token()
        response = self.client.post(
            "/habits", data={"name": "Reading", "energy_cost": "2", "csrf_token": token}
        )
        self.assertEqual(response.status_code, 302)
        dashboard = self.client.get("/")
        self.assertIn(b"A habit with that name already exists.", dashboard.data)

        response = self.post("/habits", {"name": "Too much", "energy_cost": "7"})
        self.assertEqual(response.status_code, 302)
        dashboard = self.client.get("/")
        self.assertIn(b"Choose an energy cost between 1 and 6.", dashboard.data)

    def test_archiving_habit_preserves_completion_history(self):
        response = self.post("/habits/1/complete", {})
        self.assertEqual(response.status_code, 302)
        response = self.post("/habits/1/archive", {})
        self.assertEqual(response.status_code, 302)
        dashboard = self.client.get("/")
        self.assertNotIn(b"<h3>Gym</h3>", dashboard.data)
        self.assertIn(b'<span class="activity-name">Gym</span>', dashboard.data)
        with self.app.app_context():
            count = get_db().execute(
                "SELECT COUNT(*) FROM completions WHERE habit_id = 1"
            ).fetchone()[0]
            self.assertEqual(count, 1)

    def test_current_streak_handles_today_and_grace_day(self):
        today = date.today()
        recent_dates = [
            (today - timedelta(days=offset)).isoformat() for offset in range(3)
        ]
        self.assertEqual(current_streak(recent_dates, today), 3)
        self.assertEqual(
            current_streak([recent_dates[1], recent_dates[2]], today), 2
        )
        self.assertEqual(
            current_streak([(today - timedelta(days=3)).isoformat()], today), 0
        )

    def test_post_requires_csrf_token(self):
        response = self.client.post("/habits", data={"name": "Walk", "energy_cost": "1"})
        self.assertEqual(response.status_code, 400)


if __name__ == "__main__":
    unittest.main()
