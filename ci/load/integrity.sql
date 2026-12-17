-- Intégrité après un test de charge : chaque règle ci-dessous doit donner 0 violation.
--
-- À lancer en admin PostgreSQL (un outil de test lit les trois schémas ; les services jamais, voir CONTRIBUTING.md) :
--   psql -v since=<dernier id de commande avant le test> -v hot=<produit disputé> -v hot_initial=<son stock avant>
--        -f ci/load/integrity.sql
-- Seules les commandes passées par le test (id > :since) sont vérifiées ; les commandes du seed n'ont pas de Saga.

\set ON_ERROR_STOP on
\pset footer off
\pset format aligned

WITH t AS (SELECT * FROM orders.orders WHERE id > :since),
items AS (SELECT order_id, sum(quantity) AS units FROM orders.order_items WHERE order_id > :since GROUP BY 1),
res AS (
  SELECT order_id,
         sum(quantity) FILTER (WHERE status = 'committed') AS committed,
         sum(quantity) FILTER (WHERE status = 'reserved') AS reserved,
         sum(quantity) FILTER (WHERE status = 'released') AS released,
         count(*) AS lines
  FROM inventory.reservations WHERE order_id > :since GROUP BY 1
),
pay AS (
  SELECT order_id, count(*) AS n,
         count(*) FILTER (WHERE status = 'succeeded') AS ok,
         count(*) FILTER (WHERE status = 'failed') AS ko,
         max(amount_cents) AS amount
  FROM payments.payments WHERE order_id > :since GROUP BY 1
),
order_events AS (
  SELECT (value -> 'payload' ->> 'order_id')::bigint AS order_id,
         count(*) FILTER (WHERE value ->> 'event_type' = 'order_created') AS created,
         count(*) FILTER (WHERE value ->> 'event_type' <> 'order_created') AS final
  FROM orders.outbox WHERE (value -> 'payload' ->> 'order_id')::bigint > :since GROUP BY 1
),
checks(rule, violations) AS (
  SELECT '01. every order reached a final status (none left pending)', count(*) FROM t WHERE status = 'pending'
  UNION ALL
  SELECT '02. paid = exactly one succeeded payment of the order total', count(*)
    FROM t LEFT JOIN pay ON pay.order_id = t.id
    WHERE t.status = 'paid' AND (pay.ok IS DISTINCT FROM 1 OR pay.amount <> t.total_cents)
  UNION ALL
  SELECT '03. paid = all its units committed, nothing still reserved or released', count(*)
    FROM t JOIN items ON items.order_id = t.id LEFT JOIN res ON res.order_id = t.id
    WHERE t.status = 'paid' AND (res.committed IS DISTINCT FROM items.units OR res.reserved IS NOT NULL OR res.released IS NOT NULL)
  UNION ALL
  SELECT '04. payment_failed = one refused payment, every unit released (compensation)', count(*)
    FROM t JOIN items ON items.order_id = t.id LEFT JOIN res ON res.order_id = t.id LEFT JOIN pay ON pay.order_id = t.id
    WHERE t.status = 'payment_failed'
      AND (pay.ko IS DISTINCT FROM 1 OR pay.ok <> 0 OR res.released IS DISTINCT FROM items.units
           OR res.committed IS NOT NULL OR res.reserved IS NOT NULL)
  UNION ALL
  SELECT '05. cancelled (out of stock) = no reservation and no payment', count(*)
    FROM t LEFT JOIN res ON res.order_id = t.id LEFT JOIN pay ON pay.order_id = t.id
    WHERE t.status = 'cancelled' AND (res.lines IS NOT NULL OR pay.n IS NOT NULL)
  UNION ALL
  SELECT '06. never two payments for one order (idempotency)', count(*) FROM pay WHERE n > 1
  UNION ALL
  SELECT '07. no reservation or payment for an order that does not exist', count(*)
    FROM (SELECT order_id FROM res UNION SELECT order_id FROM pay) x WHERE x.order_id NOT IN (SELECT id FROM t)
  UNION ALL
  SELECT '08. no stock line below zero', count(*) FROM inventory.stock WHERE quantity < 0
  UNION ALL
  SELECT '09. hot product: stock left + units sold = stock before the test (nothing oversold)',
    abs(:hot_initial - (SELECT coalesce(sum(quantity), 0) FROM inventory.stock WHERE product_id = :hot)
        - (SELECT coalesce(sum(quantity), 0) FROM inventory.reservations
           WHERE product_id = :hot AND order_id > :since AND status IN ('committed', 'reserved')))
  UNION ALL
  SELECT '10. one order_created and one final event per order', count(*)
    FROM t LEFT JOIN order_events e ON e.order_id = t.id WHERE e.created IS DISTINCT FROM 1 OR e.final IS DISTINCT FROM 1
  UNION ALL
  SELECT '11. every event published to Kafka (outbox empty)',
    (SELECT count(*) FROM orders.outbox WHERE published_at IS NULL)
    + (SELECT count(*) FROM inventory.outbox WHERE published_at IS NULL)
    + (SELECT count(*) FROM payments.outbox WHERE published_at IS NULL)
)
SELECT rule, violations FROM checks ORDER BY rule COLLATE "C";

-- ce qu'a fait le test, pour le rapport
SELECT status, count(*) AS orders, sum(total_cents) AS total_cents FROM orders.orders WHERE id > :since GROUP BY 1 ORDER BY 1;
