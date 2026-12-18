# Market web app

React + Vite + TypeScript, rebuilt from the maquette. The shell (login, tabs per role, API client) and the 6 tabs (plus the shop) are done.

## Run

```bash
make up-all              # the stack, with the ui profile, and the test users: app on http://localhost:5173
# or, while working on the code (Node 22):
make ui                  # vite dev server on :5173, hot reload
make ui-test             # lint, type check, unit tests, build (also the CI job "ui")
```

Log in with a test account (created by auth-service at start) (passwords in `.env`): `admin@market.local`, `analyst@market.local`, `logistics@market.local`, `catalog@market.local`, or the customer `client36@example.com`. `VITE_API_URL` changes the gateway (default `http://localhost:8000`).

## Art direction (Clic & Frag)

Minimalist art direction (2026-12-15, replaces the dark "arena" one): dark graphite background by default (light as an option), lots of space, one sober typeface (Inter from `@fontsource`, bundled by Vite so the demo works offline, then the system font), rounded corners, soft shadows, one accent color (the brand green, `--accent`) and short transitions. The sun button in the top bar switches to a light theme; only that choice is kept in `localStorage`. Every color, radius and shadow is a CSS variable at the top of `src/styles.css`; the logo is `src/components/Logo.tsx`. Screenshots: `docs/design/minimaliste/` (the older arena ones stay in `docs/design/`).

## Rules

- Every number comes from the APIs behind Kong (`http://localhost:8000`), nothing hard coded. Amounts arrive in integer cents and are turned into euros only on screen; hours and days are French ones (`Europe/Paris`).
- One client, `src/api.ts`, adds the JWT to every call. On 401 it tries the refresh token once, then sends back to login.
- The token stays in memory (`src/lib/session.ts`), never in `localStorage`: a reload asks to log in again.
- The UI hides what the role cannot do (`src/lib/rbac.ts`, a copy of the actions of `docs/rbac.md`); a 403 still shows a clear message.

## Shop (visitors and customers)

A visitor without an account, or a customer (role `customer` only), gets a shop instead of the tabs (`pages/Shop.tsx`, logic in `lib/shop.ts` and `lib/cart.ts`): a hero with the lightest wireless mouse, four collections (ultra-light, wireless, wired, under 50 €), the grid of the active mice with search and sort, a product sheet (`#produit-12`) with its specs and, once logged in, the "souris similaires" of the lake, a cart drawer (`#panier`) and "Mes commandes" (`#mes-commandes`) with a delivery tracker. Same APIs as the tabs: the public catalog (visitors go through Kong as `anonymous`), `POST /v1/orders` with an `Idempotency-Key` (the customer comes from the token; a refused payment keeps the cart), `GET /v1/orders` (a customer only reads their own). The cart keeps only product ids and quantities in `localStorage`, never a price or a token. Staff log in from "Se connecter" (`#connexion`) and get their tabs as before; "Créer un compte" (`#inscription`) calls `POST /v1/auth/register`. Screenshots: `docs/design/boutique/`.

## Tabs

| Tab | Roles | Reads from |
| --- | --- | --- |
| Login | everyone | `POST /v1/auth/login` (refresh: `POST /v1/auth/refresh`) |
| 1 Vue d'ensemble | admin, analyst, logistics, catalog_manager | `/v1/dashboard/summary`, `/hourly-orders`, `/daily`, `/top-products`, `/realtime`; for admin, analyst, logistics also `/low-stock`, `/alerts` + `/alerts/stream` |
| 2 Commandes | admin, analyst, logistics, customer (own orders) | `GET /v1/orders` (filters, cursor `before`), `GET /v1/orders/{id}` (lines + Saga trace, followed every 3 s while pending), `POST /v1/orders` with an `Idempotency-Key` (admin, customer), product names from `POST /graphql` |
| 3 Catalogue | every logged-in role | `POST /graphql`: `products` (search, category, status, max price, pages of 20), `categories`; for admin and catalog_manager `createProduct`, `updateProduct` (changed fields only), `archiveProduct`, `deleteProduct` |
| 4 Logistique | admin, analyst, logistics | `/v1/dashboard/warehouses` (live fill rate from the Stock API + units shipped today from the lake), `/low-stock?threshold=`, alerts `warehouse_saturation` and `low_stock` + `/alerts/stream` |
| 5 Observabilité | admin | `/v1/dashboard/performance` (KPIs against their objectives + trends, from Prometheus), `/v1/dashboard/services-health`, links to Grafana, Prometheus and Jaeger |
| 6 Accès & rôles | admin | rights matrix (copy of `docs/rbac.md`, `src/lib/access.ts`, checked against the docs by `access.test.ts`), `GET /v1/admin/users`, create a user (`POST /v1/admin/users`), change the roles of a staff account (`POST /v1/admin/roles`) |

## Live alerts

`GET /v1/dashboard/alerts/stream` is Server-Sent Events. The browser `EventSource` cannot send an `Authorization` header and Kong wants the JWT there, so `readSse()` in `src/api.ts` reads the stream with `fetch()` and `src/lib/sse.ts` parses it (`event: alert`, `data:` JSON, `: keep-alive` comments, `retry:`).

`src/hooks/useAlerts.ts` first loads the history (`GET /v1/dashboard/alerts`), then listens to the stream. The stream starts at the latest Kafka offset, so after a cut it reconnects (backoff from the server's `retry:` up to 30 s) and reads the history again to fill the gap. Alerts are merged by `alert_id` (`src/lib/alerts.ts`): an alert seen in both, or twice on a Kafka replay, is shown once. The badge says "En direct", "Reconnexion…" or "Non autorisé".

## Tab 2: orders and their Saga

The list shows the latest orders (a customer only gets their own: the orders service filters with the token). Picking one loads `GET /v1/orders/{id}`: its lines and the `saga` trace written by the orders service. `src/lib/orders.ts` turns the trace into the stages of the Saga, in order: stock reserved, payment, stock released (only when the payment was refused) and confirmation, each with its state:

| State | Meaning |
| --- | --- |
| réussi / échec / compensé | last outcome written for the step (a step resumed after an outage has two lines: failed, then ok) |
| reprise automatique | the step failed because a service was down, the order is still `pending`: the recovery task resumes it within seconds, so the panel refreshes every 3 s |
| à venir / non exécutée | not reached yet (pending order), or never run because the Saga ended before (not enough stock, payment refused) |

Orders of the seed (`make seed`) did not go through the Saga and have no trace. "Nouvelle commande" (admin, customer) sends `POST /v1/orders` with a new `Idempotency-Key` per order: a double click or a retry after a 503 sends the same key, so the same order, never two.

## Tab 3: catalog

Reads and writes go through `graphql()` in `src/api.ts` (one `POST /graphql`; a GraphQL error comes back as a `GraphqlError` with its `extensions.code`). Prices are typed in euros and parsed as text into integer cents (`parseEuros`, never `x * 100` on a float). `attributes` is the free JSON of each category, shown as a table and edited as JSON. An edit sends only the changed fields. Delete asks for a confirmation; the service archives instead when the product was already ordered, and the UI says so. While a mutation is not written in the catalog service, it answers `NOT_IMPLEMENTED` and the form says "pas encore disponible".

Product pictures (`components/MousePicture.tsx`): the 198 seeded mice have a real photo in `public/mice/<product_id>.webp`, listed with its source URL in `src/lib/mouse-photos.json`. They ship with the app, so the demo works offline. A product created later, or a photo that fails to load, falls back to the mouse drawn from its specs (`MouseVisual`). See `data/sources/README.md` for how the photos were collected.

## Layout

```
src/
  api.ts               the HTTP client (JWT, 401 -> refresh -> login, SSE over fetch)
  App.tsx              shop for visitors and customers, tabs of the role for staff, page in the URL hash (#logistics, #panier)
  lib/                 types of the contracts, rbac, session, SSE parser, alert merge, formats, Saga stages, product form (+ *.test.ts)
  hooks/               useApi (GET + refresh every n s), useGraphql (catalog queries), useAlerts (history + live stream)
  components/          Panel (loading / error / 403 / empty), Kpi, BarChart, LineChart, AlertList, LowStockTable
  pages/               Shop (visitors, customers), Login, Overview (tab 1), Orders (tab 2), Catalogue (tab 3), Logistics (tab 4), Observability (tab 5), Access (tab 6)
```

Charts are plain SVG (no chart library): one series per bar chart, a legend and direct labels on the line chart, a tooltip on hover.
