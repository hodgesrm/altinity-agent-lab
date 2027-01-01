# CANNOT_PARSE_TEXT

A query fails to read a value that doesn't fit its column's type. This happens when a column was given a new type, but a value in it can't be converted. The change then never finishes.

Run both queries before you answer. Replace DB and TABLE with the names from the failed query.

Query 1, changes that have not finished:

   SELECT mutation_id, command, create_time, parts_to_do, left(latest_fail_reason, 200) AS reason FROM system.mutations WHERE database = 'DB' AND table = 'TABLE' AND NOT is_done

Query 2, recent changes to the table:

   SELECT event_time, user, query FROM system.query_log WHERE type = 'QueryFinish' AND query_kind = 'Alter' AND query LIKE '%DB.TABLE%' AND user != 'agent' ORDER BY event_time DESC LIMIT 3

## What the results mean

- Query 1 has a row: that change is stuck. Its command shows the type the column is being changed TO, and its reason names the value that can't be converted. So the cause is: "The change of COLUMN to NEW_TYPE can't finish, because the value BAD_VALUE isn't a valid NEW_TYPE."
- Query 2 shows how it happened. For example, a column became a String, a value that isn't a number was added, and then someone tried to change the column back.

If query 1 has no rows, the bad value is in the data being read or inserted, not in a stuck change. Say so, and don't give the SQL below.

## Fix for a stuck change

COLUMN and NEW_TYPE come from the stuck change's command. Give the user exactly these statements, in this order:

   KILL MUTATION WHERE database = 'DB' AND table = 'TABLE' AND NOT is_done;
   ALTER TABLE DB.TABLE MODIFY COLUMN COLUMN String;
   SELECT * FROM DB.TABLE WHERE accurateCastOrNull(COLUMN, 'NEW_TYPE') IS NULL;
   ALTER TABLE DB.TABLE DELETE WHERE accurateCastOrNull(COLUMN, 'NEW_TYPE') IS NULL SETTINGS mutations_sync = 1;
   ALTER TABLE DB.TABLE MODIFY COLUMN COLUMN NEW_TYPE;

Tell the user that the fourth statement deletes the bad rows, so they must look at the result of the third first, and correct those rows instead if they matter.
