-- GÉNÉRÉ par scripts/import_mice.py à partir de la fiche technique des souris gamer. Ne pas modifier à la main.

INSERT INTO orders.customers (name, email)
SELECT 'Client ' || i, 'client' || i || '@example.com' FROM generate_series(1, 50) AS i;

-- 60 commandes passées ces derniers jours, 1 à 3 souris chacune, prix réels du catalogue
WITH o AS (INSERT INTO orders.orders (customer_id, status, total_cents, created_at) VALUES (43, 'delivered', 5999, now() - interval '3 hours') RETURNING id, created_at)
INSERT INTO orders.order_items (order_id, order_created_at, product_id, quantity, unit_price_cents)
SELECT o.id, o.created_at, v.p, v.q, v.u FROM o, (VALUES (174, 1, 5999)) AS v(p, q, u);
WITH o AS (INSERT INTO orders.orders (customer_id, status, total_cents, created_at) VALUES (4, 'delivered', 5999, now() - interval '6 hours') RETURNING id, created_at)
INSERT INTO orders.order_items (order_id, order_created_at, product_id, quantity, unit_price_cents)
SELECT o.id, o.created_at, v.p, v.q, v.u FROM o, (VALUES (57, 1, 5999)) AS v(p, q, u);
WITH o AS (INSERT INTO orders.orders (customer_id, status, total_cents, created_at) VALUES (49, 'paid', 5998, now() - interval '9 hours') RETURNING id, created_at)
INSERT INTO orders.order_items (order_id, order_created_at, product_id, quantity, unit_price_cents)
SELECT o.id, o.created_at, v.p, v.q, v.u FROM o, (VALUES (78, 2, 2999)) AS v(p, q, u);
WITH o AS (INSERT INTO orders.orders (customer_id, status, total_cents, created_at) VALUES (48, 'preparing', 6999, now() - interval '12 hours') RETURNING id, created_at)
INSERT INTO orders.order_items (order_id, order_created_at, product_id, quantity, unit_price_cents)
SELECT o.id, o.created_at, v.p, v.q, v.u FROM o, (VALUES (84, 1, 6999)) AS v(p, q, u);
WITH o AS (INSERT INTO orders.orders (customer_id, status, total_cents, created_at) VALUES (15, 'delivered', 5999, now() - interval '15 hours') RETURNING id, created_at)
INSERT INTO orders.order_items (order_id, order_created_at, product_id, quantity, unit_price_cents)
SELECT o.id, o.created_at, v.p, v.q, v.u FROM o, (VALUES (34, 1, 5999)) AS v(p, q, u);
WITH o AS (INSERT INTO orders.orders (customer_id, status, total_cents, created_at) VALUES (26, 'paid', 9999, now() - interval '18 hours') RETURNING id, created_at)
INSERT INTO orders.order_items (order_id, order_created_at, product_id, quantity, unit_price_cents)
SELECT o.id, o.created_at, v.p, v.q, v.u FROM o, (VALUES (172, 1, 9999)) AS v(p, q, u);
WITH o AS (INSERT INTO orders.orders (customer_id, status, total_cents, created_at) VALUES (21, 'payment_failed', 25997, now() - interval '21 hours') RETURNING id, created_at)
INSERT INTO orders.order_items (order_id, order_created_at, product_id, quantity, unit_price_cents)
SELECT o.id, o.created_at, v.p, v.q, v.u FROM o, (VALUES (11, 1, 15999), (112, 2, 4999)) AS v(p, q, u);
WITH o AS (INSERT INTO orders.orders (customer_id, status, total_cents, created_at) VALUES (27, 'delivered', 14999, now() - interval '24 hours') RETURNING id, created_at)
INSERT INTO orders.order_items (order_id, order_created_at, product_id, quantity, unit_price_cents)
SELECT o.id, o.created_at, v.p, v.q, v.u FROM o, (VALUES (147, 1, 14999)) AS v(p, q, u);
WITH o AS (INSERT INTO orders.orders (customer_id, status, total_cents, created_at) VALUES (11, 'preparing', 9999, now() - interval '27 hours') RETURNING id, created_at)
INSERT INTO orders.order_items (order_id, order_created_at, product_id, quantity, unit_price_cents)
SELECT o.id, o.created_at, v.p, v.q, v.u FROM o, (VALUES (104, 1, 9999)) AS v(p, q, u);
WITH o AS (INSERT INTO orders.orders (customer_id, status, total_cents, created_at) VALUES (28, 'paid', 18997, now() - interval '30 hours') RETURNING id, created_at)
INSERT INTO orders.order_items (order_id, order_created_at, product_id, quantity, unit_price_cents)
SELECT o.id, o.created_at, v.p, v.q, v.u FROM o, (VALUES (159, 1, 6999), (118, 2, 5999)) AS v(p, q, u);
WITH o AS (INSERT INTO orders.orders (customer_id, status, total_cents, created_at) VALUES (20, 'preparing', 13998, now() - interval '33 hours') RETURNING id, created_at)
INSERT INTO orders.order_items (order_id, order_created_at, product_id, quantity, unit_price_cents)
SELECT o.id, o.created_at, v.p, v.q, v.u FROM o, (VALUES (63, 1, 8999), (112, 1, 4999)) AS v(p, q, u);
WITH o AS (INSERT INTO orders.orders (customer_id, status, total_cents, created_at) VALUES (41, 'payment_failed', 20998, now() - interval '36 hours') RETURNING id, created_at)
INSERT INTO orders.order_items (order_id, order_created_at, product_id, quantity, unit_price_cents)
SELECT o.id, o.created_at, v.p, v.q, v.u FROM o, (VALUES (57, 1, 5999), (86, 1, 14999)) AS v(p, q, u);
WITH o AS (INSERT INTO orders.orders (customer_id, status, total_cents, created_at) VALUES (23, 'preparing', 4999, now() - interval '39 hours') RETURNING id, created_at)
INSERT INTO orders.order_items (order_id, order_created_at, product_id, quantity, unit_price_cents)
SELECT o.id, o.created_at, v.p, v.q, v.u FROM o, (VALUES (131, 1, 4999)) AS v(p, q, u);
WITH o AS (INSERT INTO orders.orders (customer_id, status, total_cents, created_at) VALUES (12, 'paid', 13998, now() - interval '42 hours') RETURNING id, created_at)
INSERT INTO orders.order_items (order_id, order_created_at, product_id, quantity, unit_price_cents)
SELECT o.id, o.created_at, v.p, v.q, v.u FROM o, (VALUES (166, 1, 8999), (38, 1, 4999)) AS v(p, q, u);
WITH o AS (INSERT INTO orders.orders (customer_id, status, total_cents, created_at) VALUES (12, 'paid', 7999, now() - interval '45 hours') RETURNING id, created_at)
INSERT INTO orders.order_items (order_id, order_created_at, product_id, quantity, unit_price_cents)
SELECT o.id, o.created_at, v.p, v.q, v.u FROM o, (VALUES (195, 1, 7999)) AS v(p, q, u);
WITH o AS (INSERT INTO orders.orders (customer_id, status, total_cents, created_at) VALUES (42, 'delivered', 15497, now() - interval '48 hours') RETURNING id, created_at)
INSERT INTO orders.order_items (order_id, order_created_at, product_id, quantity, unit_price_cents)
SELECT o.id, o.created_at, v.p, v.q, v.u FROM o, (VALUES (161, 1, 3999), (127, 1, 4999), (119, 1, 6499)) AS v(p, q, u);
WITH o AS (INSERT INTO orders.orders (customer_id, status, total_cents, created_at) VALUES (21, 'delivered', 10999, now() - interval '51 hours') RETURNING id, created_at)
INSERT INTO orders.order_items (order_id, order_created_at, product_id, quantity, unit_price_cents)
SELECT o.id, o.created_at, v.p, v.q, v.u FROM o, (VALUES (160, 1, 10999)) AS v(p, q, u);
WITH o AS (INSERT INTO orders.orders (customer_id, status, total_cents, created_at) VALUES (20, 'delivered', 2999, now() - interval '54 hours') RETURNING id, created_at)
INSERT INTO orders.order_items (order_id, order_created_at, product_id, quantity, unit_price_cents)
SELECT o.id, o.created_at, v.p, v.q, v.u FROM o, (VALUES (18, 1, 2999)) AS v(p, q, u);
WITH o AS (INSERT INTO orders.orders (customer_id, status, total_cents, created_at) VALUES (29, 'preparing', 9998, now() - interval '57 hours') RETURNING id, created_at)
INSERT INTO orders.order_items (order_id, order_created_at, product_id, quantity, unit_price_cents)
SELECT o.id, o.created_at, v.p, v.q, v.u FROM o, (VALUES (152, 1, 6999), (15, 1, 2999)) AS v(p, q, u);
WITH o AS (INSERT INTO orders.orders (customer_id, status, total_cents, created_at) VALUES (42, 'paid', 9999, now() - interval '60 hours') RETURNING id, created_at)
INSERT INTO orders.order_items (order_id, order_created_at, product_id, quantity, unit_price_cents)
SELECT o.id, o.created_at, v.p, v.q, v.u FROM o, (VALUES (95, 1, 9999)) AS v(p, q, u);
WITH o AS (INSERT INTO orders.orders (customer_id, status, total_cents, created_at) VALUES (36, 'delivered', 16498, now() - interval '63 hours') RETURNING id, created_at)
INSERT INTO orders.order_items (order_id, order_created_at, product_id, quantity, unit_price_cents)
SELECT o.id, o.created_at, v.p, v.q, v.u FROM o, (VALUES (24, 1, 7499), (158, 1, 8999)) AS v(p, q, u);
WITH o AS (INSERT INTO orders.orders (customer_id, status, total_cents, created_at) VALUES (39, 'payment_failed', 33996, now() - interval '66 hours') RETURNING id, created_at)
INSERT INTO orders.order_items (order_id, order_created_at, product_id, quantity, unit_price_cents)
SELECT o.id, o.created_at, v.p, v.q, v.u FROM o, (VALUES (190, 2, 6999), (11, 1, 15999), (116, 1, 3999)) AS v(p, q, u);
WITH o AS (INSERT INTO orders.orders (customer_id, status, total_cents, created_at) VALUES (7, 'preparing', 15998, now() - interval '69 hours') RETURNING id, created_at)
INSERT INTO orders.order_items (order_id, order_created_at, product_id, quantity, unit_price_cents)
SELECT o.id, o.created_at, v.p, v.q, v.u FROM o, (VALUES (39, 2, 7999)) AS v(p, q, u);
WITH o AS (INSERT INTO orders.orders (customer_id, status, total_cents, created_at) VALUES (16, 'paid', 9998, now() - interval '72 hours') RETURNING id, created_at)
INSERT INTO orders.order_items (order_id, order_created_at, product_id, quantity, unit_price_cents)
SELECT o.id, o.created_at, v.p, v.q, v.u FROM o, (VALUES (88, 1, 3999), (183, 1, 5999)) AS v(p, q, u);
WITH o AS (INSERT INTO orders.orders (customer_id, status, total_cents, created_at) VALUES (19, 'preparing', 12998, now() - interval '75 hours') RETURNING id, created_at)
INSERT INTO orders.order_items (order_id, order_created_at, product_id, quantity, unit_price_cents)
SELECT o.id, o.created_at, v.p, v.q, v.u FROM o, (VALUES (113, 1, 7999), (135, 1, 4999)) AS v(p, q, u);
WITH o AS (INSERT INTO orders.orders (customer_id, status, total_cents, created_at) VALUES (41, 'paid', 14999, now() - interval '78 hours') RETURNING id, created_at)
INSERT INTO orders.order_items (order_id, order_created_at, product_id, quantity, unit_price_cents)
SELECT o.id, o.created_at, v.p, v.q, v.u FROM o, (VALUES (87, 1, 14999)) AS v(p, q, u);
WITH o AS (INSERT INTO orders.orders (customer_id, status, total_cents, created_at) VALUES (44, 'delivered', 4999, now() - interval '81 hours') RETURNING id, created_at)
INSERT INTO orders.order_items (order_id, order_created_at, product_id, quantity, unit_price_cents)
SELECT o.id, o.created_at, v.p, v.q, v.u FROM o, (VALUES (17, 1, 4999)) AS v(p, q, u);
WITH o AS (INSERT INTO orders.orders (customer_id, status, total_cents, created_at) VALUES (39, 'delivered', 3999, now() - interval '84 hours') RETURNING id, created_at)
INSERT INTO orders.order_items (order_id, order_created_at, product_id, quantity, unit_price_cents)
SELECT o.id, o.created_at, v.p, v.q, v.u FROM o, (VALUES (65, 1, 3999)) AS v(p, q, u);
WITH o AS (INSERT INTO orders.orders (customer_id, status, total_cents, created_at) VALUES (20, 'preparing', 19998, now() - interval '87 hours') RETURNING id, created_at)
INSERT INTO orders.order_items (order_id, order_created_at, product_id, quantity, unit_price_cents)
SELECT o.id, o.created_at, v.p, v.q, v.u FROM o, (VALUES (86, 1, 14999), (21, 1, 4999)) AS v(p, q, u);
WITH o AS (INSERT INTO orders.orders (customer_id, status, total_cents, created_at) VALUES (36, 'payment_failed', 26497, now() - interval '90 hours') RETURNING id, created_at)
INSERT INTO orders.order_items (order_id, order_created_at, product_id, quantity, unit_price_cents)
SELECT o.id, o.created_at, v.p, v.q, v.u FROM o, (VALUES (179, 1, 6499), (170, 1, 11999), (101, 1, 7999)) AS v(p, q, u);
WITH o AS (INSERT INTO orders.orders (customer_id, status, total_cents, created_at) VALUES (45, 'delivered', 6999, now() - interval '93 hours') RETURNING id, created_at)
INSERT INTO orders.order_items (order_id, order_created_at, product_id, quantity, unit_price_cents)
SELECT o.id, o.created_at, v.p, v.q, v.u FROM o, (VALUES (85, 1, 6999)) AS v(p, q, u);
WITH o AS (INSERT INTO orders.orders (customer_id, status, total_cents, created_at) VALUES (43, 'payment_failed', 20997, now() - interval '96 hours') RETURNING id, created_at)
INSERT INTO orders.order_items (order_id, order_created_at, product_id, quantity, unit_price_cents)
SELECT o.id, o.created_at, v.p, v.q, v.u FROM o, (VALUES (190, 2, 6999), (176, 1, 6999)) AS v(p, q, u);
WITH o AS (INSERT INTO orders.orders (customer_id, status, total_cents, created_at) VALUES (12, 'preparing', 5999, now() - interval '99 hours') RETURNING id, created_at)
INSERT INTO orders.order_items (order_id, order_created_at, product_id, quantity, unit_price_cents)
SELECT o.id, o.created_at, v.p, v.q, v.u FROM o, (VALUES (93, 1, 5999)) AS v(p, q, u);
WITH o AS (INSERT INTO orders.orders (customer_id, status, total_cents, created_at) VALUES (7, 'preparing', 18996, now() - interval '102 hours') RETURNING id, created_at)
INSERT INTO orders.order_items (order_id, order_created_at, product_id, quantity, unit_price_cents)
SELECT o.id, o.created_at, v.p, v.q, v.u FROM o, (VALUES (88, 1, 3999), (197, 2, 4999), (125, 1, 4999)) AS v(p, q, u);
WITH o AS (INSERT INTO orders.orders (customer_id, status, total_cents, created_at) VALUES (3, 'delivered', 7999, now() - interval '105 hours') RETURNING id, created_at)
INSERT INTO orders.order_items (order_id, order_created_at, product_id, quantity, unit_price_cents)
SELECT o.id, o.created_at, v.p, v.q, v.u FROM o, (VALUES (139, 1, 7999)) AS v(p, q, u);
WITH o AS (INSERT INTO orders.orders (customer_id, status, total_cents, created_at) VALUES (25, 'delivered', 4999, now() - interval '108 hours') RETURNING id, created_at)
INSERT INTO orders.order_items (order_id, order_created_at, product_id, quantity, unit_price_cents)
SELECT o.id, o.created_at, v.p, v.q, v.u FROM o, (VALUES (197, 1, 4999)) AS v(p, q, u);
WITH o AS (INSERT INTO orders.orders (customer_id, status, total_cents, created_at) VALUES (11, 'delivered', 4749, now() - interval '111 hours') RETURNING id, created_at)
INSERT INTO orders.order_items (order_id, order_created_at, product_id, quantity, unit_price_cents)
SELECT o.id, o.created_at, v.p, v.q, v.u FROM o, (VALUES (47, 1, 4749)) AS v(p, q, u);
WITH o AS (INSERT INTO orders.orders (customer_id, status, total_cents, created_at) VALUES (29, 'payment_failed', 21998, now() - interval '114 hours') RETURNING id, created_at)
INSERT INTO orders.order_items (order_id, order_created_at, product_id, quantity, unit_price_cents)
SELECT o.id, o.created_at, v.p, v.q, v.u FROM o, (VALUES (12, 1, 6999), (106, 1, 14999)) AS v(p, q, u);
WITH o AS (INSERT INTO orders.orders (customer_id, status, total_cents, created_at) VALUES (15, 'preparing', 5999, now() - interval '117 hours') RETURNING id, created_at)
INSERT INTO orders.order_items (order_id, order_created_at, product_id, quantity, unit_price_cents)
SELECT o.id, o.created_at, v.p, v.q, v.u FROM o, (VALUES (193, 1, 5999)) AS v(p, q, u);
WITH o AS (INSERT INTO orders.orders (customer_id, status, total_cents, created_at) VALUES (13, 'preparing', 9998, now() - interval '120 hours') RETURNING id, created_at)
INSERT INTO orders.order_items (order_id, order_created_at, product_id, quantity, unit_price_cents)
SELECT o.id, o.created_at, v.p, v.q, v.u FROM o, (VALUES (80, 2, 4999)) AS v(p, q, u);
WITH o AS (INSERT INTO orders.orders (customer_id, status, total_cents, created_at) VALUES (30, 'payment_failed', 29998, now() - interval '123 hours') RETURNING id, created_at)
INSERT INTO orders.order_items (order_id, order_created_at, product_id, quantity, unit_price_cents)
SELECT o.id, o.created_at, v.p, v.q, v.u FROM o, (VALUES (147, 2, 14999)) AS v(p, q, u);
WITH o AS (INSERT INTO orders.orders (customer_id, status, total_cents, created_at) VALUES (13, 'payment_failed', 23997, now() - interval '126 hours') RETURNING id, created_at)
INSERT INTO orders.order_items (order_id, order_created_at, product_id, quantity, unit_price_cents)
SELECT o.id, o.created_at, v.p, v.q, v.u FROM o, (VALUES (98, 1, 7999), (129, 2, 7999)) AS v(p, q, u);
WITH o AS (INSERT INTO orders.orders (customer_id, status, total_cents, created_at) VALUES (36, 'preparing', 9998, now() - interval '129 hours') RETURNING id, created_at)
INSERT INTO orders.order_items (order_id, order_created_at, product_id, quantity, unit_price_cents)
SELECT o.id, o.created_at, v.p, v.q, v.u FROM o, (VALUES (36, 1, 5999), (65, 1, 3999)) AS v(p, q, u);
WITH o AS (INSERT INTO orders.orders (customer_id, status, total_cents, created_at) VALUES (18, 'paid', 16997, now() - interval '132 hours') RETURNING id, created_at)
INSERT INTO orders.order_items (order_id, order_created_at, product_id, quantity, unit_price_cents)
SELECT o.id, o.created_at, v.p, v.q, v.u FROM o, (VALUES (183, 2, 5999), (133, 1, 4999)) AS v(p, q, u);
WITH o AS (INSERT INTO orders.orders (customer_id, status, total_cents, created_at) VALUES (6, 'preparing', 6999, now() - interval '135 hours') RETURNING id, created_at)
INSERT INTO orders.order_items (order_id, order_created_at, product_id, quantity, unit_price_cents)
SELECT o.id, o.created_at, v.p, v.q, v.u FROM o, (VALUES (132, 1, 6999)) AS v(p, q, u);
WITH o AS (INSERT INTO orders.orders (customer_id, status, total_cents, created_at) VALUES (4, 'preparing', 19996, now() - interval '138 hours') RETURNING id, created_at)
INSERT INTO orders.order_items (order_id, order_created_at, product_id, quantity, unit_price_cents)
SELECT o.id, o.created_at, v.p, v.q, v.u FROM o, (VALUES (57, 2, 5999), (116, 2, 3999)) AS v(p, q, u);
WITH o AS (INSERT INTO orders.orders (customer_id, status, total_cents, created_at) VALUES (24, 'paid', 7999, now() - interval '141 hours') RETURNING id, created_at)
INSERT INTO orders.order_items (order_id, order_created_at, product_id, quantity, unit_price_cents)
SELECT o.id, o.created_at, v.p, v.q, v.u FROM o, (VALUES (96, 1, 7999)) AS v(p, q, u);
WITH o AS (INSERT INTO orders.orders (customer_id, status, total_cents, created_at) VALUES (42, 'delivered', 11998, now() - interval '144 hours') RETURNING id, created_at)
INSERT INTO orders.order_items (order_id, order_created_at, product_id, quantity, unit_price_cents)
SELECT o.id, o.created_at, v.p, v.q, v.u FROM o, (VALUES (82, 2, 5999)) AS v(p, q, u);
WITH o AS (INSERT INTO orders.orders (customer_id, status, total_cents, created_at) VALUES (31, 'preparing', 4999, now() - interval '147 hours') RETURNING id, created_at)
INSERT INTO orders.order_items (order_id, order_created_at, product_id, quantity, unit_price_cents)
SELECT o.id, o.created_at, v.p, v.q, v.u FROM o, (VALUES (38, 1, 4999)) AS v(p, q, u);
WITH o AS (INSERT INTO orders.orders (customer_id, status, total_cents, created_at) VALUES (29, 'preparing', 5999, now() - interval '150 hours') RETURNING id, created_at)
INSERT INTO orders.order_items (order_id, order_created_at, product_id, quantity, unit_price_cents)
SELECT o.id, o.created_at, v.p, v.q, v.u FROM o, (VALUES (36, 1, 5999)) AS v(p, q, u);
WITH o AS (INSERT INTO orders.orders (customer_id, status, total_cents, created_at) VALUES (10, 'paid', 4999, now() - interval '153 hours') RETURNING id, created_at)
INSERT INTO orders.order_items (order_id, order_created_at, product_id, quantity, unit_price_cents)
SELECT o.id, o.created_at, v.p, v.q, v.u FROM o, (VALUES (21, 1, 4999)) AS v(p, q, u);
WITH o AS (INSERT INTO orders.orders (customer_id, status, total_cents, created_at) VALUES (8, 'preparing', 5999, now() - interval '156 hours') RETURNING id, created_at)
INSERT INTO orders.order_items (order_id, order_created_at, product_id, quantity, unit_price_cents)
SELECT o.id, o.created_at, v.p, v.q, v.u FROM o, (VALUES (187, 1, 5999)) AS v(p, q, u);
WITH o AS (INSERT INTO orders.orders (customer_id, status, total_cents, created_at) VALUES (40, 'delivered', 11998, now() - interval '159 hours') RETURNING id, created_at)
INSERT INTO orders.order_items (order_id, order_created_at, product_id, quantity, unit_price_cents)
SELECT o.id, o.created_at, v.p, v.q, v.u FROM o, (VALUES (61, 1, 8999), (78, 1, 2999)) AS v(p, q, u);
WITH o AS (INSERT INTO orders.orders (customer_id, status, total_cents, created_at) VALUES (39, 'preparing', 2999, now() - interval '162 hours') RETURNING id, created_at)
INSERT INTO orders.order_items (order_id, order_created_at, product_id, quantity, unit_price_cents)
SELECT o.id, o.created_at, v.p, v.q, v.u FROM o, (VALUES (29, 1, 2999)) AS v(p, q, u);
WITH o AS (INSERT INTO orders.orders (customer_id, status, total_cents, created_at) VALUES (46, 'paid', 3999, now() - interval '165 hours') RETURNING id, created_at)
INSERT INTO orders.order_items (order_id, order_created_at, product_id, quantity, unit_price_cents)
SELECT o.id, o.created_at, v.p, v.q, v.u FROM o, (VALUES (162, 1, 3999)) AS v(p, q, u);
WITH o AS (INSERT INTO orders.orders (customer_id, status, total_cents, created_at) VALUES (16, 'preparing', 3999, now() - interval '168 hours') RETURNING id, created_at)
INSERT INTO orders.order_items (order_id, order_created_at, product_id, quantity, unit_price_cents)
SELECT o.id, o.created_at, v.p, v.q, v.u FROM o, (VALUES (110, 1, 3999)) AS v(p, q, u);
WITH o AS (INSERT INTO orders.orders (customer_id, status, total_cents, created_at) VALUES (34, 'paid', 4999, now() - interval '171 hours') RETURNING id, created_at)
INSERT INTO orders.order_items (order_id, order_created_at, product_id, quantity, unit_price_cents)
SELECT o.id, o.created_at, v.p, v.q, v.u FROM o, (VALUES (48, 1, 4999)) AS v(p, q, u);
WITH o AS (INSERT INTO orders.orders (customer_id, status, total_cents, created_at) VALUES (31, 'preparing', 18996, now() - interval '174 hours') RETURNING id, created_at)
INSERT INTO orders.order_items (order_id, order_created_at, product_id, quantity, unit_price_cents)
SELECT o.id, o.created_at, v.p, v.q, v.u FROM o, (VALUES (18, 1, 2999), (135, 2, 4999), (140, 1, 5999)) AS v(p, q, u);
WITH o AS (INSERT INTO orders.orders (customer_id, status, total_cents, created_at) VALUES (48, 'preparing', 11998, now() - interval '177 hours') RETURNING id, created_at)
INSERT INTO orders.order_items (order_id, order_created_at, product_id, quantity, unit_price_cents)
SELECT o.id, o.created_at, v.p, v.q, v.u FROM o, (VALUES (100, 2, 5999)) AS v(p, q, u);
WITH o AS (INSERT INTO orders.orders (customer_id, status, total_cents, created_at) VALUES (43, 'delivered', 2999, now() - interval '180 hours') RETURNING id, created_at)
INSERT INTO orders.order_items (order_id, order_created_at, product_id, quantity, unit_price_cents)
SELECT o.id, o.created_at, v.p, v.q, v.u FROM o, (VALUES (18, 1, 2999)) AS v(p, q, u);
