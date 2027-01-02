"""Checks that the QML stubs in tests/support/qml match the real Omarchy shell and Quickshell."""

import functools
import re
import unittest
from pathlib import Path
from typing import NamedTuple

from support.paths import QML_STUBS, shipped_qml_files

OMARCHY = Path("/usr/share/omarchy")
SHELL = OMARCHY / "shell"
QT_MODULES = Path("/usr/lib/qt6/qml")
# Where each stub module's real types are defined.
MODULES = {
    "qs/Commons": SHELL / "Commons",
    "qs/Ui": SHELL / "Ui",
    "Quickshell": QT_MODULES / "Quickshell",
    "Quickshell/Io": QT_MODULES / "Quickshell/Io",
}
TYPE_FILES = (
    QT_MODULES / "Quickshell/quickshell-core.qmltypes",
    QT_MODULES / "Quickshell/Io/quickshell-io.qmltypes",
    QT_MODULES / "QtQuick/Templates/plugins.qmltypes",
)
# Members that only tests use. The panel must never read one, because Omarchy does not have it.
TEST_ONLY = {
    "Util": {"rtlMode"},
    "PanelToolTip": {"showing", "target"},
    "Quickshell": {"detachedCalls", "envVars"},
    "Process": {"autoAssignPid", "emitStderr", "emitStdout", "finish"},
}
NUMBERS = {"int", "real", "double", "float"}


class Member(NamedTuple):
    kind: str
    type: str = ""
    parameters: int = 0


def without_comments_and_text(source: str) -> str:
    token = re.compile(r'"(?:[^"\\\n]|\\.)*"|\'(?:[^\'\\\n]|\\.)*\'|//[^\n]*|/\*.*?\*/', re.DOTALL)
    return token.sub(lambda m: '""' if m[0][0] in "\"'" else "", source)


def parameters(text: str) -> int:
    return len([p for p in text.split(",") if p.strip()])


def declared(source: str) -> tuple[str, dict[str, Member]]:
    """Return a QML file's base type and the members its root object declares."""
    code = without_comments_and_text(source)
    root = re.search(r"^([A-Z][\w.]*)\s*\{", code, re.MULTILINE)
    depth, lines = 1, []
    for line in code[root.end() :].split("\n"):
        if depth == 1:
            lines.append(line)
        depth += line.count("{") - line.count("}")
    members = {}
    for line in lines:
        if match := re.match(
            r"\s*(?:(?:readonly|required|default|final)\s+)*property\s+(?:alias|([\w.]+(?:<\w+>)?))\s+(\w+)",
            line,
        ):
            members[match[2]] = Member("property", match[1] or "alias")
        elif match := re.match(r"\s*signal\s+(\w+)\s*(?:\(([^)]*)\))?", line):
            members[match[1]] = Member("signal", parameters=parameters(match[2] or ""))
        elif match := re.match(r"\s*function\s+(\w+)\s*\(([^)]*)\)", line):
            members[match[1]] = Member("function", parameters=parameters(match[2]))
    return root[1].rsplit(".", 1)[-1], members


@functools.cache
def compiled_types() -> dict[str, tuple[str, dict[tuple[str, str], list[Member]]]]:
    """Return the base type and members of each compiled type, under its C++ name and its QML name."""
    found = {}
    for path in TYPE_FILES:
        if not path.is_file():
            continue
        for text in re.split(r"\n    Component \{", path.read_text(encoding="utf-8"))[1:]:
            members = {}
            entries = re.split(r"\n        (?=(?:Property|Signal|Method) \{)", text)
            for entry in entries[1:]:
                kind = {"Property": "property", "Signal": "signal", "Method": "function"}[
                    entry.split(" ", 1)[0]
                ]
                name = re.search(r'name: "(\w+)"', entry)[1]
                type_name = re.search(r'\btype: "([^"]+)"', entry) if kind == "property" else None
                member = Member(kind, type_name[1] if type_name else "", entry.count("Parameter {"))
                # A property and its signal can share a name, and a method can have overloads.
                members.setdefault((name, kind), []).append(member)
            base = re.search(r'\n        prototype: "([^"]+)"', entries[0])
            record = (base[1] if base else "", members)
            found[re.search(r'name: "([^"]+)"', entries[0])[1]] = record
            for name in re.findall(r'"[\w.]+/(\w+) [\d.]+"', entries[0]):
                found.setdefault(name, record)
    return found


def real_members(module: str, name: str) -> dict[tuple[str, str], list[Member]]:
    """Return every member of a real type, including the ones it inherits."""
    found: dict[tuple[str, str], list[Member]] = {}
    while name:
        path = next(
            (
                d / f"{name}.qml"
                for d in (MODULES[module], SHELL / "Ui")
                if (d / f"{name}.qml").is_file()
            ),
            None,
        )
        if path:
            name, members = declared(path.read_text(encoding="utf-8"))
            for key, member in members.items():
                found.setdefault((key, member.kind), []).append(member)
        elif name in compiled_types():
            name, compiled = compiled_types()[name]
            for key, overloads in compiled.items():
                found.setdefault(key, []).extend(overloads)
        else:
            break
    return found


def stubs() -> list[tuple[str, str, dict[str, Member]]]:
    found = []
    for module in MODULES:
        for path in sorted((QML_STUBS / module).glob("*.qml")):
            if path.stem != "MockBus":
                found.append((module, path.stem, declared(path.read_text(encoding="utf-8"))[1]))
    return found


def compatible(stub: Member, real: Member) -> bool:
    if stub.kind == "property":
        names = {stub.type.removeprefix("Q").lower(), real.type.removeprefix("Q").lower()}
        return bool({"var", "variant", "alias"} & names) or len(names) == 1 or names <= NUMBERS
    # A test can pass fewer values than Omarchy accepts, but never more.
    return (
        stub.parameters == real.parameters
        if stub.kind == "signal"
        else stub.parameters <= real.parameters
    )


def group_keys(source: str, name: str) -> set[str]:
    """Return the names inside a property that holds an object, such as Style.font."""
    opening = re.search(rf"\bproperty \w+ {name}: (?:\(\{{|QtObject \{{)", source)
    depth, end = 1, opening.end()
    while depth:
        depth += {"{": 1, "}": -1}.get(source[end], 0)
        end += 1
    body = source[opening.end() : end]
    return set(re.findall(r"\bproperty \w+ (\w+):", body)) or set(re.findall(r"(\w+):", body))


def panel_code() -> str:
    return "\n".join(
        without_comments_and_text(p.read_text(encoding="utf-8")) for p in shipped_qml_files()
    )


def used_members(name: str) -> set[str]:
    return set(re.findall(rf"(?<!import )\b{name}\.([a-zA-Z]\w*)", panel_code()))


class StubTests(unittest.TestCase):
    """These need only this repository."""

    def test_every_stub_declares_members(self):
        names = {name for _, name, _ in stubs()}
        self.assertEqual(
            names,
            {"Style", "Color", "Util", "I18n", "Translations", "Panel", "BarIconButton", "KeyboardPanel"}
            | {"PanelToolTip", "PanelActionButton", "Quickshell", "Process", "SplitParser", "FileView"},
        )
        for _, name, members in stubs():
            with self.subTest(stub=name):
                self.assertTrue(members)

    def test_module_files_list_every_stub(self):
        for module in MODULES:
            listed = re.findall(
                r"(\w+)\.qml$", (QML_STUBS / module / "qmldir").read_text(), re.MULTILINE
            )
            on_disk = {path.stem for path in (QML_STUBS / module).glob("*.qml")}
            with self.subTest(module=module):
                self.assertEqual(set(listed), on_disk)

    def test_the_panel_never_uses_a_test_only_member(self):
        code = panel_code()
        for name, members in TEST_ONLY.items():
            stub = next(declares for _, stub_name, declares in stubs() if stub_name == name)
            for member in members:
                with self.subTest(stub=name, member=member):
                    self.assertIn(member, stub)
                    self.assertNotIn(member, used_members(name))
        # These two would be set on a tooltip instance, such as components/Hint.qml.
        self.assertNotRegex(code, r"Ui\.PanelToolTip \{[^}]*\b(?:showing|target):")

    def test_stubs_cover_the_shared_values_the_panel_uses(self):
        for module, name, members in stubs():
            if module == "qs/Commons" and name != "Translations":
                with self.subTest(stub=name):
                    self.assertEqual(used_members(name) - set(members), set())
        style = (QML_STUBS / "qs/Commons/Style.qml").read_text(encoding="utf-8")
        color = (QML_STUBS / "qs/Commons/Color.qml").read_text(encoding="utf-8")
        code = panel_code()
        self.assertEqual(set(re.findall(r"Style\.font\.(\w+)", code)) - group_keys(style, "font"), set())
        self.assertEqual(
            set(re.findall(r"Color\.popups\.(\w+)", code)) - group_keys(color, "popups"), set()
        )

    def test_reading_declarations(self):
        source = (
            "import QtQuick\n// Item {\nRow {\n  id: x\n  readonly property int size: 1 // property int no\n"
            "  property alias item: y\n  default property list<Item> rows\n  signal plain\n  signal moved(int x, int y)\n"
            '  function go(a, b) {\n    property: "}"\n  }\n  Item {\n    property int hidden: 1\n  }\n'
            "  function last() { return 1 }\n}\n"
        )
        base, members = declared(source)
        self.assertEqual(base, "Row")
        self.assertEqual(
            members,
            {
                "size": Member("property", "int"),
                "item": Member("property", "alias"),
                "rows": Member("property", "list<Item>"),
                "plain": Member("signal"),
                "moved": Member("signal", parameters=2),
                "go": Member("function", parameters=2),
                "last": Member("function"),
            },
        )


class OmarchyContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not OMARCHY.is_dir():
            raise unittest.SkipTest(
                f"{OMARCHY} is missing, so there is no Omarchy shell to compare with"
            )

    def test_real_types_are_found(self):
        """Without this, a moved file would leave nothing to compare."""
        self.assertTrue((SHELL / "Commons/qmldir").is_file() and (SHELL / "Ui/qmldir").is_file())
        for module, name, _ in stubs():
            with self.subTest(stub=name):
                self.assertTrue(real_members(module, name))

    def test_omarchy_exports_every_stubbed_type(self):
        for module in ("qs/Commons", "qs/Ui"):
            stub = re.findall(
                r"^(?:singleton )?\w+ ", (QML_STUBS / module / "qmldir").read_text(), re.MULTILINE
            )
            real = (MODULES[module] / "qmldir").read_text(encoding="utf-8")
            for line in stub:
                if not line.startswith("module "):
                    with self.subTest(type=line.strip()):
                        self.assertRegex(real, rf"(?m)^{line}")

    def test_every_stub_member_exists_and_is_compatible(self):
        for module, name, members in stubs():
            real = real_members(module, name)
            for member, stub in members.items():
                if member in TEST_ONLY.get(name, ()):
                    continue
                with self.subTest(stub=name, member=member):
                    candidates = real.get((member, stub.kind), [])
                    self.assertTrue(candidates, f"{name}.{member} is not a {stub.kind} in Omarchy")
                    self.assertTrue(any(compatible(stub, c) for c in candidates), (stub, candidates))

    def test_test_only_members_are_still_missing_from_omarchy(self):
        for module, name, _ in stubs():
            names = {member for member, _ in real_members(module, name)}
            with self.subTest(stub=name):
                self.assertEqual(TEST_ONLY.get(name, set()) & names, set())

    def test_grouped_values_exist(self):
        for name, group in (("Style", "font"), ("Color", "popups")):
            stub = (QML_STUBS / f"qs/Commons/{name}.qml").read_text(encoding="utf-8")
            real = (SHELL / f"Commons/{name}.qml").read_text(encoding="utf-8")
            with self.subTest(group=f"{name}.{group}"):
                self.assertTrue(group_keys(stub, group))
                self.assertEqual(group_keys(stub, group) - group_keys(real, group), set())

    def test_everything_the_panel_uses_exists(self):
        for module, name, _ in stubs():
            if module not in ("qs/Commons", "Quickshell") or name == "Translations":
                continue
            names = {member for member, _ in real_members(module, name)}
            with self.subTest(type=name):
                self.assertTrue(used_members(name))
                self.assertEqual(used_members(name) - names, set())


if __name__ == "__main__":
    unittest.main()
