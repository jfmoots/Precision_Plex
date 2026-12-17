"""Regression tests for Bluetooth state rejection and smart awning close feedback."""

import asyncio
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase, TestCase
from unittest.mock import AsyncMock, Mock, patch

from custom_components.precision_plex import coordinator, cover
from custom_components.precision_plex.motion import MotionEnd, MotionResult


class TestBluetoothStateFeedback(TestCase):
    def test_return_to_stable_state_logs_glitch_and_updates_freshness(self):
        plex = object.__new__(coordinator.PrecisionPlexStateCoordinator)
        plex.__dict__.update(
            _stopped=False,
            state_words=[],
            pending_02bb_words=None,
            pending_02bb_confirmations=0,
            received_02bb_count=0,
            suppressed_02bb_glitch_count=0,
            raw_battery_state=None,
            coach_voltage=None,
            _reject_packet=Mock(),
            hass=SimpleNamespace(loop=SimpleNamespace(is_closed=lambda: True)),
        )
        stable = bytes.fromhex("00010002")
        changed = bytes.fromhex("00030002")
        plex._apply_state(stable, "test")
        first_seen = plex.last_valid_02bb_time

        plex._apply_state(changed, "test")
        self.assertEqual(plex.raw_state, stable)
        self.assertEqual(plex.last_valid_02bb_time, first_seen)
        self.assertEqual(plex.received_02bb_count, 1)

        plex._apply_state(stable, "test")
        self.assertEqual(plex.raw_state, stable)
        self.assertEqual(plex.received_02bb_count, 2)
        self.assertEqual(plex.suppressed_02bb_glitch_count, 1)
        plex._reject_packet.assert_called_once_with(
            "02BB", changed, "test", "single_sample_state_glitch", None
        )

        plex._apply_state(changed, "test")
        self.assertEqual(plex.raw_state, stable)
        plex._apply_state(changed, "test")
        self.assertEqual(plex.raw_state, changed)
        self.assertEqual(plex.received_02bb_count, 3)
        self.assertEqual(plex.suppressed_02bb_glitch_count, 1)


class TestAwningCloseFeedback(IsolatedAsyncioTestCase):
    def make_awning(self, current):
        awning = object.__new__(cover.PrecisionPlexTimedCover)
        awning.__dict__.update(
            _estimated_position=37.0,
            _position_source="time",
            _awning_close_unconfirmed=False,
            _awning_retract_confirmed_at=None,
            _plex_description=SimpleNamespace(
                key="awning", in_hold_payload=b"hold", in_state_key="awning_in",
                in_release_payload=b"release"
            ),
            coordinator=SimpleNamespace(
                async_write_hold_stream=AsyncMock(side_effect=self.finish_on_stop)
            ),
            _read_awning_current=Mock(return_value=current),
            _in_full_seconds=Mock(return_value=30.0),
            _update_estimated_position=Mock(),
            _set_provisional_motion=Mock(),
            async_write_ha_state=Mock(),
            _supports_pulse_telemetry=Mock(return_value=False),
        )
        return awning

    async def finish_on_stop(self, *, stop_event, **_kwargs):
        await stop_event.wait()
        return MotionResult(MotionEnd.STOPPED, "lin")

    async def run_close(self, awning, *, endpoint_at=None):
        now = 100.0

        async def advance_clock(wait, *, timeout):
            nonlocal now
            wait.close()
            await asyncio.sleep(0)
            self.assertEqual(timeout, 0.1)
            now += 1
            if endpoint_at is not None and now == endpoint_at:
                awning._handle_awning_endpoint_event(SimpleNamespace(data={
                    "entity_id": "binary_sensor.test_awning_retract_end_event",
                    "new_state": SimpleNamespace(state="on"),
                }))
            raise asyncio.TimeoutError

        stop = asyncio.Event()
        with (
            patch.object(cover, "time", SimpleNamespace(monotonic=lambda: now)),
            patch.object(cover, "asyncio", SimpleNamespace(
                create_task=asyncio.create_task,
                wait_for=advance_clock,
                TimeoutError=asyncio.TimeoutError,
                CancelledError=asyncio.CancelledError,
            )),
        ):
            await awning._async_smart_awning_close_runner(stop)
        self.assertTrue(stop.is_set())
        awning.coordinator.async_write_hold_stream.assert_awaited_once()
        self.assertEqual(
            awning.coordinator.async_write_hold_stream.await_args.kwargs["max_duration_seconds"],
            60.0,
        )
        awning.async_write_ha_state.assert_called()

    async def test_timeout_keeps_position_unknown_without_seat_confirmation(self):
        for current in (None, 0.0, 4.0):
            with self.subTest(current=current):
                awning = self.make_awning(current)
                with self.assertLogs(cover.__name__, "WARNING") as logs:
                    await self.run_close(awning)
                self.assertIn("without retract seat confirmation", logs.output[-1])
                self.assertTrue(awning._awning_close_unconfirmed)
                self.assertEqual(awning._estimated_position, 37.0)
                self.assertIsNone(awning.is_closed)
                self.assertIsNone(awning.current_cover_position)

    async def test_sustained_seat_current_confirms_close(self):
        awning = self.make_awning(12.0)
        await self.run_close(awning)
        self.assertFalse(awning._awning_close_unconfirmed)
        self.assertIs(awning.is_closed, True)
        self.assertEqual(awning.current_cover_position, 0)

    async def test_retract_endpoint_event_confirms_close_independently(self):
        awning = self.make_awning(4.0)
        await self.run_close(awning, endpoint_at=104.0)
        self.assertFalse(awning._awning_close_unconfirmed)
        self.assertIs(awning.is_closed, True)
        self.assertEqual(awning.current_cover_position, 0)

    async def test_restart_preserves_new_and_legacy_unconfirmed_close_states(self):
        for state, attributes, position in (
            ("unknown", {"awning_close_unconfirmed": True, "estimated_position": 28}, 28),
            ("closed", {"position_source": "current_sense_timeout", "current_position": 0}, 0),
        ):
            with self.subTest(state=state):
                awning = self.make_awning(4.0)
                awning.async_get_last_state = AsyncMock(
                    return_value=SimpleNamespace(state=state, attributes=attributes)
                )
                await awning._async_restore_last_position()
                self.assertEqual(awning._estimated_position, position)
                self.assertIsNone(awning.is_closed)
                self.assertIsNone(awning.current_cover_position)
