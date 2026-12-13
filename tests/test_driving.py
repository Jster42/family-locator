"""Unit tests for custom_components/family_locator/driving.py (no Home Assistant needed).

Run from the repo root:  python3 -m unittest discover -s tests -v
"""

import importlib.util
import pathlib
import unittest

_P = pathlib.Path(__file__).resolve().parents[1] / "custom_components" / "family_locator" / "driving.py"
_spec = importlib.util.spec_from_file_location("driving", _P)
driving = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(driving)

MPH_TO_KMH = 1 / 0.621371
DEG_PER_MI = 1 / 69.0  # latitude degrees per mile, good enough for synthetic tracks


class Track:
    """Builds a synthetic north-bound track, one point per `step` seconds."""

    def __init__(self, t0=1_800_000_000, lat=34.0, lon=-84.0):
        self.t, self.lat, self.lon, self.pts = t0, lat, lon, []

    def point(self, mph, acc=8.0):
        self.pts.append({"tst": self.t, "lat": self.lat, "lon": self.lon, "acc": acc,
                         "vel": None if mph is None else mph * MPH_TO_KMH})

    def park(self, seconds, step=60):
        for _ in range(int(seconds // step)):
            self.point(0)
            self.t += step

    def ramp(self, v0, v1, per_step=4, step=2):
        """Change speed gently (4 mph per 2 s = 0.09 g), like ordinary driving."""
        v = v0
        while abs(v1 - v) > per_step:
            v += per_step if v1 > v else -per_step
            self.drive(v, step, step)

    def drive(self, mph, seconds, step=2):
        for _ in range(int(seconds // step)):
            self.point(mph)
            self.lat += mph * step / 3600 * DEG_PER_MI
            self.t += step


def home_to_work(speeding=False, brake=False):
    tr = Track()
    tr.park(15 * 60)
    tr.ramp(0, 35)
    tr.drive(35, 120)
    tr.ramp(35, 65)
    tr.drive(65, 300)
    if speeding:
        tr.ramp(65, 86)
        tr.drive(86, 20)            # 20 s at 86: one speeding episode
        tr.ramp(86, 65)
    tr.drive(65, 300)
    if brake:
        tr.drive(60, 2)
        tr.drive(30, 2)             # 60 -> 30 in 2 s = 0.68 g
    else:
        tr.ramp(65, 30)
    tr.drive(30, 120)
    tr.ramp(30, 0)
    tr.park(15 * 60)
    return tr


class DriveDetection(unittest.TestCase):
    def test_one_drive_between_two_stops(self):
        tr = home_to_work()
        res = driving.analyze(tr.pts, now=tr.t)
        self.assertEqual(len(res["drives"]), 1)
        d = res["drives"][0]
        self.assertAlmostEqual(d["miles"], (35 * 120 + 65 * 600 + 30 * 120) / 3600, delta=0.6)
        self.assertEqual(d["top_mph"], 65)
        self.assertEqual(res["events"], [])

    def test_walk_is_not_a_drive(self):
        tr = Track()
        tr.park(15 * 60)
        tr.drive(3, 20 * 60, step=10)   # a 1-mile walk
        tr.park(15 * 60)
        self.assertEqual(driving.analyze(tr.pts, now=tr.t)["drives"], [])

    def test_parked_all_day_has_no_drives(self):
        tr = Track()
        tr.park(8 * 3600)
        self.assertEqual(driving.analyze(tr.pts, now=tr.t)["drives"], [])


class Events(unittest.TestCase):
    def test_speeding_episode(self):
        tr = home_to_work(speeding=True)
        res = driving.analyze(tr.pts, now=tr.t)
        sp = [e for e in res["events"] if e["kind"] == "speeding"]
        self.assertEqual(len(sp), 1)
        self.assertEqual(sp[0]["peak_mph"], 86)
        self.assertGreaterEqual(sp[0]["seconds"], 10)
        self.assertEqual(res["drives"][0]["events"]["speeding"], 1)

    def test_brief_spike_is_not_speeding(self):
        tr = home_to_work()
        tr.pts[30]["vel"] = 95 * MPH_TO_KMH     # one bad reading
        self.assertEqual([e for e in driving.analyze(tr.pts, now=tr.t)["events"] if e["kind"] == "speeding"], [])

    def test_threshold_is_configurable(self):
        tr = home_to_work()
        ev = driving.analyze(tr.pts, now=tr.t, speeding_mph=60)["events"]
        self.assertEqual(sum(1 for e in ev if e["kind"] == "speeding"), 1)  # the whole 65 mph stretch

    def test_short_dip_does_not_split_an_episode(self):
        tr = Track()
        tr.park(15 * 60)
        tr.ramp(0, 85)
        tr.drive(85, 20)
        tr.drive(78, 10)        # under 80 for 10 s
        tr.drive(85, 20)
        tr.ramp(85, 40)
        tr.drive(40, 60)
        tr.ramp(40, 0)
        tr.park(15 * 60)
        sp = [e for e in driving.analyze(tr.pts, now=tr.t)["events"] if e["kind"] == "speeding"]
        self.assertEqual(len(sp), 1)

    def test_hard_brake(self):
        tr = home_to_work(brake=True)
        hb = [e for e in driving.analyze(tr.pts, now=tr.t)["events"] if e["kind"] == "hard_brake"]
        self.assertEqual(len(hb), 1)
        self.assertGreaterEqual(hb[0]["g"], 0.45)

    def test_normal_braking_is_not_hard(self):
        tr = Track()
        tr.park(15 * 60)
        tr.ramp(0, 45)
        tr.drive(45, 120)
        for v in range(45, 0, -5):   # 5 mph per 2 s = 0.11 g
            tr.drive(v, 2)
        tr.park(15 * 60)
        self.assertEqual([e for e in driving.analyze(tr.pts, now=tr.t)["events"] if e["kind"] == "hard_brake"], [])

    def test_crash_level_stop_is_left_to_the_crash_check(self):
        tr = Track()
        tr.park(15 * 60)
        tr.ramp(0, 50)
        tr.drive(50, 120)
        tr.drive(0, 2)               # 50 -> 0 in 2 s = 1.1 g and stopped
        tr.park(15 * 60)
        self.assertEqual([e for e in driving.analyze(tr.pts, now=tr.t)["events"] if e["kind"] == "hard_brake"], [])

    def test_rapid_accel(self):
        tr = Track()
        tr.park(15 * 60)
        tr.drive(5, 2)
        tr.drive(25, 2)              # 5 -> 25 in 2 s = 0.46 g
        tr.ramp(25, 40)
        tr.drive(40, 120)
        tr.ramp(40, 0)
        tr.park(15 * 60)
        ra = [e for e in driving.analyze(tr.pts, now=tr.t)["events"] if e["kind"] == "rapid_accel"]
        self.assertEqual(len(ra), 1)

    def test_inaccurate_points_are_ignored(self):
        tr = home_to_work(brake=True)
        for p in tr.pts:
            p["acc"] = 120
        self.assertEqual(driving.analyze(tr.pts, now=tr.t)["events"], [])

    def test_events_outside_drives_are_dropped(self):
        tr = Track()
        tr.park(30 * 60)
        tr.pts[5]["vel"] = 90 * MPH_TO_KMH
        tr.pts[6]["vel"] = 90 * MPH_TO_KMH   # parked phone, nonsense speeds
        self.assertEqual(driving.analyze(tr.pts, now=tr.t)["events"], [])


class Weeks(unittest.TestCase):
    def test_week_buckets_and_totals(self):
        tr = home_to_work(speeding=True)
        start = tr.pts[0]["tst"]
        weeks = [(start - 7 * 86400, start), (start, start + 7 * 86400)]
        rep = driving.week_report(tr.pts, weeks, now=tr.t)
        self.assertEqual(rep[0]["totals"]["drives"], 0)
        self.assertEqual(rep[1]["totals"]["drives"], 1)
        self.assertEqual(rep[1]["totals"]["speeding"], 1)
        self.assertEqual(rep[1]["totals"]["top_mph"], 86)


if __name__ == "__main__":
    unittest.main()
