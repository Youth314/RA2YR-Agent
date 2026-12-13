import unittest

from ra2yr_agent.engine.ra2yrcpp.async_client import (
    RA2YRCppNotSent, RA2YRCppRejected, RA2YRCppUnknown)
from ra2yr_agent.engine_port.errors import ActionError
from ra2yr_agent.game_api.api import NoUsableMembers, StepFailed, SubmittedUnknown
from ra2yr_agent.mcp.command_receipts import (
    from_error, merge_receipts, receipt)


class ReceiptTests(unittest.TestCase):
    def test_shape_and_forced_states(self):
        value = receipt(submitted="all", executed="all", changed=True,
                        dropped=[2, 2, 3])
        self.assertEqual(value["submitted"], "all")
        self.assertEqual(value["executed"], "all")
        self.assertEqual(value["changed"], True)
        self.assertEqual(value["dropped"], [2, 3])
        self.assertEqual(value["details"], {})
        self.assertEqual(receipt(submitted="none", executed="all")["executed"],
                         "none")
        self.assertEqual(receipt(submitted="unknown", executed="none")["executed"],
                         "unknown")

    def test_merge_prefers_unknown_and_partial(self):
        merged = merge_receipts([
            receipt(submitted="all", executed="all", changed=False),
            receipt(submitted="unknown", executed="none", reason="transport_unknown"),
        ])
        self.assertEqual(merged["submitted"], "unknown")
        self.assertEqual(merged["executed"], "unknown")
        self.assertIsNone(merged["changed"])
        self.assertEqual(merged["reason"], "transport_unknown")
        partial = merge_receipts([
            receipt(submitted="all", executed="all"),
            receipt(submitted="none", executed="none"),
        ])
        self.assertEqual(partial["submitted"], "partial")
        self.assertEqual(partial["executed"], "partial")

    def test_from_error_maps_transport_and_ui_errors(self):
        self.assertEqual(from_error(RA2YRCppNotSent("x"))["reason"], "not_sent")
        self.assertEqual(from_error(RA2YRCppRejected("x"))["reason"], "rejected")
        self.assertEqual(from_error(RA2YRCppUnknown("x"))["reason"],
                         "transport_unknown")
        self.assertEqual(from_error(SubmittedUnknown("x"))["submitted"], "unknown")
        self.assertEqual(from_error(NoUsableMembers([4]))["reason"],
                         "members_missing")
        self.assertEqual(from_error(StepFailed(0, "x"))["executed"], "none")
        self.assertEqual(from_error(StepFailed(2, "x"))["executed"], "partial")
        self.assertEqual(from_error(ActionError("not_ready", "x"))["reason"],
                         "not_ready")

    def test_unexpected_error_is_reraised(self):
        with self.assertRaises(RuntimeError):
            from_error(RuntimeError("bug"))
