# Qualité des données

Ce que l'on garantit sur les données du lake, comment chaque règle est appliquée, ce qui arrive à une ligne refusée et comment la qualité est suivie d'un lancement à l'autre. Le rapport lui-même est **généré** à partir des tables du lake par `data/lake/tools/lake_quality.py` (section 5) : ce fichier en explique la lecture et donne le dernier résultat mesuré.

Critères de la grille couverts : 29 (la qualité des données garantit des analyses exploitables), 22 (les outils d'intégration transforment et formatent les données selon les besoins métier). Voir aussi 9 (protection des données personnelles) et 26 (pipelines qui intègrent des sources différentes).

## 1. Le principe : rien n'entre en staging sans contrôle, rien n'est jeté sans trace

Toute donnée passe par la zone raw, telle que reçue et jamais modifiée. Le job `raw_to_staging.py` (`make lake-staging`) contrôle chaque ligne avant de l'écrire en staging, la seule zone que lisent les analyses (curated, consumption, Dashboard API). Une ligne qui rate au moins un contrôle part en **quarantaine** (`quarantine/…`, même chemin que la table de staging) avec la liste des contrôles ratés et son texte d'origine. Chaque lancement écrit ses comptes dans `staging/_runs`, avec une règle vérifiable :

> lignes lues = lignes valides + lignes en quarantaine + doublons retirés

Une ligne ne peut donc pas disparaître sans que les comptes le montrent.

## 2. Les dimensions de la qualité et où chacune est garantie

| Dimension | Ce que l'on garantit | Comment | Où le voir |
| --- | --- | --- | --- |
| Validité | Chaque événement respecte son contrat ; chaque produit respecte le validateur MongoDB | Les contrôles sont **lus dans les contrats** (`contracts/events/*.json`) : types, champs obligatoires, listes fermées, minimums. Pas de seconde copie du schéma à maintenir | Quarantaine, motifs `bad_*`, `*_below_*`, `unknown_event_type` |
| Complétude | Les champs dont une analyse a besoin sont remplis | Champs obligatoires du contrat (`missing_*`), clés des tables (`missing_id`) | Quarantaine, motifs `missing_*` |
| Unicité | Un événement compte une fois, une ligne de table une fois | Événements : dédoublonnés sur `event_id` dans le lancement et entre lancements (MERGE Delta). Tables : une clé en double envoie les deux copies en quarantaine (`duplicate_key`), on ne choisit pas au hasard | `staging/_runs.duplicates_dropped`, motif `duplicate_key` |
| Règles métier | Pas de montant ni de quantité négatifs, une capacité d'entrepôt positive… | Règles ajoutées à celles des contrats (`EVENT_RULES`, `TABLE_RULES`) | Motifs `negative_*`, `*_not_positive` |
| Cohérence entre sources | Le lake dit la même chose que PostgreSQL ; chaque produit vendu est dans le catalogue MongoDB | Smoke test : totaux du lake = totaux PostgreSQL (commandes, chiffre d'affaires) ; jointure gauche avec le catalogue, les produits inconnus sont comptés (`inconnu`) au lieu de disparaître | Journal du smoke test, journal de `curated_to_consumption` |
| Confidentialité | Ni email ni nom hors de raw | Email remplacé par `email_hash` = SHA-256(sel + email normalisé), nom supprimé, aussi en quarantaine. Sans sel, le job refuse de traiter les clients | Objectif Q5 du rapport |
| Traçabilité | On sait d'où vient chaque ligne et pourquoi une ligne a été refusée | Colonnes `_batch_id`, `_extracted_at`, position Kafka ; motifs en quarantaine ; journal `staging/_runs` | Catalogue des données, rapport |
| Fraîcheur | Les analyses portent sur des données du jour | Fenêtre de 2 jours relue à chaque lancement ; `data_as_of` renvoyé par l'API | Objectif Q4 ; `docs/performance.md` (I6) |

## 3. Les règles par table

Le nom de chaque contrôle est celui qui apparaît dans la colonne `reasons` de la quarantaine. Le détail des colonnes est dans le [catalogue des données](../data/lake/catalogue/README.md) ([staging](../data/lake/catalogue/staging.md), [quarantaine](../data/lake/catalogue/quarantine.md)).

**Événements Kafka** (`events/<topic>`), contrôles communs à tous les topics : `invalid_json` (texte JSON illisible), `missing_event_id`, `unknown_event_type` (type hors de la liste du contrat), `bad_occurred_at` (date illisible). Puis, par topic :

| Table | Contrôles propres | D'où vient la règle |
| --- | --- | --- |
| `events/clicks` | `missing_session_id`, `missing_page`, `bad_device` | Contrat `click.json` |
| `events/orders` | `missing_order_id`, `missing_customer_id`, `missing_status`, `missing_total_cents`, `negative_total` | Contrat `order.json` + règle métier |
| `events/payments` | `missing_order_id`, `missing_amount_cents`, `negative_amount` | Contrat `payment.json` + règle métier |
| `events/inventory` | `missing_product_id`, `missing_warehouse_id`, `missing_delta`, `missing_quantity_after`, `quantity_after_below_0` | Contrat `stock_changed.json` |
| `events/shipments` | `missing_shipment_id`, `missing_order_id`, `missing_warehouse_id`, `missing_units`, `units_below_1` | Contrat `shipment.json` |
| `events/product_updated` | `missing_product_id`, `missing_changed_fields`, `negative_price` | Contrat `product_updated.json` + règle métier |

Doublons : Kafka livre au moins une fois. Pour un même `event_id`, on garde la première copie reçue ; les autres sont comptées dans `duplicates_dropped`, pas mises en quarantaine (ce ne sont pas des erreurs).

**Copies PostgreSQL** (`postgres/<schéma>/<table>`, dernière copie de chaque jour). Chaque table a `missing_<clé>` et `duplicate_key` sur sa clé, plus :

| Table | Clé | Contrôles propres |
| --- | --- | --- |
| `postgres/orders/customers` | `id` | `missing_email` ; puis email haché, nom supprimé |
| `postgres/orders/orders` | `id` | `missing_customer`, `negative_total` |
| `postgres/orders/order_items` | `id` | `quantity_not_positive`, `negative_price` |
| `postgres/orders/saga_log` | `id` | `missing_order` |
| `postgres/inventory/warehouses` | `id` | `capacity_not_positive` |
| `postgres/inventory/stock` | (`product_id`, `warehouse_id`) | `negative_quantity` |
| `postgres/inventory/reservations` | `id` | `quantity_not_positive` |
| `postgres/payments/payments` | `id` | `negative_amount` |

PostgreSQL empêche déjà la plupart de ces erreurs (clés primaires, `CHECK`) : ces contrôles protègent le lake le jour où une source change sans prévenir.

**Catalogue MongoDB** (`mongo/catalog`, dernière copie de chaque jour) : les règles du validateur de la collection (`01_catalog.js`) — `invalid_json`, `missing_product_id`, `product_id_below_1`, `missing_name`, `missing_category`, `missing_price_cents`, `negative_price`, `bad_status`, `duplicate_key` — plus les attributs libres que les analyses utilisent : `bad_weight_g`, `bad_dpi_max`, `bad_polling_rate_hz`, `bad_buttons` (un nombre positif quand le produit a cet attribut). Un attribut absent n'est pas une erreur : les fiches produits n'ont pas toutes les mêmes clés (données semi-structurées).

## 4. Ce qui arrive à une ligne refusée

1. Elle va en quarantaine avec `reasons` (tous les contrôles ratés, pas seulement le premier) et son texte d'origine (`value` pour un message Kafka, `document` pour un produit, les colonnes pour une table PostgreSQL, email déjà haché).
2. Elle n'atteint ni curated ni consumption : un KPI n'est jamais calculé sur une ligne fausse. Le taux de rejet du rapport dit combien de lignes manquent aux analyses.
3. On la corrige à la source, puis on la rejoue :
   - **événement** : republier le message corrigé sur son topic, avec le même `event_id`. Le lancement suivant de `make lake-staging` le fait entrer en staging ; s'il y était déjà, le MERGE sur `event_id` ne l'ajoute pas deux fois ;
   - **ligne PostgreSQL ou produit MongoDB** : corriger la base ; la prochaine extraction (`make lake-extract` ou `make lake-extract-catalog`) puis `make lake-staging` remplacent la copie du jour.

La quarantaine des événements garde tout (MERGE sur la position Kafka : un message relu n'y entre pas deux fois) ; celle des copies garde une copie par jour.

## 5. Le suivi : rapport généré, objectifs, tests

### Le rapport

`data/lake/tools/lake_quality.py` lit `staging/_runs` et les 15 tables de quarantaine et écrit un rapport Markdown en quatre parties : les objectifs (atteints ou non), le dernier passage en staging table par table (lues, valides, écrites, quarantaine, doublons, taux de rejet, « rien de perdu »), les motifs de rejet avec un exemple de ligne pour chacun, et l'évolution sur les 10 derniers lancements. Sur la stack locale, après `make lake` :

```powershell
Get-Content -Raw -Encoding UTF8 data/lake/tools/lake_quality.py | docker compose exec -T dashboard-api python - | Out-File -Encoding utf8 rapport-qualite.md
```

(Sous Linux ou macOS : `docker compose exec -T dashboard-api python - < data/lake/tools/lake_quality.py > rapport-qualite.md`.) Avec `--check`, le script sort en erreur si un objectif n'est pas atteint : c'est ce que fait le smoke test.

*Valides* et *Écrites* : le job relit les 2 derniers jours de raw, donc un événement est relu par deux lancements successifs. Il est valide les deux fois mais n'est écrit qu'une fois (MERGE sur `event_id`) : `rows_written` donne les lignes réellement ajoutées. Pour une copie PostgreSQL ou MongoDB, la copie du jour remplace la précédente, donc écrites = valides.

### Les objectifs

| # | Objectif | Pourquoi ce seuil |
| --- | --- | --- |
| Q1 | Aucune ligne perdue : lues = valides + quarantaine + doublons, pour chaque table | Une seule ligne qui manque veut dire un bug du job, pas une donnée fausse |
| Q2 | Les 15 tables (6 topics, 8 tables PostgreSQL, le catalogue) passent en staging | Une source absente fausse toutes les analyses qui la croisent |
| Q3 | Taux de rejet au plus 5 % pour chaque table | Quelques lignes isolées restent en quarantaine sans fausser un KPI ; au-delà de 5 %, c'est la source qui est cassée (contrat changé, bug d'un service) et il faut la corriger avant de publier des chiffres |
| Q4 | Dernier passage en staging il y a moins de 24 h | La chaîne batch tourne une fois par jour |
| Q5 | Ni email ni nom en staging ni en quarantaine des clients, `email_hash` présent | RGPD : les données personnelles restent en raw (critère 9) |

### Les tests

- **Chaque contrôle** est testé sur un Spark local (`data/spark/tests`, job CI `lake-jobs`) avec des lignes faites à la main : retirer un contrôle, le dédoublonnage ou le hachage fait échouer les tests.
- **Le rapport** est testé sans Docker (`ci/tests/test_lake_quality.py`) : chaque objectif échoue sur un lancement fabriqué pour le rater, la liste des 15 tables est comparée à celle du job.
- **Sur la vraie plateforme**, le smoke test (GitHub Actions, à chaque push) envoie exprès dans Kafka trois expéditions qui cassent le contrat (JSON coupé ; type inconnu et 0 unité ; entrepôt manquant) et renvoie une seconde fois un vrai message. Il vérifie que `raw_to_staging` met les trois en quarantaine et retire la copie, puis génère le rapport avec `--check` : 5 objectifs atteints et les motifs `invalid_json`, `unknown_event_type`, `units_below_1`, `missing_warehouse_id` listés. Il vérifie aussi que les totaux du lake sont ceux de PostgreSQL et qu'aucun produit vendu ne manque au catalogue.

## 6. Dernier rapport mesuré

Généré par le smoke test sur GitHub Actions le 5 décembre 2026 à 18:15 (PR 17), sur une base neuve, après l'envoi exprès des 3 expéditions invalides et du doublon (section 5). **85/85 contrôles du smoke test réussis.**

| # | Objectif | Atteint | Détail |
| --- | --- | --- | --- |
| Q1 | Aucune ligne perdue | oui | vérifié sur 15 tables |
| Q2 | Toutes les sources passent en staging | oui | 15/15 tables |
| Q3 | Taux de rejet au plus 5 % | oui | le plus haut : `events/shipments` 1,20 % (les 3 lignes envoyées exprès) |
| Q4 | Dernier passage il y a moins de 24 h | oui | il y a 0,1 h |
| Q5 | Pas d'email ni de nom hors de raw | oui | vérifié sur `staging/postgres/orders/customers` et `quarantine/postgres/orders/customers` |

| Table | Lues | Valides | Écrites | Quarantaine | Doublons | Taux de rejet |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| `events/clicks` | 3 541 | 3 541 | 3 541 | 0 | 0 | 0,00 % |
| `events/shipments` | 251 | 247 | 247 | 3 | 1 | 1,20 % |
| `events/orders`, `payments`, `inventory`, `product_updated` | 0 | 0 | 0 | 0 | 0 | – |
| `postgres/orders/customers` | 50 | 50 | 50 | 0 | 0 | 0,00 % |
| `postgres/orders/orders` | 60 | 60 | 60 | 0 | 0 | 0,00 % |
| `postgres/orders/order_items` | 87 | 87 | 87 | 0 | 0 | 0,00 % |
| `postgres/inventory/warehouses` | 3 | 3 | 3 | 0 | 0 | 0,00 % |
| `postgres/inventory/stock` | 594 | 594 | 594 | 0 | 0 | 0,00 % |
| `postgres/orders/saga_log`, `inventory/reservations`, `payments/payments` | 0 | 0 | 0 | 0 | 0 | – |
| `mongo/catalog` | 198 | 198 | 198 | 0 | 0 | 0,00 % |
| **Total** | **4 784** | **4 780** | **4 780** | **3** | **1** | **0,06 %** |

Motifs de rejet trouvés dans `quarantine/events/shipments` (3 lignes) : `missing_warehouse_id` 2, `unknown_event_type` 2, `units_below_1` 1, et pour le JSON coupé, tous les contrôles à la fois (`invalid_json`, `missing_event_id`, `bad_occurred_at`, `missing_shipment_id`, `missing_order_id`, `missing_units`). Le doublon renvoyé a été retiré (`duplicates 1`) et n'a pas été écrit deux fois.

**Ce que ce rapport dit des données.** Les données réelles de la plateforme (clics et expéditions du générateur, copies PostgreSQL, catalogue MongoDB) passent tous les contrôles : 0 rejet hors des lignes envoyées exprès. Les tables à 0 ligne sont attendues : les événements de commande, de paiement et de stock, la saga et les réservations viendront des services une fois la Saga écrite ; elles passent déjà par les mêmes contrôles et apparaîtront dans le rapport dès leurs premières lignes. Le rapport complet, avec un exemple de ligne pour chaque motif, est imprimé dans la section « Data quality report » du journal du smoke test.

## 7. Limites et suite

- **Pas de contrôle de plage sur les valeurs** au-delà des minimums : un prix de 1 000 000 € passerait. Des bornes par catégorie (à fixer avec le métier) seraient la prochaine règle.
- **Le rejeu est manuel** (section 4). Un petit job qui republie les messages corrigés de la quarantaine serait utile si les rejets devenaient fréquents.
- **Le rapport se lit, il n'alerte pas.** Il tourne avec le smoke test et à la demande. Brancher ses objectifs sur Prometheus et Grafana (onglet Observabilité) permettrait une alerte quand le taux de rejet monte.
- **Curated et consumption ne sont pas recontrôlées** : elles ne lisent que staging, déjà contrôlé, et le smoke test compare leurs totaux à PostgreSQL.
