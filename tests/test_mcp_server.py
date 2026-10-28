"""Shutdown behaviour of the stdio entry point."""

from __future__ import annotations

import unittest
from unittest.mock import patch

from ra2yr_agent.mcp import server as server_module


class MainTest(unittest.TestCase):
    def _run_with(self, error: BaseException) -> None:
        class Failing:
            def run(self, *_args, **_kwargs):
                raise error

        with patch.object(server_module, "MCPServer", Failing):
            server_module.main()

    def test_keyboard_interrupt_is_a_clean_exit(self):
        self._run_with(KeyboardInterrupt())

    def test_broken_pipe_is_a_clean_exit(self):
        self._run_with(BrokenPipeError())


if __name__ == "__main__":
    unittest.main()
