"""The per-seat runtime schedules actions, events and serialised commands."""

from __future__ import annotations

import asyncio
import sys
import threading
import time
import unittest
from pathlib import Path
from types import SimpleNamespace as NS

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from ra2yr_agent.actions.runtime import ActionRuntime, CommandGateway, Trigger


class FakePort:
    def __init__(self):
        self.frame = 0
        self.handlers = []
        self.notices = []
        self.lock = threading.Lock()

    def wait_frames(self, count, *, timeout=None):
        with self.lock:
            self.frame += count
            return self.frame

    def subscribe_events(self, handler):
        self.handlers.append(handler)
        return lambda: self.handlers.remove(handler)

    def notify_agent(self, *, notice, data=None, urgent=False, frame=None):
        self.notices.append({"notice": notice, "data": data, "urgent": urgent,
                             "frame": frame})
        return {"notice": notice}


def action(name, *, events=(), run=None, on_event=None, invoke=None, id=""):
    return NS(name=name, id=id or name, events=tuple(events), run=run,
              on_event=on_event, invoke=invoke)


class RuntimeTests(unittest.TestCase):
    def setUp(self):
        self.port = FakePort()
        self.runtime = None

    def tearDown(self):
        if self.runtime is not None:
            self.runtime.close()

    def make(self, *actions):
        self.runtime = ActionRuntime(self.port, actions)
        self.runtime.launch()
        self.addCleanup(self.runtime.close)
        return self.runtime

    def test_async_run_receives_context_and_trigger(self):
        seen = {}

        async def run(ctx, trigger):
            seen["trigger"] = trigger
            seen["frame"] = await ctx.wait_frames(2)
            return "done"

        runtime = self.make(action("probe", run=run))
        future = runtime.invoke(runtime.action("probe"), Trigger("tool", {"x": 1}))
        self.assertEqual(future.result(timeout=2), "done")
        self.assertEqual(seen["trigger"].kind, "tool")
        self.assertEqual(seen["trigger"].payload, {"x": 1})
        self.assertEqual(seen["frame"], 2)

    def test_sync_invoke_keeps_the_legacy_call_shape(self):
        runtime = self.make(action("legacy", invoke=lambda port, args: {"got": args}))
        future = runtime.invoke(runtime.action("legacy"), Trigger("tool", {"a": 1}))
        self.assertEqual(future.result(timeout=2), {"got": {"a": 1}})

    def test_event_handler_receives_the_event(self):
        seen = []

        def handler(port, event):
            seen.append(event["event"])

        runtime = self.make(action("events", events=("unit_ready",), on_event=handler))
        runtime.dispatch_event({"event": "unit_ready"})
        deadline = time.monotonic() + 2
        while not seen and time.monotonic() < deadline:
            time.sleep(0.01)
        self.assertEqual(seen, ["unit_ready"])

    def test_async_event_action_runs_from_the_loop(self):
        seen = []

        async def run(ctx, trigger):
            seen.append(trigger.payload["event"])

        runtime = self.make(action("events", events=("unit_lost",), run=run))
        runtime.dispatch_event({"event": "unit_lost"})
        deadline = time.monotonic() + 2
        while not seen and time.monotonic() < deadline:
            time.sleep(0.01)
        self.assertEqual(seen, ["unit_lost"])

    def test_commands_are_serialised_through_one_gateway(self):
        order = []

        async def run(ctx, trigger):
            await ctx.command(lambda: order.append(("first", threading.get_ident())))
            await ctx.command(lambda: order.append(("second", threading.get_ident())))
            return True

        runtime = self.make(action("serial", run=run))
        runtime.invoke(runtime.action("serial"), Trigger("tool")).result(timeout=2)
        self.assertEqual([name for name, _ in order], ["first", "second"])
        self.assertEqual(len({ident for _, ident in order}), 1)
        self.assertNotEqual(order[0][1], threading.get_ident())
        self.assertTrue(runtime.gateway.last_origin.startswith("serial#act-"))

    def test_background_action_is_cancelled_by_close(self):
        started = threading.Event()

        async def run(ctx, trigger):
            started.set()
            await asyncio.sleep(60)

        self.runtime = ActionRuntime(self.port, [action("loop", run=run)])
        self.runtime.launch()
        info = self.runtime.start("loop", trigger="start")
        self.assertTrue(started.wait(timeout=2))
        self.runtime.close()
        done = self.runtime.get(info["instance"])
        self.assertEqual(done["state"], "cancelled")

    def test_frames_iterator_stops_on_timeout(self):
        async def collect():
            out = []
            async for frame in runtime.frames(timeout=0.01):
                out.append(frame)
                if len(out) == 2:
                    break
            return out

        runtime = self.make(action("unused", run=lambda ctx, trigger: None))
        self.assertEqual(len(asyncio.run(collect())), 2)

    def test_stopping_a_parent_cancels_its_children(self):
        child_started = threading.Event()

        async def child(ctx, trigger):
            child_started.set()
            await asyncio.sleep(60)

        async def parent(ctx, trigger):
            ctx.actions.start("child")
            await asyncio.sleep(60)

        runtime = self.make(action("child", run=child), action("parent", run=parent))
        parent_info = runtime.start("parent")
        self.assertTrue(child_started.wait(timeout=2))
        runtime.stop(parent_info["instance"])
        deadline = time.monotonic() + 2
        child = None
        while time.monotonic() < deadline:
            finished = runtime.list(include_finished=True)
            child = next((item for item in finished if item["action_id"] == "child"), None)
            if child is not None and child["state"] == "cancelled":
                break
            time.sleep(0.01)
        self.assertIsNotNone(child)
        self.assertEqual(child["state"], "cancelled")

    def test_stopping_a_child_does_not_cancel_the_parent(self):
        child_started = threading.Event()

        async def child(ctx, trigger):
            child_started.set()
            await asyncio.sleep(60)

        async def parent(ctx, trigger):
            try:
                await ctx.call("child")
            except asyncio.CancelledError:
                return "child_cancelled"

        runtime = self.make(action("child", run=child), action("parent", run=parent))
        future = runtime.invoke(runtime.action("parent"), Trigger("tool"))
        self.assertTrue(child_started.wait(timeout=2))
        deadline = time.monotonic() + 2
        child = None
        while time.monotonic() < deadline:
            child = next((item for item in runtime.list()
                          if item["action_id"] == "child"), None)
            if child is not None:
                break
            time.sleep(0.01)
        self.assertIsNotNone(child)
        runtime.stop(child["instance"])
        self.assertEqual(future.result(timeout=2), "child_cancelled")
        parent_info = next(item for item in runtime.list(include_finished=True)
                           if item["action_id"] == "parent")
        self.assertEqual(parent_info["state"], "succeeded")

    def test_sync_stop_is_reported_as_cancelling(self):
        started, release = threading.Event(), threading.Event()

        def invoke(port, arguments):
            started.set()
            release.wait(2)
            return "late"

        runtime = self.make(action("sync", invoke=invoke))
        future = runtime.invoke(runtime.action("sync"), Trigger("tool"))
        self.assertTrue(started.wait(timeout=2))
        instance = next(item for item in runtime.list()
                        if item["action_id"] == "sync")
        stopped = runtime.stop(instance["instance"])
        self.assertEqual(stopped["state"], "cancelling")
        release.set()
        future.result(timeout=2)
        self.assertEqual(runtime.get(instance["instance"])["state"], "cancelled")

    def test_futures_are_removed_after_completion(self):
        runtime = self.make(action("quick", run=lambda ctx, trigger: 1))
        for _ in range(3):
            runtime.invoke(runtime.action("quick"), Trigger("tool")).result(timeout=2)
        self.assertEqual(runtime._futures, {})

    def test_finished_instances_are_capped(self):
        runtime = ActionRuntime(self.port, [action("quick", run=lambda ctx, trigger: 1)],
                                keep_finished=2)
        runtime.launch()
        self.addCleanup(runtime.close)
        for _ in range(4):
            runtime.invoke(runtime.action("quick"), Trigger("tool")).result(timeout=2)
        self.assertEqual(len(runtime.list(include_finished=True)), 2)

    def test_unknown_action_is_rejected(self):
        runtime = self.make()
        with self.assertRaises(KeyError):
            runtime.action("missing")


class GatewayTests(unittest.TestCase):
    def test_gateway_reports_errors_to_the_caller(self):
        gateway = CommandGateway("test")
        self.addCleanup(gateway.close)

        def fail():
            raise ValueError("nope")

        future = gateway.submit(fail)
        with self.assertRaises(ValueError):
            future.result(timeout=2)

    def test_a_closed_gateway_rejects_new_work(self):
        gateway = CommandGateway("test")
        gateway.close()
        with self.assertRaises(RuntimeError):
            gateway.submit(lambda: None)


if __name__ == "__main__":
    unittest.main()
