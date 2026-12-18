"""Taux de remplissage = stock / capacité, alerte au-dessus de 90 % (slide Logistique)."""

from types import SimpleNamespace

from app.services.stock_service import StockService


class FakeRepository:
    def warehouses_with_stored_units(self):
        return [
            (SimpleNamespace(id=1, name="Paris", capacity_units=1000), 620),
            (SimpleNamespace(id=2, name="Marseille", capacity_units=1000), 930),
        ]


def test_fill_rate_and_saturation():
    paris, marseille = StockService(FakeRepository()).warehouses()
    assert (paris.fill_rate, paris.status) == (0.62, "normal")
    assert (marseille.fill_rate, marseille.status) == (0.93, "near_saturation")
