"""Finds eBay card auctions ending soon that sit below a profit-safe max bid.
Read-only: it never places a bid."""
import base64, csv, json, math, os, re, statistics, subprocess, sys, time, unicodedata
import urllib.error, urllib.parse, urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

HERE = Path(__file__).parent
API = "https://api.ebay.com"
PARALLELS = set("""silver gold red blue green purple orange pink black white bronze teal aqua yellow wave ice mojo
shimmer scope cracked hyper disco velocity refractor xfractor holo sparkle sepia negative atomic lava tiger camo neon
checkerboard pulsar sapphire genesis variation sp ssp image fluorescent marble snakeskin zebra stripe
speckle raywave rainbow foil downtown kaboom patch jersey relic mini blaster fotl choice""".split())
NOISE = set("""rookie rc card cards the and of psa bgs sgc cgc gem mint mt gemmint graded nba nfl mlb nhl hot invest rare
sharp nice beautiful new look wow pop base trading sports basketball football baseball hockey case fresh""".split())
# Words that don't change which card it is. Any other extra word (an insert name, say) blocks a match.
HARMLESS = set("""panini topps upper deck bowman pack fresh year team nba nfl mlb lakers celtics warriors spurs mavericks mavs
thunder hornets pistons magic rockets hawks nets knicks bulls cavaliers cavs heat bucks timberwolves wolves pelicans sixers suns
blazers kings raptors jazz wizards nuggets pacers clippers grizzlies texans commanders bears patriots colts panthers chiefs bills
bengals ravens steelers browns cowboys eagles giants jets dolphins broncos raiders chargers packers vikings lions saints falcons
buccaneers bucs seahawks rams cardinals niners titans jaguars yankees dodgers mets cubs orioles pirates reds angels mariners
padres braves phillies astros rangers los angeles san antonio diego francisco oklahoma city dallas houston chicago boston
new york golden state orleans charlotte detroit orlando denver washington england""".split())
JUNK = re.compile(r"\b(lots?|reprint|rp|custom|digital|facsimile|repack|breaks?|you pick|u pick|pick your|choose|proxy|"
                  r"novelty|aceo|qty|set of|mystery|empty|label only|slab only|damaged|cracked case|oc|mk|st|pd)\b", re.I)


def card(title):
    """Break a listing title into the parts that decide what a card is worth."""
    t = unicodedata.normalize("NFKD", title).encode("ascii", "ignore").decode().lower().replace("x-fractor", "xfractor")
    grade = re.search(r"\b(psa|bgs|sgc|cgc)\s*(?:gem\s*)?(?:mint|mt|gem mt)?\s*(10|[1-9](?:\.5)?)\b(?![./]\d)", t)
    if grade:
        t = t[:grade.start()] + " " + t[grade.end():]
    year = re.search(r"\b((?:19|20)\d\d)(?:-\d\d(?:\d\d)?)?\b", t)
    if year:
        t = t[:year.start()] + " " + t[year.end():]
    serial = re.search(r"(?:\b\d+)?\s?/\s?(\d{1,4})\b", t)
    if serial:
        t = t[:serial.start()] + " " + t[serial.end():]
    number = re.search(r"#\s?([a-z]{0,4}-?[a-z]{0,3}\d{1,4})\b", t)
    if number:
        t = t[:number.start()] + " " + t[number.end():]
    words = re.findall(r"[a-z]{2,}", t.replace("'", "").replace(".", ""))
    return {"grade": (grade[1], grade[2]) if grade else None, "year": year[1] if year else None,
            "serial": serial[1] if serial else None, "number": number[1] if number else None,
            "auto": bool(re.search(r"\bauto(graph(ed)?|s)?\b|\bsigned\b", t)),
            "parallel": {w for w in words if w in PARALLELS},
            "words": [w for w in dict.fromkeys(words) if w not in PARALLELS | NOISE and not w.startswith("auto")]}


def same_card(a, b):
    """Strict on purpose. A missed deal is free; a wrong match is not."""
    if any(a[k] != b[k] for k in ("grade", "year", "serial", "auto", "parallel")):
        return False
    if a["number"] and b["number"] and a["number"] != b["number"]:
        return False
    x, y = set(a["words"]), set(b["words"])
    return bool(x and y) and len(x & y) >= 3 and not (x ^ y) - HARMLESS


def on_watchlist(want, got):
    return (all(want[k] == got[k] for k in ("grade", "serial", "auto", "parallel"))
            and (not want["year"] or want["year"] == got["year"])
            and (not want["number"] or want["number"] == got["number"])
            and bool(want["words"]) and set(want["words"]) <= set(got["words"])
            and not set(got["words"]) - set(want["words"]) - HARMLESS)


def max_bid(value, ship, s):
    gross = value * (1 + s["buyer_tax_pct"] / 100)
    net = value - gross * s["selling_fee_pct"] / 100 - (.4 if gross > 10 else .3) - s["resale_postage"]
    all_in = min(net - s["min_profit"], net / (1 + s["return_wanted_pct"] / 100))
    tax = 1 + s["sales_tax_pct"] / 100
    bid = max(0, min(math.floor(all_in / tax - ship + 1e-9), s["max_bid_cap"]))
    return bid, net - (bid + ship) * tax


def value_from_sold(prices, s):
    cut = s["sold_price_cut_pct"] + (10 if len(prices) < 3 else 0)
    if max(prices) / min(prices) > 1.6:
        cut += 10
    return statistics.median(prices) * (1 - min(cut, 90) / 100)


def value_from_asking(prices, s):
    p = sorted(prices)
    return p[(len(p) - 1) // 4] * (1 - s["asking_price_cut_pct"] / 100)


class Ebay:
    def __init__(self, client_id, secret, category):
        self.category, self.calls = category, 0
        auth = base64.b64encode(f"{client_id}:{secret}".encode()).decode()
        body = urllib.parse.urlencode({"grant_type": "client_credentials", "scope": API + "/oauth/api_scope"}).encode()
        self.token = self._send(urllib.request.Request(API + "/identity/v1/oauth2/token", body, {
            "Authorization": "Basic " + auth, "Content-Type": "application/x-www-form-urlencoded"}))["access_token"]

    @staticmethod
    def _send(req):
        for attempt in range(3):
            try:
                with urllib.request.urlopen(req, timeout=30) as r:
                    return json.load(r)
            except urllib.error.HTTPError as e:
                if e.code < 500 or attempt == 2:
                    raise
            except urllib.error.URLError:
                if attempt == 2:
                    raise
            time.sleep(2 ** attempt)

    def search(self, q, buying, sort=None, limit=200):
        self.calls += 1
        p = {"q": q[:100], "category_ids": self.category, "limit": limit, "filter": f"buyingOptions:{{{buying}}},itemLocationCountry:US"}
        if sort:
            p["sort"] = sort
        return self._send(urllib.request.Request(API + "/buy/browse/v1/item_summary/search?" + urllib.parse.urlencode(p), headers={
            "Authorization": "Bearer " + self.token, "X-EBAY-C-MARKETPLACE-ID": "EBAY_US"})).get("itemSummaries", [])


def money(x):
    try:
        return float(x["value"]) if x.get("currency", "USD") == "USD" else None
    except (TypeError, KeyError, ValueError, AttributeError):
        return None


def minutes_left(item, now):
    try:
        return (datetime.fromisoformat(item["itemEndDate"].replace("Z", "+00:00")) - now).total_seconds() / 60
    except (KeyError, ValueError):
        return None


def trusted(item, s):
    f = item.get("seller") or {}
    try:
        return float(f["feedbackPercentage"]) >= s["min_seller_feedback_pct"] and int(f["feedbackScore"]) >= s["min_seller_feedback_count"]
    except (KeyError, TypeError, ValueError):
        return False


def horizon(s):
    return max(s["minutes_ahead"], s.get("page_hours_ahead", 0) * 60)


def alertable(deals, s):
    return [d for d in deals if d["under"] and d["left"] <= s["minutes_ahead"]]


def scan(ebay, s, watch, now, memo=None):
    """Price every auction ending within the page's window. Only alertable() ones get sent."""
    deals, stats = {}, {"auctions": 0, "priced": 0, "skipped": 0, "errors": 0}
    quiet, memo, looked = bool(memo), {} if memo is None else memo, 0

    def soon(q):
        try:
            found = ebay.search(q, "AUCTION", "endingSoonest")
        except (urllib.error.URLError, TimeoutError) as e:
            stats["errors"] += 1
            print(f"Search failed for {q!r}: {e}", file=sys.stderr)
            return []
        out = []
        lefts = [m for m in (minutes_left(i, now) for i in found) if m is not None]
        in_time = [i for i in found if 2 < (minutes_left(i, now) or 0) <= horizon(s)]
        quiet or print(f"{q!r}: {len(found)} auctions, {len(in_time)} ending in time, "
              f"{sum(bool(JUNK.search(i.get('title', ''))) for i in in_time)} lots or junk, {sum(not trusted(i, s) for i in in_time)} low-feedback sellers, "
              f"soonest {min(lefts, default=0):.0f} min, latest {max(lefts, default=0) / 60:.0f} h")
        for i in found:
            left = minutes_left(i, now)
            if left is not None and 2 < left <= horizon(s) and not JUNK.search(i.get("title", "")) and trusted(i, s):
                out.append((i, left))
        return out

    def consider(item, left, value, basis):
        bid_now = money(item.get("currentBidPrice"))
        bid_now = money(item.get("price")) if bid_now is None else bid_now
        if bid_now is None or value < s["min_value"]:
            return
        costs = [c for c in (money(o.get("shippingCost")) for o in item.get("shippingOptions") or []) if c is not None]
        ship = min(costs) if costs else s["default_shipping"]
        top, profit = max_bid(value, ship, s)
        if top:
            deals[item["itemId"]] = {"under": bid_now <= top * s["current_bid_below_pct_of_max"] / 100, "id": item["itemId"], "title": item["title"], "url": item.get("itemWebUrl", "").split("?")[0],
                "ends": item["itemEndDate"], "left": round(left), "bid": bid_now, "bids": item.get("bidCount", 0), "max": top,
                "profit": profit, "value": value, "ship": ship, "ship_known": bool(costs), "basis": basis}

    for name, sold in watch:
        want = card(name)
        for item, left in soon(name):
            if on_watchlist(want, card(item["title"])):
                stats["auctions"] += 1
                consider(item, left, value_from_sold(sold, s), f"your {len(sold)} sold prices")

    pool = {}
    for q in s["searches"]:
        for item, left in soon(q):
            if item["itemId"] not in deals:
                pool[item["itemId"]] = (item, left)
    for item, left in sorted(pool.values(), key=lambda x: x[1]):
        c = card(item["title"])
        stats["auctions"] += 1
        if not c["grade"] or not c["year"] or len(c["words"]) < 3:
            continue
        q = " ".join([c["year"], *c["words"][:5], *sorted(c["parallel"]), *c["grade"]])
        if q not in memo:
            if looked >= s["lookups_per_run"]:
                stats["skipped"] += 1
                continue
            looked += 1
            try:
                memo[q] = ebay.search(q, "FIXED_PRICE", limit=100)
            except (urllib.error.URLError, TimeoutError) as e:
                stats["errors"] += 1
                memo[q] = []
                print(f"Lookup failed: {e}", file=sys.stderr)
        asks = [money(x.get("price")) for x in memo[q] if x["itemId"] != item["itemId"]
                and "AUCTION" not in x.get("buyingOptions", []) and not JUNK.search(x.get("title", "")) and same_card(c, card(x["title"]))]
        asks = [a for a in asks if a]
        quiet or print(f"{item['title']!r}: {len(memo[q])} Buy It Now results for {q!r}, {len(asks)} match")
        if len(asks) < s["min_matching_listings"]:
            continue
        stats["priced"] += 1
        consider(item, left, value_from_asking(asks, s), f"{len(asks)} Buy It Now listings (check sold prices)")
    return sorted(deals.values(), key=lambda d: d["ends"]), stats


def report(deals, tz="America/Chicago"):
    from zoneinfo import ZoneInfo
    out = []
    for d in deals:
        title = re.sub(r"([\\`*_\[\]<>|#@~])", lambda m: "&#%d;" % ord(m[0]), d["title"])
        c = card(d["title"])
        q = " ".join(filter(None, [c["year"], *c["words"][:5], *sorted(c["parallel"]), *(c["grade"] or ())]))
        sold = "https://www.ebay.com/sch/i.html?" + urllib.parse.urlencode({"_nkw": q, "LH_Sold": 1, "LH_Complete": 1})
        ends = datetime.fromisoformat(d["ends"].replace("Z", "+00:00")).astimezone(ZoneInfo(tz))
        link = f"[Open auction]({d['url']})" if d["url"].startswith("https://www.ebay.com/") else "Item " + re.sub(r"[^\w|]", "", d["id"])
        out.append(f"### Max bid ${d['max']}: {title}\n\n"
                   f"- Now ${d['bid']:.2f} with {d['bids']} bids, ends {ends:%-I:%M %p %Z on %b %-d}\n"
                   f"- About ${d['profit']:.2f} profit if you win at the max\n"
                   f"- Resale estimate ${d['value']:.2f}, from {d['basis']}\n"
                   f"- Shipping ${d['ship']:.2f}{'' if d['ship_known'] else ' is a guess. Check the listing'}\n"
                   f"- {link} · [Sold prices]({sold})\n")
    return "\n".join(out)


def read_watchlist(path):
    rows = []
    with open(path, newline="", encoding="utf-8-sig") as f:
        for r in csv.DictReader(f):
            prices = [float(x) for x in re.findall(r"\d+(?:\.\d+)?", r.get("sold_prices") or "") if float(x) > 0]
            if (r.get("card") or "").strip() and prices:
                rows.append((r["card"].strip(), prices))
    return rows


def open_issue(title, body):
    repo, token = os.environ.get("GITHUB_REPOSITORY"), os.environ.get("GITHUB_TOKEN")
    if not (repo and token):
        return
    data = json.dumps({"title": title, "body": body, "assignees": [repo.split("/")[0]]}).encode()
    urllib.request.urlopen(urllib.request.Request(f"https://api.github.com/repos/{repo}/issues", data, {
        "Authorization": "Bearer " + token, "Accept": "application/vnd.github+json"}), timeout=30).close()


def key_problem(cid, sec):
    """Say what looks wrong with the eBay keys, without ever printing them."""
    c, k = cid.upper(), sec.upper()
    if "-SBX-" in c or k.startswith("SBX-"):
        return "These are Sandbox keys. Use the App ID and Cert ID from the Production keyset."
    if c.startswith("PRD-") and "-PRD-" in k:
        return "The two keys are swapped. EBAY_CLIENT_ID is the App ID and EBAY_CLIENT_SECRET is the Cert ID."
    if "-PRD-" not in c:
        return "EBAY_CLIENT_ID doesn't look like a Production App ID, which has -PRD- in the middle."
    if not k.startswith("PRD-"):
        return "EBAY_CLIENT_SECRET doesn't look like a Production Cert ID, which starts with PRD-. The Dev ID won't work."
    return "The keys have the right shape. Check that both come from the same keyset, were copied in full, and that eBay shows the keyset as enabled."


def sign_in(cid, sec, s):
    try:
        return Ebay(cid, sec, s["category_id"])
    except urllib.error.HTTPError as e:
        try:
            why = re.sub(r"[^a-z_]", "", str(json.load(e).get("error", "")))
        except (ValueError, AttributeError):
            why = ""
        sys.exit(f"eBay refused the sign-in ({e.code} {why}). {key_problem(cid, sec) if e.code in (400, 401) else 'Try again later.'}")


def save(deals, stats, s, live_until):
    """Write the page's data and send an alert for deals not seen before."""
    now = datetime.now(timezone.utc)
    seen_file = HERE / "seen.json"
    seen = json.loads(seen_file.read_text()) if seen_file.exists() else {}
    seen = {k: v for k, v in seen.items() if v > now.isoformat()}
    fresh = [d for d in alertable(deals, s) if d["id"] not in seen]
    (HERE / "DEALS.md").write_text("# Auctions under your max bid\n\n" + (report([d for d in deals if d["under"]]) or "Nothing under the limit right now.\n"))
    (HERE / "deals.json").write_text(json.dumps({"scanned": now.isoformat(timespec="seconds"), "live_until": live_until and live_until.isoformat(timespec="seconds"),
                                                 "stats": stats, "settings": s, "deals": deals}, indent=1))
    if fresh:
        open_issue(f"{len(fresh)} card auction{'s' if len(fresh) > 1 else ''} under your max bid", report(fresh[:25]))
    seen.update({d["id"]: d["ends"].replace("Z", "+00:00") for d in fresh})
    seen_file.write_text(json.dumps(seen, indent=1))


def push():
    """Live mode only: send results to the page between scans."""
    git = lambda *a: subprocess.run(["git", *a], cwd=HERE).returncode
    git("add", "DEALS.md", "seen.json", "deals.json")
    if git("diff", "--cached", "--quiet"):
        git("commit", "-qm", "Update deals (live)")
        git("pull", "-q", "--rebase") or git("push", "-q")


def main():
    s = json.loads((HERE / "settings.json").read_text())
    cid, sec = (re.sub(r"\s", "", os.environ.get(k) or "") for k in ("EBAY_CLIENT_ID", "EBAY_CLIENT_SECRET"))
    if not (cid and sec):
        if os.environ.get("GITHUB_EVENT_NAME") == "schedule":
            return print("No eBay keys yet, so this hourly run was skipped.")
        sys.exit("Add EBAY_CLIENT_ID and EBAY_CLIENT_SECRET first. See README.md.")
    preview = os.environ.get("PREVIEW_HOURS", "").strip()
    if preview:
        s["minutes_ahead"] = min(48, float(preview)) * 60
    watch = read_watchlist(HERE / "watchlist.csv")
    if preview:
        return print("PREVIEW, nothing saved or sent.\n" + report(alertable(scan(sign_in(cid, sec, s), s, watch, datetime.now(timezone.utc))[0], s)))
    live = min(120, float(os.environ.get("LIVE_MINUTES", "").strip() or 0))
    start = time.monotonic()
    until = datetime.now(timezone.utc) + timedelta(minutes=live)
    ebay, signed_in, memo, pushed, last = sign_in(cid, sec, s), start, {}, 0, None
    while True:
        began = time.monotonic()
        if began - signed_in > 3600:
            ebay, signed_in, memo = sign_in(cid, sec, s), began, {}
        deals, stats = scan(ebay, s, watch, datetime.now(timezone.utc), memo)
        print(f"{stats} {ebay.calls} eBay calls", flush=True)
        if stats["errors"] and not stats["auctions"] and not live:
            sys.exit("Every search failed.")
        if not stats["errors"]:
            save(deals, stats, s, until if live else None)
            now_bids = [(d["id"], d["bid"], d["max"]) for d in deals]
            if live and (now_bids != last or began - pushed > 120):
                push()
                pushed, last = began, now_bids
        wait = 30 if not stats["errors"] else 120
        if time.monotonic() + wait > start + live * 60:
            return
        time.sleep(max(1, wait - (time.monotonic() - began)))


if __name__ == "__main__":
    main()
