from __future__ import annotations

import uuid

import pytest

from deployone.deployments.release import container_name
from deployone.deployments.service import ConfirmationRequiredError, refuse_production
from deployone.projects.models import Environment
from deployone.projects.service import default_hostname, route_id


def test_names_fit_the_agents_patterns() -> None:
    assert container_name("Shop", "staging", 12) == "d1-shop-staging-12"
    assert len(container_name("x" * 60, "y" * 30, 99999)) <= 63
    assert (
        default_hostname("staging", "shop", "apps.example.test") == "staging-shop.apps.example.test"
    )
    assert default_hostname("staging", "shop", None) is None
    assert route_id(uuid.UUID(int=1)).startswith("env-") and len(route_id(uuid.uuid4())) == 24


def test_production_is_refused_on_the_direct_path() -> None:
    with pytest.raises(ConfirmationRequiredError):
        refuse_production(
            Environment(kind="production", name="production", id=uuid.uuid4()), "Deploying"
        )
    refuse_production(Environment(kind="staging", name="staging", id=uuid.uuid4()), "Deploying")
