import unittest
from datetime import datetime, timedelta
import run_buddy as rb

CFG = {"plan_start": "2027-01-01", "easy_hr_cap": 160, "high_hr_alert": 200, "hard_sessions_enabled": False}


def runs(*hrs, start=datetime(2027, 1, 1), gap=2):
    return [{"id": str(i), "start": start + timedelta(days=gap * i), "miles": 2.0, "minutes": 28.0, "hr": h}
            for i, h in enumerate(hrs)]


class PlanTests(unittest.TestCase):
    def test_levels(self):
        self.assertEqual(rb.level_for([], 160), 1)
        self.assertEqual(rb.level_for(runs(155, 158), 160), 2)
        self.assertEqual(rb.level_for(runs(180, 185), 160), 0)
        self.assertEqual(rb.level_for(runs(165, 168), 160), 1)

    def test_old_runs_do_not_change_level(self):
        old = runs(190, 200, start=datetime(2026, 12, 1))
        self.assertIn("2 min easy jog", rb.next_run(old, CFG)[1])

    def test_hard_day_is_locked_until_enabled(self):
        r = runs(*[150] * 8)
        self.assertIn("continuous", rb.next_run(r, CFG)[1])
        self.assertIn("Hard day", rb.next_run(r, {**CFG, "hard_sessions_enabled": True})[1])
        r[-1]["hr"] = 185
        self.assertNotIn("Hard day", rb.next_run(r, {**CFG, "hard_sessions_enabled": True})[1])

    def test_lighter_fourth_week(self):
        self.assertIn("Lighter week", rb.next_run(runs(165, start=datetime(2027, 1, 23)), CFG)[1])

    def test_high_hr_alert(self):
        self.assertIn("very high", rb.message(runs(204), CFG))
        self.assertNotIn("very high", rb.message(runs(155), CFG))


if __name__ == "__main__":
    unittest.main()
