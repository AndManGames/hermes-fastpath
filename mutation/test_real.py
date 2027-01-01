import pytest

from mutation.gate import Policy
from mutation.lab import instance

ADD = "Setze eine Packung Testreis auf die Einkaufsliste."
REMOVE = "Entferne eine Packung Testreis von der Einkaufsliste."


@pytest.fixture(scope="module")
def catalog():
    with instance() as api:
        location = api.request("GET", "objects/locations")[0]["id"]
        unit = api.add("quantity_units", name="Packung", name_plural="Packungen")
        pack = api.add("quantity_units", name="Carton", name_plural="Cartons")
        base = dict(qu_id_purchase=unit, qu_id_stock=unit, location_id=location)
        product = api.add("products", name="Testreis", **base)
        api.add("products", name="Tee", **base)
        api.add("products", name="TEE", **base)
        api.add("products", name="Reiskorn", **base)
        carton = api.add(
            "products", name="Trial Rice", **dict(base, qu_id_purchase=pack, qu_id_stock=pack)
        )
        mixed = api.add("products", name="Testmehl", **dict(base, qu_id_purchase=pack))
        other = api.add("shopping_lists", name="Reserved")
        chosen = api.add("shopping_lists", name="Pilot")
        policy = Policy(
            chosen,
            "Pilot",
            product,
            "Testreis",
            unit,
            "Packung",
            ("Laborreis",),
        )
        yield api, policy, other, carton, pack, mixed
