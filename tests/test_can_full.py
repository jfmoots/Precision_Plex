"""No hardware. Replay split receiver and direct GATT fallback."""

import asyncio
from contextlib import asynccontextmanager
from types import SimpleNamespace as NS
from unittest import IsolatedAsyncioTestCase
from unittest.mock import Mock, AsyncMock, patch
from homeassistant.exceptions import HomeAssistantError
from custom_components.precision_plex.can_full import DriveGuard, LIMITS
from custom_components.precision_plex.coordinator import (
    PrecisionPlexStateCoordinator as Coordinator,
)
from custom_components.precision_plex.motion import MotionEnd
from custom_components.precision_plex.lin_transport import PrecisionPlexLinTelemetry


class TestGuard(IsolatedAsyncioTestCase):
    def setUp(self):
        self.states = {}
        self.hass = NS(states=self.states)
        self.clock = 0
        self.enterContext(
            patch(
                "custom_components.precision_plex.can_full.monotonic",
                lambda: self.clock,
            )
        )
        self.setup_guard()

    def setup_guard(self, key="sofa_slide", extend=True):
        self.g = DriveGuard(self.hass, key, extend)
        self.change("faults", "Stored only")
        self.change("drive", "Stopped")
        self.change("output_latch", "Clear")
        self.change("travel", "done 4 2 603 20000 0")

    def change(self, k, v):
        self.states[self.g.prefix + k] = NS(state=v, last_changed=self.clock)

    def test_travel(self):
        for key in LIMITS:
            for direction in (2, 3):
                self.setup_guard(key, direction == 3)
                self.clock = 0
                self.g.arm()
                self.assertEqual(self.g.poll(), "can_wait")
                for i in range(1, (20 if key == "wardrobe_slide" else 34) * 4):
                    self.clock = i * 0.25
                    self.change(
                        "travel", f"run 5 {direction} 700 {int(self.clock * 1000)} 0"
                    )
                    self.assertEqual(self.g.poll(), "can_drive")
                self.change(
                    "travel", f"wait 5 {direction} 700 {int(self.clock * 1000)} 0"
                )
                self.assertEqual(self.g.poll(), "can_end")

    def test_invalid(self):
        for sample in (
            "run 5 2 800 10 0",
            "run 5 3 400 11 1",
            "unavailable",
            "run 7 3 800 11 0",
            "offline",
            "done 5 3 705 40 0",
        ):
            self.setup_guard()
            self.g.arm()
            self.change("travel", sample)
            with self.assertRaises(HomeAssistantError):
                self.g.poll()

    def test_stale(self):
        self.g.arm()
        self.change("travel", "run 5 3 700 20 0")
        self.g.poll()
        self.clock = 0.7
        with self.assertRaises(HomeAssistantError):
            self.g.poll()

    def test_active_fault(self):
        self.change("faults", "Active")
        with self.assertRaises(HomeAssistantError):
            self.g.arm()

    def test_never_started(self):
        self.g.arm()
        self.clock = 2.6
        with self.assertRaises(HomeAssistantError):
            self.g.poll()

    async def test_lin(self):
        t = PrecisionPlexLinTelemetry(
            self.hass,
            Mock(),
            selected_bridge_id="pmm-lin-rx",
            injector_id="esphome-web-055454",
        )
        self.assertTrue(t.can_full_installation)
        ops = []
        status = {"firmware_version": "lin-telemetry-v0.6.17-build019.0-can"}

        async def send(domain, service, data, **kw):
            op = data["operation"]
            ops.append(op)
            status["sofa_slide_motion_request"] = data["request_id"]
            status["sofa_slide_motion_status"] = (
                "can_stopped" if op == "can_end" else "moving"
            )
            if op == "can_start":
                self.change("travel", "run 5 3 853 33 0")
            if op == "can_drive":
                self.change("travel", "wait 5 3 853 33000 0")

        self.hass.services = NS(async_call=send)
        with (
            patch.object(type(t), "snapshot_fresh", True),
            patch.object(type(t), "_command_state", status),
            patch.object(type(t), "motion_action", return_value="action"),
        ):
            result = await t.async_motion_hold(
                "sofa_slide", "action", True, asyncio.Event(), 0.001, self.g
            )
        self.assertEqual(result, MotionEnd.CAN_STOPPED)
        self.assertEqual(ops, ["can_start", "can_drive", "can_end"])

    async def test_bluetooth(self):
        c = object.__new__(Coordinator)
        c.hass = self.hass
        c._stopped = False
        c._lin_motion_lock = asyncio.Lock()
        c.lin = NS(motion_action=Mock(return_value=None))
        c._begin_command_stream = Mock()
        c._end_command_stream = Mock()

        @asynccontextmanager
        async def session(*args):
            yield True

        c._ble_command_session = session
        sent = []

        async def write(char, data, response):
            sent.append(data)
            if data == b"H":
                if len(sent) == 2:
                    self.change("travel", "run 5 3 100 40 0")
                else:
                    self.change("travel", "wait 5 3 100 30000 0")

        c._async_get_control_char = AsyncMock(
            return_value=(NS(write_gatt_char=write), "control")
        )
        with patch.object(DriveGuard, "inferred", AsyncMock(return_value=True)):
            result = await c.async_write_hold_stream(
                b"R",
                b"H",
                asyncio.Event(),
                0.02,
                0.001,
                lin_direction="out",
                lin_motion_key="sofa_slide",
                can_full=True,
            )
        self.assertEqual(sent, [b"R", b"H", b"H", b"R"])
        self.assertEqual(result.end, MotionEnd.CAN_ENDPOINT)
        self.assertEqual(result.transport, "bluetooth")

    async def test_endpoint_requires_matching_postcheck(self):
        self.g.arm()
        self.change("travel", "run 5 3 700 30 0")
        self.g.poll()
        self.change("travel", "wait 5 3 700 29800 0")
        self.assertEqual(self.g.poll(), "can_end")
        self.change("travel", "done 5 3 700 29800 0")
        obs = NS(
            state="Stopped", attributes={"endpoint": None, "risks": 0}, last_updated=1
        )
        self.states["sensor.precision_plex_sofa_travel_observer"] = obs
        self.assertFalse(await self.g.inferred(asyncio.Event()))
        obs.attributes["endpoint"] = 100
        self.assertTrue(await self.g.inferred(asyncio.Event()))
        self.change("travel", "done 5 3 700 29800 1")
        with self.assertRaises(HomeAssistantError):
            await self.g.inferred(asyncio.Event())

    async def test_no_ambiguous_retry(self):
        c = object.__new__(Coordinator)
        c.hass = self.hass
        c._lin_motion_lock = asyncio.Lock()
        c._stopped = False
        c.lin = NS(
            motion_action=Mock(return_value="action"),
            async_motion_hold=AsyncMock(side_effect=HomeAssistantError("lost")),
        )
        c._async_write_hold_stream_locked = AsyncMock()
        with self.assertRaises(HomeAssistantError):
            await c.async_write_hold_stream(
                b"R",
                b"H",
                asyncio.Event(),
                lin_direction="out",
                lin_motion_key="sofa_slide",
                can_full=True,
            )
        c._async_write_hold_stream_locked.assert_not_awaited()

    async def test_full_cover_selection(self):
        from custom_components.precision_plex.cover import PrecisionPlexTimedCover
        from custom_components.precision_plex.motion import MotionResult

        for endpoint in [None, 0, 25, 100]:
            entity = object.__new__(PrecisionPlexTimedCover)
            send = AsyncMock(return_value=MotionResult(MotionEnd.STOPPED, "lin"))
            entity.__dict__.update(
                coordinator=NS(
                    lin=NS(can_full_installation=True), async_write_hold_stream=send
                ),
                _plex_description=NS(
                    key="sofa_slide",
                    out_state_key="sofa_slide_out",
                    in_state_key="sofa_slide_in",
                ),
                _update_estimated_position=Mock(),
                _set_provisional_motion=Mock(),
                _publish_position=Mock(),
                _estimated_position=45.0,
            )
            await entity._async_hold_runner(
                "in" if endpoint == 0 else "out",
                b"R",
                b"H",
                asyncio.Event(),
                3,
                endpoint,
            )
            self.assertEqual(send.call_args.kwargs.get("can_full",False), endpoint in (0, 100))
            self.assertEqual(entity._estimated_position, 45)
