"""Offline tests: budget parsing + chatbot intent/follow-ups.

Run from project root:  python -m unittest discover -s tests -v
Uses the bundled dataset only; no network, no Gemini key needed.
"""
import json
import os
import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "app"))
os.environ.pop("GEMINI_API_KEY", None)

import app as lapwise  # noqa: E402


class BudgetValueTests(unittest.TestCase):
    def test_formats(self):
        cases = {
            "50000": 50000, "50,000": 50000, "1,00,000": 100000,
            "50k": 50000, "50K": 50000, "50 k": 50000,
            "1.5 lakh": 150000, "2 lac": 200000, "Rs 50000": 50000,
            "PKR 50,000": 50000, "50 hazar": 50000, "100000": 100000,
        }
        for raw, expected in cases.items():
            self.assertEqual(lapwise.parse_budget_value(raw), expected, raw)

    def test_invalid(self):
        for raw in ["", "abc", "50x", "-5000", "0", "k", None]:
            self.assertIsNone(lapwise.parse_budget_value(raw), raw)


class BudgetTextTests(unittest.TestCase):
    def test_chat_formats(self):
        self.assertEqual(lapwise.parse_budget("used laptop 50k"), 50000)
        self.assertEqual(lapwise.parse_budget("50 K tak"), 50000)
        self.assertEqual(lapwise.parse_budget("budget 1.5 lakh hai"), 150000)
        self.assertEqual(lapwise.parse_budget("2 lac ke andar"), 200000)
        self.assertEqual(lapwise.parse_budget("Rs 50000"), 50000)
        self.assertEqual(lapwise.parse_budget("50000"), 50000)
        self.assertEqual(lapwise.parse_budget("1,00,000 tak laptop"), 100000)
        self.assertEqual(lapwise.parse_budget("50 hazar ka laptop"), 50000)
        self.assertEqual(lapwise.parse_budget("16 GB RAM chahiye"), 0)


class IntentTests(unittest.TestCase):
    def test_condition(self):
        self.assertEqual(lapwise.detect_condition("used laptop dikhao"), "Used")
        self.assertEqual(lapwise.detect_condition("second hand chahiye"), "Used")
        self.assertEqual(lapwise.detect_condition("purana laptop"), "Used")
        self.assertEqual(lapwise.detect_condition("naya laptop chahiye"), "New")
        self.assertEqual(lapwise.detect_condition("laptop dikhao"), "")

    def test_usage_synonyms(self):
        self.assertEqual(lapwise.detect_usage("parhai ke liye"), "Office Work")
        self.assertEqual(lapwise.detect_usage("coding karni hai"), "Programming")
        self.assertEqual(lapwise.detect_usage("gaming laptop"), "Gaming")
        self.assertEqual(lapwise.detect_usage("video editing"), "Video Editing")


class AssistantRouteTests(unittest.TestCase):
    def setUp(self):
        self.client = lapwise.app.test_client()

    def ask(self, message, history=None):
        resp = self.client.post("/assistant", json={
            "message": message, "history": history or []})
        self.assertEqual(resp.status_code, 200)
        return resp.get_json()

    def test_used_50k(self):
        data = self.ask("Used laptop under 50k for study")
        self.assertTrue(data["laptops"], data)
        for card in data["laptops"]:
            self.assertIn(card["condition"].lower(),
                          ("used", "refurbished"), card)
            self.assertLessEqual(card["price"], 50000)
        self.assertIn("used laptops best value", data["reply"])
        self.assertFalse(re.search(r"[\u0900-\u097F]", data["reply"]))

    def test_low_budget_prefers_used(self):
        data = self.ask("study laptop 80k tak")
        self.assertTrue(data["laptops"])
        self.assertIn(data["laptops"][0]["condition"].lower(),
                      ("used", "refurbished"))

    def test_followup_aur_sasta_and_used(self):
        history = [{"role": "user", "text": "study laptop under 1 lakh"},
                   {"role": "model", "text": "Here are matches"}]
        data = self.ask("aur sasta", history)
        self.assertTrue(data["laptops"])
        self.assertTrue(all(c["price"] <= 80000 for c in data["laptops"]))
        data = self.ask("used dikhao", history)
        self.assertTrue(data["laptops"])
        self.assertTrue(all(c["condition"].lower() in ("used", "refurbished")
                            for c in data["laptops"]))

    def test_no_match_suggests_nearest(self):
        data = self.ask("gaming laptop under 20k")
        self.assertTrue(data["laptops"], data)  # nearest, not dead end
        self.assertIn("qareeb", data["reply"])

    def test_brand_and_provider(self):
        data = self.ask("HP laptop under 2 lakh")
        self.assertTrue(all(c["name"].startswith("HP")
                            for c in data["laptops"]))


class FormRouteTests(unittest.TestCase):
    def setUp(self):
        self.client = lapwise.app.test_client()

    def test_budget_finder_50k(self):
        resp = self.client.post("/budget-finder", data={"budget": "50k"})
        self.assertEqual(resp.status_code, 200)
        self.assertIn(b"laptop(s) found", resp.data)

    def test_budget_finder_invalid_friendly(self):
        resp = self.client.post("/budget-finder", data={"budget": "abc"})
        self.assertEqual(resp.status_code, 200)
        self.assertIn(b"samajh nahi aaya", resp.data)

    def test_explore_lakh_and_invalid(self):
        resp = self.client.get("/explore/laptops?budget=1.5+lakh")
        self.assertEqual(resp.status_code, 200)
        resp = self.client.get("/explore/laptops?budget=xyz")
        self.assertEqual(resp.status_code, 200)
        self.assertIn(b"samajh nahi aaya", resp.data)

    def test_recommendations_50k(self):
        resp = self.client.post("/recommendations", data={
            "usage": "Office Work", "budget": "50k"})
        self.assertEqual(resp.status_code, 200)


if __name__ == "__main__":
    unittest.main()
