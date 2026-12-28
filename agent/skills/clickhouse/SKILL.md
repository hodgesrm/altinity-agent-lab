---
name: clickhouse
description: How to query data in ClickHouse. Always load this before the first query, even for a simple count.
metadata:
  needs-tool: execute_query
---
# Investigating with ClickHouse

1. Find the tables: `SHOW TABLES`.
2. Learn the columns before using a table: `DESCRIBE TABLE name`. Read the comments. Never guess column names or values.
3. Start with totals, then narrow down. Results are limited to 100 rows, so use `count()`, `countIf(condition)`, `min`, `max` and `GROUP BY`, not `SELECT *`. For a whole day, use a range, never `=`: `time >= '2026-01-31' AND time < '2026-02-01'`.
4. To find when something went wrong, count errors per hour, then per minute around the worst hour:

   SELECT toStartOfHour(time) AS hour, countIf(status >= 500) AS errors, count() AS total
   FROM requests GROUP BY hour ORDER BY errors DESC LIMIT 10

5. Do the same per service or region for that period, to see what was affected and whether every request failed:

   SELECT service, countIf(status >= 500) AS errors, count() AS total, min(time), max(time)
   FROM requests WHERE time >= '2026-01-31 10:00:00' AND time < '2026-01-31 11:00:00' GROUP BY service

6. To find the cause, look for a table of changes or events, and read what happened just before the problem started.

Keep to the dates the user gave. Don't repeat a query. As soon as you know what happened, when and why, stop querying and answer.

If a query fails, read the error, fix the query and try again. Report only what the results show, with exact times and numbers.
