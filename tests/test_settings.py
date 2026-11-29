import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from app.settings import Settings


class SettingsTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "nested" / "settings.json"

    def test_missing_settings_use_safe_defaults(self):
        self.assertEqual(Settings.load(self.path), Settings())

    def test_round_trip_and_replace(self):
        Settings().save(self.path)
        settings = Settings("Mic", "Speaker", 130, 30)
        settings.save(self.path)
        self.assertEqual(Settings.load(self.path), settings)
        self.assertEqual(set(json.loads(self.path.read_text(encoding="utf-8"))),
                         {"microphone", "speaker", "input_gain", "output_level"})
        self.assertEqual(list(self.path.parent.iterdir()), [self.path])

    def test_invalid_fields_and_active_state_are_ignored(self):
        self.path.parent.mkdir()
        self.path.write_text(
            '{"microphone":[],"speaker":"USB","input_gain":true,"output_level":101,'
            '"running":true,"muted":false}', encoding="utf-8"
        )
        self.assertEqual(Settings.load(self.path), Settings(speaker="USB"))

    def test_malformed_settings_are_reported(self):
        self.path.parent.mkdir()
        for payload in ("{broken", "[]"):
            with self.subTest(payload=payload):
                self.path.write_text(payload, encoding="utf-8")
                with self.assertRaises(ValueError):
                    Settings.load(self.path)


if __name__ == "__main__":
    unittest.main()
