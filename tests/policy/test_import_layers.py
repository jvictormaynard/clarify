"""Import boundaries between product layers, legacy code, and deployed images."""

import ast
import re
import subprocess
import sys
import unittest
from functools import cache
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

# Reachable only from the legacy Tk app and one release script.
LEGACY_ONLY = {
    "desktop_state",
    "dictionary_settings",
    "workflow_settings",
    "update_security",
}
# Routes that leave the computer. Local speech must not reach them.
CLOUD_ROUTES = {
    "apple_clarity_provider",
    "chatgpt_provider",
    "opencode_provider",
    "provider_http",
    "provider_registry",
    "workflow_provider",
}


@cache
def python_files() -> tuple[str, ...]:
    listed = subprocess.run(
        ["git", "-C", str(ROOT), "ls-files", "-z", "--", "*.py"],
        check=True,
        capture_output=True,
        timeout=10,
    ).stdout.decode("utf-8")
    return tuple(name for name in listed.split("\0") if name)


@cache
def root_modules() -> frozenset[str]:
    return frozenset(Path(name).stem for name in python_files() if "/" not in name)


@cache
def imports(path: str) -> tuple[tuple[str, int], ...]:
    """Absolute module names imported anywhere in a file, including lazy imports."""
    tree = ast.parse((ROOT / path).read_text(encoding="utf-8"), path)
    package = Path(path).with_suffix("").parts[:-1]
    typing_only = {
        id(child)
        for node in ast.walk(tree)
        if isinstance(node, ast.If) and "TYPE_CHECKING" in ast.unparse(node.test)
        for statement in node.body
        for child in ast.walk(statement)
    }
    found = []
    for node in ast.walk(tree):
        if id(node) in typing_only:
            continue
        if isinstance(node, ast.Import):
            found += [(alias.name, node.lineno) for alias in node.names]
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                base = list(package[: len(package) - node.level + 1])
                name = ".".join(base + ([node.module] if node.module else []))
            else:
                name = node.module or ""
            found.append((name, node.lineno))
        elif (
            isinstance(node, ast.Call)
            and getattr(node.func, "attr", getattr(node.func, "id", ""))
            == "import_module"
            and node.args
            and isinstance(node.args[0], ast.Constant)
            and isinstance(node.args[0].value, str)
        ):
            found.append((node.args[0].value, node.lineno))
    return tuple(found)


def top(module: str) -> str:
    return module.split(".", 1)[0]


def is_test(path: str) -> bool:
    return path.startswith(("tests/", "ci/tests/")) or "/tests/" in path


def is_product(path: str) -> bool:
    return not is_test(path) and path != "app.py" and not path.startswith("spikes/")


class ImportLayerTests(unittest.TestCase):
    def violations(self, source, forbidden, allowed=frozenset()):
        return [
            f"{path}:{line} imports {module}"
            for path in python_files()
            if source(path)
            for module, line in imports(path)
            if forbidden(module) and (path, top(module)) not in allowed
        ]

    def test_product_code_does_not_depend_on_legacy_entrypoints(self):
        self.assertEqual(
            self.violations(is_product, lambda m: top(m) in {"app", "spikes"}), []
        )
        self.assertEqual(
            self.violations(
                lambda p: is_product(p) and p != "scripts/create_release_manifest.py",
                lambda m: top(m) in LEGACY_ONLY,
            ),
            [],
            "These modules serve only app.py; move live behavior to a product owner",
        )

    def test_ui_toolkits_stay_in_their_shells(self):
        self.assertEqual(
            self.violations(
                lambda p: is_product(p) and not p.startswith("clarify/desktop/"),
                lambda m: top(m) == "PySide6",
            ),
            [],
            "Root modules stay UI-free; Qt code belongs in clarify/desktop/",
        )
        self.assertEqual(
            self.violations(
                lambda p: (
                    not p.startswith(("spikes/", "tests/compatibility/"))
                    and p != "app.py"
                ),
                lambda m: top(m) in {"tkinter", "customtkinter"},
            ),
            [],
        )

    def test_mcp_entry_point_starts_without_qt(self):
        loaded = subprocess.run(
            [
                sys.executable,
                "-c",
                "import sys, clarify.mcp; "
                "print(sorted({m.split('.')[0] for m in sys.modules}))",
            ],
            cwd=ROOT,
            check=True,
            capture_output=True,
            text=True,
            timeout=60,
        ).stdout
        self.assertNotIn("PySide6", loaded)
        self.assertNotIn("tkinter", loaded)

    def test_local_speech_has_no_cloud_route(self):
        self.assertEqual(
            self.violations(
                lambda p: re.fullmatch(r"local_asr\w*\.py", p) is not None,
                lambda m: top(m) in CLOUD_ROUTES,
            ),
            [],
            "Local processing must not fall back to a cloud provider",
        )

    def test_provider_transport_does_not_read_the_environment(self):
        for name in ("provider_http.py", "provider_adapters.py", "provider_types.py"):
            tree = ast.parse((ROOT / name).read_text(encoding="utf-8"))
            reads = [
                node.lineno
                for node in ast.walk(tree)
                if isinstance(node, ast.Attribute)
                and isinstance(node.value, ast.Name)
                and node.value.id == "os"
                and node.attr in {"environ", "getenv"}
            ]
            self.assertEqual(reads, [], f"{name}: pass configuration explicitly")

    def test_server_image_copies_every_local_module_it_imports(self):
        dockerfile = (ROOT / "server" / "Dockerfile").read_text(encoding="utf-8")
        copied = set(re.findall(r"^COPY (\w+)\.py ", dockerfile, re.M))
        copies_shared = re.search(r"^COPY shared ", dockerfile, re.M) is not None
        pending = [
            p for p in python_files() if p.startswith("server/") and not is_test(p)
        ]
        seen, missing = set(pending), []
        while pending:
            path = pending.pop()
            for module, line in imports(path):
                if top(module) in root_modules():
                    target = f"{top(module)}.py"
                    if top(module) not in copied:
                        missing.append(f"{path}:{line} imports {module}")
                elif top(module) == "shared":
                    target = module.replace(".", "/") + ".py"
                    if not copies_shared:
                        missing.append(f"{path}:{line} imports {module}")
                else:
                    continue
                if target not in seen and (ROOT / target).is_file():
                    seen.add(target)
                    pending.append(target)
        self.assertEqual(missing, [], "Add a COPY to server/Dockerfile")

    def test_requirements_use_only_the_essentials_qt_distribution(self):
        files = sorted(ROOT.glob("requirements*.txt")) + [ROOT / "pyproject.toml"]
        rejected = [
            f"{path.name}: {line.strip()}"
            for path in files
            for line in path.read_text(encoding="utf-8").splitlines()
            if re.match(r"\s*\"?pyside6(-addons)?\s*(?:[=<>~!;\[\"]|$)", line, re.I)
        ]
        self.assertEqual(rejected, [], "Use PySide6-Essentials, not PySide6/Addons")


if __name__ == "__main__":
    unittest.main()
