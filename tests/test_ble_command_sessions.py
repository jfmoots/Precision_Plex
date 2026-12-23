"""Verify connection lifetimes and stop behavior without touching equipment."""

import asyncio
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

from homeassistant.exceptions import HomeAssistantError

from custom_components.precision_plex import coordinator
from custom_components.precision_plex.const import AWNING_LIGHT_TAP_SEQUENCE
from custom_components.precision_plex.motion import MotionEnd


class TestBleCommandSessions(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.plex = coordinator.PrecisionPlexStateCoordinator(
            SimpleNamespace(loop=asyncio.get_running_loop()),
            SimpleNamespace(data={"address": "00:00:00:00:00:01"}, options={}),
        )
        self.plex.lin.has_command_feedback = Mock(return_value=True)
        self.client = self.make_client()
        self.plex._connect_ble = AsyncMock(return_value=self.client)
        self.plex._async_start_state_notify = AsyncMock()
        self.plex._async_start_battery_notify = AsyncMock()

    @staticmethod
    def make_client():
        client = SimpleNamespace(
            is_connected=True,
            services=SimpleNamespace(get_characteristic=Mock(return_value="control")),
            write_gatt_char=AsyncMock(),
        )

        async def disconnect():
            client.is_connected = False

        client.disconnect = AsyncMock(side_effect=disconnect)
        return client

    async def test_awning_light_arms_on_toggle_and_uses_one_command_session(self):
        events = []
        self.plex._arm_local_toggle_intent = Mock(side_effect=lambda key: events.append(key))

        async def write(characteristic, payload, *, response):
            self.assertEqual(characteristic, "control")
            self.assertTrue(response)
            events.append(payload[5])

        self.client.write_gatt_char.side_effect = write
        await self.plex.async_write_command_sequence(
            AWNING_LIGHT_TAP_SEQUENCE, delay_seconds=0, local_toggle_key="awning_light",
            toggle_index=0,
        )

        self.assertEqual(events, ["awning_light", 0x00, 0x3F])
        self.plex.lin.has_command_feedback.assert_called_once_with("awning_light")
        self.plex._connect_ble.assert_awaited_once()
        self.client.disconnect.assert_awaited_once()
        self.plex._async_start_state_notify.assert_not_awaited()
        self.plex._async_start_battery_notify.assert_not_awaited()
        self.assertIsNone(self.plex._command_client)

    async def test_hvac_prepares_payload_after_connect_and_disconnects(self):
        def make_payload():
            self.plex._connect_ble.assert_awaited_once()
            return b"hvac"

        await self.plex.async_write_command(
            make_payload,
            feedback_key="hvac_zone_1_setpoint",
            require_short_lived=True,
        )
        self.client.write_gatt_char.assert_awaited_once_with("control", b"hvac", response=True)
        self.client.disconnect.assert_awaited_once()
        self.plex._async_start_state_notify.assert_not_awaited()

    async def test_hvac_never_uses_subscribed_fallback_without_lin(self):
        self.plex.lin.has_command_feedback.return_value = False
        with self.assertRaises(HomeAssistantError):
            await self.plex.async_write_command(
                b"hvac",
                feedback_key="hvac_zone_1_setpoint",
                require_short_lived=True,
            )
        self.plex._connect_ble.assert_not_awaited()
        self.client.write_gatt_char.assert_not_awaited()

    async def test_hvac_sequence_keeps_one_connection_and_lock_until_complete(self):
        async with self.plex.async_hvac_command_session("hvac_zone_1_setpoint") as write:
            await write(lambda: b"mode")
            self.assertTrue(self.plex._write_lock.locked())
            self.client.disconnect.assert_not_awaited()
            await write(lambda: b"setpoint")
            await write(lambda: b"fan")
        self.plex._connect_ble.assert_awaited_once()
        self.assertEqual(self.client.write_gatt_char.await_count, 3)
        self.client.disconnect.assert_awaited_once()
        self.assertFalse(self.plex._write_lock.locked())

    async def test_hvac_session_does_not_reconnect_or_replay_after_link_loss(self):
        async with self.plex.async_hvac_command_session("hvac_zone_1_setpoint") as write:
            await write(lambda: b"mode")
            self.client.is_connected = False
            with self.assertRaises(coordinator.BleakError):
                await write(lambda: b"fan")
        self.plex._connect_ble.assert_awaited_once()
        self.client.write_gatt_char.assert_awaited_once()

    async def test_hvac_session_disconnects_on_failed_step(self):
        self.client.write_gatt_char.side_effect = coordinator.BleakError("uncertain delivery")
        with self.assertRaises(coordinator.BleakError):
            async with self.plex.async_hvac_command_session("hvac_zone_1_setpoint") as write:
                await write(lambda: b"mode")
        self.client.write_gatt_char.assert_awaited_once()
        self.client.disconnect.assert_awaited_once()
        self.assertFalse(self.plex._write_lock.locked())

    async def test_bridge_hvac_refuses_when_pi_monitor_owns_ble(self):
        self.plex._client = self.client
        self.plex.lin.async_hvac_ble_command = AsyncMock()
        with self.assertRaisesRegex(HomeAssistantError, "idle Pi BLE monitor"):
            await self.plex.async_hvac_via_bridge(1, {"mode": 0x20})
        self.plex.lin.async_hvac_ble_command.assert_not_awaited()

    async def test_stale_feedback_uses_subscribed_fallback(self):
        self.plex.lin.has_command_feedback.return_value = False
        await self.plex.async_write_command(b"command", feedback_key="generator_status")
        self.plex._async_start_state_notify.assert_awaited_once_with(self.client)
        self.plex._async_start_battery_notify.assert_awaited_once_with(self.client)
        self.client.disconnect.assert_not_awaited()

    async def test_reuses_existing_subscribed_session(self):
        self.plex._client = self.client
        await self.plex.async_write_command(b"command", feedback_key="awning_light")
        self.plex._connect_ble.assert_not_awaited()
        self.client.disconnect.assert_not_awaited()

    async def test_uncertain_write_disconnects_without_repeating_toggle(self):
        self.client.write_gatt_char.side_effect = asyncio.TimeoutError
        with self.assertRaises(asyncio.TimeoutError):
            await self.plex.async_write_command(b"toggle", feedback_key="awning_light")
        self.client.write_gatt_char.assert_awaited_once()
        self.client.disconnect.assert_awaited_once()

    async def test_cancellation_during_disconnect_keeps_lock_until_link_closes(self):
        started = asyncio.Event()
        finish = asyncio.Event()
        original_disconnect = self.client.disconnect.side_effect

        async def disconnect():
            started.set()
            await finish.wait()
            await original_disconnect()

        self.client.disconnect.side_effect = disconnect
        command = asyncio.create_task(
            self.plex.async_write_command(b"toggle", feedback_key="awning_light")
        )
        await started.wait()
        command.cancel()
        await asyncio.sleep(0)
        self.assertTrue(self.plex._write_lock.locked())
        finish.set()
        with self.assertRaises(asyncio.CancelledError):
            await command
        self.assertFalse(self.client.is_connected)
        self.assertFalse(self.plex._write_lock.locked())

    async def test_stop_during_reconnect_only_releases_on_new_connection(self):
        stop = asyncio.Event()
        recovered = self.make_client()
        self.client.write_gatt_char.side_effect = [None, coordinator.BleakError("link lost")]

        async def connect():
            if self.plex._connect_ble.await_count == 1:
                return self.client
            stop.set()
            return recovered

        self.plex._connect_ble.side_effect = connect
        result = await self.plex.async_write_hold_stream(
            b"release", b"hold", stop, feedback_key="awning_out"
        )
        self.assertEqual(result.end, MotionEnd.STOPPED)
        recovered.write_gatt_char.assert_awaited_once_with("control", b"release", response=True)
        recovered.disconnect.assert_awaited_once()
