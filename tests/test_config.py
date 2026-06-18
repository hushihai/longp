import os
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from config import load_longport_config


class ConfigTest(unittest.TestCase):
    def test_load_longport_config_prefers_environment_variables(self):
        env = {
            "LONGPORT_APP_KEY": "key-from-env",
            "LONGPORT_APP_SECRET": "secret-from-env",
            "LONGPORT_ACCESS_TOKEN": "token-from-env",
        }
        with patch.dict(os.environ, env, clear=True):
            result = load_longport_config()

        self.assertEqual(result["APP_KEY"], "key-from-env")
        self.assertEqual(result["APP_SECRET"], "secret-from-env")
        self.assertEqual(result["ACCESS_TOKEN"], "token-from-env")

    def test_load_longport_config_falls_back_to_yaml(self):
        yaml_data = {
            "APP_KEY": "yaml-key",
            "APP_SECRET": "yaml-secret",
            "ACCESS_TOKEN": "yaml-token",
        }
        with patch.dict(os.environ, {}, clear=True):
            import config
            with patch.object(config, "_parse_yaml_section", return_value=yaml_data):
                result = load_longport_config()

        self.assertEqual(result["APP_KEY"], "yaml-key")


if __name__ == "__main__":
    unittest.main()
