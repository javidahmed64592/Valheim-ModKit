"""Tests for the UnityPy reading helpers."""

from types import SimpleNamespace

from fakes import FakePointer, FakeReader, mono_behaviour, script

from valheim_asset_tools.unity import (
    MAX_LIST_ITEMS,
    component_fields,
    component_kind,
    describe_pointer,
    object_name,
    plain_value,
    script_class,
)


def test_object_name() -> None:
    """Objects use their own name, components their GameObject's, and failures give an empty name."""
    assert object_name(FakeReader("Material", SimpleNamespace(m_Name="wood"))) == "wood"
    assert object_name(mono_behaviour("Piece", owner="wood_beam")) == "wood_beam"
    assert object_name(mono_behaviour("Recipe")) == ""

    class Broken(FakeReader):
        def peek_name(self) -> str | None:
            raise ValueError

    assert object_name(Broken("Thing", SimpleNamespace())) == ""


def test_script_class_and_kind() -> None:
    """Script names include the namespace; unresolvable scripts fall back to MonoBehaviour."""
    namespaced = FakeReader("MonoBehaviour", SimpleNamespace(m_Script=script("Image", "UnityEngine.UI")))
    assert script_class(namespaced) == "UnityEngine.UI.Image"
    missing = FakeReader("MonoBehaviour", SimpleNamespace(m_Script=FakePointer(None, error=FileNotFoundError("x"))))
    assert script_class(missing) == "MonoBehaviour"
    assert component_kind(FakeReader("BoxCollider")) == "BoxCollider"
    assert component_kind(mono_behaviour("Piece")) == "Piece"


def test_describe_pointer() -> None:
    """Pointers describe their target; null and broken pointers are handled."""
    assert describe_pointer(FakePointer(mono_behaviour("ItemDrop", owner="Wood"))) == "ItemDrop:Wood"
    assert describe_pointer(FakePointer(mono_behaviour("Recipe"))) == "Recipe"
    assert describe_pointer(FakePointer(None)) is None
    assert describe_pointer(FakePointer(None, file_id=3, error=FileNotFoundError("gone"))) == "<unresolved 3:99: gone>"


def test_plain_value() -> None:
    """Pointers resolve through the assets file; lists are cut; bytes and floats are simplified."""
    target = FakeReader("Sprite", SimpleNamespace(m_Name="icon"))
    assets_file = SimpleNamespace(objects={target.path_id: target})
    pointer = {"m_FileID": 0, "m_PathID": target.path_id}
    value = {
        "icon": pointer,
        "none": {"m_FileID": 0, "m_PathID": 0},
        "list": list(range(MAX_LIST_ITEMS + 2)),
        "raw": b"abc",
        "number": 1.23456789,
        "nested": ({"x": 1},),
    }
    plain = plain_value(value, assets_file)
    assert plain["icon"] == "Sprite:icon"
    assert plain["none"] is None
    assert plain["list"][-1] == "... 2 more"
    assert len(plain["list"]) == MAX_LIST_ITEMS + 1
    assert plain["raw"] == "<3 bytes>"
    assert plain["number"] == 1.234568
    assert plain["nested"] == [{"x": 1}]
    assert plain_value(pointer, assets_file, resolve=False) == f"ptr 0:{target.path_id}"


def test_component_fields() -> None:
    """Unity's bookkeeping fields are dropped and typetree errors are reported, not raised."""
    reader = mono_behaviour("Piece", {"m_Script": {}, "m_Enabled": 1, "m_name": "$piece"})
    assert component_fields(reader) == {"m_name": "$piece"}
    broken = FakeReader("MonoBehaviour")
    broken.typetree = ValueError("bad tree")
    assert component_fields(broken) == {"error": "couldn't read typetree: bad tree"}
