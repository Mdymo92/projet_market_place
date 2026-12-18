"""Les contrats sont des fichiers valides, et le générateur d'événements suit les contrats d'événements."""

import json
import random
import sys

import jsonschema
import pytest
import yaml

from conftest import ROOT

OPENAPI = sorted((ROOT / "contracts" / "openapi").glob("*.yaml"))
EVENTS = {p.stem: json.loads(p.read_text()) for p in (ROOT / "contracts" / "events").glob("*.json")}


@pytest.mark.parametrize("path", OPENAPI, ids=lambda p: p.name)
def test_openapi_files_are_valid(path):
    from openapi_spec_validator import validate

    validate(yaml.safe_load(path.read_text()))


@pytest.mark.parametrize("name", sorted(EVENTS))
def test_event_schemas_are_valid(name):
    jsonschema.Draft202012Validator.check_schema(EVENTS[name])


def test_generator_events_match_contracts():
    sys.path.insert(0, str(ROOT / "data" / "generator"))
    import generate

    rng = random.Random(42)
    session = generate.Session(rng)
    for _ in range(200):
        topic, _, event = session.next_event("black_friday")
        assert topic == "clicks"
        jsonschema.validate(event, EVENTS["click"])
        if session.done:
            session = generate.Session(rng)
    _, _, event = generate.shipment_event(rng)
    jsonschema.validate(event, EVENTS["shipment"])
