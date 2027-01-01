"""No hardware calls. Exercise two independent bridge clocks and service receipts."""
import json
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase
from unittest.mock import Mock, patch

from custom_components.precision_plex import lin_transport as lin


class SplitTransport(IsolatedAsyncioTestCase):
    def setUp(self):
        self.now = 10.0
        self.enterContext(patch.object(lin, "time", SimpleNamespace(monotonic=lambda: self.now)))
        self.enterContext(patch.object(lin, "async_call_later", return_value=Mock()))
        self.handlers = {}
        def listen(event, cb):
            self.handlers[event] = cb
            return lambda: self.handlers.pop(event)
        self.hass = SimpleNamespace(bus=SimpleNamespace(async_listen=listen),
                                    services=SimpleNamespace(has_service=lambda *args: True))
        self.t = lin.PrecisionPlexLinTelemetry(self.hass, Mock(), selected_bridge_id="rx",
                                               injector_id="tp-node")
        self.t.start()
        self.addCleanup(self.t.stop)

    def emit(self, node, **changes):
        p = dict(schema=1, bus_active=True, outputs_active=True, telemetry_active=True,
                 output_control_capable=True, generator_command_capable=True,
                 bedroom_slide_motion_capable=True, uptime_ms=100, outputs_age_ms=1)
        p.update(changes)
        event = SimpleNamespace(time_fired=datetime.now(timezone.utc), data={
            "bridge_id": node, "payload": json.dumps(p), "device_id": node + "_device"})
        self.handlers[lin.PMM_EVENT if node == "rx" else lin.LIN_SNAPSHOT_EVENT](event)

    def test_independent_sources_and_loss(self):
        self.emit("rx", water_pump=True, command_intent_capable=True, command_sequence=3,
                  command_age_ms=0, command_key="water_pump")
        self.assertIsNone(self.t.generator_action)
        self.emit("other", water_pump=False)
        self.assertIsNone(self.t.generator_action)
        self.emit("tp-node", water_pump=False)
        self.assertTrue(self.t.value("water_pump"))
        self.assertEqual(self.t.device_id, "rx_device")
        self.assertEqual(self.t.motion_action("bedroom_slide"),
                         "tp_node_precision_plex_bedroom_slide_motion")
        self.now += 5
        self.emit("rx", snapshot_reason="heartbeat", uptime_ms=5000)
        self.assertTrue(self.t.value("water_pump"))
        self.assertEqual(self.t.command_intent["key"], "water_pump")
        self.assertIsNone(self.t.generator_action)
        self.now += 5
        self.emit("tp-node", water_pump=False)
        self.assertFalse(self.t.snapshot_fresh)
        self.assertTrue(self.t.injector_health["lin_injector_fresh"])
        self.assertFalse(self.t.injector_health["lin_injector_actions_ready"])
        self.assertIsNone(self.t.value("water_pump"))
        self.assertIsNone(self.t.generator_action)

    async def test_receipts_only_from_injector(self):
        self.emit("rx", water_pump=False)
        self.emit("tp-node")
        async def dispatch(domain, action, data, **kwargs):
            cmd = "generator" if "generator" in action else "output"
            self.assertTrue(action.startswith("tp_node_precision_plex_"))
            fields = {cmd+"_request_id":data["request_id"],cmd+"_request_status":"refused"}
            self.emit("rx", **fields)
            fields[cmd+"_request_status"] = "accepted" if cmd=="generator" else "confirmed"
            self.emit("tp-node", **fields)
        self.hass.services.async_call = dispatch
        self.assertTrue(await self.t.async_set_output("water_pump", True))
        self.assertTrue(await self.t.async_generator_command("test"))
        self.assertFalse(self.t.value("water_pump"))

    def test_shutdown_and_reconnect(self):
        self.emit("rx", water_pump=True)
        self.emit("tp-node")
        self.t.stop()
        self.assertFalse(self.handlers)
        self.t.start()
        self.emit("rx", water_pump=False)
        self.assertIsNone(self.t.generator_action)
        self.assertFalse(self.t.value("water_pump"))

    async def test_motion_status_and_renewal_use_injector(self):
        import asyncio
        from custom_components.precision_plex.motion import MotionEnd
        calls = []
        self.emit("rx")
        self.emit("tp-node")
        async def dispatch(domain, action, data, **kwargs):
            self.assertEqual(action, "tp_node_precision_plex_bedroom_slide_motion")
            calls.append(data["operation"])
            self.emit("rx", bedroom_slide_motion_request=data["request_id"],
                      bedroom_slide_motion_status="refused")
            self.emit("tp-node", bedroom_slide_motion_request=data["request_id"],
                      bedroom_slide_motion_status="moving" if len(calls)==1 else "duration_complete")
        self.hass.services.async_call = dispatch
        result = await self.t.async_motion_hold(
            "bedroom_slide", self.t.motion_action("bedroom_slide"), True, asyncio.Event(), 1
        )
        self.assertEqual(result, MotionEnd.DURATION_COMPLETE)
        self.assertEqual(calls, ["start", "renew"])
