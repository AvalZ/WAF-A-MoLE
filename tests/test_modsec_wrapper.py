import tempfile
import unittest
from pathlib import Path
from unittest import mock

from click.testing import CliRunner

import wafamole.cli
from wafamole.exceptions.models_exceptions import RulesLoadError

try:
    from wafamole.models.modsec_wrapper import PyModSecurityWrapper
except ImportError:
    PyModSecurityWrapper = None

RULE = (
    'SecRule ARGS "@contains {word}" '
    "\"id:{id},phase:2,pass,log,severity:'CRITICAL',tag:'paranoia-level/1'\"\n"
)
BROKEN = "SecThisDirectiveDoesNotExist On\n"


@unittest.skipIf(PyModSecurityWrapper is None, "pymodsecurity is not installed")
class PyModSecurityWrapperTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name)
        (self.path / "rules").mkdir()
        self.write("modsecurity.conf", "SecRuleEngine On\n")
        self.write("crs-setup.conf", "# setvar:tx.blocking_paranoia_level=1\n")
        self.write("rules/1.conf", RULE.format(id=1001, word="evil"))
        self.write("rules/2.conf", RULE.format(id=1002, word="wicked"))

    def write(self, name, content):
        (self.path / name).write_text(content)

    def evade(self):
        return CliRunner().invoke(
            wafamole.cli.wafamole,
            ["evade", "-T", "modsecurity_pl1", str(self.path), "harmless"],
        )

    def test_valid_rules_are_loaded(self):
        model = PyModSecurityWrapper(str(self.path), 1)
        self.assertEqual(model.classify("harmless"), 0)
        self.assertEqual(model.classify("evil"), 5)
        self.assertEqual(model.classify("evil wicked"), 10)

    def test_every_rejected_file_is_reported(self):
        self.write("modsecurity.conf", "SecRuleEngine On\n" + BROKEN)
        self.write("rules/2.conf", BROKEN)
        with self.assertRaises(RulesLoadError) as context:
            PyModSecurityWrapper(str(self.path), 1)
        message = str(context.exception)
        self.assertEqual(message.count("modsecurity.conf: "), 1)
        self.assertEqual(message.count("2.conf: "), 1)
        self.assertNotIn("1.conf: ", message)

    def test_missing_unicode_mapping_is_reported(self):
        self.write("modsecurity.conf", "SecUnicodeMapFile unicode.mapping 20127\n")
        with self.assertRaisesRegex(RulesLoadError, "unicode.mapping"):
            PyModSecurityWrapper(str(self.path), 1)

    def test_empty_rules_directory_is_rejected(self):
        for rule_file in (self.path / "rules").iterdir():
            rule_file.unlink()
        with self.assertRaises(FileNotFoundError):
            PyModSecurityWrapper(str(self.path), 1)

    def test_cli_reports_rejected_file(self):
        self.write("rules/2.conf", BROKEN)
        result = self.evade()
        self.assertEqual(result.exit_code, 1)
        self.assertIn("2.conf", result.output)
        self.assertNotIn("not installed", result.output)

    def test_cli_reports_missing_config(self):
        (self.path / "modsecurity.conf").unlink()
        result = self.evade()
        self.assertEqual(result.exit_code, 1)
        self.assertIn("modsecurity.conf not found", result.output)


class MissingPyModSecurityTest(unittest.TestCase):
    def test_cli_reports_missing_module(self):
        with mock.patch.object(wafamole.cli, "PyModSecurityWrapper", None):
            result = CliRunner().invoke(
                wafamole.cli.wafamole, ["evade", "-T", "modsecurity_pl1", ".", "x"]
            )
        self.assertEqual(result.exit_code, 1)
        self.assertIn("not installed", result.output)


if __name__ == "__main__":
    unittest.main()
