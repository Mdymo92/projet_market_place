# Souris similaires (recommandations)

Sous chaque fiche produit de l'onglet 3, la boutique propose les 4 souris qui ressemblent le plus à celle que l'on regarde. Elles sont calculées par Spark dans le lake, en croisant les trois sources de la plateforme : le catalogue MongoDB (les caractéristiques), les clics Kafka (ce que les visiteurs regardent dans une même visite) et les commandes PostgreSQL (ce qu'ils achètent ensemble).

Critères de la grille visés : 24 (données structurées pour des analyses multidimensionnelles), 26 (pipelines qui intègrent des sources différentes), 23 (intégration fluide et cohérente de sources variées), 14 (l'architecture rend les données accessibles, ici jusqu'au client).

## 1. Le chemin des données

```mermaid
flowchart LR
  MG[(MongoDB<br/>catalogue)] --> P[curated/products]
  K[Kafka clicks] --> SP[curated/session_products]
  PG[(PostgreSQL<br/>commandes)] --> OL[curated/order_lines]
  P --> R[consumption/product_similarity]
  SP --> R
  OL --> R
  R --> API["GET /v1/dashboard/products/{id}/similar"]
  API --> UI[Onglet 3<br/>fiche produit]
```

| Étape | Où | Quoi |
| --- | --- | --- |
| Produits vus ensemble | `staging_to_curated.py` → `curated/session_products` | Une ligne par visite et par produit regardé ou mis au panier |
| Score | `curated_to_consumption.py` → `consumption/product_similarity` (`make lake-consumption`, dernier job de `make lake`) | Pour chaque produit, les 6 souris en vente les plus proches, avec un score et ses raisons |
| Exposition | Dashboard API, `GET /v1/dashboard/products/{id}/similar?limit=4` | Lecture Delta sans Spark ; retire les produits archivés depuis le calcul (catalogue en direct) |
| Affichage | `ui/src/pages/Catalogue.tsx`, `SimilarMice` | 4 cartes : photo, pourcentage de ressemblance, raisons (le détail par source est dans l'infobulle), clic = ouvre la fiche de la souris proposée |

## 2. Le score

Le score final est un mélange de trois signaux, chacun entre 0 et 1 :

> score = 60 % caractéristiques + 25 % vues ensemble + 15 % achats ensemble

**Caractéristiques (`spec_score`).** On compare chaque couple de produits sur 7 caractéristiques typées du catalogue. Chacune donne une proximité entre 0 et 1, et le score est leur moyenne pondérée, calculée seulement sur les caractéristiques que les deux produits ont (une fiche incomplète n'est pas pénalisée).

| Caractéristique | Poids | Proximité |
| --- | --- | --- |
| Poids (g) | 25 % | 1 − écart / 40 g (0 au-delà de 40 g) |
| Marque | 15 % | 1 si identique |
| Connexion (filaire, sans fil) | 15 % | 1 si identique |
| Prise en main (palm, claw, fingertip) | 15 % | Jaccard : prises communes / prises des deux |
| Prix | 15 % | 1 − écart / plus haut des deux prix |
| DPI max | 10 % | 1 − écart / 20 000 |
| Polling (Hz) | 5 % | 1 − écart / 8 000 |

Le poids pèse le plus parce que c'est le premier critère de choix d'une souris gamer (une souris de 55 g et une de 120 g ne s'adressent pas aux mêmes joueurs).

**Vues ensemble (`view_score`) et achats ensemble (`purchase_score`).** Une visite (ou une commande payée) est un panier. Pour deux produits A et B :

> cosinus = paniers qui contiennent A et B / √(paniers avec A × paniers avec B)

Le cosinus évite qu'une souris très vue soit « proche » de tout. Il est ensuite ramené à 1 pour le meilleur couple de A, pour être comparable aux caractéristiques. Deux règles enlèvent le bruit : un couple vu ou acheté ensemble **moins de 2 fois** compte pour 0 (le hasard), et seuls les **30 derniers jours** comptent (les goûts changent). Une commande non payée ne compte pas comme un achat.

**Pourquoi ce mélange.** Les caractéristiques seules donnent toujours une réponse, même au premier lancement ou pour un produit neuf (démarrage à froid) : sans clics ni commandes, elles classent seules. Les comportements disent ce que les caractéristiques ne voient pas (deux souris de marques différentes que les joueurs comparent). Les achats pèsent moins que les vues parce qu'il y en a beaucoup moins (60 commandes au départ contre des milliers de visites) : avec ce volume, un poids plus fort ferait surtout remonter du hasard.

**Les raisons.** Chaque proposition porte ses raisons en clair, montrées au client : « même marque », « même connexion », « poids proche » (10 g ou moins), « même prise en main », « prix proche » (20 % ou moins), « vues ensemble dans N sessions », « achetées ensemble N fois ». Le survol d'une carte donne le détail du score (« specs 80 % · vues 100 % · achats 50 % »).

## 3. Un modèle multidimensionnel

`product_similarity` est une table de faits « couple de produits » : chaque ligne croise la dimension produit (MongoDB) deux fois avec deux mesures de comportement (Kafka, PostgreSQL), sur une fenêtre de temps. Les mêmes tables curated servent déjà aux analyses jour × catégorie × marque (`sales_by_category_daily`) : on peut, par exemple, mesurer quelle part des souris proposées est de la même marque, ou si les visiteurs comparent plutôt des souris de même poids que de même prix.

## 4. Des données de navigation réalistes

Le générateur choisissait chaque produit regardé au hasard : il n'y aurait rien eu à apprendre des clics. Il navigue maintenant comme une personne qui compare : après un produit, il en ouvre souvent (6 fois sur 10) un qui lui ressemble (même marque, ou même connexion et 12 g d'écart au plus), et il met surtout au panier le produit qu'il vient de regarder (`data/generator/generate.py`, `neighbours()`). Les règles du générateur sont plus simples que le score : le score doit retrouver cette structure à partir des clics, pas la recopier.

## 5. Règles et garanties

- **Jamais de produit archivé proposé.** Spark ne propose que des produits actifs au moment du calcul ; l'API retire en plus ceux archivés depuis (catalogue en direct, nom à jour). Si le catalogue ne répond pas, la liste du lake est montrée telle quelle : c'est une suggestion, pas une vente.
- **Pas de donnée personnelle.** `session_products` ne garde que l'identifiant de session, pas le client. La recommandation est la même pour tout le monde (pas de profil individuel), donc rien à déclarer de plus au registre RGPD.
- **Droits.** La route demande l'action `catalog:read` : tous les rôles connectés, clients compris, puisque la boutique les montre. Elle passe par Kong (JWT, quotas) comme les autres routes du tableau de bord.
- **Fraîcheur.** Recalculé à chaque `make lake` ; `data_as_of` dit à quelle heure (« calculées par Spark le … » sous le titre).

## 6. Mesures et tests

| Quoi | Résultat |
| --- | --- |
| Calcul sur le vrai catalogue (198 souris, 39 006 couples) et 20 000 visites simulées par le générateur (175 435 lignes produit × visite), Spark local à 2 cœurs | 1 188 lignes (198 × 6) en 6,6 s |
| Exemple : Delux M625 | 1. Delux M626 (même marque, poids proche, même prise en main, vues ensemble dans 78 sessions) |
| Exemple : Nixeus Revel | 1. Nixeus Revel Fit (même marque, même connexion, même prise en main, prix proche) |
| Tests Spark (`data/spark/tests/test_product_similarity.py`) | Score des caractéristiques calculé à la main, jamais soi-même ni un produit archivé, seuil de 2 et fenêtre de 30 jours, achats payés seulement, mélange 60/25/15, top N, caractéristiques seules sans comportement, `session_products` depuis les clics |
| Tests API (`data/dashboard-api/tests/test_dashboard.py`) | Ordre, produit archivé depuis retiré et rangs resserrés, nom du catalogue en direct, client autorisé, 401 sans jeton, 422 hors bornes, catalogue en panne |
| Test complet (`ci/smoke-test.sh`, `ci/smoke-test.ps1`) | 198 produits ont des souris similaires ; en client, 4 autres souris, scores entre 0 et 1, avec raisons |

Un premier essai comptait une caractéristique absente comme « très éloignée » (`greatest()` de Spark ignore les valeurs vides) : le test calculé à la main l'a montré, la comparaison vérifie maintenant que les deux valeurs existent.
