# Queries that fail after a table was changed

A query that used to work often fails because a column was renamed, removed or given another type.

Run both queries before you answer. Replace DB and TABLE with the names from the failed query.

Query 1, recent changes to the table:

   SELECT event_time, user, query FROM system.query_log WHERE type = 'QueryFinish' AND query_kind IN ('Alter', 'Rename', 'Drop', 'Create') AND query LIKE '%DB.TABLE%' AND user != 'agent' ORDER BY event_time DESC LIMIT 3

Query 2, the columns as they are now:

   SELECT name, type FROM system.columns WHERE database = 'DB' AND table = 'TABLE'

## What the results mean

The cause is a change that came just before the first error, and that affects a column the failed query uses. For example, sum() needs a number, so it fails after a column becomes a String. The table's CREATE statement in query 1 shows the original type.

If no change explains the error, say so. Report the error message and the columns, and don't guess.

## Fix for a changed type

COLUMN is the changed column and OLD_TYPE its original type. Give the user these statements:

   SELECT count() FROM DB.TABLE WHERE accurateCastOrNull(COLUMN, 'OLD_TYPE') IS NULL;
   ALTER TABLE DB.TABLE MODIFY COLUMN COLUMN OLD_TYPE;

The first counts values that can't be converted. Run the second only if that count is 0.
