"""Checks that i18n/en.json and the panel's source agree with each other."""

import functools
import json
import re
import unittest

from support.paths import (
    I18N_EN,
    LIB,
    QML_TESTS,
    ROOT,
    shipped_js_files,
    shipped_qml_files,
)

# Entries nothing reads. Remove one here when it is removed from en.json, and never add one.
DEAD_KEYS = {"aur", "help.skip", "preference", "savedPreference", "use"}

CALL = re.compile(r"(?<![\w.])(?:[\w.]+\.)?(t|tr|tn|count)\(")
LITERAL = re.compile(r'"((?:[^"\\]|\\.)*)"')
PLACEHOLDER = re.compile(r"%(\d)")


def read(rel) -> str:
    return (ROOT / rel).read_text(encoding="utf-8")


@functools.cache
def catalog() -> dict:
    return json.loads(I18N_EN.read_text(encoding="utf-8"))


def literals(text: str) -> list[str]:
    return LITERAL.findall(text)


# Reading the source


@functools.cache
def masked(source: str) -> str:
    """Blank out comments, regular expressions, and string contents, keeping every offset."""
    out = list(source)
    i, previous = 0, ""
    while i < len(source):
        char = source[i]
        end = i
        if source.startswith("//", i):
            end = source.find("\n", i)
            end = len(source) if end < 0 else end
            out[i:end] = " " * (end - i)
        elif source.startswith("/*", i):
            end = source.index("*/", i) + 2
            out[i:end] = [c if c == "\n" else " " for c in source[i:end]]
        elif char in "\"'`" or (char == "/" and (not previous or previous in "(,=:[!&|?{};")):
            end, in_class = i + 1, False
            while source[end] != char or in_class:
                if source[end] == "\\":
                    end += 1
                elif char == "/" and source[end] in "[]":
                    in_class = source[end] == "["
                end += 1
            out[i + 1 : end] = " " * (end - i - 1)
            end += 1
            previous = char
        if end > i:
            i = end
            continue
        if not char.isspace():
            previous = char
        i += 1
    return "".join(out)


def closing(code: str, start: int) -> int:
    """Return the offset of the bracket that closes the one at start, in masked code."""
    depth = 0
    for i in range(start, len(code)):
        if code[i] in "([{":
            depth += 1
        elif code[i] in ")]}":
            depth -= 1
            if not depth:
                return i
    raise AssertionError(f"Unbalanced bracket: {code[start : start + 60]!r}")


def split_top(text: str, token: str) -> tuple[str, str] | None:
    """Split an expression at the first token outside brackets and strings."""
    code, i = masked(text), 0
    while i < len(code):
        if code[i] in "([{":
            i = closing(code, i)
        elif code.startswith(token, i) and not (token == "?" and code.startswith("?.", i)):
            return text[:i], text[i + len(token) :]
        i += 1
    return None


def results(expression: str) -> list[str]:
    """Return every expression that a ternary, a fallback, or an indexed list can produce."""
    text = expression.strip()
    if text.startswith("(") and closing(masked(text), 0) == len(text) - 1:
        return results(text[1:-1])
    if parts := split_top(text, "?"):
        rest, depth = parts[1], 0
        # Match this ternary's own colon, past the ones of nested ternaries.
        code, i = masked(rest), 0
        while i < len(code):
            if code[i] in "([{":
                i = closing(code, i)
            elif code[i] == "?" and not code.startswith("?.", i):
                depth += 1
            elif code[i] == ":":
                if not depth:
                    return results(rest[:i]) + results(rest[i + 1 :])
                depth -= 1
            i += 1
    if parts := split_top(text, "||"):
        return results(parts[0]) + results(parts[1])
    if text.startswith("[") and re.fullmatch(r"\[[\w.]+\]", text[closing(masked(text), 0) + 1 :]):
        return [f'"{value}"' for value in literals(text) if value]
    return [text]


@functools.cache
def translate_calls() -> list[dict]:
    """Return every call that looks up a label, with the results its key can have."""
    calls = []
    for path in (*shipped_qml_files(), *shipped_js_files()):
        source = path.read_text(encoding="utf-8")
        code = masked(source)
        for match in CALL.finditer(code):
            if re.search(r"function\s+$", code[: match.start()]):
                continue
            end = closing(code, match.end() - 1)
            arguments = source[match.end() : end]
            first = split_top(arguments, ",")
            filled, chain = 0, end + 1
            while arg := re.compile(r"\s*\.arg\(").match(code, chain):
                filled += 1
                chain = closing(code, arg.end() - 1) + 1
            calls.append(
                {
                    "where": f"{path.relative_to(ROOT)}:{source.count(chr(10), 0, match.start()) + 1}",
                    "file": path.name,
                    "function": match[1],
                    "results": results(first[0] if first else arguments),
                    "filled": filled,
                }
            )
    return calls


# The values that computed keys can take, read from where the panel defines them


def block(source: str, opening: str) -> str:
    """Return the bracketed block that starts at the end of opening."""
    start = source.index(opening) + len(opening) - 1
    return source[start : closing(masked(source), start) + 1]


def line_list(source: str, opening: str) -> list[str]:
    return literals(source[source.index(opening) :].split("\n", 1)[0])


def tabs() -> list[str]:
    return line_list(read("Dashboard.qml"), "property var tabs:")


def filters() -> list[str]:
    source = read("Dashboard.qml")
    found = literals(source[source.index("property var filters:") : source.index("property var list:")])
    return [key for key in found if key]


def offered_actions() -> set[str]:
    """Return the names in the views' action lists. They are the quoted words that have an icon."""
    regions = [
        block(read("Dashboard.qml"), "readonly property var actions: {"),
        block(read("views/FilesView.qml"), "  actions: {"),
        block(read("views/FilesView.qml"), "function fileActions(r) {"),
        block(read("views/AppsView.qml"), "function appActions(r, selectedScope) {"),
    ]
    found = {value for region in regions for value in literals(region)}
    found.update(line_list(read("views/AppsView.qml"), "  actions: ["))
    found.update(line_list(read("views/SettingsView.qml"), "  actions: group"))
    icons = block(read("Actions.js"), "return {")
    names = set(re.findall(r'([a-zA-Z][\w-]*)"?:', icons))
    # The push confirmation is a text button without an icon.
    return found & (names | {"acknowledgePush"})


def icon_lookups() -> set[str]:
    # actionLabel() gives these actions an entry of their own.
    return offered_actions() - {"ignore-folder", "unignore-folder", "edit-gitignore"}


def categories() -> set[str]:
    source = read("AppGroups.js")
    subs = block(source, "var SUB_ORDER = {")
    found = set(literals(block(source, "var TOP_ORDER = [")))
    for top, names in re.findall(r"(\w+): \[(.*?)\]", subs):
        found.update(f"{top}.{name}" for name in literals(names))
    return found


def help_sections() -> dict[str, list[list[str]]]:
    source = block(read("views/HelpView.qml"), "property var sections: ({")
    return {
        tab: [literals(row) for row in re.findall(r"\[([^\[\]]+)\]", rows)]
        for tab, rows in re.findall(r"(\w+):\[(.*?)\n    \]", source, re.DOTALL)
    }


def help_terms() -> set[str]:
    return {term for rows in help_sections().values() for row in rows for term in row[1:]}


def help_tips() -> set[str]:
    source = block(read("views/HelpView.qml"), "function meaning(k) {")
    (names,) = re.findall(r"\[(\"user\".*?)\]\.includes", source)
    return set(literals(names))


def help_meanings() -> set[str]:
    named = {term for term in help_terms() if len(term) > 1 and not term.startswith("history.")}
    return {term.removeprefix("app.") for term in named - help_tips() - {"ownerOnly"}}


def shortcuts() -> set[str]:
    source = read("views/HelpView.qml")
    (always,) = re.findall(r"model: (\[.*?\])\.concat\(help\.shortcuts.*?,(\[.*?\])\)", source)
    return set(literals(block(source, "property var shortcuts: ({") + "".join(always)))


def app_types() -> set[str]:
    return {term.removeprefix("app.") for term in help_terms() if term.startswith("app.")}


def indicators() -> set[str]:
    return set(re.findall(r"(\w+): \"", block(read("Omasync.qml"), "property var glyphs: ({")))


def settings_rows() -> set[str]:
    """Return the labels of settings rows that have no title of their own."""
    rows = re.findall(r"\{\s*key:[^{}]*", read("views/SettingsView.qml"))
    found = set()
    for row in rows:
        if not re.search(r"\btitle:", row):
            found.add((re.findall(r'label:\s*"(\w+)"', row) or re.findall(r'key:\s*"(\w+)"', row))[0])
    return found


def settings_sections() -> set[str]:
    return set(re.findall(r'section:\s*"(\w+)"', read("views/SettingsView.qml")))


def settings_groups() -> set[str]:
    return set(re.findall(r'if \(group === "(\w+)"\)', read("views/SettingsView.qml"))) - {"profiles"}


def intervals() -> set[str]:
    return set(line_list(read("views/SettingsView.qml"), "property var intervals:"))


def named_profiles() -> set[str]:
    source = block(read("views/SettingsView.qml"), "function label(name) {")
    return set(literals(source[: source.index("includes")]))


def default_kinds() -> set[str]:
    (kinds,) = re.findall(r'"defaults": \((.*?)\)', read("lib/configuration.py"))
    return set(literals(kinds))


def sync_states() -> set[str]:
    source = read("views/CheckpointFilesView.qml")
    return set(literals(source[source.index("property string syncKey:") :].split(".includes", 1)[0]))


def not_sent_reasons() -> set[str]:
    return {"binary", "partial", "sensitive"}


def prefixed(prefix: str, names, suffix: str = "") -> set[str]:
    return {prefix + name + suffix for name in names}


def file_states() -> set[str]:
    (codes,) = re.findall(r'"([A-Z]+)"\.includes', read("components/FileRow.qml"))
    return prefixed("file.", codes)


# Passes a key it was given to the catalog. The calls that supply the key are checked instead.
FORWARDS = {
    ("Dashboard.qml", "k"),
    ("Field.qml", "key"),
}
# Every computed key, with the entries it can name. A new one must be added here.
COMPUTED = {
    ("Dashboard.qml", "key"): icon_lookups,
    ("Dashboard.qml", '"tip." + key'): lambda: {"tip.keep", "tip.exclude", "tip.skip", "tip.skipGroup"},
    ("Dashboard.qml", "r.label"): lambda: {"setup"},
    ("Dashboard.qml", "r.labelKey"): lambda: prefixed("category.", categories()),
    ("Dashboard.qml", "filters[sub]"): filters,
    ("Dashboard.qml", '"app."+r.app_type'): lambda: prefixed("app.", app_types()),
    ("Dashboard.qml", "modelData"): lambda: {*tabs(), *filters()},
    ("Dashboard.qml", '"tip."+modelData'): lambda: prefixed("tip.", filters()),
    ("Dashboard.qml", "page.item.key"): set,
    ("Omasync.qml", '"status." + root.indicator'): lambda: prefixed("status.", indicators()),
    ("FileRow.qml", '"file."+code[0]'): file_states,
    ("FileRow.qml", '"file."+c'): file_states,
    ("CheckpointFilesView.qml", "view.syncKey"): lambda: prefixed("history.", sync_states()),
    ("CheckpointFilesView.qml", 'view.syncKey + "Short"'): lambda: prefixed(
        "history.", sync_states(), "Short"
    ),
    ("CheckpointView.qml", "key"): lambda: (
        prefixed("notSent.", not_sent_reasons())
        | prefixed("tip.notSent.", not_sent_reasons())
        | {"groupStep", "groupStepUngrouped"}
    ),
    ("HelpView.qml", "k"): lambda: {term for term in help_terms() if len(term) > 1 and term != "aur"},
    ("HelpView.qml", 'k.replace(/Short$/, "")'): lambda: {
        term.removesuffix("Short") for term in help_terms() if term.startswith("history.")
    },
    ("HelpView.qml", '"file."+k'): lambda: prefixed(
        "file.", {term for term in help_terms() if len(term) == 1 and term != "U"}
    ),
    ("HelpView.qml", '"tip."+k'): lambda: prefixed("tip.", help_tips() & help_terms()),
    ("HelpView.qml", '"help."+k.replace(/^app\\./,"")'): lambda: prefixed("help.", help_meanings()),
    ("HelpView.qml", "help.panel.tabName"): tabs,
    ("HelpView.qml", "section.modelData[0]"): lambda: {
        row[0] for rows in help_sections().values() for row in rows
    },
    ("HelpView.qml", '"key."+help.shortcutKey(modelData)'): lambda: (
        prefixed("key.", shortcuts()) | {"key.filtersExtras"}
    ),
    ("HelpView.qml", '"shortcut."+modelData'): lambda: prefixed("shortcut.", shortcuts()),
    ("HelpView.qml", '"legend."+modelData'): lambda: prefixed("legend.", indicators()),
    ("SettingsView.qml", "key"): intervals,
    ("SettingsView.qml", "name"): intervals,
    ("SettingsView.qml", '"profile."+name'): lambda: prefixed("profile.", named_profiles()),
    ("SettingsView.qml", '"about."+row.entry.name'): lambda: prefixed("about.", named_profiles()),
    ("SettingsView.qml", '"default."+r.name'): lambda: prefixed("default.", default_kinds()),
    ("SettingsView.qml", "settings.group"): settings_groups,
    ("SettingsView.qml", "entry.section"): settings_sections,
    ("SettingsView.qml", "row.entry.label"): settings_rows,
    ("SettingsView.qml", "row.entry.key"): settings_rows,
    ("AppGroups.js", "key"): lambda: prefixed("category.", categories()),
    ("AppGroups.js", '"app." + r.app_type'): lambda: prefixed("app.", app_types()),
}


def notification_keys() -> set[str]:
    """Return the entries that the background check reads for desktop notifications."""
    source = (LIB / "notifications.py").read_text(encoding="utf-8")
    state = source[source.index("def pull_state(") : source.index("def remote_notice(")]
    kinds = set(re.findall(r'return "(\w+)"', state)) | {"diverged"}
    reminders = set(re.findall(r'"(\w+)": "', re.search(r"LOCAL_REMINDERS = .*", source)[0]))
    found = {key for key in re.findall(r'labels\["([^"]+)"\]', source) if not key.endswith(".")}
    found |= prefixed("notification.", kinds) | prefixed("notification.", kinds, ".action")
    found |= prefixed("notification.", reminders) | prefixed("notification.", reminders, ".title")
    found |= prefixed("notification.", re.findall(r'count\("(\w+)"', source))
    return found


@functools.cache
def panel_keys() -> dict[str, list[str]]:
    """Return every entry the panel can look up, with the places that do."""
    found: dict[str, list[str]] = {}
    for call in translate_calls():
        for result in call["results"]:
            if literal := LITERAL.fullmatch(result):
                keys = [literal[1]]
            elif (call["file"], result) in FORWARDS:
                continue
            else:
                keys = COMPUTED.get((call["file"], result), set)()
            for key in keys:
                found.setdefault(key, []).append(call["where"])
    return found


def forms(value) -> dict[str, str]:
    return value if isinstance(value, dict) else {"other": value}


class CatalogTests(unittest.TestCase):
    def test_file_is_plain_utf8_json_without_duplicate_keys(self):
        raw = I18N_EN.read_bytes()
        self.assertFalse(raw.startswith(b"\xef\xbb\xbf"), "en.json starts with a byte order mark")

        def unique(pairs):
            names = [name for name, _ in pairs]
            self.assertEqual(sorted({n for n in names if names.count(n) > 1}), [])
            return dict(pairs)

        data = json.loads(raw.decode("utf-8"), object_pairs_hook=unique)
        self.assertIsInstance(data, dict)
        self.assertGreater(len(data), 400)

    def test_every_value_is_text_or_english_plural_forms(self):
        for key, value in catalog().items():
            with self.subTest(key=key):
                self.assertIsInstance(value, (str, dict))
                if isinstance(value, dict):
                    self.assertEqual(set(value), {"one", "other"})
                for text in forms(value).values():
                    self.assertIsInstance(text, str)
                    self.assertTrue(text.strip())
                    self.assertEqual(text, text.strip())
                    self.assertNotRegex(text, r"[\x00-\x09\x0b-\x1f\x7f]")

    def test_placeholders_count_up_from_one_and_match_across_plural_forms(self):
        for key, value in catalog().items():
            with self.subTest(key=key):
                found = {name: set(map(int, PLACEHOLDER.findall(t))) for name, t in forms(value).items()}
                numbers = found["other"]
                self.assertEqual(numbers, set(range(1, len(numbers) + 1)))
                if isinstance(value, dict):
                    self.assertEqual(found["one"], numbers)
                    self.assertIn(1, numbers, "a plural entry shows its count")

    def test_tooltips_do_not_end_with_a_period(self):
        for key, value in catalog().items():
            if key.startswith("tip."):
                for text in forms(value).values():
                    with self.subTest(key=key):
                        self.assertFalse(text.endswith("."), text)


class SourceTests(unittest.TestCase):
    def test_every_shipped_file_is_scanned(self):
        scanned = {call["file"] for call in translate_calls()}
        for path in (*shipped_qml_files(), *shipped_js_files()):
            source = path.read_text(encoding="utf-8")
            if re.search(r"\bt\(\"", source):
                with self.subTest(file=path.name):
                    self.assertIn(path.name, scanned)
        self.assertGreater(len(translate_calls()), 200)
        on_disk = {p for pattern in ("*.qml", "*.js") for p in ROOT.glob(pattern)}
        on_disk |= {
            p for folder in ("components", "views") for p in (ROOT / folder).rglob("*.[qj][ms]*")
        }
        self.assertEqual(on_disk, {*shipped_qml_files(), *shipped_js_files()})

    def test_every_computed_key_is_declared(self):
        """List new computed keys in COMPUTED, so the checks below know which entries they need."""
        found = {
            (call["file"], result)
            for call in translate_calls()
            for result in call["results"]
            if not LITERAL.fullmatch(result)
        }
        declared = FORWARDS | set(COMPUTED)
        self.assertEqual(found - declared, set(), "undeclared computed keys")
        self.assertEqual(declared - found, set(), "declared keys the panel no longer computes")

    def test_declared_values_are_read_from_the_source(self):
        """An empty or partial list would hide missing entries."""
        self.assertEqual(tabs(), ["files", "apps", "extras", "history", "settings"])
        self.assertEqual(len(filters()), 11)
        self.assertEqual(set(help_sections()), set(tabs()))
        self.assertTrue(
            {"back", "stage", "unstage", "discard", "changeIcon", "save"} <= offered_actions()
        )
        self.assertTrue({"desktop", "launchers.web", "system.core"} <= categories())
        self.assertTrue({"navigate", "back", "selectAll"} <= shortcuts())
        self.assertEqual(default_kinds(), {"agent", "browser", "dictation", "editor", "terminal"})
        self.assertEqual(sync_states(), {"unpushed", "unpulled", "local", "detached"})
        self.assertEqual(
            indicators(),
            {"clean", "dirty", "ahead", "behind", "diverged", "error", "busy", "setup"},
        )
        self.assertEqual(named_profiles(), {"desktop", "laptop", "shared"})
        self.assertEqual(intervals(), {"off", "30m", "1h", "4h"})
        self.assertTrue({"machineProfile", "doctor", "openSetup", "shared", "local"} <= settings_rows())
        self.assertEqual(file_states(), prefixed("file.", "MADRCT"))

    def test_every_key_exists(self):
        missing = {key: where for key, where in panel_keys().items() if key not in catalog()}
        self.assertEqual(missing, {})
        self.assertEqual(notification_keys() - set(catalog()), set())

    def test_no_entry_is_unused(self):
        unused = set(catalog()) - set(panel_keys()) - notification_keys()
        self.assertEqual(unused - DEAD_KEYS, set(), "remove these entries or use them")
        self.assertEqual(DEAD_KEYS - unused, set(), "remove these from DEAD_KEYS")

    def test_calls_fill_every_placeholder(self):
        for call in translate_calls():
            # count() fills in the number itself.
            filled = call["filled"] + (call["function"] == "count")
            for result in call["results"]:
                literal = LITERAL.fullmatch(result)
                if literal and literal[1] in catalog():
                    with self.subTest(where=call["where"], key=literal[1]):
                        text = forms(catalog()[literal[1]])["other"]
                        self.assertEqual(filled, len(set(PLACEHOLDER.findall(text))))

    def test_plural_entries_are_only_read_with_a_count(self):
        for call in translate_calls():
            for result in call["results"]:
                literal = LITERAL.fullmatch(result)
                if literal and literal[1] in catalog():
                    with self.subTest(where=call["where"], key=literal[1]):
                        self.assertEqual(
                            isinstance(catalog()[literal[1]], dict), call["function"] in ("tn", "count")
                        )


class SyntaxTests(unittest.TestCase):
    """CI runs Qt 6.4, which is older than the Qt on an Omarchy desktop."""

    UNSUPPORTED = (
        ("nullish coalescing", r"\?\?"),
        ("String.replaceAll", r"\.replaceAll\("),
        ("at()", r"\.at\("),
        ("Array.flat", r"\.flat\("),
        ("object spread", r"(?:[({,:=]|return)\s*\{\s*\.\.\."),
        (
            "Qt 6.4 reserved identifier",
            r"\b(?:const|let|var)\s+(?:short|int|byte|char|long|float|double|final|native)\b",
        ),
    )

    def problems(self, source: str) -> list[str]:
        code = masked(source)
        found = [name for name, pattern in self.UNSUPPORTED if re.search(pattern, code)]
        for match in re.finditer(r"\.arg\(", code):
            end = closing(code, match.end() - 1)
            if split_top(source[match.end() : end], ","):
                found.append("arg() with several values")
        return found

    def test_shipped_files_avoid_unsupported_syntax(self):
        for path in (*shipped_qml_files(), *shipped_js_files()):
            with self.subTest(file=path.name):
                self.assertEqual(self.problems(path.read_text(encoding="utf-8")), [])

    def test_gui_tests_avoid_unsupported_syntax(self):
        for path in sorted(QML_TESTS.glob("*.qml")):
            with self.subTest(file=path.name):
                self.assertEqual(self.problems(path.read_text(encoding="utf-8")), [])

    def test_the_check_finds_each_problem_and_ignores_text(self):
        for source in (
            "a ?? b",
            's.replaceAll("a", "b")',
            "list.at(-1)",
            "list.flat()",
            "x = {...a}",
            "const short = 1",
        ):
            with self.subTest(source=source):
                self.assertEqual(len(self.problems(source)), 1)
        self.assertEqual(self.problems('t("x").arg(a, b)'), ["arg() with several values"])
        for source in (
            't("x").arg(f(a, b)).arg(c)',
            '"a ?? b"',
            "// a ?? b",
            "/* x.at(1) */",
            "a?.b ? c : d",
        ):
            with self.subTest(source=source):
                self.assertEqual(self.problems(source), [])


class ScannerTests(unittest.TestCase):
    def test_results_of_an_expression(self):
        cases = {
            '"a"': ['"a"'],
            'x === "b" ? "a" : "c"': ['"a"', '"c"'],
            'x ? "a" :\n (y ? "b" : z ? "c" : "d")': ['"a"', '"b"', '"c"', '"d"'],
            'f(x ? 1 : 2) ? "a" : "p." + k': ['"a"', '"p." + k'],
            '["","a","b"][panel.sub] || "c"': ['"a"', '"b"', '"c"'],
            "r.label || r.key": ["r.label", "r.key"],
            'k.replace(/a?"/, "")': ['k.replace(/a?"/, "")'],
            'r?.x ? "a" : "b"': ['"a"', '"b"'],
        }
        for source, expected in cases.items():
            with self.subTest(source=source):
                self.assertEqual(results(source), expected)

    def test_masking_keeps_offsets(self):
        for path in (*shipped_qml_files(), *shipped_js_files()):
            source = path.read_text(encoding="utf-8")
            code = masked(source)
            with self.subTest(file=path.name):
                self.assertEqual(len(code), len(source))
                self.assertEqual(code.count("\n"), source.count("\n"))
                self.assertEqual(closing(f"({code})", 0), len(code) + 1)


if __name__ == "__main__":
    unittest.main()
