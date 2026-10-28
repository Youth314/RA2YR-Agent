"""The generated TypeScript field table must stay in step with the Python schema."""

import unittest

from scripts import gen_spawn_fields


class GeneratedFieldsTest(unittest.TestCase):
    def test_generated_module_is_current(self):
        """Re-render the schema and compare with the committed file."""
        self.assertEqual(
            gen_spawn_fields.TARGET.read_text(encoding="utf-8"),
            gen_spawn_fields.render(),
            "run `python3 scripts/gen_spawn_fields.py` after changing spawn_schema.py",
        )


if __name__ == "__main__":
    unittest.main()
