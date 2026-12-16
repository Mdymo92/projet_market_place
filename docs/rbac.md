# Roles and rights (RBAC)

Source of truth in code: `app/security/rbac.py`, identical in every service (edited in `services/orders-service`, copied by `scripts/sync_service_kit.py`). It follows the rights matrix of the brief plus the teacher's note on customers; `ci/tests/test_rbac_matrix.py` checks it row by row. Kong refuses a missing or expired token (401); each service refuses a role that is not allowed (403) and logs the refusal (who, what, when).

## Who logs in when

- **Staff** (admin, catalog_manager, analyst, logistics): log in before anything else. Without a valid token, Kong answers 401 on every route except login.
- **Customers**: browse the site and the catalog without an account. They sign up (`POST /v1/auth/register`) or log in only to order, because every order belongs to an identified customer. Same mechanism as staff: login gives a JWT, Kong checks the token (401), each service checks the role (403).
- **Visitors** (no token): only the catalog route lets them through (Kong jwt plugin with an `anonymous` consumer). The catalog service gives them the pseudo role `anonymous`, which only allows reading active products. A token that is sent must still be valid, else 401.

## Matrix

| Action | admin | catalog_manager | analyst | logistics | service_account | customer | visitor |
| --- | :-: | :-: | :-: | :-: | :-: | :-: | :-: |
| Create and delete users, assign roles (`POST /v1/admin/users`, `DELETE /v1/admin/users/{id}`, `/v1/admin/roles`) | ✓ | | | | | | |
| Sign up as a customer (`POST /v1/auth/register`) | | | | | | | ✓ |
| Read all orders (`GET /v1/orders`) | ✓ | | ✓ | ✓ | ✓ | | |
| Read **own** orders only (`orders:read_own`) | | | | | | ✓ | |
| Create an order | ✓ | | | | ✓ | ✓ own | |
| Read catalog | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ active | ✓ active |
| "Souris similaires" of a product (`GET /v1/dashboard/products/{id}/similar`, `catalog:read`) | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | (token needed: Kong) |
| Create / edit products | ✓ | ✓ | | | | | |
| Read stock and warehouses | ✓ | | ✓ | ✓ | ✓ | | |
| Change stock (`PUT /v1/inventory/{id}`) | ✓ | | | ✓ | ✓ | | |
| Reserve / release stock (Saga) | ✓ | | | | ✓ | | |
| Create a payment | | | | | ✓ | | |
| Read payments | ✓ | | ✓ | | | | |
| Dashboard KPIs (tab 1) | ✓ | ✓ | ✓ | ✓ | | | |
| Alerts, low stock, logistics (tabs 1, 4) | ✓ | | ✓ | ✓ | | | |
| Services health and performance KPIs (tab 5) | ✓ | | | | | | |

The web app shows this matrix to admins in tab 6 "Accès & rôles", with the users and the two admin routes (`ui/src/lib/access.ts`: a test fails if it differs from this table).

"Own" is checked by the orders service, not only by the role: the customer is found from the token (`sub` = auth user id, linked to `orders.customers.user_id`), never from the request. A `customer_id` sent by a customer is ignored when reading and refused (403) when ordering for someone else; reading another customer's order is refused (403).

Test accounts (created by `make up` through the one-shot service `auth-seed`, or `make seed`; passwords in `.env`): `admin@market.local`, `catalog@market.local`, `analyst@market.local`, `logistics@market.local`, the customer `client36@example.com` ("Client 36", 3 orders in the seed), plus the service accounts `orders-service` and `catalog-service` (API keys `ORDERS_SERVICE_API_KEY`, `CATALOG_SERVICE_API_KEY` in `.env`).

Why a catalog service account: `catalog_manager` may edit products but not stock nor orders (brief matrix). Creating a product makes its empty stock lines (`PUT /v1/inventory/{id}`, `stock:write`) and deleting one asks whether it was ever ordered (`GET /v1/orders?product_id=`, `orders:read`), then removes the empty stock lines of a product never ordered (`DELETE /v1/inventory/{id}`, `stock:write`). The catalog service does both calls itself with its own `service_account` token, after checking `catalog:write` on the caller: the person never gets more rights than the matrix gives. The same account reads the stock lines (`GET /v1/inventory/stock`, `stock:read`) so the catalog can show the total stock of each product, to everyone who may see the product: a number per product, never the lines per warehouse.

Demo for the jury:
1. Catalog without token → 200 (public), a mutation without token → FORBIDDEN
2. `GET /v1/orders` without token → 401 (Kong); same with an expired token → 401
3. `POST /v1/orders` as analyst → 403 (orders service)
4. Log in as `client36@example.com`: `GET /v1/orders` → only their 3 orders; another customer's order → 403
5. `POST /v1/orders` as admin → 201
