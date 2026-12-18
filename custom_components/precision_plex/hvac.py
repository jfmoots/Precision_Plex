"""Georgetown HVAC commands confirmed by PID37."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from dataclasses import dataclass
from enum import IntEnum
from functools import cached_property
from secrets import randbelow
from typing import TYPE_CHECKING

from bleak import BleakError
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.storage import Store

from .const import DOMAIN

if TYPE_CHECKING:
    from .coordinator import PrecisionPlexStateCoordinator

MIN_SETPOINT = 45
MAX_SETPOINT = 100
CONFIRM_TIMEOUT = 6
# Georgetown's Android profile uses its two-speed AC fan capability in
# Off and Cool, with a different final selection for each HVAC mode.
FAN_CYCLES_BY_MODE = {0x00: (0, 1, 3), 0x01: (0, 1, 3), 0x20: (4, 1, 3), 0x21: (4, 1, 3)}
FAN_MODES = {0: "off", 1: "low", 3: "high", 4: "auto"}
HEAT_SOURCES = {0x11: "Heat Pump", 0x12: "Furnace", 0x10: "Auto Heat"}


class Operation(IntEnum):
    """Legacy app command operations."""

    SETPOINT = 0
    NEXT_MODE = 1
    NEXT_FAN = 2


def encode_hvac_command(zone: int, operation: Operation, target: int, sequence: int) -> bytes:
    """Encode a thermostat write with a modulo-256 checksum."""
    payload = bytes((0x55, 0x1D, 0x12, 0x0B, 0, 0, 0, 0, zone, operation, target, sequence, 0, 0, 0))
    return payload + bytes((-sum(payload) & 0xFF,))


@dataclass(frozen=True)
class ZoneState:
    """Fresh PID37 feedback for one zone."""

    mode: int
    fan: int
    target: int
    room: int | None
    operating_state: str | None
    request_phase: str | None

    @property
    def selected_fan(self) -> int:
        return self.fan >> 4

    @property
    def fan_cycle(self) -> tuple[int, ...]:
        return FAN_CYCLES_BY_MODE.get(self.mode, ())


class PrecisionPlexHvacControl:
    """Serialize HVAC requests across zones and confirm each step on LIN."""

    def __init__(self, coordinator: PrecisionPlexStateCoordinator) -> None:
        self._coordinator = coordinator
        self.zones = coordinator.profile.get("hvac_zones", {})
        self._lock = asyncio.Lock()
        self._sequence: int | None = None

    @cached_property
    def _store(self) -> Store[dict[str, int]]:
        address = self._coordinator.address.replace(":", "").lower()
        return Store(self._coordinator.hass, 1, f"{DOMAIN}.{address}.hvac")

    def state(self, zone: int) -> ZoneState | None:
        """Read typed feedback from the live snapshot for the requested zone."""
        if zone not in self.zones:
            return None
        snapshot = self._coordinator.lin.snapshot
        prefix = f"hvac_zone_{zone}_"
        if snapshot.get(prefix + "active") is not True:
            return None
        mode = snapshot.get(prefix + "mode_raw")
        fan = snapshot.get(prefix + "fan_raw")
        target = snapshot.get(prefix + "setpoint")
        if not all(type(value) is int for value in (mode, fan, target)):
            return None
        if not 0 <= fan <= 255 or not MIN_SETPOINT <= target <= MAX_SETPOINT:
            return None
        temperature = snapshot.get(prefix + "room_temp")
        return ZoneState(
            mode,
            fan,
            target,
            temperature if type(temperature) is int and 0 < temperature < 255 else None,
            snapshot.get(prefix + "operating_state"),
            snapshot.get(prefix + "request_phase"),
        )

    def _require_state(self, zone: int) -> ZoneState:
        state = self.state(zone)
        if state is None:
            raise HomeAssistantError("Live Precision Plex HVAC feedback is unavailable")
        return state

    async def _send(self, zone: int, operation: Operation, target: int | None,
                    check_state: Callable[[ZoneState], bool]) -> None:
        if self._sequence is None:
            stored = (await self._store.async_load() or {}).get("next_sequence")
            self._sequence = stored if type(stored) is int and 1 <= stored <= 255 else 1 + randbelow(255)

        sequence = self._sequence
        self._sequence = sequence % 255 + 1
        # Reserve the sequence before connecting. A write failure can leave delivery uncertain.
        await self._store.async_save({"next_sequence": self._sequence})

        def prepare_write() -> bytes:
            current = self._require_state(zone)
            if not check_state(current):
                raise HomeAssistantError("The touchscreen or another control changed the HVAC state")
            return encode_hvac_command(
                zone, operation, current.target if target is None else target, sequence
            )

        try:
            await self._coordinator.async_write_command(
                prepare_write,
                feedback_key=f"hvac_zone_{zone}_setpoint",
                require_short_lived=True,
            )
        except (BleakError, TimeoutError, OSError) as err:
            raise HomeAssistantError("Precision Plex could not complete the HVAC BLE write") from err

    async def _confirm(self, zone: int, read: Callable[[ZoneState], int],
                       previous: int, expected: int) -> ZoneState:
        updated = asyncio.Event()

        def check() -> None:
            if (current := self.state(zone)) is None or read(current) != previous:
                updated.set()

        unsubscribe = self._coordinator.async_add_listener(check)
        try:
            check()
            await asyncio.wait_for(updated.wait(), timeout=CONFIRM_TIMEOUT)
        except TimeoutError as err:
            raise HomeAssistantError("PID37 did not confirm the HVAC command") from err
        finally:
            unsubscribe()
        current = self._require_state(zone)
        if read(current) != expected:
            raise HomeAssistantError("PID37 reported an unexpected HVAC change")
        return current

    async def _cycle(self, zone: int, operation: Operation, order: tuple[int, ...],
                     read: Callable[[ZoneState], int], desired: int) -> None:
        if desired not in order:
            raise HomeAssistantError("This HVAC selection is unavailable for the zone")
        state = self._require_state(zone)
        if read(state) not in order:
            raise HomeAssistantError("The current HVAC selection is outside the verified cycle")
        while (previous := read(state)) != desired:
            mode = state.mode
            expected = order[(order.index(previous) + 1) % len(order)]
            await self._send(
                zone, operation, None,
                lambda current: read(current) == previous and current.mode == mode,
            )
            state = await self._confirm(zone, read, previous, expected)
            if operation is Operation.NEXT_FAN and state.mode != mode:
                raise HomeAssistantError("The HVAC mode changed during the fan request")

    async def _set_mode(self, zone: int, desired: str | int) -> None:
        zone_profile = self.zones[zone]
        order = zone_profile["mode_cycle"]
        if desired == "heat":
            if self._require_state(zone).mode in HEAT_SOURCES:
                return
            desired = zone_profile["default_heat"]
        await self._cycle(zone, Operation.NEXT_MODE, order, lambda state: state.mode, desired)

    async def async_set_mode(self, zone: int, desired: str | int) -> None:
        """Advance to a requested verified mode."""
        async with self._lock:
            await self._set_mode(zone, desired)

    async def async_set_fan(self, zone: int, desired: int) -> None:
        """Advance through the fan cycle for the current HVAC mode."""
        async with self._lock:
            order = self._require_state(zone).fan_cycle
            if not order:
                raise HomeAssistantError("Fan selection is available in Off and Cool")
            await self._cycle(zone, Operation.NEXT_FAN, order,
                              lambda state: state.selected_fan, desired)

    async def async_set_temperature(self, zone: int, target: int, mode: str | int | None) -> None:
        """Apply a mode and setpoint as one serialized request."""
        if not MIN_SETPOINT <= target <= MAX_SETPOINT:
            raise HomeAssistantError("The requested Precision Plex setpoint is outside the supported range")
        async with self._lock:
            if mode is not None:
                initial_mode = self._require_state(zone).mode
                await self._set_mode(zone, mode)
                selected_mode = self._require_state(zone).mode
                if selected_mode != initial_mode:
                    # PID37 can report the new mode before restoring its remembered target.
                    await asyncio.sleep(0.6)
                    if self._require_state(zone).mode != selected_mode:
                        raise HomeAssistantError("The HVAC mode changed during the request")
            state = self._require_state(zone)
            if state.target == target:
                return
            await self._send(
                zone, Operation.SETPOINT, target,
                lambda current: current.mode == state.mode and current.target == state.target,
            )
            confirmed = await self._confirm(zone, lambda current: current.target, state.target, target)
            if confirmed.mode != state.mode:
                raise HomeAssistantError("The HVAC mode changed during the setpoint request")
