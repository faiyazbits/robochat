"""Cross-language guard: the Pydantic SSE models must match the shared fixture.

The same fixture (``packages/shared-types/sse-events.fixture.json``) is asserted
by the TypeScript test in ``packages/shared-types``. If the TS contract, the
Pydantic models, and this fixture ever disagree on event types, field names, or
optionality, one of the two parity tests fails.
"""

from __future__ import annotations

import json
import typing
from pathlib import Path

from robochat_api.sse_events import EVENT_MODELS

REPO_ROOT = Path(__file__).resolve().parents[3]
FIXTURE_PATH = REPO_ROOT / "packages" / "shared-types" / "sse-events.fixture.json"


def _fixture_events() -> dict[str, dict[str, bool]]:
    """Map each fixture event type to ``{field_name: is_optional}``."""
    raw = json.loads(FIXTURE_PATH.read_text())["events"]
    parsed: dict[str, dict[str, bool]] = {}
    for event_type, fields in raw.items():
        parsed[event_type] = {
            name.removesuffix("?"): name.endswith("?") for name in fields
        }
    return parsed


def _model_discriminant(model: type) -> str:
    """The literal value of a model's ``type`` field."""
    annotation = model.model_fields["type"].annotation
    (literal_value,) = typing.get_args(annotation)
    return literal_value


def _model_fields(model: type) -> dict[str, bool]:
    """Map each model field to ``is_optional``. ``type`` is always required."""
    result: dict[str, bool] = {}
    for name, field in model.model_fields.items():
        result[name] = False if name == "type" else not field.is_required()
    return result


def test_event_types_match_fixture() -> None:
    fixture = _fixture_events()
    model_types = {_model_discriminant(m) for m in EVENT_MODELS}
    assert model_types == set(fixture)


def test_fields_and_optionality_match_fixture() -> None:
    fixture = _fixture_events()
    for model in EVENT_MODELS:
        event_type = _model_discriminant(model)
        assert _model_fields(model) == fixture[event_type], event_type
