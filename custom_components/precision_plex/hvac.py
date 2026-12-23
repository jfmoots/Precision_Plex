"""Georgetown HVAC commands confirmed by PID37."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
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
MODE_SETTLE_SECONDS = 0.6
BRIDGE_SEQUENCE_RESERVATION = 8

HvacWrite = Callable[[Callable[[], bytes]], Awaitable[None]]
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

    async def _reserve_sequence(self, count: int = 1) -> int:
        if self._sequence is None:
            stored = (await self._store.async_load() or {}).get("next_sequence")
            self._sequence = stored if type(stored) is int and 1 <= stored <= 255 else 1 + randbelow(255)
        sequence = self._sequence
        self._sequence = (sequence - 1 + count) % 255 + 1
        # A lost response can still leave these values in use by the Wireless TP.
        await self._store.async_save({"next_sequence": self._sequence})
        return sequence

    async def _step(
        self, write: HvacWrite, zone: int, operation: Operation, state: ZoneState,
        read: Callable[[ZoneState], int], expected: int,
    ) -> ZoneState:
        previous = read(state)
        sequence = await self._reserve_sequence()

        changed = asyncio.Event()
        started = False
        unexpected = False

        def observe() -> None:
            nonlocal unexpected
            if not started:
                return
            current = self.state(zone)
            if current is not None:
                value = read(current)
                if operation is Operation.NEXT_MODE or current.mode == state.mode:
                    if value == expected:
                        changed.set()
                        return
                    if value == previous and not changed.is_set():
                        return
            unexpected = True
            changed.set()

        def prepare() -> bytes:
            nonlocal started
            current = self._require_state(zone)
            if current.mode != state.mode or read(current) != previous:
                raise HomeAssistantError("The touchscreen or another control changed the HVAC state")
            started = True
            target = expected if operation is Operation.SETPOINT else current.target
            return encode_hvac_command(zone, operation, target, sequence)

        unsubscribe = self._coordinator.async_add_listener(observe)
        try:
            await write(prepare)
            observe()
            try:
                await asyncio.wait_for(changed.wait(), timeout=CONFIRM_TIMEOUT)
            except TimeoutError as err:
                raise HomeAssistantError("PID37 did not confirm the HVAC command") from err
            if not unexpected and operation is Operation.NEXT_MODE:
                # The new mode can arrive before the coach restores its remembered target.
                await asyncio.sleep(MODE_SETTLE_SECONDS)
            observe()
            if unexpected:
                raise HomeAssistantError("PID37 reported an unexpected HVAC change")
            return self._require_state(zone)
        finally:
            unsubscribe()

    async def _cycle(
        self, write: HvacWrite, zone: int, operation: Operation, state: ZoneState,
        order: tuple[int, ...], read: Callable[[ZoneState], int], desired: int,
    ) -> ZoneState:
        while (previous := read(state)) != desired:
            expected = order[(order.index(previous) + 1) % len(order)]
            state = await self._step(write, zone, operation, state, read, expected)
        return state

    async def async_apply(
        self, zone: int, *, mode: str | int | None = None,
        target: int | None = None, fan: int | None = None,
    ) -> None:
        """Apply mode, setpoint and fan in order over one BLE connection."""
        if target is not None and not MIN_SETPOINT <= target <= MAX_SETPOINT:
            raise HomeAssistantError("The requested Precision Plex setpoint is outside the supported range")
        async with self._lock:
            state = self._require_state(zone)
            profile = self.zones[zone]
            mode_order = profile["mode_cycle"]
            if mode == "heat":
                mode = state.mode if state.mode in HEAT_SOURCES else profile["default_heat"]
            desired_mode = state.mode if mode is None else mode
            if desired_mode not in mode_order:
                raise HomeAssistantError("This HVAC selection is unavailable for the zone")
            if state.mode not in mode_order:
                raise HomeAssistantError("The current HVAC selection is outside the verified cycle")
            fan_order = FAN_CYCLES_BY_MODE.get(desired_mode, ())
            if fan is not None:
                if not fan_order:
                    raise HomeAssistantError("Fan selection is available in Off and Cool")
                if fan not in fan_order:
                    raise HomeAssistantError("This fan selection is unavailable in the requested HVAC mode")
                if desired_mode == state.mode and state.selected_fan not in fan_order:
                    raise HomeAssistantError("The current fan selection is outside the verified cycle")
            if (
                desired_mode == state.mode
                and target in (None, state.target)
                and fan in (None, state.selected_fan)
            ):
                return

            try:
                if self._coordinator.lin.hvac_ble_capable:
                    sequence = await self._reserve_sequence(BRIDGE_SEQUENCE_RESERVATION)
                    confirmed = await self._coordinator.async_hvac_via_bridge(zone, {
                        "mode": desired_mode,
                        "target": target if target is not None else -1,
                        "fan": fan if fan is not None else -1,
                        "baseline_mode": state.mode,
                        "baseline_target": state.target,
                        "baseline_fan": state.selected_fan,
                        "sequence": sequence,
                    })
                    if confirmed:
                        return
                    current = self._require_state(zone)
                    if (current.mode, current.target, current.selected_fan) != (
                        state.mode, state.target, state.selected_fan,
                    ):
                        raise HomeAssistantError("PID37 changed before the Pi could take over")
                    state = current

                async with self._coordinator.async_hvac_command_session(
                    f"hvac_zone_{zone}_setpoint",
                ) as write:
                    state = await self._cycle(
                        write, zone, Operation.NEXT_MODE, state, mode_order,
                        lambda current: current.mode, desired_mode,
                    )
                    if target is not None and state.target != target:
                        state = await self._step(
                            write, zone, Operation.SETPOINT, state, lambda current: current.target, target,
                        )
                    if fan is not None:
                        if state.selected_fan not in fan_order:
                            raise HomeAssistantError("The current fan selection is outside the verified cycle")
                        await self._cycle(
                            write, zone, Operation.NEXT_FAN, state, fan_order,
                            lambda current: current.selected_fan, fan,
                        )
            except (BleakError, TimeoutError, OSError) as err:
                raise HomeAssistantError("Precision Plex could not complete the HVAC BLE write") from err

    async def async_set_mode(self, zone: int, desired: str | int) -> None:
        await self.async_apply(zone, mode=desired)

    async def async_set_fan(self, zone: int, desired: int) -> None:
        await self.async_apply(zone, fan=desired)

    async def async_set_temperature(self, zone: int, target: int, mode: str | int | None) -> None:
        await self.async_apply(zone, mode=mode, target=target)
