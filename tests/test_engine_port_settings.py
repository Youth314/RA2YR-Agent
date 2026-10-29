"""Connection target resolution: explicit arguments win over the environment."""

from __future__ import annotations

import unittest
from unittest.mock import patch

from ra2yr_agent.engine_port.api import connect_settings


class ConnectSettingsTest(unittest.TestCase):
    def test_explicit_values_win_over_the_environment(self):
        with patch.dict("os.environ", {"RA2YR_HOST": "10.0.0.5", "RA2YR_PORT": "15000",
                                       "RA2YR_TIMEOUT": "9"}):
            self.assertEqual(connect_settings(), ("10.0.0.5", 15000, 9.0))
            self.assertEqual(connect_settings(host="127.0.0.1", port=14522, timeout=2),
                             ("127.0.0.1", 14522, 2.0))

    def test_defaults_apply_without_an_environment(self):
        with patch.dict("os.environ", {}, clear=True):
            self.assertEqual(connect_settings(), ("127.0.0.1", 14521, 5.0))


if __name__ == "__main__":
    unittest.main()
