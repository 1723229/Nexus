"""What a rate-limit row may carry: the route template its path names, and counts a column holds."""

import pytest
from pydantic import ValidationError

from src.modules.rate_limit.models import RateLimit
from src.modules.rate_limit.schemas import RateLimitCreate, RateLimitRead, RateLimitUpdate


def _create(path: str) -> RateLimitCreate:
    return RateLimitCreate(path=path, limit=5, period=60)


@pytest.mark.parametrize(
    "path",
    ["/api/users", "/api/users/", "/api/users/{username}", "/files/{filepath:path}"],
)
def test_a_route_template_is_accepted(path: str):
    assert _create(path).path == path


@pytest.mark.parametrize(
    "path",
    [
        "/api/users/{",
        "/api/users}",
        "/api/{a}{b}",
        "api/v1/users",
        "/api//v1",
        "/api/users\n",
        "/api/users\n/api/tiers",
        "/api/users ",
        "/api/{id:bogus}",
    ],
)
def test_a_malformed_path_is_refused(path: str):
    with pytest.raises(ValidationError, match="route template|forward slash"):
        _create(path)


@pytest.mark.parametrize(
    "path",
    [
        "/api/items/{id:int}",
        "/api/items/{id:uuid}",
        "/api/items/{id:float}",
        "/api/items/{slug:str}",
        "/files/{filepath:path}",
        "/api/items/{id}.json",
        "/v{version}/items",
        "/api/items/{id}/sub-items",
    ],
)
def test_a_template_starlette_declares_is_accepted(path: str):
    """Converters and a template with text around the braces are how routes are written."""
    assert _create(path).path == path


def test_an_update_validates_the_path_the_same_way():
    assert RateLimitUpdate(path="/api/users/{username}").path == "/api/users/{username}"

    with pytest.raises(ValidationError, match="route template"):
        RateLimitUpdate(path="/api/users/{")


def _required_columns(model) -> tuple[str, ...]:
    return tuple(
        attribute.key for attribute in model.__mapper__.column_attrs if not any(column.nullable for column in attribute.columns)
    )


def test_the_guarded_names_are_the_models_required_columns():
    assert RateLimitUpdate.NOT_NULLABLE == _required_columns(RateLimit)


def test_a_required_column_cannot_be_nulled():
    with pytest.raises(ValidationError, match="cannot be set to null"):
        RateLimitUpdate(path=None)


def test_reading_a_row_the_app_already_holds_is_not_validated_as_input():
    """A row stored before the path format was tightened must still serialize."""
    row = RateLimitRead(id=1, tier_id=2, name="legacy", path="/api/users/42", limit=5, period=60)

    assert row.path == "/api/users/42"
    assert RateLimitRead(id=1, tier_id=2, name="odd", path="/a{", limit=0, period=0).limit == 0


@pytest.mark.parametrize("count", [3000000000, 0])
@pytest.mark.parametrize("field", ["limit", "period"])
def test_a_count_the_column_cannot_hold_is_refused(field: str, count: int):
    """``limit`` and ``period`` reach ``Integer`` columns, and a value past one answered 500."""
    with pytest.raises(ValidationError):
        RateLimitCreate.model_validate({"path": "/api/users/", "limit": 5, "period": 60, field: count})

    with pytest.raises(ValidationError):
        RateLimitUpdate.model_validate({field: count})


def test_the_largest_count_the_column_holds_is_accepted():
    accepted = RateLimitCreate(path="/api/users/", limit=2147483647, period=2147483647)

    assert (accepted.limit, accepted.period) == (2147483647, 2147483647)
    assert RateLimitUpdate(limit=2147483647).limit == 2147483647
