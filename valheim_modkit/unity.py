"""Helpers for reading UnityPy objects: names, pointers, scripts and typetree values."""

import logging
from typing import Any

from UnityPy.classes import PPtr

logger = logging.getLogger(__name__)

POINTER_KEYS = {"m_FileID", "m_PathID"}
SKIPPED_FIELDS = {
    "m_GameObject",
    "m_Enabled",
    "m_Script",
    "m_Name",
    "m_EditorHideFlags",
    "m_EditorClassIdentifier",
    "m_ObjectHideFlags",
    "m_CorrespondingSourceObject",
    "m_PrefabInstance",
    "m_PrefabAsset",
}
MAX_LIST_ITEMS = 64


def object_name(reader: Any) -> str:  # noqa: ANN401
    """Return a readable name for an object: its own name, or its GameObject's name for components."""
    try:
        name = reader.peek_name()
    except (AttributeError, ValueError, KeyError, TypeError):
        name = None
    if name:
        return str(name)
    try:
        game_object = reader.read().m_GameObject
        if game_object and game_object.m_PathID:
            return str(game_object.read().m_Name)
    except (AttributeError, FileNotFoundError, ValueError, KeyError):
        pass
    return ""


def script_class(reader: Any) -> str:  # noqa: ANN401
    """Return the class name of a MonoBehaviour's script, e.g. `Piece`, or `MonoBehaviour` if unknown."""
    try:
        script = reader.read().m_Script.read()
        namespace = getattr(script, "m_Namespace", "")
        return f"{namespace}.{script.m_ClassName}" if namespace else str(script.m_ClassName)
    except (AttributeError, FileNotFoundError, ValueError, KeyError) as error:
        logger.debug("Couldn't resolve script: %s", error)
        return "MonoBehaviour"


def component_kind(reader: Any) -> str:  # noqa: ANN401
    """Return a component's type, using the script class for MonoBehaviours."""
    kind = str(reader.type.name)
    return script_class(reader) if kind == "MonoBehaviour" else kind


def describe_pointer(pointer: Any) -> str | None:  # noqa: ANN401
    """Describe what a PPtr points at, e.g. `GameObject:wood_beam`, or None for a null pointer."""
    if not pointer.m_PathID:
        return None
    try:
        reader = pointer.deref()
    except (FileNotFoundError, KeyError, ValueError) as error:
        return f"<unresolved {pointer.m_FileID}:{pointer.m_PathID}: {error}>"
    kind = component_kind(reader)
    name = object_name(reader)
    return f"{kind}:{name}" if name else kind


def _plain_pointer(value: dict[str, Any], assets_file: Any, *, resolve: bool) -> str | None:  # noqa: ANN401
    if not value["m_PathID"]:
        return None
    if not resolve:
        return f"ptr {value['m_FileID']}:{value['m_PathID']}"
    return describe_pointer(PPtr(m_FileID=value["m_FileID"], m_PathID=value["m_PathID"], assetsfile=assets_file))


def plain_value(value: Any, assets_file: Any, *, resolve: bool = True) -> Any:  # noqa: ANN401
    """Turn a typetree value into JSON-friendly data, describing pointers by what they point at.

    Args:
        value: A value from `read_typetree()`.
        assets_file: The file the value was read from, used to resolve pointers.
        resolve: Resolve pointers (may load other bundles). When False they are left as numbers.

    Returns:
        Dicts, lists, numbers and strings only. Long lists are cut to 64 items.
    """
    if isinstance(value, dict):
        if set(value) == POINTER_KEYS:
            return _plain_pointer(value, assets_file, resolve=resolve)
        return {key: plain_value(item, assets_file, resolve=resolve) for key, item in value.items()}
    if isinstance(value, list | tuple):
        items = [plain_value(item, assets_file, resolve=resolve) for item in value[:MAX_LIST_ITEMS]]
        if len(value) > MAX_LIST_ITEMS:
            items.append(f"... {len(value) - MAX_LIST_ITEMS} more")
        return items
    if isinstance(value, bytes):
        return f"<{len(value)} bytes>"
    return round(value, 6) if isinstance(value, float) else value


def component_fields(reader: Any, *, resolve: bool = True) -> dict[str, Any]:  # noqa: ANN401
    """Return a component's serialized fields as plain data, without Unity's bookkeeping fields."""
    try:
        tree = reader.read_typetree()
    except (ValueError, KeyError, TypeError, AttributeError) as error:
        return {"error": f"couldn't read typetree: {error}"}
    return {
        key: plain_value(value, reader.assets_file, resolve=resolve)
        for key, value in tree.items()
        if key not in SKIPPED_FIELDS
    }
