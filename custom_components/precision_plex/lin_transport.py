"""Auto-discovery and state access for Precision Plex LIN telemetry."""

from __future__ import annotations

import asyncio
import json
import logging
import time
from collections.abc import Callable
from typing import Any
from uuid import uuid4

from homeassistant.const import EVENT_STATE_CHANGED, STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import Event, HomeAssistant, State, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.util import slugify
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.event import async_call_later

from .motion import MotionEnd
from .can_full import DriveGuard

_LOGGER = logging.getLogger(__name__)

LIN_SNAPSHOT_EVENT = "esphome.precision_plex_lin_snapshot"
PMM_EVENT = "esphome.precision_plex_pmm_snapshot"
SNAPSHOT_MAX_AGE_SECONDS = 4.0
OUTPUT_COMMAND_TIMEOUT_SECONDS = 7.0
HVAC_BLE_RESPONSE_TIMEOUT_SECONDS = 30.0
LIN_MOTION_KEYS = ("awning", "bedroom_slide", "sofa_slide", "wardrobe_slide")
LIN_CONTROL_KEYS = frozenset({"awning_light", "water_heater", "water_pump"})
SOURCE_GRACE_SECONDS = 30.0
COMMAND_INTENT_MAX_AGE_MS = 5000
_SNAPSHOT_SOURCE_KEYS = {
    "core": "telemetry_active",
    "outputs": "outputs_active",
    "power": "power_active",
    "hvac_zone_1": "hvac_zone_1_active",
    "hvac_zone_2": "hvac_zone_2_active",
}
_VOLATILE_SNAPSHOT_KEYS = {
    "uptime_ms",
    "outputs_age_ms",
    "snapshot_sequence",
    "snapshot_reason",
    "packets_per_second",
    "known_packets",
    "unknown_packets",
    "crc_errors",
    "last_pid",
}

LIN_ENTITY_NAMES = {
    "health": "LIN Telemetry Active",
    "outputs_health": "LIN Output State Active",
    "coach_voltage": "LIN House Battery Voltage",
    "fresh_water_level": "LIN Fresh Tank",
    "grey_water_level": "LIN Grey Tank",
    "black_water_level": "LIN Black Tank",
    "lp_gas_level": "LIN Propane",
    "generator_running": "LIN Generator Running",
    "generator_status": "LIN Generator State",
    "generator_runtime_hours": "LIN Generator Runtime",
    "awning_light": "LIN Awning Light Status",
    "water_heater": "LIN Water Heater Status",
    "tank_heater": "LIN Tank Heater Status",
    "water_pump": "LIN Water Pump Status",
    "ac_converter_present": "LIN AC Converter Present",
    "ignition_on": "LIN Ignition On",
    "awning_out": "LIN Patio Awning Extending",
    "awning_in": "LIN Patio Awning Retracting",
    "sofa_slide_out": "LIN Sofa Slide Extending",
    "sofa_slide_in": "LIN Sofa Slide Retracting",
    "bed_slide_out": "LIN Bedroom Slide Extending",
    "bed_slide_in": "LIN Bedroom Slide Retracting",
    "wardrobe_slide_out": "LIN Wardrobe Slide Extending",
    "wardrobe_slide_in": "LIN Wardrobe Slide Retracting",
    "hvac_zone_1_room_temp": "HVAC Zone 1 Room Temperature",
    "hvac_zone_1_setpoint": "HVAC Zone 1 Setpoint",
    "hvac_zone_1_mode": "HVAC Zone 1 Mode",
    "hvac_zone_1_request_phase": "HVAC Zone 1 Request Phase",
    "hvac_zone_1_operating_state": "HVAC Zone 1 Operating State",
    "hvac_zone_1_fan": "HVAC Zone 1 Fan",
    "hvac_zone_1_compressor_lockout": "HVAC Zone 1 Compressor Lockout",
    "hvac_zone_1_lockout_seconds": "HVAC Zone 1 PID37 Lockout Seconds",
    "hvac_zone_2_room_temp": "HVAC Zone 2 Room Temperature",
    "hvac_zone_2_setpoint": "HVAC Zone 2 Setpoint",
    "hvac_zone_2_mode": "HVAC Zone 2 Mode",
    "hvac_zone_2_request_phase": "HVAC Zone 2 Request Phase",
    "hvac_zone_2_operating_state": "HVAC Zone 2 Operating State",
    "hvac_zone_2_fan": "HVAC Zone 2 Fan",
    "hvac_zone_2_compressor_lockout": "HVAC Zone 2 Compressor Lockout",
    "hvac_zone_2_lockout_seconds": "HVAC Zone 2 PID37 Lockout Seconds",
}

LIN_COMMAND_ENTITY_NAMES = {
    "awning_light": "LIN Test PID5E Muted Awning Light Toggle",
    "water_heater": "LIN Command PID5E Water Heater Toggle",
    "water_pump": "LIN Command PID5E Water Pump Toggle",
}

_NAME_TO_KEY = {name: key for key, name in LIN_ENTITY_NAMES.items()}
_COMMAND_NAME_TO_KEY = {
    name: key for key, name in LIN_COMMAND_ENTITY_NAMES.items()
}
_BAD_STATES = {STATE_UNKNOWN, STATE_UNAVAILABLE, "", None}
_OUTPUT_KEYS = {
    "generator_running",
    "awning_light",
    "water_heater",
    "tank_heater",
    "water_pump",
    "awning_out",
    "awning_in",
    "sofa_slide_out",
    "sofa_slide_in",
    "bed_slide_out",
    "bed_slide_in",
    "wardrobe_slide_out",
    "wardrobe_slide_in",
}
_POWER_KEYS = {"ac_converter_present", "ignition_on"}
_HVAC_ZONE_1_KEYS = {key for key in LIN_ENTITY_NAMES if key.startswith("hvac_zone_1_")}
_HVAC_ZONE_2_KEYS = {key for key in LIN_ENTITY_NAMES if key.startswith("hvac_zone_2_")}


class PrecisionPlexLinTelemetry:
    """Track a co-located ESPHome LIN bridge without fixed entity IDs."""

    _injector_id: str | None = None

    def __init__(
        self,
        hass: HomeAssistant,
        listener: Callable[[], None],
        *,
        selected_bridge_id: str | None = None,
        injector_id: str | None = None,
        allow_auto_binding: Callable[[], bool] = lambda: True,
        on_heartbeat: Callable[[], None] | None = None,
    ) -> None:
        self.hass = hass
        self._listener = listener
        self._selected_bridge_id = selected_bridge_id
        self._injector_id = injector_id
        self._injector: dict[str, Any] = {}
        self._injector_received: float | None = None
        self._unsub_injector = None
        self._unsub_injector_expiry = None
        self._allow_auto_binding = allow_auto_binding
        self._on_heartbeat = on_heartbeat
        self._multiple_bridges_seen = False
        self.entity_ids: dict[str, str] = {}
        self.command_entity_ids: dict[str, str] = {}
        self.device_id: str | None = None
        self._unsub_state: Callable[[], None] | None = None
        self._unsub_snapshot: Callable[[], None] | None = None
        self._unsub_expiry: Callable[[], None] | None = None
        self._unsub_source_expiry: dict[str, Callable[[], None] | None] = {
            source: None for source in _SNAPSHOT_SOURCE_KEYS
        }
        self._snapshot: dict[str, Any] = {}
        self._snapshot_received: float | None = None
        self._source_last_active: dict[str, float | None] = {
            source: None for source in _SNAPSHOT_SOURCE_KEYS
        }
        self._source_stale_count = dict.fromkeys(_SNAPSHOT_SOURCE_KEYS, 0)
        self._source_last_stale: dict[str, str | None] = dict.fromkeys(
            _SNAPSHOT_SOURCE_KEYS
        )
        self.bridge_id: str | None = None
        self._legacy_initial_command_identity: tuple[str, int] | None = None
        self._last_uptime_ms: int | None = None
        self._command_waiters: dict[tuple[str | None, str], asyncio.Future[str]] = {}

    @callback
    def start(self) -> None:
        """Discover existing bridge entities and watch for late ESPHome setup."""
        if not self._injector_id:
            self._discover()
            self._unsub_state = self.hass.bus.async_listen(
                EVENT_STATE_CHANGED, self._handle_state_changed
            )
        self._unsub_snapshot = self.hass.bus.async_listen(
            PMM_EVENT if self._injector_id else LIN_SNAPSHOT_EVENT, self._handle_snapshot
        )
        if self._injector_id:
            self._unsub_injector = self.hass.bus.async_listen(
                LIN_SNAPSHOT_EVENT, self._handle_injector
            )

    @callback
    def stop(self) -> None:
        """Stop watching Home Assistant state changes."""
        if self._unsub_injector:
            self._unsub_injector()
            self._unsub_injector = None
        if self._unsub_injector_expiry:
            self._unsub_injector_expiry()
            self._unsub_injector_expiry = None
        self._injector.clear()
        self._injector_received = None
        if self._unsub_state is not None:
            self._unsub_state()
            self._unsub_state = None
        if self._unsub_snapshot is not None:
            self._unsub_snapshot()
            self._unsub_snapshot = None
        if self._unsub_expiry is not None:
            self._unsub_expiry()
            self._unsub_expiry = None
        for source in _SNAPSHOT_SOURCE_KEYS:
            if self._unsub_source_expiry[source] is not None:
                self._unsub_source_expiry[source]()
                self._unsub_source_expiry[source] = None
        for waiter in self._command_waiters.values():
            waiter.cancel()
        self._command_waiters.clear()
        self.entity_ids.clear()
        self.command_entity_ids.clear()
        self.device_id = None
        self._snapshot.clear()
        self._snapshot_received = None
        self._source_last_active = {
            source: None for source in _SNAPSHOT_SOURCE_KEYS
        }
        self.bridge_id = None
        self._multiple_bridges_seen = False
        self._legacy_initial_command_identity = None
        self._last_uptime_ms = None

    @callback
    def _handle_snapshot(self, event: Event) -> None:
        """Accept a versioned snapshot emitted by the ESPHome LIN component."""
        payload = event.data.get("payload")
        if isinstance(payload, str):
            try:
                payload = json.loads(payload)
            except (TypeError, ValueError):
                _LOGGER.warning("Ignoring malformed Precision Plex LIN snapshot")
                return
        if not isinstance(payload, dict) or payload.get("schema") != 1:
            return

        # Firmware v0.6.4+ sends compact heartbeat payloads so Home Assistant
        # does not receive the complete telemetry snapshot every two seconds.
        # Merge those liveness fields into the last change snapshot while
        # retaining compatibility with older firmware's full heartbeats.
        raw_bridge_id = event.data.get("bridge_id")
        bridge_id = (
            raw_bridge_id if isinstance(raw_bridge_id, str) and raw_bridge_id else "unknown"
        )
        if self._selected_bridge_id is not None:
            if bridge_id != self._selected_bridge_id:
                return
        elif not self._allow_auto_binding() or self._multiple_bridges_seen:
            return
        elif self.bridge_id is not None and bridge_id != self.bridge_id:
            self._multiple_bridges_seen = True
            _LOGGER.warning("Multiple Precision Plex LIN bridges detected; configure a bridge ID")
            self._listener()
            return

        was_fresh = self.snapshot_fresh
        if (
            payload.get("snapshot_reason") == "heartbeat"
            and self._snapshot
            and bridge_id == self.bridge_id
            and isinstance(payload.get("uptime_ms"), int)
            and self._last_uptime_ms is not None
            and payload["uptime_ms"] >= self._last_uptime_ms
        ):
            payload = {**self._snapshot, **payload}

        meaningful_changed = self._meaningful_snapshot(payload) != self._meaningful_snapshot(
            self._snapshot
        )
        bridge_changed = bridge_id != self.bridge_id
        uptime_ms = payload.get("uptime_ms")
        bridge_restarted = (
            isinstance(uptime_ms, int)
            and self._last_uptime_ms is not None
            and uptime_ms < self._last_uptime_ms
        )
        if bridge_changed or bridge_restarted:
            self._legacy_initial_command_identity = None
            self._source_last_active = {
                source: None for source in _SNAPSHOT_SOURCE_KEYS
            }
            for source in _SNAPSHOT_SOURCE_KEYS:
                if self._unsub_source_expiry[source] is not None:
                    self._unsub_source_expiry[source]()
                    self._unsub_source_expiry[source] = None
        if isinstance(uptime_ms, int):
            self._last_uptime_ms = uptime_ms
        sequence = payload.get("command_sequence")
        if (
            self._legacy_initial_command_identity is None
            and isinstance(sequence, int)
            and sequence > 0
            and not isinstance(payload.get("command_age_ms"), int)
        ):
            # Firmware before v0.6.5 has no command age. Its first complete
            # snapshot can contain an arbitrarily old intent retained across
            # a Home Assistant restart, so establish a baseline without
            # replaying that intent.
            self._legacy_initial_command_identity = (bridge_id, sequence)

        if was_fresh and not bridge_changed and not bridge_restarted:
            for source, active_key in _SNAPSHOT_SOURCE_KEYS.items():
                if self._snapshot.get(active_key) is True and payload.get(active_key) is False:
                    self._source_stale_count[source] += 1
                    self._source_last_stale[source] = event.time_fired.isoformat()

        self._snapshot = payload
        received = time.monotonic()
        self._snapshot_received = received
        self.bridge_id = bridge_id
        for source, active_key in _SNAPSHOT_SOURCE_KEYS.items():
            if payload.get(active_key) is not True:
                continue
            self._source_last_active[source] = received
            if self._unsub_source_expiry[source] is not None:
                self._unsub_source_expiry[source]()
            self._unsub_source_expiry[source] = async_call_later(
                self.hass,
                SOURCE_GRACE_SECONDS,
                lambda _now, source=source: self._handle_source_expired(source),
            )
        if self._unsub_expiry is not None:
            self._unsub_expiry()
        self._unsub_expiry = async_call_later(
            self.hass,
            SNAPSHOT_MAX_AGE_SECONDS,
            self._handle_snapshot_expired,
        )
        if not self._injector_id:
            self._resolve_requests(bridge_id, payload)
        elif event.data.get("device_id"):
            self.device_id = event.data["device_id"]
        if meaningful_changed or bridge_changed or bridge_restarted or not was_fresh:
            self._listener()
        elif self._on_heartbeat is not None:
            self._on_heartbeat()

    def _resolve_requests(self, bridge_id: str, payload: dict[str, Any]) -> None:
        for command in ("output", "generator"):
            request_id = payload.get(f"{command}_request_id")
            status = payload.get(f"{command}_request_status")
            if isinstance(request_id, str) and isinstance(status, str):
                waiter = self._command_waiters.get((bridge_id, request_id))
                if waiter is not None and not waiter.done():
                    waiter.set_result(status)

    @property
    def _command_state(self) -> dict[str, Any]:
        if not self._injector_id:
            return self._snapshot
        if (self._injector_received is None or
                time.monotonic() - self._injector_received > SNAPSHOT_MAX_AGE_SECONDS):
            return {}
        return self._injector

    @callback
    def _expire_injector(self, _now: Any) -> None:
        self._unsub_injector_expiry = None
        self._injector_received = None
        self._injector.clear()
        self._listener()

    @callback
    def _handle_injector(self, event: Event) -> None:
        """Consume only action readiness and receipts. Never refresh COM1 data."""
        if not self._injector_id or event.data.get("bridge_id") != self._injector_id:
            return
        payload = event.data.get("payload")
        if isinstance(payload, str):
            try:
                payload = json.loads(payload)
            except ValueError:
                return
        if not isinstance(payload, dict) or payload.get("schema") != 1:
            return
        # Build 015.0 includes these fields even in compact heartbeats.
        state = {key: value for key, value in payload.items()
                 if key in ("bus_active", "firmware_version", *_SNAPSHOT_SOURCE_KEYS.values())
                 or key.endswith(("_capable", "_motion_request", "_motion_status",
                                  "_request_id", "_request_status"))}
        changed = state != self._command_state
        self._injector = state
        self._injector_received = time.monotonic()
        if self._unsub_injector_expiry:
            self._unsub_injector_expiry()
        self._unsub_injector_expiry = async_call_later(
            self.hass, SNAPSHOT_MAX_AGE_SECONDS, self._expire_injector
        )
        self._resolve_requests(self._injector_id, state)
        if changed:
            self._listener()

    def fresh_output_value(self, key: str) -> bool | None:
        """Read an output from a recent PID32 frame, excluding display grace."""
        age_ms = self._snapshot.get("outputs_age_ms")
        if isinstance(age_ms, int) and self._snapshot_received is not None:
            age_seconds = age_ms / 1000 + time.monotonic() - self._snapshot_received
            value = self._snapshot.get(key)
            if self.snapshot_fresh and self._snapshot.get("outputs_active") is True:
                if age_seconds <= 3.0 and isinstance(value, bool):
                    return value
        return None

    @property
    def output_control_capable(self) -> bool:
        """Return whether the most recent bridge advertises desired-state control."""
        return self._command_state.get("output_control_capable") is True

    @property
    def output_control_available(self) -> bool:
        """Return whether the active bridge offers the desired-state action."""
        return self._output_action is not None

    @property
    def _output_action(self) -> str | None:
        return self._command_action("set_output", "output_control_capable", "outputs_active")

    async def async_set_output(self, key: str, desired: bool) -> bool:
        """Return false only when LIN is unavailable or the bridge sent nothing."""
        service = self._output_action
        bridge_id = self.bridge_id
        if service is None or bridge_id is None or key not in LIN_CONTROL_KEYS:
            return False

        return await self._async_send_command(
            service, key, {"output_key": key, "desired_state": desired}, {"confirmed"}
        )

    @property
    def generator_action(self) -> str | None:
        """Find the generator action on a live, capable LIN bridge."""
        return self._command_action(
            "generator_command", "generator_command_capable", "telemetry_active"
        )

    @property
    def full_command_support(self) -> bool:
        """Return whether the bridge firmware advertises the complete command set."""
        return (
            self._command_state.get("generator_command_capable") is True
            and self._command_state.get("output_control_capable") is True
            and all(self._command_state.get(f"{key}_motion_capable") is True for key in LIN_MOTION_KEYS)
        )

    @property
    def bridge_problem(self) -> str | None:
        """Identify a bridge or bus problem independently of decoded feedback."""
        if self._selected_bridge_id is None and (
            not self._allow_auto_binding() or self._multiple_bridges_seen
        ):
            return "LIN bridge selection"
        if not self.snapshot_fresh:
            return "LIN bridge heartbeat"
        if self._snapshot.get("bus_active") is not True:
            return "LIN bus traffic"
        return None

    @property
    def command_path_problems(self) -> dict[str, tuple[str, ...] | None]:
        """Report live command problems, with dependent paths unknown during a bridge loss."""
        if bridge_problem := self.bridge_problem:
            return {"bridge": (bridge_problem,), "generator": None, "outputs": None}

        if self._snapshot.get("telemetry_active") is not True:
            generator = ("PIDBA generator feedback stale",)
        elif self.generator_action is None:
            generator = ("generator action unavailable",)
        else:
            generator = ()

        if self._snapshot.get("outputs_active") is not True:
            return {
                "bridge": (),
                "generator": generator,
                "outputs": ("PID32 output feedback stale",),
            }

        missing_outputs = []
        if not self.output_control_available:
            missing_outputs.append("outputs")
        missing_outputs.extend(key for key in LIN_MOTION_KEYS if self.motion_action(key) is None)
        return {"bridge": (), "generator": generator, "outputs": tuple(missing_outputs)}

    async def async_generator_command(self, key: str) -> bool:
        """Confirm acceptance through PIDBA, with fallback only if nothing was sent."""
        service = self.generator_action
        if service is None:
            return False
        return await self._async_send_command(
            service, key, {"command_key": key}, {"accepted", "sent_idle"}
        )

    async def _async_send_command(
        self, service: str, key: str, data: dict[str, Any], success: set[str]
    ) -> bool:
        request_id = uuid4().hex
        request = (self._injector_id or self.bridge_id, request_id)
        future = asyncio.get_running_loop().create_future()
        self._command_waiters[request] = future

        async def dispatch() -> str:
            await self.hass.services.async_call(
                "esphome", service, {**data, "request_id": request_id}, blocking=True
            )
            return await future

        try:
            status = await asyncio.wait_for(dispatch(), timeout=OUTPUT_COMMAND_TIMEOUT_SECONDS)
        except (asyncio.TimeoutError, HomeAssistantError) as err:
            raise HomeAssistantError(
                f"LIN command outcome for {key} is unknown. Check the reported state."
            ) from err
        finally:
            self._command_waiters.pop(request, None)
            if not future.done():
                future.cancel()

        if status in success:
            return True
        if status == "not_sent":
            return False
        raise HomeAssistantError(
            f"LIN command for {key} reported {status}. Check the reported state."
        )

    @property
    def hvac_ble_capable(self) -> bool:
        """Whether the reporting LIN bridge supports the HVAC BLE transaction."""
        return self.snapshot_fresh and self._command_state.get("hvac_ble_capable") is True

    async def async_hvac_ble_command(self, zone: int, data: dict[str, int]) -> bool:
        """Return False only for a correlated, explicit zero-write refusal."""
        action = self._command_action("hvac_ble", "hvac_ble_capable", f"hvac_zone_{zone}_active")
        if action is None:
            raise HomeAssistantError("The LIN bridge's HVAC BLE action is unavailable")
        request_id = uuid4().hex
        try:
            result = await asyncio.wait_for(
                self.hass.services.async_call(
                    "esphome", action, {**data, "zone": zone, "request_id": request_id},
                    blocking=True, return_response=True,
                ),
                timeout=HVAC_BLE_RESPONSE_TIMEOUT_SECONDS,
            )
        except (TimeoutError, HomeAssistantError) as err:
            raise HomeAssistantError("The bridge HVAC write outcome is unknown") from err
        if isinstance(result, dict) and result.get("request_id") == request_id:
            status, writes = result.get("status"), result.get("writes")
            if type(writes) is int:
                if status == "not_sent" and writes == 0:
                    _LOGGER.info("Bridge reported zero HVAC writes for zone %s; using the Pi", zone)
                    return False
                if (status == "confirmed" and 1 <= writes <= 7) or (status == "already" and writes == 0):
                    _LOGGER.debug("Bridge HVAC confirmed zone %s with %s writes", zone, writes)
                    return True
                if status in ("busy", "rejected") and writes == 0:
                    reason = result.get("reason", status)
                    raise HomeAssistantError(f"The bridge declined the HVAC request: {reason}")
        raise HomeAssistantError("The bridge HVAC write outcome is unknown")

    def motion_action(self, key: str) -> str | None:
        """Find the native leased motion action on the active bridge."""
        return self._command_action(
            f"{key}_motion", f"{key}_motion_capable", "outputs_active"
        )

    def _command_action(self, action: str, capability: str, source: str) -> str | None:
        """Require live feedback on both ends before dispatching to the injector."""
        bridge_id = self._injector_id or self.bridge_id
        if (
            not self.snapshot_fresh
            or self._snapshot.get("bus_active") is not True
            or self._command_state.get("bus_active") is not True
            or self._command_state.get(source) is not True
            or self._command_state.get(capability) is not True
            or self._snapshot.get(source) is not True
            or bridge_id is None
            or bridge_id == "unknown"
        ):
            return None
        service = f"{slugify(bridge_id)}_precision_plex_{action}"
        return service if self.hass.services.has_service("esphome", service) else None

    @property
    def can_full_installation(self):
        return (
            self._injector_id == "esphome-web-055454"
            and self._selected_bridge_id == "pmm-lin-rx"
        )

    async def async_motion_hold(
        self,
        key: str,
        service: str,
        extend: bool,
        stop_event: asyncio.Event,
        duration: float,
        guard: DriveGuard | None = None,
    ) -> MotionEnd:
        """Return the bridge-confirmed completion, or raise on uncertain results."""
        request_id = uuid4().hex
        bridge_id = self.bridge_id
        if guard:
            if (
                self._command_state.get("firmware_version")
                not in ("lin-telemetry-v0.6.17-build019.0-can", "lin-telemetry-v0.6.16-build018.0-can", "lin-telemetry-v0.6.11-build015.0-canfull1")
            ):
                raise HomeAssistantError("CAN full-travel injector firmware required")
            duration = guard.limit
        max_ms = max(1, min(90000, round(duration * 1000)))

        def status() -> str | None:
            if self.bridge_id != bridge_id or not self.snapshot_fresh:
                return None
            if self._command_state.get(f"{key}_motion_request") != request_id:
                return None
            return self._command_state.get(f"{key}_motion_status")

        async def send(operation: str) -> None:
            await asyncio.wait_for(
                self.hass.services.async_call(
                    "esphome",
                    service,
                    {
                        "operation": operation,
                        "extend": extend,
                        "request_id": request_id,
                        "max_ms": max_ms,
                    },
                    blocking=True,
                ),
                timeout=0.6,
            )

        if stop_event.is_set():
            return MotionEnd.CANCELED
        if self._injector_id and self.motion_action(key) != service:
            raise HomeAssistantError("LIN injector is no longer available")
        loop = asyncio.get_running_loop()
        started = loop.time()
        finish_by = started + max_ms / 1000 + 1.5
        terminal = set(MotionEnd)
        running = {None, "armed", "moving"}
        released = False
        if guard:
            guard.arm()
        last_wait = started
        try:
            await send("can_start" if guard else "start")
            while loop.time() < finish_by:
                current = status()
                if current in terminal:
                    if current == "motion_ended" and not stop_event.is_set():
                        raise HomeAssistantError(
                            f"LIN {key} motion ended before the requested stop"
                        )
                    return MotionEnd(current)
                if current not in running:
                    raise HomeAssistantError(f"LIN {key} reported {current}")
                if stop_event.is_set():
                    break
                if loop.time() - started > 1.2 and current is None:
                    raise HomeAssistantError(
                        f"LIN {key} did not acknowledge the motion request"
                    )
                # The bridge lease starts when it receives start. Its status
                # event can take longer to arrive, so renew the same request
                # while waiting for acknowledgement as well. The bridge only
                # renews an already active request with this ID.
                if self._injector_id and self.motion_action(key) != service:
                    raise HomeAssistantError("Lost LIN feedback during motion")
                op = guard.poll() if guard else "renew"
                if op == "can_wait":
                    if loop.time() - last_wait < 0.2:
                        op = None
                    else:
                        last_wait = loop.time()
                if op:
                    await send(op)
                    if op == "can_end":
                        released = True
                        break
                try:
                    await asyncio.wait_for(
                        stop_event.wait(), timeout=0.05 if guard else 0.2
                    )
                except asyncio.TimeoutError:
                    pass
        finally:
            if not released and status() in running:
                try:
                    await send("stop")
                except (HomeAssistantError, asyncio.TimeoutError):
                    _LOGGER.warning(
                        "LIN %s stop dispatch failed; bridge lease will expire", key
                    )

        confirm_by = loop.time() + 1.0
        while loop.time() < confirm_by:
            current = status()
            if current in terminal:
                return MotionEnd(current)
            if current not in running:
                break
            await asyncio.sleep(0.05)
        raise HomeAssistantError(f"PID32 did not confirm that LIN {key} stopped")

    @staticmethod
    def _meaningful_snapshot(payload: dict[str, Any]) -> dict[str, Any]:
        """Remove heartbeat-only diagnostics before deciding to update entities."""
        return {
            key: value
            for key, value in payload.items()
            if key not in _VOLATILE_SNAPSHOT_KEYS
        }

    @callback
    def _handle_snapshot_expired(self, _now: Any) -> None:
        """Refresh entity availability when the snapshot heartbeat stops."""
        self._unsub_expiry = None
        self._listener()

    @callback
    def _handle_source_expired(self, source: str) -> None:
        """Refresh entities after one decoded LIN source grace period expires."""
        self._unsub_source_expiry[source] = None
        self._listener()

    def _snapshot_source_active(self, source: str) -> bool:
        """Return effective freshness for one source while snapshots are alive."""
        active_key = _SNAPSHOT_SOURCE_KEYS[source]
        if self._snapshot.get(active_key) is True:
            return True
        last_active = self._source_last_active[source]
        return (
            last_active is not None
            and time.monotonic() - last_active <= SOURCE_GRACE_SECONDS
        )

    @property
    def source_feedback(self) -> dict[str, dict[str, Any]]:
        """Expose raw freshness, cached feedback, and per-source stale episodes."""
        snapshot = self.snapshot
        readings = {}
        for source, active_key in _SNAPSHOT_SOURCE_KEYS.items():
            status = "Unavailable"
            if snapshot.get(active_key) is True:
                status = "Fresh"
            elif snapshot and self._snapshot_source_active(source):
                status = "Last known"
            readings[source] = {
                "status": status,
                "stale_count": self._source_stale_count[source],
                "last_stale": self._source_last_stale[source],
            }
        return readings

    @callback
    def _discover(self) -> None:
        registry = er.async_get(self.hass)
        candidates: dict[str, dict[str, str]] = {}
        command_candidates: dict[str, dict[str, str]] = {}
        previous_command_entities = self.command_entity_ids

        for entry in registry.entities.values():
            if entry.platform != "esphome" or entry.device_id is None:
                continue
            original_name = entry.original_name or ""
            if key := _NAME_TO_KEY.get(original_name):
                candidates.setdefault(entry.device_id, {})[key] = entry.entity_id
            if command_key := _COMMAND_NAME_TO_KEY.get(original_name):
                command_candidates.setdefault(entry.device_id, {})[
                    command_key
                ] = entry.entity_id

        if command_candidates:
            _command_device_id, command_entities = max(
                command_candidates.items(), key=lambda item: len(item[1])
            )
            self.command_entity_ids = command_entities
        else:
            self.command_entity_ids = {}
        commands_changed = self.command_entity_ids != previous_command_entities

        valid = [
            (device_id, entities)
            for device_id, entities in candidates.items()
            if "health" in entities and len(entities) > 1
        ]
        if not valid:
            if commands_changed:
                _LOGGER.info(
                    "Precision Plex discovered %s ESPHome LIN command controls",
                    len(self.command_entity_ids),
                )
                self._listener()
            return

        device_id, entities = max(valid, key=lambda item: len(item[1]))
        if device_id == self.device_id and entities == self.entity_ids:
            if commands_changed:
                self._listener()
            return

        self.device_id = device_id
        self.entity_ids = entities
        _LOGGER.info(
            "Precision Plex discovered ESPHome LIN telemetry bridge with %s mapped entities",
            len(entities),
        )
        self._listener()

    @callback
    def _handle_state_changed(self, event: Event) -> None:
        entity_id = event.data.get("entity_id")
        if (
            entity_id in self.entity_ids.values()
            or entity_id in self.command_entity_ids.values()
        ):
            self._listener()
            return

        # ESPHome may finish setting up after this integration. Only rescan
        # when the changed entity is one of the bridge names we understand.
        new_state = event.data.get("new_state")
        if not isinstance(new_state, State):
            return
        registry_entry = er.async_get(self.hass).async_get(entity_id)
        if (
            registry_entry is not None
            and registry_entry.platform == "esphome"
            and (
                (registry_entry.original_name or "") in _NAME_TO_KEY
                or (registry_entry.original_name or "") in _COMMAND_NAME_TO_KEY
            )
        ):
            self._discover()

    def command_available(self, key: str) -> bool:
        """Return whether a preferred PID5E command can be queued safely."""
        if not self.snapshot_fresh or self._snapshot.get("bus_active") is not True:
            return False
        if not self.command_intent_capable:
            return False
        entity_id = self.command_entity_ids.get(key)
        if entity_id is None:
            return False
        state = self.hass.states.get(entity_id)
        return state is not None and state.state != STATE_UNAVAILABLE

    async def async_send_toggle(self, key: str) -> None:
        """Queue one named PID5E toggle through its ESPHome bridge button."""
        entity_id = self.command_entity_ids.get(key)
        if entity_id is None or not self.command_available(key):
            raise RuntimeError(f"LIN command path is unavailable for {key}")
        await self.hass.services.async_call(
            "button",
            "press",
            {"entity_id": entity_id},
            blocking=True,
        )

    def state(self, key: str) -> State | None:
        """Return a usable LIN entity state."""
        if (
            self._selected_bridge_id is not None
            or self.bridge_id is not None
            or not self._allow_auto_binding()
        ):
            return None
        entity_id = self.entity_ids.get(key)
        if entity_id is None:
            return None
        state = self.hass.states.get(entity_id)
        if state is None or state.state in _BAD_STATES:
            return None
        return state

    @property
    def active(self) -> bool:
        """Return whether the bridge reports any fresh preferred telemetry."""
        return (
            self.core_active
            or self.outputs_active
            or self.power_active
            or self.hvac_active(1)
            or self.hvac_active(2)
        )

    @property
    def core_active(self) -> bool:
        """Return whether battery/tank/generator telemetry is fresh."""
        if self.snapshot_fresh:
            return self._snapshot_source_active("core")
        state = self.state("health")
        return state is not None and state.state == "on"

    @property
    def outputs_active(self) -> bool:
        """Return whether the PID32 output bitmap is fresh."""
        if self.snapshot_fresh:
            return self._snapshot_source_active("outputs")
        state = self.state("outputs_health")
        return state is not None and state.state == "on"

    @property
    def power_active(self) -> bool:
        """Return whether PIDEC coach flags are fresh."""
        if self.snapshot_fresh:
            return self._snapshot_source_active("power")
        return any(self.state(key) is not None for key in _POWER_KEYS)

    def hvac_active(self, zone: int) -> bool:
        """Return whether one PID37 HVAC zone is fresh."""
        if self.snapshot_fresh:
            return self._snapshot_source_active(f"hvac_zone_{zone}")
        keys = _HVAC_ZONE_1_KEYS if zone == 1 else _HVAC_ZONE_2_KEYS
        return any(self.state(key) is not None for key in keys)

    @property
    def snapshot_fresh(self) -> bool:
        """Return whether the event heartbeat is still current."""
        return (
            (
                self._selected_bridge_id is not None
                or (self._allow_auto_binding() and not self._multiple_bridges_seen)
            )
            and self._snapshot_received is not None
            and time.monotonic() - self._snapshot_received <= SNAPSHOT_MAX_AGE_SECONDS
        )

    @property
    def snapshot(self) -> dict[str, Any]:
        """Return the current snapshot for diagnostic attributes."""
        return dict(self._snapshot) if self.snapshot_fresh else {}

    @property
    def injector_health(self) -> dict[str, Any]:
        """Report injector health even if the separate receiver has gone offline."""
        if not self._injector_id:
            return {}
        state = self._command_state
        return {
            "lin_injector_id": self._injector_id,
            "lin_injector_fresh": bool(state),
            "lin_injector_bus_active": state.get("bus_active"),
            "lin_injector_firmware": state.get("firmware_version"),
            "lin_injector_actions_ready": (
                self.generator_action is not None and self.output_control_available
                and all(self.motion_action(key) is not None for key in LIN_MOTION_KEYS)
            ),
        }

    @property
    def command_intent_capable(self) -> bool:
        """Return whether the live bridge publishes normalized command intent."""
        return self.snapshot_fresh and self._snapshot.get("command_intent_capable") is True

    @property
    def command_intent(self) -> dict[str, Any] | None:
        """Return the latest normalized PID1F/PID5E command event."""
        if not self.command_intent_capable:
            return None
        sequence = self._snapshot.get("command_sequence")
        if not isinstance(sequence, int) or sequence <= 0:
            return None
        command_age_ms = self._snapshot.get("command_age_ms")
        if isinstance(command_age_ms, int):
            if command_age_ms > COMMAND_INTENT_MAX_AGE_MS:
                return None
        elif self._legacy_initial_command_identity == (self.bridge_id, sequence):
            return None
        return {
            "sequence": sequence,
            "source": self._snapshot.get("command_source"),
            "key": self._snapshot.get("command_key"),
            "action": self._snapshot.get("command_action"),
            "phase": self._snapshot.get("command_phase"),
            "opcode": self._snapshot.get("command_opcode"),
            "argument": self._snapshot.get("command_argument"),
        }

    @staticmethod
    def _value_source(key: str) -> str:
        """Return the snapshot source for a telemetry field."""
        if key in _OUTPUT_KEYS:
            return "outputs"
        if key in _POWER_KEYS:
            return "power"
        if key in _HVAC_ZONE_1_KEYS:
            return "hvac_zone_1"
        if key in _HVAC_ZONE_2_KEYS:
            return "hvac_zone_2"
        return "core"

    def has_command_feedback(self, key: str) -> bool:
        """Require live LIN feedback, excluding cached display values."""
        if key in _OUTPUT_KEYS:
            return self.fresh_output_value(key) is not None
        active_key = _SNAPSHOT_SOURCE_KEYS[self._value_source(key)]
        return (
            self.snapshot_fresh
            and self._snapshot.get(active_key) is True
            and self._snapshot.get(key) is not None
        )

    def value(self, key: str) -> Any | None:
        """Return a typed LIN value only while coach telemetry is fresh."""
        source = self._value_source(key)
        if source.startswith("hvac_zone_"):
            source_active = self.hvac_active(int(source[-1]))
        else:
            source_active = getattr(self, f"{source}_active")
        if not source_active:
            return None
        if self.snapshot_fresh and key in self._snapshot:
            return self._snapshot[key]
        state = self.state(key)
        if state is None:
            return None
        if state.state == "on":
            return True
        if state.state == "off":
            return False
        try:
            return float(state.state)
        except (TypeError, ValueError):
            return state.state

    def source_for(self, key: str) -> str:
        """Return the selected source label for a telemetry field."""
        return "lin" if self.value(key) is not None else "bluetooth"
