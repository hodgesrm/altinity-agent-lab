-- Sample data: one week of requests to a small online shop, 1-7 December 2026 (UTC).
-- A bad configuration change takes checkout down on 5 December from 14:00 to 14:40.
-- The data is generated the same way every time.

CREATE DATABASE IF NOT EXISTS demo;

CREATE TABLE demo.requests
(
    time        DateTime('UTC')        COMMENT 'When the request arrived, UTC',
    service     LowCardinality(String) COMMENT 'checkout, search, catalog or login',
    region      LowCardinality(String) COMMENT 'us-east, eu-west or ap-south',
    status      UInt16                 COMMENT 'HTTP status: 200 is success, 500 and above are errors',
    duration_ms UInt32                 COMMENT 'Time taken to respond, in milliseconds'
)
ENGINE = MergeTree
ORDER BY (service, time)
COMMENT 'One row per HTTP request to the shop, 1-7 December 2026';

INSERT INTO demo.requests
WITH
    toDateTime('2026-12-01 00:00:00', 'UTC') + number * 3 AS t,
    ['checkout', 'search', 'catalog', 'login'][1 + cityHash64(number, 'service') % 4] AS s,
    s = 'checkout' AND t >= toDateTime('2026-12-05 14:00:00', 'UTC')
                   AND t <  toDateTime('2026-12-05 14:40:00', 'UTC') AS outage
SELECT
    t,
    s,
    ['us-east', 'eu-west', 'ap-south'][1 + cityHash64(number, 'region') % 3],
    multiIf(outage, 503, cityHash64(number, 'error') % 1000 < 5, 500, 200),
    if(outage, 5000, 20 + cityHash64(number, 'duration') % 180)
FROM numbers(7 * 24 * 3600 / 3);

CREATE TABLE demo.deployments
(
    time    DateTime('UTC')        COMMENT 'When the change went live, UTC',
    service LowCardinality(String) COMMENT 'The service that was changed',
    change  String                 COMMENT 'What was changed'
)
ENGINE = MergeTree
ORDER BY time
COMMENT 'Releases and configuration changes';

INSERT INTO demo.deployments VALUES
    ('2026-12-02 09:15:00', 'search',   'Release 4.2.0: faster suggestions'),
    ('2026-12-03 16:30:00', 'login',    'Release 2.8.1: security updates'),
    ('2026-12-05 13:59:00', 'checkout', 'Configuration change: new payment gateway address'),
    ('2026-12-05 14:40:00', 'checkout', 'Rollback of the payment gateway address'),
    ('2026-12-06 10:00:00', 'catalog',  'Release 3.1.0: larger product images');
