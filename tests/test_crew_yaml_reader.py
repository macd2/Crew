"""config.yaml sections are read with the parser Hermes itself ships: hermes_yaml (ruamel) on Hermes 1.x, which has no
PyYAML, else PyYAML on Hermes before hermes_yaml existed (GitHub issue #28: install.py died on Hermes 1.0.4 with
`No module named 'yaml'`). Both readers: install.py's _SECTION_READER (a child of Hermes's python) and
crew_lineup.yaml_section (in-process)."""
import importlib.util
import json
import os
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import module_env  # noqa: E402
module_env.pin(globals(), HERMES_BIN="/bin/false")
import test_crew_lineup as TCL  # noqa: E402

REPO = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("crew_install_yaml_reader", str(REPO / "install.py"))
CI = importlib.util.module_from_spec(spec)
spec.loader.exec_module(CI)
crew_lineup = TCL.crew_lineup

HOOKS = {"pre_tool_call": [{"command": "/bin/true"}]}
# A stand-in for Hermes's hermes_yaml that marks what it read, so a test can tell which parser answered.
STUB = ("import json\n"
        "def safe_load(fh):\n"
        "    d = json.loads(fh if isinstance(fh, (str, bytes)) else fh.read())\n"
        "    d['hooks']['_via'] = 'hermes_yaml'\n"
        "    return d\n")
NO_PYYAML = "raise ImportError('No module named yaml (test: PyYAML hidden)')\n"


class SectionReaderTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        t = Path(self.tmp.name)
        self.home = t / "home"
        self.home.mkdir()
        (self.home / "config.yaml").write_text(json.dumps({"hooks": HOOKS, "model": "x"}), encoding="utf-8")
        self.stub_root = t / "hermes_new"     # Hermes 1.x tree: has hermes_yaml
        self.stub_root.mkdir()
        (self.stub_root / "hermes_yaml.py").write_text(STUB, encoding="utf-8")
        self.old_root = t / "hermes_old"      # Hermes before hermes_yaml
        self.old_root.mkdir()
        self.block = t / "block"              # first on PYTHONPATH: hides PyYAML
        self.block.mkdir()
        (self.block / "yaml.py").write_text(NO_PYYAML, encoding="utf-8")
        self.addCleanup(self.tmp.cleanup)

    def read(self, py, root, hide_pyyaml):
        env = {"PYTHONPATH": str(self.block)} if hide_pyyaml else {"PYTHONPATH": ""}
        with mock.patch.object(CI, "_hermes_python", return_value=(py, str(root))), \
                mock.patch.object(CI, "resolve_profile_home", return_value=str(self.home)), \
                mock.patch.dict(os.environ, env):
            self.assertIs(CI.h, CI._REAL_H)
            return CI._sections("p", ["hooks"])["hooks"]

    def test_hermes_1x_without_pyyaml_reads_through_hermes_yaml(self):
        self.assertEqual(dict(HOOKS, _via="hermes_yaml"), self.read(sys.executable, self.stub_root, True))

    def test_older_hermes_without_hermes_yaml_reads_through_pyyaml(self):
        self.assertEqual(HOOKS, self.read(sys.executable, self.old_root, False))

    def test_hermes_yaml_wins_when_both_are_there(self):
        self.assertEqual("hermes_yaml", self.read(sys.executable, self.stub_root, False)["_via"])

    def test_no_parser_at_all_is_a_named_error_not_an_empty_section(self):
        with self.assertRaisesRegex(RuntimeError, "cannot read hooks"):
            self.read(sys.executable, self.old_root, True)

    def test_real_hermes_python_and_tree_without_pyyaml(self):
        py, root = CI._hermes_python()
        if not py or not os.path.isfile(os.path.join(root or "", "hermes_yaml.py")):
            self.skipTest("no Hermes install with hermes_yaml on this machine")
        (self.home / "config.yaml").write_text(
            "model: x\nhooks:\n  pre_tool_call:\n    - command: /bin/true\n", encoding="utf-8")
        self.assertEqual(HOOKS, self.read(py, root, True))


class LineupYamlSectionTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        Path(self.tmp.name, "config.yaml").write_text(json.dumps({"hooks": HOOKS}), encoding="utf-8")
        self.stub = types.ModuleType("hermes_yaml")
        exec(STUB, self.stub.__dict__)

    def section(self, modules):
        with mock.patch.dict(sys.modules, modules):
            return crew_lineup.yaml_section(self.tmp.name, "hooks")

    def test_hermes_1x_without_pyyaml(self):
        self.assertEqual(dict(HOOKS, _via="hermes_yaml"), self.section({"yaml": None, "hermes_yaml": self.stub}))

    def test_older_hermes_without_hermes_yaml(self):
        self.assertEqual(HOOKS, self.section({"hermes_yaml": None}))

    def test_no_parser_is_none(self):
        self.assertIsNone(self.section({"yaml": None, "hermes_yaml": None}))

    def test_missing_file_is_empty(self):
        with mock.patch.dict(sys.modules, {"yaml": None, "hermes_yaml": self.stub}):
            self.assertEqual({}, crew_lineup.yaml_section(os.path.join(self.tmp.name, "nope"), "hooks"))


if __name__ == "__main__":
    unittest.main()
