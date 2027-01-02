"""Cover platform for Precision Plex awning and slide controls."""

from __future__ import annotations

import asyncio
import logging
import time
from dataclasses import dataclass
from statistics import median
from typing import Any

from homeassistant.components.cover import CoverDeviceClass, CoverEntity, CoverEntityFeature
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, State, callback
from homeassistant.helpers.device_registry import CONNECTION_BLUETOOTH
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.restore_state import RestoreEntity
from homeassistant.helpers.storage import Store

from .const import (
    AWNING_IN_HOLD,
    AWNING_IN_RELEASE,
    AWNING_OUT_HOLD,
    AWNING_OUT_RELEASE,
    BED_SLIDE_IN_HOLD,
    BED_SLIDE_IN_RELEASE,
    BED_SLIDE_OUT_HOLD,
    BED_SLIDE_OUT_RELEASE,
    WARDROBE_SLIDE_IN_HOLD,
    WARDROBE_SLIDE_IN_RELEASE,
    WARDROBE_SLIDE_OUT_HOLD,
    WARDROBE_SLIDE_OUT_RELEASE,
    SOFA_SLIDE_IN_HOLD,
    SOFA_SLIDE_IN_RELEASE,
    SOFA_SLIDE_OUT_HOLD,
    SOFA_SLIDE_OUT_RELEASE,
    DOMAIN,
    STATE_BITS,
)
from .coordinator import PrecisionPlexStateCoordinator
from .motion import MotionEnd

_LOGGER = logging.getLogger(__name__)

HOLD_INTERVAL_SECONDS = 0.30

AWNING_CURRENT_ZERO_THRESHOLD_AMPS = 1.0
AWNING_CURRENT_ZERO_CONFIRM_SECONDS = 0.5
AWNING_SMART_EXTRA_TIMEOUT_SECONDS = 5.0

AWNING_RESTORE_ENDPOINT_SNAP_PERCENT = 10.0


@dataclass(frozen=True)
class PrecisionPlexCoverDescription:
    """Description for a Precision Plex press-and-hold cover."""

    key: str
    name: str
    out_state_key: str
    in_state_key: str
    out_release_payload: bytes
    out_hold_payload: bytes
    in_release_payload: bytes
    in_hold_payload: bytes
    out_full_seconds: float
    in_full_seconds: float
    out_seconds_setting_key: str
    in_seconds_setting_key: str
    jog_seconds_setting_key: str


COVERS: tuple[PrecisionPlexCoverDescription, ...] = (
    PrecisionPlexCoverDescription(
        key="awning",
        name="Patio Awning",
        out_state_key="awning_out",
        in_state_key="awning_in",
        out_release_payload=AWNING_OUT_RELEASE,
        out_hold_payload=AWNING_OUT_HOLD,
        in_release_payload=AWNING_IN_RELEASE,
        in_hold_payload=AWNING_IN_HOLD,
        out_full_seconds=18.0,
        in_full_seconds=25.0,
        out_seconds_setting_key="awning_open_seconds",
        in_seconds_setting_key="awning_close_seconds",
        jog_seconds_setting_key="awning_jog_seconds",
    ),
    PrecisionPlexCoverDescription(
        key="bed_slide",
        name="Bedroom Slide",
        out_state_key="bed_slide_out",
        in_state_key="bed_slide_in",
        out_release_payload=BED_SLIDE_OUT_RELEASE,
        out_hold_payload=BED_SLIDE_OUT_HOLD,
        in_release_payload=BED_SLIDE_IN_RELEASE,
        in_hold_payload=BED_SLIDE_IN_HOLD,
        out_full_seconds=28.0,
        in_full_seconds=24.0,
        out_seconds_setting_key="bed_slide_open_seconds",
        in_seconds_setting_key="bed_slide_close_seconds",
        jog_seconds_setting_key="bed_slide_jog_seconds",
    ),
    PrecisionPlexCoverDescription(
        key="wardrobe_slide",
        name="Wardrobe Slide",
        out_state_key="wardrobe_slide_out",
        in_state_key="wardrobe_slide_in",
        out_release_payload=WARDROBE_SLIDE_OUT_RELEASE,
        out_hold_payload=WARDROBE_SLIDE_OUT_HOLD,
        in_release_payload=WARDROBE_SLIDE_IN_RELEASE,
        in_hold_payload=WARDROBE_SLIDE_IN_HOLD,
        out_full_seconds=18.0,
        in_full_seconds=17.0,
        out_seconds_setting_key="wardrobe_slide_open_seconds",
        in_seconds_setting_key="wardrobe_slide_close_seconds",
        jog_seconds_setting_key="wardrobe_slide_jog_seconds",
    ),
    PrecisionPlexCoverDescription(
        key="sofa_slide",
        name="Sofa Slide",
        out_state_key="sofa_slide_out",
        in_state_key="sofa_slide_in",
        out_release_payload=SOFA_SLIDE_OUT_RELEASE,
        out_hold_payload=SOFA_SLIDE_OUT_HOLD,
        in_release_payload=SOFA_SLIDE_IN_RELEASE,
        in_hold_payload=SOFA_SLIDE_IN_HOLD,
        out_full_seconds=32.0,
        in_full_seconds=28.0,
        out_seconds_setting_key="sofa_slide_open_seconds",
        in_seconds_setting_key="sofa_slide_close_seconds",
        jog_seconds_setting_key="sofa_slide_jog_seconds",
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up Precision Plex cover entities."""
    coordinator: PrecisionPlexStateCoordinator = hass.data[DOMAIN][entry.entry_id]
    entities = []
    for description in COVERS:
        # v4.2.4 stops creating the preserved legacy cover entities.
        # The jog/calibration/timing controls remain available, and the clean
        # native covers are now the only cover entities created by the platform.
        entities.append(PrecisionPlexCleanNativeCover(coordinator, entry, description))

    async_add_entities(entities)


class PrecisionPlexTimedCover(CoverEntity, RestoreEntity):
    """Native Home Assistant cover entity using app-like press-and-hold BLE packets.

    Legacy jog and calibration buttons remain available on the same device.
    """

    _position_store: Store | None = None
    _queued_position: float | None = None
    _attr_has_entity_name = True
    _attr_supported_features = (
        CoverEntityFeature.OPEN
        | CoverEntityFeature.CLOSE
        | CoverEntityFeature.STOP
        | CoverEntityFeature.SET_POSITION
    )

    def __init__(
        self,
        coordinator: PrecisionPlexStateCoordinator,
        entry: ConfigEntry,
        description: PrecisionPlexCoverDescription,
    ) -> None:
        """Initialize the cover."""
        self.coordinator = coordinator
        self.entry = entry
        self._plex_description = description
        # Legacy cover entities are preserved for backward compatibility,
        # but new installs should use the clean native cover entities instead.
        self._attr_name = f"{description.name} Legacy"
        self._attr_unique_id = f"{coordinator.address}_{description.key}_cover"
        self._attr_entity_registry_enabled_default = False
        if description.key == "awning":
            self._attr_device_class = CoverDeviceClass.AWNING
        self._remove_listener = None
        self._remove_awning_endpoint_listener = None
        self._command_lock = asyncio.Lock()
        self._hold_task: asyncio.Task | None = None
        self._stop_event: asyncio.Event | None = None
        self._active_direction: str | None = None

        self._estimated_position = 0.0
        self._position_source = "time"
        self._awning_close_unconfirmed = False
        self._awning_retract_confirmed_at: float | None = None
        self._motion_direction: str | None = None
        self._motion_started_at: float | None = None
        self._last_position_update_at: float | None = None
        # Hold a current-sense endpoint through trailing controller motion
        # telemetry (notably the Carefree Flip retract) until idle is observed.
        self._synthetic_endpoint_hold: float | None = None
        # Controller motion bits can briefly be stale while transports settle
        # after an HA restart.  Do not let an old "out" bit advance the
        # time-based awning estimate until the controller has first reported
        # both directions idle.  Explicit HA commands arm tracking immediately.
        self._startup_motion_ready = False

        if not hasattr(self.coordinator, "cover_entities"):
            self.coordinator.cover_entities = {}
        self.coordinator.cover_entities[description.key] = self

    async def async_added_to_hass(self) -> None:
        """Restore last estimated position and subscribe to coordinator updates."""
        await super().async_added_to_hass()
        if not self._is_awning():
            address = self.coordinator.address.replace(":", "").lower()
            key = f"{DOMAIN}.{address}.{self._plex_description.key}"
            self._position_store = Store(self.hass, 1, key, atomic_writes=True)
        await self._async_restore_last_position()
        self._queue_position_save()

        self._remove_listener = self.coordinator.async_add_listener(
            self._handle_coordinator_update
        )
        if self._is_awning():
            self._remove_awning_endpoint_listener = self.hass.bus.async_listen(
                "state_changed", self._handle_awning_endpoint_event
            )
        self._sync_motion_from_state()

    def _queue_position_save(self) -> None:
        """Coalesce motion updates and save the final estimate after settling."""
        if self._position_store is None:
            return
        position = self._estimated_position
        if position != self._queued_position:
            self._queued_position = position
            self._position_store.async_delay_save(lambda: {"position": position}, 0.5)

    def _publish_position(self) -> None:
        self.async_write_ha_state()
        self._queue_position_save()

    async def _async_restore_last_position(self) -> None:
        """Restore the last Home Assistant estimated cover position."""
        if self._position_store is not None:
            data = await self._position_store.async_load()
            position = data.get("position") if isinstance(data, dict) else None
            if type(position) in (float, int) and 0 <= position <= 100:
                self._estimated_position = self._queued_position = float(position)
                return
        last_state = await self.async_get_last_state()
        if last_state is None:
            return

        restored_source = last_state.attributes.get("position_source")
        if self._is_awning():
            self._awning_close_unconfirmed = (
                last_state.attributes.get("awning_close_unconfirmed") is True
                or restored_source == "current_sense_timeout"
            )
            if self._awning_close_unconfirmed:
                self._position_source = "current_sense_timeout"

        restored_position = last_state.attributes.get("current_position")
        if not self._is_awning():
            restored_position = last_state.attributes.get("estimated_position", restored_position)
            if restored_position is None:
                return
        if restored_position is None and self._awning_close_unconfirmed:
            restored_position = last_state.attributes.get("estimated_position")

        if restored_position is None:
            # Fallback for older states or unusual recorder data.
            if last_state.state == "open":
                restored_position = 100
            elif last_state.state == "closed":
                restored_position = 0

        if restored_position is None:
            return

        try:
            self._estimated_position = float(max(0, min(100, float(restored_position))))
        except (TypeError, ValueError):
            _LOGGER.debug(
                "Precision Plex %s could not restore position from state=%s attributes=%s",
                self._plex_description.key,
                last_state.state,
                dict(last_state.attributes),
            )
            return

        # The current-sense awning intentionally exposes synthetic endpoints:
        # fully seated is 0%, and the completed Carefree Flip is 100%.  When
        # movement came from the wall panel, the last time estimate can stop a
        # few percent short because the motor reaches its physical endpoint
        # before the configured full-travel timer.  Normalize those narrow
        # endpoint bands during restore so a restart cannot turn a physically
        # closed awning into 7%, or a completed Flip into roughly 91%.
        if self._is_awning() and not self._awning_close_unconfirmed and restored_source in (None, "time"):
            if self._estimated_position <= AWNING_RESTORE_ENDPOINT_SNAP_PERCENT:
                self._estimated_position = 0.0
                self._position_source = "restored_endpoint"
            elif self._estimated_position >= (
                100.0 - AWNING_RESTORE_ENDPOINT_SNAP_PERCENT
            ):
                self._estimated_position = 100.0
                self._position_source = "restored_endpoint"

        _LOGGER.debug(
            "Precision Plex %s restored estimated position to %.1f%%",
            self._plex_description.key,
            self._estimated_position,
        )

    async def async_will_remove_from_hass(self) -> None:
        """Stop stream and unsubscribe."""
        await self._async_stop_hold_task()
        if self._remove_listener is not None:
            self._remove_listener()
            self._remove_listener = None
        if self._remove_awning_endpoint_listener is not None:
            self._remove_awning_endpoint_listener()
            self._remove_awning_endpoint_listener = None
        if self._position_store is not None:
            await self._position_store.async_save({"position": self._estimated_position})
        await super().async_will_remove_from_hass()

    @callback
    def _handle_coordinator_update(self) -> None:
        self._sync_motion_from_state()
        self._publish_position()

    @callback
    def _handle_awning_endpoint_event(self, event: Any) -> None:
        """Persist current-sense awning endpoints from ESPHome telemetry."""
        new_state = event.data.get("new_state")
        if new_state is None or new_state.state != "on":
            return

        entity_id = str(event.data.get("entity_id", "")).lower()
        if entity_id.endswith("_awning_retract_end_event"):
            endpoint = 0.0
            self._awning_retract_confirmed_at = time.monotonic()
        elif entity_id.endswith("_awning_extend_event"):
            endpoint = 100.0
        else:
            return

        self._awning_close_unconfirmed = False
        self._estimated_position = endpoint
        self._position_source = "current_sense"
        self._synthetic_endpoint_hold = endpoint
        self._motion_direction = None
        self._motion_started_at = None
        self._last_position_update_at = None
        _LOGGER.info(
            "Precision Plex awning endpoint telemetry forced position to %.0f%% from %s",
            endpoint,
            entity_id,
        )
        self._publish_position()

    @property
    def available(self) -> bool:
        """Return availability."""
        out_desc = STATE_BITS[self._plex_description.out_state_key]
        in_desc = STATE_BITS[self._plex_description.in_state_key]
        key = self._lin_motion_key()
        command_available = self.coordinator.available or (
            key is not None and self.coordinator.lin.motion_action(key) is not None
        )
        return (
            command_available
            and self.coordinator.is_bit_on(out_desc["bit"], out_desc.get("word_index", 0)) is not None
            and self.coordinator.is_bit_on(in_desc["bit"], in_desc.get("word_index", 0)) is not None
        )

    @property
    def is_opening(self) -> bool:
        """Return true if cover is moving out."""
        return self._controller_is_out()

    @property
    def is_closing(self) -> bool:
        """Return true if cover is moving in."""
        return self._controller_is_in()

    @property
    def is_closed(self) -> bool | None:
        """Return closed if estimated fully retracted."""
        if self._awning_close_unconfirmed:
            return None
        return self._estimated_position <= 0.5

    @property
    def current_cover_position(self) -> int | None:
        """Return estimated cover position."""
        self._update_estimated_position()
        if self._awning_close_unconfirmed:
            return None
        return round(self._estimated_position)

    @property
    def device_info(self) -> dict[str, Any]:
        """Return device information."""
        return {
            "identifiers": {(DOMAIN, self.coordinator.address)},
            "connections": {(CONNECTION_BLUETOOTH, self.coordinator.address)},
            "name": "Precision Plex",
            "manufacturer": "Precision Circuits",
            "model": "Precision Plex Wireless TP Monitor",
        }

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return diagnostic attributes."""
        self._update_estimated_position()
        attrs = {
            "telemetry_source": self.coordinator.telemetry_source_for(
                self._plex_description.out_state_key
            ),
            "command_mode": "press_and_hold_stream",
            "full_travel_mode": "can_drive" if self._can_full_enabled() else "timed_or_awning",
            "can_full_pending":getattr(self,"_can_pending",False),
            "last_full_travel":getattr(self,"_last_full_travel",None),
            "active_ha_direction": self._active_direction,
            "tracked_motion_direction": self._motion_direction,
            "estimated_position": round(self._estimated_position, 1),
            "position_source": self._position_source,
            "open_full_seconds": self._out_full_seconds(),
            "close_full_seconds": self._in_full_seconds(),
            "hold_interval_seconds": HOLD_INTERVAL_SECONDS,
            "jog_seconds": self._jog_seconds(),
            "native_cover_entity": False,
            "legacy_cover_entity": True,
            "replacement_entity": f"{self._plex_description.name}",
            "legacy_jog_buttons_available": True,
            "legacy_calibration_buttons_available": True,
        }
        if self._is_awning():
            attrs.update(
                {
                    "awning_close_unconfirmed": self._awning_close_unconfirmed,
                    "awning_smart_available": self._smart_awning_available(),
                    "awning_control_method": (
                        "Smart Current Sense" if self._smart_awning_available() else "Timed"
                    ),
                }
            )
        else:
            attrs["slide_control_method"] = "Timed"
            for name, direction in (("open", "extend"), ("close", "retract")):
                attrs[name + "_timing_source"] = (
                    "learned" if self._learned_seconds(direction) else "configured"
                )
            attrs["open_padding_seconds"] = self._padding_seconds("open")
            attrs["close_padding_seconds"] = self._padding_seconds("close")
        return attrs

    async def async_open_cover(self, **kwargs: Any) -> None:
        """Extend/open until stopped or safety limit expires."""
        if self._is_awning() and self._smart_awning_available():
            await self._async_start_smart_awning_open()
            return

        remaining_seconds = self._remaining_open_seconds()
        if remaining_seconds <= 0:
            self._estimated_position = 100.0
            self._publish_position()
            return

        await self._async_start_hold(
            direction="out",
            release_payload=self._plex_description.out_release_payload,
            hold_payload=self._plex_description.out_hold_payload,
            max_duration_seconds=self._hold_duration(remaining_seconds, "open"),
            target_endpoint=100.0,
        )

    async def async_close_cover(self, **kwargs: Any) -> None:
        """Retract/close until stopped or safety limit expires."""
        if self._is_awning() and self._smart_awning_available():
            await self._async_start_smart_awning_close()
            return

        remaining_seconds = self._remaining_close_seconds()
        if remaining_seconds <= 0:
            self._estimated_position = 0.0
            self._publish_position()
            return

        await self._async_start_hold(
            direction="in",
            release_payload=self._plex_description.in_release_payload,
            hold_payload=self._plex_description.in_hold_payload,
            max_duration_seconds=self._hold_duration(remaining_seconds, "close"),
            target_endpoint=0.0,
        )

    async def async_set_cover_position(self, **kwargs: Any) -> None:
        """Move cover toward a requested estimated position."""
        target = kwargs.get("position")
        if target is None:
            return

        target_position = float(max(0, min(100, target)))
        self._update_estimated_position()

        # Some Home Assistant UI surfaces and HomeKit bridges send full open/close
        # requests as SET_POSITION 100/0 instead of native open_cover/close_cover.
        # Route those full-travel awning requests through the same smart current-
        # sense handlers so the Carefree-style flip and retract-seat detection are
        # used consistently everywhere.  Intermediate positions intentionally keep
        # the existing time-based behavior because current sensing only identifies
        # the physical endpoints, not an arbitrary percentage along the travel.
        if self._is_awning() and self._smart_awning_available():
            if target_position >= 99.0:
                await self._async_start_smart_awning_open()
                return
            if target_position <= 1.0:
                await self._async_start_smart_awning_close()
                return

        if not self._is_awning():
            if target_position == 100:
                return await self.async_open_cover()
            if target_position == 0:
                return await self.async_close_cover()

        delta = target_position - self._estimated_position

        if abs(delta) < 1.0:
            self._estimated_position = target_position
            self._publish_position()
            return

        if delta > 0:
            seconds = (delta / 100.0) * self._out_full_seconds()
            await self._async_start_hold(
                direction="out",
                release_payload=self._plex_description.out_release_payload,
                hold_payload=self._plex_description.out_hold_payload,
                max_duration_seconds=seconds,
                target_endpoint=target_position if not self._is_awning() else (100.0 if target_position >= 99.0 else None),
            )
        else:
            seconds = (abs(delta) / 100.0) * self._in_full_seconds()
            await self._async_start_hold(
                direction="in",
                release_payload=self._plex_description.in_release_payload,
                hold_payload=self._plex_description.in_hold_payload,
                max_duration_seconds=seconds,
                target_endpoint=target_position if not self._is_awning() else (0.0 if target_position <= 1.0 else None),
            )


    async def async_jog(self, direction: str) -> None:
        """Manually jog the cover for the configured duration, ignoring estimated limits."""
        duration = self._jog_seconds()
        if direction == "out":
            await self._async_start_hold(
                direction="out",
                release_payload=self._plex_description.out_release_payload,
                hold_payload=self._plex_description.out_hold_payload,
                max_duration_seconds=duration,
            )
        elif direction == "in":
            await self._async_start_hold(
                direction="in",
                release_payload=self._plex_description.in_release_payload,
                hold_payload=self._plex_description.in_hold_payload,
                max_duration_seconds=duration,
            )
        else:
            raise ValueError(f"Unsupported Precision Plex jog direction: {direction}")

    async def async_reset_estimated_position(self, position: float) -> None:
        """Reset the timed position estimate."""
        async with self._command_lock:
            await self._async_stop_hold_task()
            self._motion_direction = None
            self._motion_started_at = None
            self._last_position_update_at = None
            self._active_direction = None
            target_position = max(0.0, min(100.0, float(position)))
            self._estimated_position = target_position
            self._awning_close_unconfirmed = False
            self._position_source = "time"
            self._publish_position()

    async def async_stop_cover(self, **kwargs: Any) -> None:
        """Stop cover movement."""
        async with self._command_lock:
            self._update_estimated_position()

            controller_idle = not self._controller_is_out() and not self._controller_is_in()
            no_ha_stream = self._hold_task is None or self._hold_task.done()

            # If the cover is already idle and HA has no active hold stream,
            # do not send BLE release packets. This avoids waking/reconnecting
            # the BLE command path just because the user presses Stop after the
            # cover has already stopped.
            if controller_idle and no_ha_stream:
                self._set_provisional_motion(None)
                self._motion_direction = None
                self._motion_started_at = None
                self._last_position_update_at = None
                self._active_direction = None
                self._publish_position()
                return

            await self._async_stop_hold_task()
            self._set_provisional_motion(None)

            # Send both releases for safety. These are best-effort so a stale
            # BlueZ/Bleak connection cannot make the entity unavailable from
            # an exception in the websocket service call.
            # The active LIN-capable stream releases through its own transport.
            releases = (
                (self._plex_description.out_release_payload, self._plex_description.out_state_key),
                (self._plex_description.in_release_payload, self._plex_description.in_state_key),
            ) if self._lin_motion_key() is None or no_ha_stream else ()
            for payload, feedback_key in releases:
                try:
                    await self.coordinator.async_write_command(payload, feedback_key=feedback_key)
                except Exception as err:
                    _LOGGER.warning(
                        "Precision Plex %s stop release failed safely: %r",
                        self._plex_description.key,
                        err,
                    )

            self._motion_direction = None
            self._motion_started_at = None
            self._last_position_update_at = None
            self._active_direction = None
            self._publish_position()


    async def _async_start_smart_awning_open(self) -> None:
        """Start smart awning extend with current-sensed arm lock and fabric flip."""
        async with self._command_lock:
            _LOGGER.info(
                "Precision Plex smart awning open requested; current=%.2fA position=%.1f%%",
                self._read_awning_current() or 0.0,
                self._estimated_position,
            )
            await self._async_stop_hold_task()

            self._update_estimated_position()
            self._start_tracking_motion("out")
            self._set_provisional_motion("out")

            self._stop_event = asyncio.Event()
            self._active_direction = "out"
            self._hold_task = asyncio.create_task(
                self._async_smart_awning_open_runner(self._stop_event)
            )
            self._publish_position()

    async def _async_start_smart_awning_close(self) -> None:
        """Start smart awning retract with current-sensed seat confirmation."""
        async with self._command_lock:
            _LOGGER.info(
                "Precision Plex smart awning close requested; current=%.2fA position=%.1f%%",
                self._read_awning_current() or 0.0,
                self._estimated_position,
            )
            await self._async_stop_hold_task()

            self._update_estimated_position()
            self._start_tracking_motion("in")
            self._set_provisional_motion("in")

            self._stop_event = asyncio.Event()
            self._active_direction = "in"
            self._hold_task = asyncio.create_task(
                self._async_smart_awning_close_runner(self._stop_event)
            )
            self._publish_position()

    async def _async_smart_awning_open_runner(self, stop_event: asyncio.Event) -> None:
        """Run smart awning open sequence.

        Sequence:
        extend -> detect arm-lock current -> overrun briefly -> stop ->
        retract briefly to tighten fabric -> stop.
        """
        detected_arm_lock = False
        stream_task: asyncio.Task | None = None
        extend_stop_event = asyncio.Event()
        try:
            max_duration = self._out_full_seconds() + AWNING_SMART_EXTRA_TIMEOUT_SECONDS
            stream_task = asyncio.create_task(
                self.coordinator.async_write_hold_stream(
                    release_payload=self._plex_description.out_release_payload,
                    hold_payload=self._plex_description.out_hold_payload,
                    stop_event=extend_stop_event,
                    interval_seconds=HOLD_INTERVAL_SECONDS,
                    max_duration_seconds=max_duration,
                    lin_direction="out",
                    feedback_key=self._plex_description.out_state_key,
                )
            )

            ignore_seconds = self._runtime_setting("awning_current_ignore_seconds", 2.0)
            threshold = self._runtime_setting("awning_arm_lock_threshold", 6.0)
            confirm_seconds = self._runtime_setting("awning_current_confirm_milliseconds", 300.0) / 1000.0
            overrun_seconds = self._runtime_setting("awning_extend_overrun_milliseconds", 100.0) / 1000.0
            flip_seconds = self._runtime_setting("awning_fabric_tighten_milliseconds", 4000.0) / 1000.0

            _LOGGER.info(
                "Precision Plex smart awning open runner started; threshold=%.2fA ignore=%.2fs confirm=%.2fs safety_max=%.2fs overrun=%.2fs flip=%.2fs current=%.2fA",
                threshold,
                ignore_seconds,
                confirm_seconds,
                max_duration,
                overrun_seconds,
                flip_seconds,
                self._read_awning_current() or 0.0,
            )

            detected_arm_lock = await self._async_wait_for_awning_current_above(
                threshold=threshold,
                confirm_seconds=confirm_seconds,
                ignore_seconds=ignore_seconds,
                stop_event=stop_event,
                max_wait_seconds=max_duration,
            )

            if detected_arm_lock and not stop_event.is_set():
                _LOGGER.info(
                    "Precision Plex smart awning arm lock detected at %.2fA; overrun %.2fs then flip %.2fs",
                    self._read_awning_current() or 0.0,
                    overrun_seconds,
                    flip_seconds,
                )
                if overrun_seconds > 0:
                    _LOGGER.info("Precision Plex smart awning open overrun started for %.2fs", overrun_seconds)
                    try:
                        await asyncio.wait_for(stop_event.wait(), timeout=overrun_seconds)
                    except asyncio.TimeoutError:
                        pass
                    _LOGGER.info("Precision Plex smart awning open overrun complete; stopping extend stream")


            extend_stop_event.set()

            result = await stream_task
            if result.end is MotionEnd.CANCELED:
                return
            _LOGGER.info("Precision Plex smart awning extend stream stopped; detected_arm_lock=%s current=%.2fA", detected_arm_lock, self._read_awning_current() or 0.0)

            # Send one explicit extend release after the hold stream exits. This
            # mirrors the manual Stop behavior and makes sure the Precision Plex
            # controller is not left latched before the fabric-tighten retract.
            if result.transport == "bluetooth":
                try:
                    await self.coordinator.async_write_command(
                        self._plex_description.out_release_payload,
                        feedback_key=self._plex_description.out_state_key,
                    )
                except Exception as err:
                    _LOGGER.debug("Precision Plex smart awning open extra extend release failed safely: %r", err)

            if detected_arm_lock and flip_seconds > 0 and not stop_event.is_set():
                _LOGGER.info("Precision Plex smart awning Carefree flip started for %.2fs", flip_seconds)
                self._active_direction = "in"
                self._start_tracking_motion("in")
                self._set_provisional_motion("in")
                flip = await self.coordinator.async_write_hold_stream(
                    release_payload=self._plex_description.in_release_payload,
                    hold_payload=self._plex_description.in_hold_payload,
                    stop_event=stop_event,
                    interval_seconds=HOLD_INTERVAL_SECONDS,
                    max_duration_seconds=flip_seconds,
                    lin_direction="in",
                    feedback_key=self._plex_description.in_state_key,
                )
                if flip.end is not MotionEnd.DURATION_COMPLETE:
                    return
                _LOGGER.info("Precision Plex smart awning Carefree flip complete; current=%.2fA", self._read_awning_current() or 0.0)

            if detected_arm_lock and not stop_event.is_set():
                self._estimated_position = 100.0
                self._position_source = "current_sense"
                self._awning_close_unconfirmed = False
                self._synthetic_endpoint_hold = 100.0
                _LOGGER.info("Precision Plex smart awning open complete; position forced to 100%%")
            else:
                _LOGGER.warning("Precision Plex smart awning open ended without arm-lock detection; current=%.2fA", self._read_awning_current() or 0.0)
        except Exception as err:
            _LOGGER.warning(
                "Precision Plex smart awning open ended safely after error: %r",
                err,
            )
        finally:
            extend_stop_event.set()
            if stream_task is not None and not stream_task.done():
                stream_task.cancel()
                try:
                    await stream_task
                except asyncio.CancelledError:
                    pass
                except Exception as err:
                    _LOGGER.debug("Precision Plex smart awning stream cleanup failed safely: %r", err)

            self._motion_direction = None
            self._set_provisional_motion(None)
            self._motion_started_at = None
            self._last_position_update_at = None
            self._active_direction = None
            self._hold_task = None
            self._stop_event = None
            self._publish_position()

    async def _async_smart_awning_close_runner(self, stop_event: asyncio.Event) -> None:
        """Run smart awning close sequence using high-current seat detection.

        The Solera/Precision Plex retract path does not reliably drop current to
        zero while the retract command is still being streamed.  In testing, the
        ESPHome Retract End Event stayed ON until the user released the button.
        Therefore the reliable closed signal is the sustained high-current seat
        event, not drop-to-zero.
        """
        stream_task: asyncio.Task | None = None
        detected_retract_seat = False
        try:
            # In smart mode this is only a safety guardrail.  Normal stopping is
            # driven by current, not by the old timed close estimate.
            max_duration = max(self._in_full_seconds() + AWNING_SMART_EXTRA_TIMEOUT_SECONDS, 60.0)
            stream_task = asyncio.create_task(
                self.coordinator.async_write_hold_stream(
                    release_payload=self._plex_description.in_release_payload,
                    hold_payload=self._plex_description.in_hold_payload,
                    stop_event=stop_event,
                    interval_seconds=HOLD_INTERVAL_SECONDS,
                    max_duration_seconds=max_duration,
                    lin_direction="in",
                    feedback_key=self._plex_description.in_state_key,
                )
            )

            ignore_seconds = self._runtime_setting("awning_current_ignore_seconds", 2.0)
            threshold = self._runtime_setting("awning_retract_end_threshold", 11.0)
            confirm_seconds = self._runtime_setting("awning_current_confirm_milliseconds", 300.0) / 1000.0
            start_time = time.monotonic()
            above_since: float | None = None
            _LOGGER.info(
                "Precision Plex smart awning close runner started; threshold=%.2fA ignore=%.2fs confirm=%.2fs max=%.2fs current=%.2fA",
                threshold,
                ignore_seconds,
                confirm_seconds,
                max_duration,
                self._read_awning_current() or 0.0,
            )

            while not stop_event.is_set():
                elapsed = time.monotonic() - start_time
                if elapsed >= max_duration:
                    confirmed_at = self._awning_retract_confirmed_at
                    if confirmed_at is None or confirmed_at < start_time:
                        self._awning_close_unconfirmed = True
                        self._position_source = "current_sense_timeout"
                        _LOGGER.warning(
                            "Precision Plex smart awning close timed out without retract seat confirmation"
                        )
                    break

                current = self._read_awning_current()
                if current is not None and elapsed >= ignore_seconds:
                    if current >= threshold:
                        if above_since is None:
                            above_since = time.monotonic()
                        elif (time.monotonic() - above_since) >= confirm_seconds:
                            detected_retract_seat = True
                            _LOGGER.info(
                                "Precision Plex smart awning close detected retract seat at %.2fA",
                                current,
                            )
                            break
                    else:
                        above_since = None

                try:
                    await asyncio.wait_for(stop_event.wait(), timeout=0.1)
                except asyncio.TimeoutError:
                    pass

            stop_event.set()

            result = await stream_task
            if result.end is MotionEnd.CANCELED:
                return

            # Always send one additional release after the stream exits.  This is
            # intentionally redundant and mirrors the manual Stop action that
            # clears the Precision Plex active/moving bit if the stream exit
            # release was missed or the controller stayed latched.
            if result.transport == "bluetooth":
                try:
                    await self.coordinator.async_write_command(
                        self._plex_description.in_release_payload,
                        feedback_key=self._plex_description.in_state_key,
                    )
                except Exception as err:
                    _LOGGER.debug("Precision Plex smart awning close extra release failed safely: %r", err)

            if detected_retract_seat:
                self._estimated_position = 0.0
                self._position_source = "current_sense"
                self._awning_close_unconfirmed = False
        except Exception as err:
            _LOGGER.warning(
                "Precision Plex smart awning close ended safely after error: %r",
                err,
            )
        finally:
            if stream_task is not None and not stream_task.done():
                stream_task.cancel()
                try:
                    await stream_task
                except asyncio.CancelledError:
                    pass
                except Exception as err:
                    _LOGGER.debug("Precision Plex smart awning close stream cleanup failed safely: %r", err)

            self._motion_direction = None
            self._set_provisional_motion(None)
            self._motion_started_at = None
            self._last_position_update_at = None
            self._active_direction = None
            self._hold_task = None
            self._stop_event = None
            self._publish_position()

    async def _async_wait_for_awning_current_above(
        self,
        threshold: float,
        confirm_seconds: float,
        ignore_seconds: float,
        stop_event: asyncio.Event,
        max_wait_seconds: float,
    ) -> bool:
        """Wait for awning arm-lock current.

        The ACS758 arm-lock signature can be very short.  Polling the current
        sensor is not always enough because Home Assistant may publish a brief
        current spike or ESPHome extend-event pulse between polling intervals.
        Listen for state_changed events too, and latch the first qualifying
        sample/event after the ignore window.
        """
        start_time = time.monotonic()
        latched = asyncio.Event()
        current_state = self._find_awning_current_state()
        current_entity_id = current_state.entity_id if current_state is not None else None
        _LOGGER.info(
            "Precision Plex smart awning waiting for arm-lock current; threshold=%.2fA ignore=%.2fs confirm=%.2fs current_entity=%s current=%.2fA",
            threshold,
            ignore_seconds,
            confirm_seconds,
            current_entity_id,
            self._read_awning_current() or 0.0,
        )

        @callback
        def _state_changed(event) -> None:
            if latched.is_set() or stop_event.is_set():
                return
            if (time.monotonic() - start_time) < ignore_seconds:
                return

            entity_id = str(event.data.get("entity_id", ""))
            new_state = event.data.get("new_state")
            if new_state is None:
                return

            # ESPHome template binary sensor: this is the cleanest arm-lock
            # pulse when it is available.  It may be too brief for polling, so
            # latch it from the event bus.
            if entity_id.endswith("_awning_extend_event") and new_state.state == "on":
                _LOGGER.info("Precision Plex smart awning latched extend event from %s", entity_id)
                latched.set()
                return

            # Also latch directly from the raw current sensor update.  This
            # protects us if the binary event is renamed/disabled but current
            # still crosses the configured threshold.
            if (
                entity_id == current_entity_id
                or entity_id.endswith("_awning_motor_current")
                or entity_id.endswith(".awning_motor_current")
            ):
                try:
                    current = float(new_state.state)
                except (TypeError, ValueError):
                    return
                if current >= threshold:
                    _LOGGER.info(
                        "Precision Plex smart awning latched current %.2fA from %s",
                        current,
                        entity_id,
                    )
                    latched.set()

        unsubscribe = self.hass.bus.async_listen("state_changed", _state_changed)
        try:
            while not stop_event.is_set():
                elapsed = time.monotonic() - start_time
                if elapsed >= max_wait_seconds:
                    return False

                if latched.is_set():
                    return True

                current = self._read_awning_current()
                if elapsed >= ignore_seconds and current is not None and current >= threshold:
                    _LOGGER.info("Precision Plex smart awning latched polled current %.2fA", current)
                    return True

                try:
                    await asyncio.wait_for(stop_event.wait(), timeout=0.05)
                except asyncio.TimeoutError:
                    pass

            return False
        finally:
            unsubscribe()


    async def _async_start_hold(
        self,
        direction: str,
        release_payload: bytes,
        hold_payload: bytes,
        max_duration_seconds: float,
        target_endpoint: float | None = None,
    ) -> None:
        """Start app-like hold stream for a direction."""
        async with self._command_lock:
            await self._async_stop_hold_task()

            self._update_estimated_position()
            self._start_tracking_motion(direction)
            self._set_provisional_motion(direction)

            self._stop_event = asyncio.Event()
            self._active_direction = direction
            self._hold_task = asyncio.create_task(
                self._async_hold_runner(
                    direction=direction,
                    release_payload=release_payload,
                    hold_payload=hold_payload,
                    stop_event=self._stop_event,
                    max_duration_seconds=max_duration_seconds,
                    target_endpoint=target_endpoint,
                )
            )
            self._publish_position()

    async def _async_hold_runner(
        self,
        direction: str,
        release_payload: bytes,
        hold_payload: bytes,
        stop_event: asyncio.Event,
        max_duration_seconds: float,
        target_endpoint: float | None,
    ) -> None:
        """Run hold stream and clean up when complete."""
        completed = False
        try:
            lin_motion_key = self._lin_motion_key()
            can_full = self._can_full_enabled() and target_endpoint in (0, 100)
            self._can_pending = can_full
            if can_full:
                self._last_full_travel = "Pending"
            result = await self.coordinator.async_write_hold_stream(
                **({"can_full": True} if can_full else {}),
                release_payload=release_payload,
                hold_payload=hold_payload,
                stop_event=stop_event,
                interval_seconds=HOLD_INTERVAL_SECONDS,
                max_duration_seconds=max_duration_seconds,
                lin_direction=direction if lin_motion_key else None,
                lin_motion_key=lin_motion_key or "awning",
                feedback_key=(
                    self._plex_description.out_state_key
                    if direction == "out"
                    else self._plex_description.in_state_key
                ),
            )
            if can_full:
                self._last_full_travel = f"{result.transport} · {result.end.value}"
            completed = (
                result.end
                is (MotionEnd.CAN_ENDPOINT if can_full else MotionEnd.DURATION_COMPLETE)
                and not stop_event.is_set()
            )
        except Exception as err:
            if getattr(self, "_can_pending", False):
                self._last_full_travel = "Interrupted or refused"
            # Keep transport failures from leaking out of the background task.
            _LOGGER.warning(
                "Precision Plex %s hold task failed: %r",
                self._plex_description.key,
                err,
            )
        finally:
            self._update_estimated_position()
            if getattr(self, "_can_pending", False):
                self._can_pending = False
                if completed:
                    self._position_source = "can_inferred"
                elif direction == "out":
                    self._estimated_position = min(self._estimated_position, 99)
                else:
                    self._estimated_position = max(self._estimated_position, 1)
            # Acknowledgement and release latency must not inflate timed targets.
            if completed and target_endpoint is not None:
                self._estimated_position = target_endpoint

            self._motion_direction = None
            self._set_provisional_motion(None)
            self._motion_started_at = None
            self._last_position_update_at = None
            self._active_direction = None
            self._hold_task = None
            self._stop_event = None
            self._publish_position()

    async def _async_stop_hold_task(self) -> None:
        """Signal any active hold stream to stop without letting it wedge HA."""
        task = self._hold_task
        event = self._stop_event

        if event is not None:
            event.set()

        if task is not None and not task.done():
            try:
                await asyncio.wait_for(task, timeout=2.0)
            except asyncio.TimeoutError:
                _LOGGER.warning(
                    "Precision Plex %s hold task did not stop promptly; cancelling",
                    self._plex_description.key,
                )
                task.cancel()
                try:
                    await task
                except asyncio.CancelledError:
                    pass
                except Exception as err:
                    _LOGGER.warning(
                        "Precision Plex %s cancelled hold task ended safely: %r",
                        self._plex_description.key,
                        err,
                    )
            except Exception as err:
                _LOGGER.warning(
                    "Precision Plex %s hold task ended safely during stop: %r",
                    self._plex_description.key,
                    err,
                )

        self._hold_task = None
        self._stop_event = None
        self._active_direction = None

    def _controller_is_out(self) -> bool:
        """Return whether controller reports cover moving out."""
        desc = STATE_BITS[self._plex_description.out_state_key]
        return bool(
            self.coordinator.is_bit_on(
                desc["bit"],
                desc.get("word_index", 0),
            )
        )


    def _set_provisional_motion(self, direction: str | None) -> None:
        """Expose an HA command immediately while slow PID32 catches up."""
        self.coordinator.set_provisional_states(
            {
                self._plex_description.out_state_key: direction == "out",
                self._plex_description.in_state_key: direction == "in",
            }
        )


    def _controller_is_in(self) -> bool:
        """Return whether controller reports cover moving in."""
        desc = STATE_BITS[self._plex_description.in_state_key]
        return bool(
            self.coordinator.is_bit_on(
                desc["bit"],
                desc.get("word_index", 0),
            )
        )


    def _sync_motion_from_state(self) -> None:
        """Track position from live state bits, including wall-panel movement."""
        controller_direction: str | None = None
        if self._controller_is_out():
            controller_direction = "out"
        elif self._controller_is_in():
            controller_direction = "in"

        if self._synthetic_endpoint_hold is not None:
            self._estimated_position = self._synthetic_endpoint_hold
            self._position_source = "current_sense"
            self._motion_direction = None
            self._motion_started_at = None
            self._last_position_update_at = None

            # The effective motion state includes our provisional command
            # overlay, which is cleared as soon as the Fabric Tighten stream
            # ends.  PID32/02BB can still report retract for several seconds.
            # Release the synthetic endpoint only after authoritative controller
            # telemetry confirms both directions idle.
            out_desc = STATE_BITS[self._plex_description.out_state_key]
            in_desc = STATE_BITS[self._plex_description.in_state_key]
            confirmed_out = self.coordinator.confirmed_bit_on(
                out_desc["bit"], out_desc.get("word_index", 0)
            )
            confirmed_in = self.coordinator.confirmed_bit_on(
                in_desc["bit"], in_desc.get("word_index", 0)
            )
            if confirmed_out is False and confirmed_in is False:
                _LOGGER.info(
                    "Precision Plex awning synthetic %.0f%% endpoint confirmed after authoritative idle telemetry",
                    self._synthetic_endpoint_hold,
                )
                self._synthetic_endpoint_hold = None
            return

        if not self._startup_motion_ready:
            if controller_direction is None and self.available:
                self._startup_motion_ready = True
                _LOGGER.debug(
                    "Precision Plex cover startup motion guard armed after idle telemetry"
                )
            elif controller_direction is not None:
                _LOGGER.debug(
                    "Precision Plex cover ignored startup %s motion bit until idle telemetry",
                    controller_direction,
                )
            return

        if controller_direction == self._motion_direction:
            self._update_estimated_position()
            return

        # Direction changed or motion stopped.
        self._update_estimated_position()

        if controller_direction is None:
            self._motion_direction = None
            self._motion_started_at = None
            self._last_position_update_at = None
            self._clamp_position()
            return

        self._start_tracking_motion(controller_direction)

    def _start_tracking_motion(self, direction: str) -> None:
        """Begin position tracking for a movement direction."""
        now = time.monotonic()
        self._synthetic_endpoint_hold = None
        self._startup_motion_ready = True
        self._motion_direction = direction
        self._motion_started_at = now
        self._last_position_update_at = now

    def _update_estimated_position(self) -> None:
        """Integrate command time using the directional travel setting."""
        now = time.monotonic()

        if self._motion_direction is None:
            return

        if self._last_position_update_at is None:
            return

        elapsed = max(0.0, now - self._last_position_update_at)
        self._last_position_update_at = now

        if elapsed <= 0:
            return

        self._position_source = "time"
        if self._motion_direction == "out":
            self._estimated_position += (elapsed / self._out_full_seconds()) * 100.0
        elif self._motion_direction == "in":
            self._estimated_position -= (elapsed / self._in_full_seconds()) * 100.0

        self._clamp_position()
        if getattr(self, "_can_pending", False):
            if self._motion_direction == "out":
                self._estimated_position = min(99, self._estimated_position)
            else:
                self._estimated_position = max(1, self._estimated_position)

    def _can_full_enabled(self):
        return (
            self._lin_motion_key() in ("sofa_slide", "bedroom_slide", "wardrobe_slide")
            and getattr(
                getattr(self.coordinator, "lin", None), "can_full_installation", False
            )
            is True
        )

    def _lin_motion_key(self) -> str | None:
        """Return the bridge motion key for a LIN-capable cover."""
        return {
            "awning": "awning",
            "bed_slide": "bedroom_slide",
            "sofa_slide": "sofa_slide",
            "wardrobe_slide": "wardrobe_slide",
        }.get(self._plex_description.key)

    def _is_awning(self) -> bool:
        """Return whether this cover is the patio awning."""
        return self._plex_description.key == "awning"

    def _runtime_setting(self, key: str, default: float) -> float:
        """Return a numeric runtime setting."""
        try:
            return float(getattr(self.coordinator, "runtime_settings", {}).get(key, default))
        except (TypeError, ValueError):
            return float(default)

    def _smart_awning_available(self) -> bool:
        """Return whether the awning current telemetry sensor is available."""
        return self._read_awning_current() is not None

    def _read_awning_current(self) -> float | None:
        """Read absolute awning current from ESPHome if present."""
        state = self._find_awning_current_state()
        if state is None:
            return None
        try:
            value = abs(float(state.state))
        except (TypeError, ValueError):
            return None
        return value

    def _read_awning_motor_running(self) -> bool | None:
        """Read ESPHome awning motor-running binary sensor if present."""
        if self.hass is None:
            return None

        invalid_states = ("unknown", "unavailable")
        candidates = (
            "binary_sensor.lippert_awning_telemetry_awning_motor_running",
            "binary_sensor.awning_motor_running",
        )
        for entity_id in candidates:
            state = self.hass.states.get(entity_id)
            if state is not None and state.state not in invalid_states:
                return state.state == "on"

        for state in self.hass.states.async_all():
            if state.state in invalid_states:
                continue
            entity_id = state.entity_id.lower()
            friendly = str(state.attributes.get("friendly_name", "")).lower()
            if (
                entity_id.endswith("_awning_motor_running")
                or friendly == "awning motor running"
                or friendly.endswith(" awning motor running")
            ):
                return state.state == "on"

        return None

    def _find_awning_current_state(self) -> State | None:
        """Find the ESPHome awning motor current sensor."""
        if self.hass is None:
            return None

        invalid_states = ("unknown", "unavailable")

        candidates = (
            "sensor.lippert_awning_telemetry_awning_motor_current",
            "sensor.awning_motor_current",
        )
        for entity_id in candidates:
            state = self.hass.states.get(entity_id)
            if state is not None and state.state not in invalid_states:
                return state

        for state in self.hass.states.async_all():
            if state.state in invalid_states:
                continue
            entity_id = state.entity_id.lower()
            friendly = str(state.attributes.get("friendly_name", "")).lower()
            if (
                entity_id.endswith("_awning_motor_current")
                or friendly == "awning motor current"
                or friendly.endswith(" awning motor current")
            ):
                return state

        return None


    def _learned_seconds(self, direction: str) -> float | None:
        """Require three consistent accepted full trips in this direction."""
        key = self._lin_motion_key()
        hass = getattr(self, "hass", None)
        if not hass or not key or self._is_awning():
            return None
        slide = key.removesuffix("_slide")
        obs = hass.states.get(f"sensor.precision_plex_{slide}_travel_observer")
        if not obs or obs.state in ("unknown", "unavailable", "Waiting for CAN"):
            return None
        if obs.attributes.get("source") != f"sensor.precision_plex_lin_receiver_{slide}_can_travel":
            return None
        runs = obs.attributes.get(direction + "_runs")
        if not isinstance(runs, (list, tuple)) or len(runs) < 3:
            return None
        recent = runs[-3:]
        value = obs.attributes.get(direction)
        if not all(
            type(x) in (int, float) and 1 <= x <= 60 for x in [*recent, value]
        ):
            return None
        center = median(recent)
        if any(abs(x - center) > 0.10 * center for x in [*recent, value]):
            return None
        return float(value)

    def _out_full_seconds(self) -> float:
        return self._learned_seconds("extend") or self._configured_out_seconds()

    def _in_full_seconds(self) -> float:
        return self._learned_seconds("retract") or self._configured_in_seconds()

    def _configured_out_seconds(self) -> float:
        """Return current configured full open/extend travel time."""
        return float(
            getattr(self.coordinator, "runtime_settings", {}).get(
                self._plex_description.out_seconds_setting_key,
                self._plex_description.out_full_seconds,
            )
        )

    def _configured_in_seconds(self) -> float:
        """Return current configured full close/retract travel time."""
        return float(
            getattr(self.coordinator, "runtime_settings", {}).get(
                self._plex_description.in_seconds_setting_key,
                self._plex_description.in_full_seconds,
            )
        )

    def _jog_seconds(self) -> float:
        """Return current configured jog duration."""
        return float(
            getattr(self.coordinator, "runtime_settings", {}).get(
                self._plex_description.jog_seconds_setting_key,
                2.0 if self._plex_description.key == "awning" else 5.0,
            )
        )

    def _hold_duration(self, remaining: float, direction: str) -> float:
        if self._is_awning():
            return remaining
        return min(90.0, remaining + self._padding_seconds(direction))

    def _padding_seconds(self, direction: str) -> float:
        """Extra hold time only for a requested slide endpoint."""
        if self._is_awning():
            return 0.0
        key = f"{self._plex_description.key}_{direction}_padding_seconds"
        return min(5.0, max(0.0, self._runtime_setting(key, 0.0)))

    def _remaining_open_seconds(self) -> float:
        """Return remaining estimated seconds to fully open."""
        self._update_estimated_position()
        return max(
            0.0,
            ((100.0 - self._estimated_position) / 100.0)
            * self._configured_out_seconds(),
        )

    def _remaining_close_seconds(self) -> float:
        """Return remaining estimated seconds to fully close."""
        self._update_estimated_position()
        return max(
            0.0,
            (self._estimated_position / 100.0)
            * self._configured_in_seconds(),
        )

    def _clamp_position(self) -> None:
        """Keep the estimate within the cover range."""
        self._estimated_position = max(0.0, min(100.0, self._estimated_position))


class PrecisionPlexCleanNativeCover(PrecisionPlexTimedCover):
    """Clean native cover entity exposed alongside the original legacy cover.

    The original cover unique IDs are intentionally preserved by
    PrecisionPlexTimedCover. This class creates new, cleanly named entities for
    Home Assistant dashboards and HomeKit without forcing a migration.
    """

    _attr_has_entity_name = True

    def __init__(
        self,
        coordinator: PrecisionPlexStateCoordinator,
        entry: ConfigEntry,
        description: PrecisionPlexCoverDescription,
    ) -> None:
        """Initialize the clean native cover."""
        super().__init__(coordinator, entry, description)
        self._attr_name = description.name
        self._attr_unique_id = f"{coordinator.address}_{description.key}_native_cover"
        self._attr_entity_registry_enabled_default = True
        self._attr_translation_key = None
        if description.key != "awning":
            # RV slides do not have a perfect Home Assistant device class.
            # Leaving them generic avoids the misleading window icon.
            self._attr_device_class = None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return diagnostic attributes."""
        attrs = super().extra_state_attributes
        attrs.update(
            {
                "native_cover_entity": True,
                "clean_homekit_entity": True,
                "legacy_cover_entity_preserved": True,
            }
        )
        return attrs
