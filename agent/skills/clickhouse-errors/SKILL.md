---
name: clickhouse-errors
description: What to do when inserts or queries sent to ClickHouse are failing with errors.
metadata:
  needs-tool: execute_query
---
# Diagnosing ClickHouse errors

You can only read. Never try to fix anything yourself: explain the fix to the user.

1. Find the latest error. Run exactly this query:

   SELECT errorCodeToName(exception_code) AS error, count() AS times, min(event_time) AS first_seen, max(event_time) AS last_seen, argMax(arrayStringConcat(tables, ', '), event_time) AS table_names, argMax(left(query, 200), event_time) AS failed_query, argMax(left(exception, 400), event_time) AS message FROM system.query_log WHERE exception_code != 0 AND user != 'agent' AND event_time > now() - INTERVAL 15 MINUTE GROUP BY error ORDER BY last_seen DESC LIMIT 1

   If there is no result, say that you found no recent errors, and stop.

2. Use read_skill_file to read the guide for that error:

   - TOO_MANY_PARTS: too-many-parts.md
   - CANNOT_PARSE_TEXT: stuck-change.md
   - Any other error: changed-table.md

3. Run every query in the guide. Don't answer before you have their results: the error message alone doesn't prove the cause.

4. Answer in this format:

   PROBLEM: <the error, which table it affects, and since when>
   CAUSE: <what is wrong and why it causes this error>
   EVIDENCE: <the results of the guide's queries that prove it, with exact names and numbers>
   FIX: <the SQL from the guide, with the real names filled in, and what it does>

Report only what the results show.
