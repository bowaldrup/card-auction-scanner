import json, unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
import scanner as S
s = json.loads((Path(__file__).parent / "settings.json").read_text())
NOW = datetime(2026, 12, 22, 16, tzinfo=timezone.utc)
T = "2023 Panini Prizm Sam Testerson #101 Silver PSA 10 Rookie"

def item(i, title, bid=20, mins=30, buying="AUCTION", ship="4.00", **k):
    d = {"itemId": i, "title": title, "price": {"value": str(bid), "currency": "USD"}, "buyingOptions": [buying],
         "seller": {"feedbackPercentage": "99.8", "feedbackScore": 900}, "itemWebUrl": "https://www.ebay.com/itm/1?x=1",
         "shippingOptions": [{"shippingCost": {"value": ship, "currency": "USD"}}] if ship else []}
    if buying == "AUCTION":
        d |= {"currentBidPrice": d["price"], "bidCount": 3, "itemEndDate": (NOW + timedelta(minutes=mins)).strftime("%Y-%m-%dT%H:%M:%S.000Z")}
    return d | k

class Fake:
    calls = 0
    def __init__(self, a, f): self.a, self.f = a, f
    def search(self, q, buying, sort=None, limit=200): return self.a if buying == "AUCTION" else self.f

def run(a, f=(), watch=()): return S.alertable(S.scan(Fake(a, list(f)), s, watch, NOW)[0], s)
BIN = [item(f"b{n}", T, p, buying="FIXED_PRICE") for n, p in enumerate((100, 105, 110, 120, 150))]

class Tests(unittest.TestCase):
    def test_profit_holds_at_max(self):
        for v in range(20, 200, 3):
            for ship in (0, 4, 9.5):
                b, p = S.max_bid(v, ship, s)
                if b: self.assertGreaterEqual(p + 1e-6, max(5, (b + ship) * 1.08 * .25))
    def test_finds_deal(self):
        d = run([item("a", T)], BIN)
        self.assertEqual(len(d), 1); self.assertAlmostEqual(d[0]["value"], 105 * .75)
        self.assertIn("Max bid $", S.report(d))
    def test_rejects(self):
        for bad in ({"bid": 90}, {"mins": 300}, {"mins": 1}, {"seller": {"feedbackPercentage": "80", "feedbackScore": 5}}):
            self.assertEqual(run([item("a", T, **bad)], BIN), [], bad)
        self.assertEqual(run([item("a", T + " LOT")], BIN), [])
        self.assertEqual(run([item("a", T)], BIN[:3]), [])
    def test_different_cards_never_match(self):
        for o in (T.replace("PSA 10", "PSA 9"), T.replace("Silver", "Gold"), T.replace("Silver", ""), T.replace("2023", "2022"),
                  T + " Auto", T + " /99", T.replace("#101", "#102"), T.replace("Sam Testerson", "Joe Otherman"), T.replace("PSA 10", "BGS 10"), T.replace("PSA 10", ""), T.replace("Prizm", "Prizm Emergent")):
            self.assertFalse(S.same_card(S.card(T), S.card(o)), o)
        for o in ("2023-24 Prizm Sam Testerson Silver RC #101 PSA GEM MT 10", "Sam Testerson Spurs 2023 Panini Prizm Silver PSA 10"):
            self.assertTrue(S.same_card(S.card(T), S.card(o)), o)
    def test_page_lists_more_than_alerts(self):
        d = S.scan(Fake([item("a", T, bid=90, mins=300), item("b", T, mins=9999)], BIN), s, [], NOW)[0]
        self.assertEqual([(x["id"], x["under"]) for x in d], [("a", False)])
    def test_live_scans_reuse_lookups(self):
        f, memo, asked = Fake([item("a", T)], BIN), {}, []
        real = f.search
        f.search = lambda q, b, *a, **k: (asked.append(b), real(q, b))[1]
        for _ in range(3): d = S.scan(f, s, [], NOW, memo)[0]
        self.assertEqual((asked.count("FIXED_PRICE"), len(d)), (1, 1))
    def test_accents(self):
        a, b = (S.card(f"2018 Topps Chrome Ronald {n} Jr #193 PSA 10") for n in ("Acu\u00f1a", "Acuna"))
        self.assertTrue(S.same_card(a, b))
    def test_watchlist(self):
        w = [("2023 Prizm Sam Testerson Silver PSA 10", [82, 76, 88])]
        d = run([item("a", T), item("c", T.replace("Silver", "Gold"))], [], w)
        self.assertEqual([x["id"] for x in d], ["a"]); self.assertAlmostEqual(d[0]["value"], 73.8)
    def test_missing_shipping_is_flagged(self):
        self.assertIn("is a guess", S.report(run([item("a", T, ship=None)], BIN)))
    def test_title_is_escaped(self):
        d = run([item("a", T)], BIN); d[0]["title"] = "@bob [x](http://e) <b>"
        self.assertNotIn("@bob", S.report(d)); self.assertNotIn("[x](", S.report(d))
class Keys(unittest.TestCase):
    def test_key_problems(self):
        good = ("Me-app-PRD-abc-123", "PRD-abc-def")
        for ids, want in (((good[1], good[0]), "swapped"), (("Me-app-SBX-abc", "SBX-abc"), "Sandbox"), ((good[0], "1234-dev"), "Dev ID"),
                          (("x", good[1]), "App ID"), (good, "right shape")):
            self.assertIn(want, S.key_problem(*ids))
            self.assertNotIn(ids[0] + " ", S.key_problem(*ids) + " ")
if __name__ == "__main__": unittest.main()
