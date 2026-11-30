# Data sources

## gaming_mouse_specs.xlsx

Community spreadsheet "Gaming Mouse Spec-sheets" shared on r/MouseReview
([thread](https://www.reddit.com/r/MouseReview/comments/bl7lou/spreadsheet_for_gaming_mouse_specs/)), last updated 2021-01-29.
264 mice with grip, interface, weight, dimensions, buttons, switches, sensor, DPI, speed, acceleration, polling rate and MSRP.

The author warns that some values may be wrong. We use it as realistic sample data for the Market catalog, not as a reference.

`scripts/import_mice.py` turns it into:

| Output | Content |
| --- | --- |
| `services/catalog-service/mongo/catalog_mice.json` | 198 products (mice with a price), French attribute names, prices in cents |
| `services/stock-service/app/seed_data/stock_seed.sql` | 3 warehouses (62 %, 78 % and 93 % full), stock for every product |
| `services/orders-service/app/seed_data/orders_seed.sql` | 50 customers, 60 past orders |
| `data/generator/products.json` | product ids and prices used by the event generator |

Each SQL seed only touches its own service's schema; the service loads it at start (`python -m app.seed`) when its tables are empty.

Choices made during the import:
- the 66 mice without a price are left out: a shop cannot sell them;
- MSRP in USD is used as the price in EUR;
- category is "Souris gamer filaire" or "Souris gamer sans fil" (wireless or both);
- about 5 % of stock lines are nearly empty so the "rupture proche" alert has something to show;
- Marseille starts at 93 % so the logistics alert above 90 % can be shown;
- random values use a fixed seed, so the files are the same at every run.

Regenerate after changing the sheet or the script: `make catalog`.
