"""Regression coverage for PID37-confirmed zone commands."""

import asyncio
import unittest
from contextlib import asynccontextmanager
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from homeassistant.components.climate import HVACAction, HVACMode
from homeassistant.exceptions import HomeAssistantError

from custom_components.precision_plex.climate import PrecisionPlexClimate
from custom_components.precision_plex.hvac import Operation, PrecisionPlexHvacControl, encode_hvac_command
from custom_components.precision_plex.profiles.georgetown_gt5_34m5 import PROFILE


class HvacClimateTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.frames = {
            "hvac_zone_1_active": True, "hvac_zone_1_mode_raw": 0x20,
            "hvac_zone_1_fan_raw": 0x40, "hvac_zone_1_setpoint": 72,
            "hvac_zone_1_room_temp": 70,
            "hvac_zone_2_active": True, "hvac_zone_2_mode_raw": 0x21,
            "hvac_zone_2_fan_raw": 0x40, "hvac_zone_2_setpoint": 72,
            "hvac_zone_2_room_temp": 71,
        }
        self.listeners = set()
        self.packets = []
        self.sessions = 0
        self.coach = SimpleNamespace(
            address="00:00:00:00:00:01",
            profile=PROFILE,
            lin=SimpleNamespace(snapshot=self.frames, hvac_ble_capable=False),
            async_hvac_command_session=self.command_session,
            async_write_command=AsyncMock(side_effect=self.write),
            async_add_listener=self.subscribe,
        )
        self.control = PrecisionPlexHvacControl(self.coach)
        self.control._store = SimpleNamespace(
            async_load=AsyncMock(return_value={"next_sequence": 255}),
            async_save=AsyncMock(),
        )

    @asynccontextmanager
    async def command_session(self, feedback_key):
        self.sessions += 1
        async def write(prepare):
            await self.coach.async_write_command(
                prepare, feedback_key=feedback_key, require_short_lived=True
            )
        yield write

    def subscribe(self, listener):
        self.listeners.add(listener)
        return lambda: self.listeners.remove(listener)

    def update(self, **changes):
        self.frames.update(changes)
        for listener in list(self.listeners):
            listener()

    async def write(self, make_packet, *, feedback_key, require_short_lived):
        packet = make_packet()
        self.assertEqual(sum(packet) % 256, 0)
        zone, operation, target, sequence = packet[8:12]
        self.assertEqual(feedback_key, f"hvac_zone_{zone}_setpoint")
        self.assertTrue(require_short_lived)
        self.packets.append((zone, operation, target, sequence))

    async def test_front_direct_fan_waits_for_selection_and_stops_at_high(self):
        async def send(*args, **kwargs):
            await self.write(*args, **kwargs)
            selected = (0x10, 0x31)[len(self.packets) - 1]
            asyncio.get_running_loop().call_soon(
                lambda: self.update(hvac_zone_1_fan_raw=selected)
            )
        self.coach.async_write_command.side_effect = send
        front = PrecisionPlexClimate(self.control, self.coach, 1)
        await front.async_set_fan_mode("high")
        self.assertEqual(self.packets, [(1, 2, 72, 255), (1, 2, 72, 1)])
        self.assertEqual(front.fan_mode, "high")
        self.assertEqual(self.frames["hvac_zone_2_fan_raw"], 0x40)
        self.assertFalse(self.listeners)

    async def test_off_cycles_low_high_off_without_a_mode_change(self):
        self.update(hvac_zone_2_mode_raw=0x01, hvac_zone_2_fan_raw=0)
        rear = PrecisionPlexClimate(self.control, self.coach, 2)
        self.assertEqual(rear.fan_modes, ["off", "low", "high"])

        async def send(*args, **kwargs):
            await self.write(*args, **kwargs)
            selected = (0x11, 0x37, 0x00)[len(self.packets) - 1]
            operating = ("fan_low_running", "fan_high_running", "off_idle")[len(self.packets) - 1]
            self.update(hvac_zone_2_fan_raw=selected, hvac_zone_2_operating_state=operating)

        self.coach.async_write_command.side_effect = send
        await rear.async_set_fan_mode("high")
        self.assertEqual(rear.hvac_mode, HVACMode.OFF)
        self.assertEqual(rear.hvac_action, HVACAction.FAN)
        self.assertEqual(rear.fan_mode, "high")
        await rear.async_set_fan_mode("off")
        self.assertEqual(rear.hvac_action, HVACAction.OFF)
        self.assertEqual(self.packets, [(2, 2, 72, 255), (2, 2, 72, 1), (2, 2, 72, 2)])

    async def test_fan_gates_heat_and_distinguishes_off_from_cool(self):
        front = PrecisionPlexClimate(self.control, self.coach, 1)
        self.assertEqual(front.fan_modes, ["auto", "low", "high"])
        with self.assertRaisesRegex(HomeAssistantError, "unavailable"):
            await front.async_set_fan_mode("off")
        for mode in (0x10, 0x11, 0x12):
            self.update(hvac_zone_1_mode_raw=mode)
            self.assertIsNone(front.fan_modes)
            self.assertIsNone(front.fan_mode)
            with self.assertRaisesRegex(HomeAssistantError, "Off and Cool"):
                await front.async_set_fan_mode("low")
        self.update(hvac_zone_1_mode_raw=0x00, hvac_zone_1_fan_raw=0)
        with self.assertRaisesRegex(HomeAssistantError, "unavailable"):
            await front.async_set_fan_mode("auto")
        self.assertEqual(self.packets, [])

    async def test_rear_direct_heat_uses_rear_modes_and_front_stays_cool(self):
        async def send(*args, **kwargs):
            await self.write(*args, **kwargs)
            self.update(hvac_zone_2_mode_raw=(0x01, 0x11)[len(self.packets) - 1])
        self.coach.async_write_command.side_effect = send
        rear = PrecisionPlexClimate(self.control, self.coach, 2)
        await rear.async_set_hvac_mode(HVACMode.HEAT)
        self.assertEqual(self.packets, [(2, 1, 72, 255), (2, 1, 72, 1)])
        self.assertEqual(rear.hvac_mode, HVACMode.HEAT)
        self.assertEqual(self.frames["hvac_zone_1_mode_raw"], 0x20)
        self.assertIsNone(rear.fan_modes)

    async def test_no_replay_when_a_mode_step_is_unconfirmed(self):
        with patch("custom_components.precision_plex.hvac.CONFIRM_TIMEOUT", 0.01):
            with self.assertRaisesRegex(HomeAssistantError, "did not confirm"):
                await self.control.async_set_mode(1, 0x12)
        self.assertEqual(len(self.packets), 1)

    async def test_no_fan_write_if_touchscreen_changes_selection_during_connect(self):
        async def send(*args, **kwargs):
            self.update(hvac_zone_1_fan_raw=0x30)
            await self.write(*args, **kwargs)
        self.coach.async_write_command.side_effect = send
        with self.assertRaisesRegex(HomeAssistantError, "changed the HVAC state"):
            await self.control.async_set_fan(1, 3)
        self.assertEqual(self.packets, [])

    async def test_setpoint_tracks_touchscreen_and_refuses_stale_data(self):
        async def send(*args, **kwargs):
            await self.write(*args, **kwargs)
            self.update(hvac_zone_1_setpoint=73)
        self.coach.async_write_command.side_effect = send
        front = PrecisionPlexClimate(self.control, self.coach, 1)
        await front.async_set_temperature(temperature=73)
        self.assertEqual(front._target_temperature(), 73)
        self.update(hvac_zone_1_setpoint=71)
        self.assertEqual(front._target_temperature(), 71)
        self.update(hvac_zone_1_active=False)
        self.assertFalse(front.available)
        with self.assertRaisesRegex(HomeAssistantError, "unavailable"):
            await front.async_set_temperature(temperature=72)
        self.assertEqual(len(self.packets), 1)

    def test_matches_verified_front_setpoint_packet(self):
        self.assertEqual(
            encode_hvac_command(1, Operation.SETPOINT, 73, 0x13),
            bytes.fromhex("55 1D 12 0B 00 00 00 00 01 00 49 13 00 00 00 14"),
        )

    async def test_combined_request_applies_mode_temperature_and_fan_in_one_session(self):
        self.update(hvac_zone_1_mode_raw=0x00, hvac_zone_1_fan_raw=0)
        modes = iter((0x11, 0x12, 0x10, 0x20))

        async def send(*args, **kwargs):
            await self.write(*args, **kwargs)
            _zone, operation, target, _sequence = self.packets[-1]
            if operation == Operation.NEXT_MODE:
                mode = next(modes)
                self.update(hvac_zone_1_mode_raw=mode, hvac_zone_1_fan_raw=0x40 if mode == 0x20 else 0)
            elif operation == Operation.SETPOINT:
                self.update(hvac_zone_1_setpoint=target)
            else:
                value = 0x10 if self.frames["hvac_zone_1_fan_raw"] == 0x40 else 0x30
                self.update(hvac_zone_1_fan_raw=value)

        self.coach.async_write_command.side_effect = send
        front = PrecisionPlexClimate(self.control, self.coach, 1)
        with patch("custom_components.precision_plex.hvac.MODE_SETTLE_SECONDS", 0):
            await front.async_set_hvac(hvac_mode=HVACMode.COOL, temperature_f=73, fan_mode="high")
        self.assertEqual(self.sessions, 1)
        self.assertEqual([p[1] for p in self.packets], [1, 1, 1, 1, 0, 2, 2])
        self.assertEqual(front.hvac_mode, HVACMode.COOL)
        self.assertEqual(front._target_temperature(), 73)
        self.assertEqual(front.fan_mode, "high")
        self.assertFalse(self.listeners)

    async def test_empty_and_already_satisfied_requests_open_no_connection(self):
        front = PrecisionPlexClimate(self.control, self.coach, 1)
        with self.assertRaisesRegex(HomeAssistantError, "at least one"):
            await front.async_set_hvac()
        await front.async_set_hvac(hvac_mode=HVACMode.COOL, temperature_f=72, fan_mode="auto")
        self.assertEqual(self.sessions, 0)
        self.assertEqual(self.packets, [])

    async def test_combined_request_validates_fan_before_any_mode_write(self):
        front = PrecisionPlexClimate(self.control, self.coach, 1)
        with self.assertRaisesRegex(HomeAssistantError, "unavailable"):
            await front.async_set_hvac(hvac_mode=HVACMode.OFF, fan_mode="auto")
        self.assertEqual(self.sessions, 0)
        self.assertEqual(self.packets, [])

    async def test_unexpected_feedback_aborts_remaining_steps(self):
        async def send(*args, **kwargs):
            await self.write(*args, **kwargs)
            self.update(hvac_zone_1_setpoint=74)

        self.coach.async_write_command.side_effect = send
        with self.assertRaisesRegex(HomeAssistantError, "unexpected"):
            await self.control.async_apply(1, target=73, fan=3)
        self.assertEqual(len(self.packets), 1)
        self.assertFalse(self.listeners)

    async def test_bridge_confirmation_does_not_also_write_from_pi(self):
        self.coach.lin.hvac_ble_capable = True
        self.coach.async_hvac_via_bridge = AsyncMock(return_value=True)
        await self.control.async_apply(1, target=73)
        self.assertEqual(self.sessions, 0)
        self.assertEqual(self.packets, [])
        args = self.coach.async_hvac_via_bridge.call_args.args
        self.assertEqual(args[0], 1)
        self.assertEqual(args[1]["baseline_target"], 72)
        self.assertEqual(args[1]["sequence"], 255)
        self.assertEqual(self.control._sequence, 8)

    async def test_explicit_bridge_zero_write_result_uses_pi_with_new_sequence(self):
        self.coach.lin.hvac_ble_capable = True
        self.coach.async_hvac_via_bridge = AsyncMock(return_value=False)

        async def send(*args, **kwargs):
            await self.write(*args, **kwargs)
            self.update(hvac_zone_1_setpoint=73)

        self.coach.async_write_command.side_effect = send
        await self.control.async_apply(1, target=73)
        self.assertEqual(self.sessions, 1)
        self.assertEqual(self.packets, [(1, 0, 73, 8)])

    async def test_unknown_bridge_outcome_never_falls_back_to_pi(self):
        self.coach.lin.hvac_ble_capable = True
        self.coach.async_hvac_via_bridge = AsyncMock(side_effect=HomeAssistantError("unknown outcome"))
        with self.assertRaisesRegex(HomeAssistantError, "unknown outcome"):
            await self.control.async_apply(1, target=73)
        self.assertEqual(self.sessions, 0)
        self.assertEqual(self.packets, [])

    async def test_bridge_fallback_requires_unchanged_pid37_baseline(self):
        self.coach.lin.hvac_ble_capable = True

        async def refuse(*_args):
            self.update(hvac_zone_1_setpoint=74)
            return False

        self.coach.async_hvac_via_bridge = AsyncMock(side_effect=refuse)
        with self.assertRaisesRegex(HomeAssistantError, "changed before"):
            await self.control.async_apply(1, target=73)
        self.assertEqual(self.sessions, 0)
