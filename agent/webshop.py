#!/usr/bin/env python3
"""A small online shop that writes to ClickHouse, and can be broken on purpose.

    python3 webshop.py run          # take orders and run reports until Ctrl-C
    python3 webshop.py break mv     # in another terminal: release a bad change
    python3 webshop.py break --help # what each bad change does
    python3 webshop.py reset        # start again with a healthy shop
"""
import argparse
import json
import random
import re
import sys
import textwrap
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

ENV_FILE = Path(__file__).resolve().parent.parent / "clickhouse" / ".env"
PAUSE = 0.5  # seconds between rounds of work
PRODUCTS = {"keyboard": 49.90, "mouse": 19.95, "monitor": 229.00, "cable": 7.50}
PAGES = ["/", "/search", "/product", "/cart"]

ORDERS = """
    CREATE TABLE shop.orders (
        order_id UInt64,
        time     DateTime('UTC'),
        user_id  UInt32,
        product  LowCardinality(String),
        amount   Decimal(10, 2)
    ) ENGINE = MergeTree PARTITION BY toYYYYMM(time) ORDER BY (time, order_id)"""
PAGE_VIEWS = """
    CREATE TABLE shop.page_views (
        time    DateTime('UTC'),
        user_id UInt32,
        page    LowCardinality(String)
    ) ENGINE = MergeTree PARTITION BY {partition} ORDER BY (time, user_id)
    SETTINGS max_parts_in_total = 1000"""  # low, so that problems show quickly
PER_MINUTE = """
    CREATE TABLE shop.page_views_per_minute (
        minute          DateTime('UTC'),
        user_id         UInt32,
        views           SimpleAggregateFunction(sum, UInt64),
        unique_pages    AggregateFunction(uniq, LowCardinality(String)),
        unique_visitors AggregateFunction(uniq, UInt32)
    ) ENGINE = AggregatingMergeTree PARTITION BY user_id ORDER BY (minute, user_id)
    SETTINGS max_parts_in_total = 1000"""
PER_MINUTE_VIEW = """
    CREATE MATERIALIZED VIEW shop.page_views_per_minute_mv TO shop.page_views_per_minute AS
    SELECT toStartOfMinute(time) AS minute, user_id, count() AS views,
           uniqState(page) AS unique_pages, uniqState(user_id) AS unique_visitors
    FROM shop.page_views GROUP BY minute, user_id"""

SETUP = ["DROP DATABASE IF EXISTS shop SYNC", "CREATE DATABASE shop", ORDERS,
         PAGE_VIEWS.format(partition="toYYYYMM(time)")]

# Each is a bad release: its purpose, what the help says about it, and the statements it runs
BREAKS = {
    "mv": ("summarizes page views per minute in a materialized view",
           """Adds a materialized view that counts views, unique pages and unique visitors
           per minute. Its table is partitioned by user_id. Within about 15 seconds, new
           page views fail. Based on a real case from Altinity support.""",
           ["DROP VIEW IF EXISTS shop.page_views_per_minute_mv SYNC",
            "DROP TABLE IF EXISTS shop.page_views_per_minute SYNC", PER_MINUTE, PER_MINUTE_VIEW]),
    "parts": ("speeds up page view lookups by user",
              """Creates the page_views table again, partitioned by user_id. This deletes the
              page views so far. Within about 15 seconds, new page views fail.""",
              ["DROP TABLE shop.page_views SYNC", PAGE_VIEWS.format(partition="user_id")]),
    "upgrade": ("lets orders hold amounts in any currency",
                """Changes the amount column of the orders table from a number to text. Orders
                still work, but the sales report fails at once.""",
                ["ALTER TABLE shop.orders MODIFY COLUMN amount String"]),
    "rollback": ("lets orders hold amounts in any currency, and then rolled it back",
                 """Makes the same change as upgrade, takes an order with the amount "N/A", and
                 then tries to change the column back. That never finishes, and the sales
                 report fails at once. The hardest to fix.""",
                 ["ALTER TABLE shop.orders MODIFY COLUMN amount String",
                  "INSERT INTO shop.orders VALUES (1, now(), 7, 'cable', 'N/A')",
                  # Don't wait for the change to finish, because it never will
                  "ALTER TABLE shop.orders MODIFY COLUMN amount Decimal(10, 2) "
                  "SETTINGS alter_sync = 0, mutations_sync = 0"]),
}


class ShopError(RuntimeError):
    pass


def password():
    try:
        found = re.search(r"^APP_PASSWORD=(\S+)", ENV_FILE.read_text(), re.M)
    except OSError:
        found = None
    if not found:
        raise ShopError(f"No APP_PASSWORD in {ENV_FILE}. See 'Troubleshooting' in README.md.")
    return found[1]


class Database:
    def __init__(self, url, secret):
        self.url = url.rstrip("/")
        self.headers = {"X-ClickHouse-User": "app", "X-ClickHouse-Key": secret}

    def run(self, sql, rows=None):
        """Run a statement. For an INSERT, `rows` is a list of dicts."""
        if rows is None:
            url, body = self.url, sql
        else:
            url = self.url + "/?" + urllib.parse.urlencode({"query": sql + " FORMAT JSONEachRow"})
            body = "\n".join(map(json.dumps, rows))
        try:
            request = urllib.request.Request(url, body.encode(), self.headers)
            with urllib.request.urlopen(request, timeout=60) as resp:
                return resp.read().decode().strip()
        except urllib.error.HTTPError as e:
            with e:
                raise ShopError(e.read().decode(errors="replace").strip()) from None
        except OSError as e:
            raise ShopError(f"Cannot reach ClickHouse at {self.url}: "
                            f"{getattr(e, 'reason', e)}") from None


def order_rows(number):
    rows = []
    for i in range(5):
        product = random.choice(list(PRODUCTS))
        rows.append({"order_id": number * 5 + i, "time": int(time.time()),
                     "user_id": random.randrange(100_000), "product": product,
                     "amount": f"{PRODUCTS[product]:.2f}"})
    return rows


def view_rows():
    return [{"time": int(time.time()), "user_id": random.randrange(100_000),
             "page": random.choice(PAGES)} for _ in range(50)]


def work(db, number):
    """One round of the shop's work. Returns {task: error, or None if it worked}."""
    tasks = {
        "orders": lambda: db.run("INSERT INTO shop.orders", order_rows(number)),
        "page views": lambda: db.run("INSERT INTO shop.page_views", view_rows()),
        "sales report": lambda: db.run(
            "SELECT product, sum(amount) AS sales FROM shop.orders GROUP BY product"),
        "traffic report": lambda: db.run(
            "SELECT page, count() AS views FROM shop.page_views GROUP BY page"),
    }
    results = {}
    for name, task in tasks.items():
        try:
            task()
            results[name] = None
        except ShopError as e:
            results[name] = str(e)
    return results


def run(db, seconds=None):
    """Work until Ctrl-C, or for a number of seconds. Returns {task: [successes, failures]}."""
    if db.run("EXISTS TABLE shop.orders") == "0":
        reset(db)
    totals, last, number = {}, None, int(time.time())
    end = None if seconds is None else time.monotonic() + seconds
    try:
        while end is None or time.monotonic() < end:
            results = work(db, number)
            number += 1
            for name, error in results.items():
                totals.setdefault(name, [0, 0])[error is not None] += 1
            state = {name: error is None for name, error in results.items()}
            if state != last:  # print only changes, to keep the output short
                clock = time.strftime("%H:%M:%S")
                print(f"{clock}  " + "  ".join(f"{name} {'ok' if ok else 'FAILED'}"
                                               for name, ok in state.items()), flush=True)
                for name, error in results.items():
                    if error and (last is None or last[name]):
                        print(f"          {name}: {error[:200]}...", flush=True)
                last = state
            time.sleep(PAUSE)
    except KeyboardInterrupt:
        print()
    for name, (good, bad) in totals.items():
        print(f"{name + ':':16}{good} worked, {bad} failed")
    return totals


def reset(db):
    for statement in SETUP:
        db.run(statement)
    print("The shop's tables are new and healthy.")


def break_help():
    text = "Release a bad change while 'webshop.py run' is running in another terminal.\n"
    for name, (_, effect, _) in BREAKS.items():
        text += "\n" + textwrap.fill(" ".join(effect.split()), 78, initial_indent=f"  {name:10}",
                                     subsequent_indent=" " * 12) + "\n"
    return text + "\nTo undo any of them, use 'webshop.py reset'. It deletes the shop's data."


def main():
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--url", default="http://localhost:8123", help="ClickHouse's HTTP address")
    commands = parser.add_subparsers(dest="command", required=True)
    runner = commands.add_parser("run", help="take orders and run reports")
    runner.add_argument("--seconds", type=float, help="stop after this long (default: at Ctrl-C)")
    breaker = commands.add_parser("break", help="release a bad change; see 'break --help'",
                                  description=break_help(),
                                  formatter_class=argparse.RawDescriptionHelpFormatter)
    breaker.add_argument("what", choices=BREAKS, help="the change to release")
    commands.add_parser("reset", help="start again with a healthy shop")
    args = parser.parse_args()
    try:
        db = Database(args.url, password())
        if args.command == "run":
            run(db, args.seconds)
        elif args.command == "reset":
            reset(db)
        else:
            purpose, _, statements = BREAKS[args.what]
            if db.run("EXISTS TABLE shop.orders") == "0":
                raise ShopError("Start the shop first: python3 webshop.py run")
            for statement in statements:
                db.run(statement)
            print(f"Released a change that {purpose}. What could go wrong?")
    except ShopError as e:
        sys.exit(str(e))


if __name__ == "__main__":
    main()
