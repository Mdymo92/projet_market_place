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

## Mouse photos (web app, tab 3)

One photo per mouse, shipped with the web app in `ui/public/mice/<product_id>.webp` (480 px max, white background made transparent), listed in `ui/src/lib/mouse-photos.json` with the URL it was downloaded from.

| Step | Script | What it does |
| --- | --- | --- |
| Download | `scripts/fetch_mouse_photos.py` (stdlib only, needs Internet) | For each mouse: the product image announced by the manufacturer page (`og:image` of `page_produit`) when the page still exists, then the image results of `scripts/mouse_photo_urls.json`. Everything goes to `ui/mouse-photos-raw/` (not committed) |
| Pick and shrink | `scripts/build_mouse_photos.py` (Pillow) | Keeps one candidate per mouse (`scripts/mouse_photo_choices.json` overrides the default, `"none"` keeps the drawing), trims it, writes the WebP and the credits |

`mouse_photo_urls.json` holds the first Bing Images results for "<name> gaming mouse", collected once in a browser and ranked by how many words of the product name their title contains: queried from a script, Bing answers with unrelated pictures. Every chosen photo was checked by eye. 186 of the 198 mice have one; the other 12 keep the drawing: the 9 COUGAR mice (their site answers scripts with a picture of a puma), ROCCAT Kone Pure EMP (no right picture found), Cooler Master CM310 and Xtrfy M3 (only boxes or watermarked shots).

Licence: these are product photos owned by the manufacturers or the shops that published them. We use them only to illustrate this non-commercial school project, with the source of each one kept in `mouse-photos.json`; they are not covered by the repository's licence. Remove `ui/public/mice/` (the app falls back to the drawings) before any other use.
