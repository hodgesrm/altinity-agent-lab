# TOO_MANY_PARTS

Run both queries before you answer. The error message names the table as 'DB.TABLE (id)' after "in table". Replace DB with the part before the dot and TABLE with the part after it, without the id. This can be a different table from the one in the failed query: an insert also fills the tables of any materialized views, and fails if one of those does.

Query 1, the parts and partitions:

   SELECT count() AS parts, uniq(partition) AS partitions, sum(rows) AS total_rows FROM system.parts WHERE active AND database = 'DB' AND table = 'TABLE'

Query 2, the current partition key, and the SQL that replaces it:

   SELECT partition_key AS current_partition_key, format('CREATE TABLE {0}_new AS {0} ENGINE = {1} PARTITION BY toYYYYMM({2}) ORDER BY ({3}); INSERT INTO {0}_new SELECT * FROM {0}; EXCHANGE TABLES {0} AND {0}_new; DROP TABLE {0}_new;', concat(database, '.', name), engine, (SELECT name FROM system.columns WHERE database = 'DB' AND table = 'TABLE' AND type LIKE 'Date%' ORDER BY position LIMIT 1), sorting_key) AS fix FROM system.tables WHERE database = 'DB' AND name = 'TABLE'

## What the results mean

ClickHouse writes each insert as new parts, one for each partition that the rows fall in, and merges them later. It never merges parts from different partitions.

- About as many partitions as parts: the partition key is wrong, because it has too many different values. Name the current_partition_key from query 2. Merging can't help, and a higher limit only delays the problem.
- Few partitions but many parts: the application makes too many small inserts. The fix is larger batches, less often, and not the SQL below.

## Fix for a wrong partition key

A partition key can't be changed, so the data moves to a new table. The fix result of query 2 has the four statements for this: create the new table, copy the data to it, swap the two, and drop the old one. Copy them exactly, one per line. Tell the user to stop if any statement fails, because the last one deletes the old table.
