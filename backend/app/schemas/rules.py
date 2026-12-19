from datetime import datetime
from typing import Any, Literal
import uuid
from pydantic import BaseModel, ConfigDict, Field, model_validator

SUPPORTED_RULE_OPERATORS = {"gt", "lt", "eq", "gte", "lte", "ne"}
SUPPORTED_CONDITION_TYPES = {
    "threshold",
    "range_outside",
    "event_match",
    "duration",
    "sustained_threshold",
    "rolling_count",
    "group",
}


def validate_condition_tree(cond: dict[str, Any]) -> None:
    """Validate that a rule condition JSON uses only allowlisted types and operators."""
    if not isinstance(cond, dict):
        raise ValueError("Condition must be a JSON object")

    # Support AND/OR group format: {"operator": "AND"|"OR", "conditions": [...]}
    if "conditions" in cond:
        group_op = str(cond.get("operator", "")).upper()
        if group_op not in {"AND", "OR"}:
            raise ValueError(f"Unsupported group operator '{group_op}'; expected AND or OR")
        sub = cond.get("conditions")
        if not isinstance(sub, list) or not (1 <= len(sub) <= 10):
            raise ValueError("Group conditions must contain between 1 and 10 items")
        for item in sub:
            validate_condition_tree(item)
        return

    cond_type = cond.get("type", "threshold")
    if cond_type not in SUPPORTED_CONDITION_TYPES:
        raise ValueError(f"Unsupported condition type '{cond_type}'")

    if cond_type in {"threshold", "sustained_threshold", "rolling_count"}:
        if not cond.get("field"):
            raise ValueError(f"Condition '{cond_type}' requires 'field'")
        op = cond.get("operator")
        if op not in SUPPORTED_RULE_OPERATORS:
            raise ValueError(f"Unsupported operator '{op}'; allowed: {sorted(SUPPORTED_RULE_OPERATORS)}")
        if "value" not in cond:
            raise ValueError(f"Condition '{cond_type}' requires 'value'")
    elif cond_type == "range_outside":
        if not cond.get("field"):
            raise ValueError("Condition 'range_outside' requires 'field'")
        if "min" not in cond or "max" not in cond:
            raise ValueError("Condition 'range_outside' requires 'min' and 'max'")
        if float(cond["min"]) >= float(cond["max"]):
            raise ValueError("Condition 'range_outside' requires min < max")


class RuleRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    organization_id: uuid.UUID | None = None
    name: str
    description: str | None = None
    event_type: str
    scope: dict[str, Any]
    condition: dict[str, Any]
    actions: list[dict[str, Any]]
    severity: str
    enabled: bool
    is_system: bool
    version: int
    location_id: uuid.UUID | None = None
    device_category: str | None = None
    created_by: str | None = None
    created_at: datetime
    updated_at: datetime


class RuleCreate(BaseModel):
    name: str = Field(min_length=2, max_length=200)
    description: str | None = Field(default=None, max_length=500)
    event_type: str = Field(min_length=1, max_length=100)
    scope: dict[str, Any] = Field(default_factory=dict)
    condition: dict[str, Any]
    actions: list[dict[str, Any]] = Field(default_factory=list)
    severity: Literal["warning", "major", "critical"] = "major"
    enabled: bool = True
    location_id: uuid.UUID | None = None
    device_category: str | None = None

    @model_validator(mode="after")
    def _validate_condition(self) -> "RuleCreate":
        validate_condition_tree(self.condition)
        return self


class RuleUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=200)
    description: str | None = Field(default=None, max_length=500)
    event_type: str | None = Field(default=None, min_length=1, max_length=100)
    scope: dict[str, Any] | None = None
    condition: dict[str, Any] | None = None
    actions: list[dict[str, Any]] | None = None
    severity: Literal["warning", "major", "critical"] | None = None
    enabled: bool | None = None
    location_id: uuid.UUID | None = None
    device_category: str | None = None

    @model_validator(mode="after")
    def _validate_condition(self) -> "RuleUpdate":
        if self.condition is not None:
            validate_condition_tree(self.condition)
        return self
