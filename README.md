# Card auction scanner

Checks eBay on a schedule for card auctions ending soon, works out a max bid that leaves your profit, and opens a GitHub issue for each new batch. It never bids. You place the bids yourself.

## Set it up

1. Join the eBay Developers Program at https://developer.ebay.com and create a Production keyset. If eBay asks about account deletion notifications, this bot stores no eBay user data.
2. In this repository, open Settings, Secrets and variables, Actions. Add `EBAY_CLIENT_ID` (App ID) and `EBAY_CLIENT_SECRET` (Cert ID). Never put them in a file.
3. Open Actions, Scan auctions, Run workflow.
4. Install the GitHub phone app and turn on notifications to get alerts.

## Live mode

Actions, Scan auctions, Run workflow, then enter 60 under Live mode. It scans every 30 seconds for that many minutes. Each hour uses roughly 400 to 500 of eBay's 5,000 daily calls.

## Where the value comes from

- **Your sold prices.** Add cards to `watchlist.csv`. This is the reliable one.
- **Buy It Now listings.** For other graded cards, it takes a low asking price from at least 4 matching listings and cuts 25%. Asking prices are not sales, so tap Sold prices before you bid.

Example watchlist row (made-up card and prices):

    card,sold_prices
    2023 Prizm Sample Player Silver #101 PSA 10,82 76 88 79

## Change the rules

Edit `settings.json`. Set `sales_tax_pct` to your own rate first.
