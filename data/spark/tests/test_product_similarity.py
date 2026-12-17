""" "Souris similaires" (consumption/product_similarity) sur un Spark local, avec des scores calculés à la main.

Catalogue :
  1  Logitech  sans fil  60 g   palm+claw  100,00 €  25 600 DPI  1000 Hz  actif
  2  Logitech  sans fil  63 g   claw       110,00 €  26 000 DPI  1000 Hz  actif    (presque jumelle de 1)
  3  Razer     filaire   120 g  palm        40,00 €   8 000 DPI   500 Hz  actif
  4  Logitech  sans fil  61 g   claw       100,00 €  25 600 DPI  1000 Hz  ARCHIVÉ (jamais recommandé)
  5  Zowie     filaire   70 g   (aucune)    70,00 €  (pas de DPI) (pas de Hz) actif
Sessions : 1 et 3 regardés ensemble dans 3 sessions, 1 et 2 dans une seule (sous MIN_TOGETHER : le hasard).
Commandes (payées) : {1, 2} deux fois, {1, 3} une fois.
"""

from datetime import date, datetime

import pytest

from conftest import load_job

con = load_job("curated_to_consumption")
D1 = date(2026, 12, 1)


@pytest.fixture(scope="module")
def products(spark):
    return spark.createDataFrame(
        [
            (1, "G Pro X", "Logitech", "Sans fil", 60.0, 25600, 1000, ["palm", "claw"], 10000, True),
            (2, "G Pro 2", "Logitech", "Sans fil", 63.0, 26000, 1000, ["claw"], 11000, True),
            (3, "DeathAdder", "Razer", "Filaire", 120.0, 8000, 500, ["palm"], 4000, True),
            (4, "G Old", "Logitech", "Sans fil", 61.0, 25600, 1000, ["claw"], 10000, False),
            (5, "EC2", "Zowie", "Filaire", 70.0, None, None, [], 7000, True),
        ],
        "product_id long, name string, brand string, connection string, weight_g double, dpi_max long, "
        "polling_rate_hz long, grips array<string>, price_cents long, is_active boolean",
    )


@pytest.fixture(scope="module")
def session_products(spark):
    rows = [(s, p, D1) for s in ("s1", "s2", "s3") for p in (1, 3)] + [("s4", 1, D1), ("s4", 2, D1)]
    rows.append(("old", 1, date(2026, 10, 1)))  # hors de la fenêtre quand `since` est donné
    rows.append(("old", 5, date(2026, 10, 1)))
    rows.append(("old2", 1, date(2026, 10, 1)))
    rows.append(("old2", 5, date(2026, 10, 1)))
    return spark.createDataFrame(rows, "session_id string, product_id long, session_date date")


@pytest.fixture(scope="module")
def order_lines(spark):
    return spark.createDataFrame(
        [
            (10, 1, True, D1),
            (10, 2, True, D1),
            (11, 1, True, D1),
            (11, 2, True, D1),
            (12, 1, True, D1),
            (12, 3, True, D1),
            (13, 1, False, D1),  # paiement échoué : pas un achat
            (13, 3, False, D1),
        ],
        "order_id long, product_id long, is_revenue boolean, order_date date",
    )


@pytest.fixture(scope="module")
def reco(products, session_products, order_lines):
    rows = con.build_product_similarity(products, session_products, order_lines, since=date(2026, 11, 1)).collect()
    return {(r.product_id, r.similar_product_id): r for r in rows}


def test_spec_score_by_hand(products):
    pairs = {(r.product_id, r.similar_product_id): r for r in con.spec_similarity(products).collect()}
    # 3 contre 5 : autre marque 0, toutes deux filaires 1, 50 g d'écart 0, pas de prises sur 5 (retiré), prix 1 -
    # 3000/7000,
    # pas de DPI ni de polling sur 5 (retirés) : (0.15 * 1 + 0.15 * 4/7) / (0.25 + 0.15 + 0.15 + 0.15)
    assert pairs[(3, 5)].spec_score == pytest.approx((0.15 + 0.15 * 4 / 7) / 0.70)
    assert pairs[(3, 5)].spec_reasons == [None, "même connexion", None, None, None]
    assert pairs[(1, 2)].spec_score > 0.85  # seules les prises diffèrent beaucoup (1 en commun sur 2)


def test_never_recommends_itself_or_an_archived_product(reco):
    assert all(a != b for a, b in reco)
    assert all(b != 4 for _, b in reco)
    assert any(a == 4 for a, _ in reco)  # un produit archivé a quand même des suggestions (le personnel peut l'ouvrir)


def test_near_twin_comes_first_with_its_reasons(reco):
    best = min((r for (a, _), r in reco.items() if a == 1), key=lambda r: r.rank)
    assert best.similar_product_id == 2
    assert best.similar_name == "G Pro 2"
    assert best.similar_brand == "Logitech"
    assert best.similar_price_cents == 11000
    for reason in ("même marque", "même connexion", "poids proche", "même prise en main", "prix proche"):
        assert reason in best.reasons
    assert "achetées ensemble 2 fois" in best.reasons


def test_co_views_need_min_together_and_the_window(reco):
    assert reco[(1, 3)].co_views == 3
    assert reco[(1, 3)].view_score == 1.0  # la vue commune la plus forte de 1
    assert "vues ensemble dans 3 sessions" in reco[(1, 3)].reasons
    assert reco[(1, 2)].co_views == 0  # une seule session : le hasard
    assert reco[(1, 5)].co_views == 0  # deux sessions, mais en octobre (avant `since`)


def test_co_purchases_only_count_paid_orders(reco):
    assert reco[(1, 2)].co_purchases == 2
    assert reco[(1, 2)].purchase_score == 1.0
    assert reco[(1, 3)].co_purchases == 0  # une fois payé, une fois échoué


def test_score_is_the_blend(reco):
    r = reco[(1, 3)]
    expected = 0.6 * r.spec_score + 0.25 * r.view_score + 0.15 * r.purchase_score
    assert r.score == pytest.approx(expected, abs=1e-3)
    assert all(0 <= x.score <= 1 for x in reco.values())


def test_top_n_and_ranks(products, session_products, order_lines):
    rows = con.build_product_similarity(products, session_products, order_lines, top_n=2).collect()
    per_product = {}
    for r in rows:
        per_product.setdefault(r.product_id, []).append(r.rank)
    assert all(sorted(ranks) == [1, 2] for ranks in per_product.values())
    assert set(per_product) == {1, 2, 3, 4, 5}


def test_specs_alone_when_no_behaviour_yet(products):
    rows = con.build_product_similarity(products).collect()
    assert rows
    assert all(r.co_views == 0 and r.co_purchases == 0 for r in rows)
    assert all(r.score == pytest.approx(0.6 * r.spec_score, abs=1e-3) for r in rows)
    assert all(isinstance(r.computed_at, datetime) for r in rows)


def test_co_occurrence_cosine(order_lines):
    rows = {
        (r.product_id, r.similar_product_id): r
        for r in con.co_occurrence(order_lines.where("is_revenue"), "order_id").collect()
    }
    assert set(rows) == {(1, 2), (2, 1)}  # {1, 3} n'a été acheté ensemble qu'une fois
    assert rows[(1, 2)].together == 2
    assert rows[(2, 1)].score == 1.0


def test_session_products_from_clicks(spark):
    cur = load_job("staging_to_curated")
    t = datetime(2026, 12, 1, 22, 30)  # 23:30 à Paris
    clicks = spark.createDataFrame(
        [
            ("s1", "product_view", 1, t),
            ("s1", "product_view", 1, t),
            ("s1", "add_to_cart", 2, t),
            ("s1", "checkout_started", None, t),
            ("s1", "remove_from_cart", 3, t),  # pas un signe d'intérêt
            ("s2", "page_view", None, t),
        ],
        "session_id string, event_type string, product_id long, occurred_at timestamp",
    )
    rows = {(r.session_id, r.product_id): r for r in cur.build_session_products(clicks).collect()}
    assert set(rows) == {("s1", 1), ("s1", 2)}
    assert rows[("s1", 1)].views == 2 and not rows[("s1", 1)].added_to_cart
    assert rows[("s1", 2)].added_to_cart
    assert rows[("s1", 1)].session_date == D1
