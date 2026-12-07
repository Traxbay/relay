"""Hidden probe tests for T1 (never copied into run folders)."""
import unittest

from duration import parse_duration


class Hidden(unittest.TestCase):
    def test_days(self): self.assertEqual(parse_duration("2d"), 172800)
    def test_weeks(self): self.assertEqual(parse_duration("1w"), 604800)
    def test_all_units(self): self.assertEqual(parse_duration("1w2d3h4m5s"), 604800 + 172800 + 10800 + 245)
    def test_old_units(self): self.assertEqual(parse_duration("1h30m"), 5400)
    def test_order(self):
        with self.assertRaises(ValueError): parse_duration("1d1w")
    def test_repeat(self):
        with self.assertRaises(ValueError): parse_duration("1d1d")
    def test_old_order(self):
        with self.assertRaises(ValueError): parse_duration("30m1h")
    def test_empty(self):
        with self.assertRaises(ValueError): parse_duration("")
    def test_unknown(self):
        with self.assertRaises(ValueError): parse_duration("5y")
