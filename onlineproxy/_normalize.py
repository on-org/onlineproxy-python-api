"""Client-side normalisation of server quirks and request encoding shared by the sections."""

from __future__ import annotations

import enum
from typing import Any, Dict, List, Mapping, Optional, Union


class Unset(enum.Enum):
    """Marks an argument that was not passed where ``None`` is a meaningful value (``prolong_period=None``)."""

    UNSET = enum.auto()


UNSET = Unset.UNSET

_FILTER_KEYS = ("geo_country", "geo_region", "geo_city", "geo_operator", "type", "protocol")


def as_list(value: Any) -> List[Any]:
    """A list that may arrive as an object with numeric keys (``{"0":"RU","2":"BG"}``): its values, in order."""
    if isinstance(value, list):
        return list(value)
    if isinstance(value, dict):
        return list(value.values())
    return []


def filter_wire(filters: Optional[Mapping[str, Any]]) -> Dict[str, Union[List[str], bool]]:
    """Filters -> wire keys: non-empty lists, plus ``city_rotation`` when set. Unknown keys raise ``TypeError``."""
    out: Dict[str, Union[List[str], bool]] = {}
    if not filters:
        return out
    unknown = set(filters) - {*_FILTER_KEYS, "city_rotation"}
    if unknown:
        raise TypeError(f"Unknown filter keys: {sorted(unknown)}")
    for key in _FILTER_KEYS:
        values = filters.get(key)
        if values:
            out[key] = [str(v) for v in values]
    if filters.get("city_rotation") is not None:
        out["city_rotation"] = bool(filters["city_rotation"])
    return out


def compact(**values: Any) -> Dict[str, Any]:
    """Drop ``None`` and :data:`UNSET` values (unset optional parameters are omitted, never sent empty)."""
    return {k: v for k, v in values.items() if v is not None and v is not UNSET}


def path_id(value: int) -> int:
    """A path id: a positive integer, else ``TypeError`` (never sent to the server)."""
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise TypeError(f"Expected a positive integer id, got {value!r}")
    return value
