"""Precision Plex read-only BLE state coordinator."""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime
from collections.abc import Awaitable, Callable
from contextlib import asynccontextmanager, suppress

from bleak import BleakError
from bleak_retry_connector import BleakClientWithServiceCache, establish_connection

from homeassistant.components import bluetooth
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_ADDRESS
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.event import async_call_later
from homeassistant.helpers.start import async_at_started
from homeassistant.util import dt as dt_util

from .const import (
    CONF_LIN_BRIDGE_ID,
    CONF_LIN_INJECTOR_ID,
    DOMAIN,
    PAIRING_CHARACTERISTIC_UUID,
    PAIRING_INIT_PAYLOAD,
    STATE_CHARACTERISTIC_UUID,
    BATTERY_CHARACTERISTIC_UUID,
    CONTROL_CHARACTERISTIC_UUID,
    COACH_BATTERY_NOTIFY_HANDLE,
    DEFAULT_PROFILE_ID,
    get_profile,
)
from .lin_transport import LIN_CONTROL_KEYS, SNAPSHOT_MAX_AGE_SECONDS, PrecisionPlexLinTelemetry
from .motion import MotionEnd, MotionResult
from .can_full import DriveGuard

_LOGGER = logging.getLogger(__name__)

CONNECT_TIMEOUT = 12.0
GATT_TIMEOUT = 8.0
RECONNECT_DELAY_SECONDS = 4.0
LIN_FEEDBACK_ALERT_DELAY_SECONDS = 6.0
GENERATOR_RUNTIME_MAX_PLAUSIBLE_TENTHS = 10000  # 1000.0 hours; protects against misdecoded 02AA frames
GENERATOR_RUNTIME_MAX_JUMP_TENTHS = 50  # 5.0 hours between accepted samples is implausible for live telemetry
COACH_VOLTAGE_MIN_TENTHS = 100
COACH_VOLTAGE_MAX_TENTHS = 158
COACH_VOLTAGE_MAX_UNCONFIRMED_JUMP_TENTHS = 10
STATE_FRAME_MIN_LEN = 4
STATE_FRAME_MAX_LEN = 20
PID32_COMMAND_CONFIRMATION_TIMEOUT_SECONDS = 45.0
LOCAL_TOGGLE_INTENT_MATCH_SECONDS = 5.0
BLUETOOTH_OUTPUT_MAX_AGE_SECONDS = 10.0
GENERATOR_COMMAND_FEEDBACK_TIMEOUT_SECONDS = 12.0

_MOTION_OPPOSITES = {
    "awning_out": "awning_in",
    "awning_in": "awning_out",
    "sofa_slide_out": "sofa_slide_in",
    "sofa_slide_in": "sofa_slide_out",
    "bed_slide_out": "bed_slide_in",
    "bed_slide_in": "bed_slide_out",
    "wardrobe_slide_out": "wardrobe_slide_in",
    "wardrobe_slide_in": "wardrobe_slide_out",
}
_LIN_ONLY_COMMAND_INTENT_KEYS = {"tank_heater"}

BLE_EXCEPTIONS = (
    BleakError,
    asyncio.TimeoutError,
    OSError,
    EOFError,
    AssertionError,
)


class PrecisionPlexStateCoordinator:
    """Maintain a read-only BLE subscription to Precision Plex state."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        """Initialize the coordinator."""
        self.hass = hass
        self.entry = entry
        self.address: str = entry.data[CONF_ADDRESS]
        self.profile_id: str = entry.options.get("coach_profile", DEFAULT_PROFILE_ID)
        self.profile = get_profile(self.profile_id)

        self.state_word: int | None = None
        self.state_words: list[int] = []
        self.raw_state: bytes | None = None
        self.raw_battery_state: bytes | None = None
        self.coach_voltage: float | None = None
        self.fresh_water_level: int | None = None
        self.raw_fresh_level: int | None = None
        self.grey_water_level: int | None = None
        self.raw_grey_level: int | None = None
        self.black_water_level: int | None = None
        self.raw_black_level: int | None = None
        self.lp_gas_level: int | None = None
        self.raw_lp_level: int | None = None
        self.raw_lp_byte: int | None = None
        self.last_rejected_lp_byte: int | None = None
        self.last_rejected_lp_reason: str | None = None
        self.pending_lp_gas_level: int | None = None
        self.pending_lp_confirmations: int = 0
        self.generator_running: bool | None = None
        self.generator_status: str | None = None
        self.generator_status_key: str | None = None
        self.generator_runtime_hours: float | None = None
        self.raw_generator_status: int | None = None
        self.raw_generator_status_word: int | None = None
        self.raw_generator_runtime_tenths: int | None = None
        self.ignored_generator_runtime_tenths: int | None = None
        self.ignored_generator_runtime_reason: str | None = None
        self.available = False

        # BLE/packet health diagnostics. These counters are intentionally kept
        # in the coordinator so diagnostics can distinguish real state changes
        # from rejected one-frame telemetry ghosts.
        self.rejected_02aa_count: int = 0
        self.rejected_02bb_count: int = 0
        self.last_rejected_packet_reason: str | None = None
        self.last_rejected_packet_source: str | None = None
        self.last_rejected_packet_hex: str | None = None
        self.last_rejected_packet_type: str | None = None
        self.last_rejected_packet_length: int | None = None
        self.last_rejected_packet_sender: str | None = None
        self.last_rejected_02aa_hex: str | None = None
        self.last_rejected_02aa_length: int | None = None
        self.last_rejected_02bb_hex: str | None = None
        self.last_rejected_02bb_length: int | None = None
        self.reject_reason_counts: dict[str, int] = {}
        self.packet_length_counts: dict[str, int] = {}
        self.packet_type_counts: dict[str, int] = {}
        self.rejected_packet_log: list[dict[str, object | None]] = []
        self.max_rejected_packet_log_entries: int = 100
        self.last_rejected_packet_changed_byte_indices: list[int] = []
        self.last_rejected_packet_changed_byte_count: int | None = None
        self.last_rejected_packet_changed_bytes: list[dict[str, object]] = []
        self.last_rejected_packet_seconds_since_last_good: float | None = None
        self.last_rejected_packet_seconds_since_connect: float | None = None
        self.rejected_packet_changed_byte_counts: dict[str, int] = {}
        self.rejected_packet_changed_value_counts: dict[str, int] = {}
        self.last_rejected_packet_variant: str | None = None
        self.rejected_packet_variant_counts: dict[str, int] = {}
        self.pending_02bb_words: list[int] | None = None
        self.pending_02bb_confirmations: int = 0
        self.suppressed_02bb_glitch_count: int = 0
        self.pending_coach_voltage_tenths: int | None = None
        self.pending_coach_voltage_confirmations: int = 0
        self.rejected_coach_voltage_tenths: int | None = None
        self.rejected_coach_voltage_reason: str | None = None
        self.ble_reconnect_count: int = 0
        self.ble_disconnect_count: int = 0
        self.received_02aa_count: int = 0
        self.received_02bb_count: int = 0
        self.last_valid_02aa_time: datetime | None = None
        self.last_valid_02bb_time: datetime | None = None
        self.last_valid_packet_time: datetime | None = None
        self.last_valid_packet_source: str | None = None
        self.last_ble_connect_time: datetime | None = None
        self.last_ble_disconnect_time: datetime | None = None
        self.hold_stream_recoveries: int = 0
        self.hold_stream_interruption_count: int = 0
        self.last_hold_stream_error: str | None = None

        self._client: BleakClientWithServiceCache | None = None
        self._command_client: BleakClientWithServiceCache | None = None
        self._task: asyncio.Task | None = None
        self._listeners: list[Callable[[], None]] = []
        self._stopped = False
        self._write_lock = asyncio.Lock()
        self._preferred_toggle_lock = asyncio.Lock()
        self.generator_command_lock = asyncio.Lock()
        self.lin_commands_expected = False
        self.lin_command_problems: dict[str, tuple[str, ...] | None] = {
            "bridge": None,
            "generator": None,
            "outputs": None,
        }
        self._lin_command_alert_unsubs: dict[str, Callable[[], None]] = {}
        self._lin_motion_lock = asyncio.Lock()
        self._active_command_streams = 0
        self._start_unsub: Callable[[], None] | None = None
        self._provisional_states: dict[str, bool] = {}
        self._provisional_expiry_unsubs: dict[str, Callable[[], None]] = {}
        self._local_toggle_intent_deadlines: dict[str, float] = {}
        self._generator_command_pending_status: str | None = None
        self._generator_command_confirmation_keys: set[str] = set()
        self._generator_command_baseline_key: str | None = None
        self._generator_command_expiry_unsub: Callable[[], None] | None = None
        self._last_lin_command_identity: tuple[str | None, int] | None = None
        self._last_lin_uptime_ms: int | None = None
        self._last_command_transport: dict[str, str] = {}
        self.lin = PrecisionPlexLinTelemetry(
            hass,
            self._handle_lin_update,
            selected_bridge_id=entry.options.get(CONF_LIN_BRIDGE_ID) or None,
            injector_id=entry.options.get(CONF_LIN_INJECTOR_ID) or None,
            allow_auto_binding=lambda: len(hass.config_entries.async_entries(DOMAIN)) == 1,
            on_heartbeat=self._handle_lin_heartbeat,
        )

    async def async_start(self) -> None:
        """Start the BLE connection task.

        During normal Home Assistant startup we defer until HA reaches the
        started/running state. When a config entry is added from the UI after
        HA is already running, async_at_started will not give us another
        startup event, so start the coordinator immediately.
        """
        self._stopped = False
        self.lin.start()

        hass_state = getattr(self.hass, "state", None)
        hass_is_running = bool(getattr(self.hass, "is_running", False))
        if hass_is_running or str(hass_state).lower().endswith("running"):
            _LOGGER.debug(
                "Precision Plex config entry added while Home Assistant is already running; starting BLE monitor immediately"
            )
            self._handle_homeassistant_started(self.hass)
            return

        self._start_unsub = async_at_started(
            self.hass,
            self._handle_homeassistant_started,
        )

    @callback
    def _handle_homeassistant_started(self, hass: HomeAssistant) -> None:
        """Start the BLE connection task after HA has started."""
        if self._stopped:
            return

        if self._task is None or self._task.done():
            # This BLE monitor is a long-running task for the lifetime of the
            # config entry.  It must be created as a background task; using
            # hass.async_create_task during bootstrap causes Home Assistant to
            # wait for the task to finish, which can leave startup stuck on
            # "Wrapping up startup" until bootstrap times out.
            task_name = f"precision_plex_connection_loop_{self.entry.entry_id}"
            if hasattr(self.hass, "async_create_background_task"):
                self._task = self.hass.async_create_background_task(
                    self._connection_loop(),
                    task_name,
                )
            else:
                self._task = asyncio.create_task(
                    self._connection_loop(),
                    name=task_name,
                )

    async def async_stop(self) -> None:
        """Stop coordinator, cancel the monitor task, and disconnect BLE cleanly."""
        self._stopped = True
        self.lin.stop()
        for cancel in self._lin_command_alert_unsubs.values():
            cancel()
        self._lin_command_alert_unsubs.clear()
        self.clear_all_provisional_states(notify=False)
        self.clear_generator_command_pending(notify=False)

        if self._start_unsub is not None:
            self._start_unsub()
            self._start_unsub = None

        task = self._task
        self._task = None

        if task is not None and not task.done():
            task.cancel()
            with suppress(asyncio.CancelledError):
                await task

        async with self._write_lock:
            with suppress(*BLE_EXCEPTIONS):
                await self._finish_ble_command()
            await self._async_disconnect()

        self.available = False
        self.coach_voltage = None
        self.fresh_water_level = None
        self.raw_fresh_level = None
        self.grey_water_level = None
        self.raw_grey_level = None
        self.black_water_level = None
        self.raw_black_level = None
        self.lp_gas_level = None
        self.raw_lp_level = None
        self.raw_lp_byte = None
        self.last_rejected_lp_byte = None
        self.last_rejected_lp_reason = None
        self.generator_running = None
        self.generator_status = None
        self.generator_status_key = None
        self.generator_runtime_hours = None
        self.raw_generator_status = None
        self.raw_generator_status_word = None
        self.raw_generator_runtime_tenths = None
        self.ignored_generator_runtime_tenths = None
        self.ignored_generator_runtime_reason = None
        self.raw_battery_state = None
        self.pending_02bb_words = None
        self.pending_02bb_confirmations = 0
        self.pending_coach_voltage_tenths = None
        self.pending_coach_voltage_confirmations = 0
        self.rejected_coach_voltage_tenths = None
        self.rejected_coach_voltage_reason = None
        self._notify_listeners()
        self._listeners.clear()

    @callback
    def async_add_listener(self, listener: Callable[[], None]) -> Callable[[], None]:
        """Add a listener that fires when state changes."""
        self._listeners.append(listener)

        @callback
        def remove_listener() -> None:
            if listener in self._listeners:
                self._listeners.remove(listener)

        return remove_listener

    @callback
    def _notify_listeners(self) -> None:
        """Notify subscribed HA entities."""
        for listener in list(self._listeners):
            listener()

    @callback
    def _handle_lin_update(self) -> None:
        """Marshal a LIN transport update onto Home Assistant's event loop."""
        snapshot = self.lin.snapshot
        intent = self.lin.command_intent
        bridge_id = self.lin.bridge_id

        try:
            running_loop = asyncio.get_running_loop()
        except RuntimeError:
            running_loop = None

        if running_loop is self.hass.loop:
            self._process_lin_update(snapshot, intent, bridge_id)
        elif not self.hass.loop.is_closed():
            self.hass.loop.call_soon_threadsafe(
                self._process_lin_update,
                snapshot,
                intent,
                bridge_id,
            )

    @callback
    def _process_lin_update(
        self,
        snapshot: dict[str, object],
        intent: dict[str, object] | None,
        bridge_id: str | None,
    ) -> None:
        """Apply one normalized bus command and publish it from the HA loop."""
        uptime = snapshot.get("uptime_ms")
        if isinstance(uptime, int):
            if self._last_lin_uptime_ms is not None and uptime < self._last_lin_uptime_ms:
                self._last_lin_command_identity = None
            self._last_lin_uptime_ms = uptime

        if intent is not None:
            identity = (bridge_id, intent["sequence"])
            if identity != self._last_lin_command_identity:
                self._last_lin_command_identity = identity
                self._apply_lin_command_intent(intent)
        self._refresh_lin_command_health(notify=False)
        self._notify_listeners()

    @callback
    def _handle_lin_heartbeat(self) -> None:
        """Check command availability even when telemetry values are unchanged."""
        self._refresh_lin_command_health()

    @callback
    def _apply_lin_command_intent(self, intent: dict[str, object]) -> None:
        """Overlay requested output state until PID32/02BB confirms it."""
        key = intent.get("key")
        action = intent.get("action")
        if not isinstance(key, str) or (
            key not in self.profile["state_bits"]
            and key not in _LIN_ONLY_COMMAND_INTENT_KEYS
        ):
            return

        if action == "toggle":
            local_deadline = self._local_toggle_intent_deadlines.pop(key, None)
            if (
                local_deadline is not None
                and self.hass.loop.time() <= local_deadline
            ):
                # The integration already published the desired state before
                # writing the command.  The fast LIN intent is the echo of
                # that same command, not a second toggle.
                return
            current = self._provisional_states.get(key)
            if current is None:
                description = self.profile["state_bits"].get(key)
                if description is None:
                    lin_value = self.lin.value(key)
                    current = lin_value if isinstance(lin_value, bool) else None
                else:
                    current = self.confirmed_bit_on(
                        description["bit"], description.get("word_index", 0)
                    )
            if current is None:
                return
            self.set_provisional_states({key: not current}, notify=False, force=True)
            return

        opposite = _MOTION_OPPOSITES.get(key)
        if opposite is None:
            return
        if action == "motion_start":
            self.set_provisional_states(
                {key: True, opposite: False}, notify=False, force=True
            )
        elif action == "motion_stop":
            self.set_provisional_states(
                {key: False, opposite: False}, notify=False, force=True
            )

    def is_bit_on(self, bit: int, word_index: int = 0) -> bool | None:
        """Return effective state, including an unconfirmed HA command."""
        key: str | None = None
        for key, description in self.profile["state_bits"].items():
            if description.get("word_index", 0) != word_index or description["bit"] != bit:
                continue
            break
        else:
            key = None

        confirmed = self.confirmed_bit_on(bit, word_index)
        if key is None:
            return confirmed

        provisional = self._provisional_states.get(key)
        if provisional is None:
            return confirmed

        # The next matching PID32/02BB value confirms the command.  Clear the
        # overlay but return the same value so entities do not bounce.
        if confirmed is provisional:
            self.clear_provisional_state(key, notify=False)
            return confirmed
        return provisional

    def confirmed_bit_on(self, bit: int, word_index: int = 0) -> bool | None:
        """Return transport-confirmed state without a provisional overlay."""
        for key, description in self.profile["state_bits"].items():
            if description.get("word_index", 0) != word_index or description["bit"] != bit:
                continue
            lin_value = self.lin.value(key)
            if isinstance(lin_value, bool):
                return lin_value
            break
        if not self.available or not self.state_words or word_index >= len(self.state_words):
            return None
        return bool(self.state_words[word_index] & bit)

    @callback
    def set_provisional_state(
        self,
        key: str,
        value: bool,
        timeout_seconds: float = PID32_COMMAND_CONFIRMATION_TIMEOUT_SECONDS,
        *,
        notify: bool = True,
        force: bool = False,
    ) -> None:
        """Publish a requested PID32 state until telemetry confirms or expires."""
        self.set_provisional_states(
            {key: value}, timeout_seconds, notify=notify, force=force
        )

    @callback
    def set_local_provisional_state(
        self,
        key: str,
        value: bool,
        timeout_seconds: float = PID32_COMMAND_CONFIRMATION_TIMEOUT_SECONDS,
    ) -> None:
        """Publish a locally requested toggle state immediately."""
        self.set_provisional_state(
            key,
            value,
            timeout_seconds,
            force=True,
        )

    @callback
    def _arm_local_toggle_intent(self, key: str) -> None:
        """Match the next fast LIN toggle event to a write about to be sent."""
        now = self.hass.loop.time()
        self._local_toggle_intent_deadlines = {
            pending_key: deadline
            for pending_key, deadline in self._local_toggle_intent_deadlines.items()
            if deadline > now
        }
        self._local_toggle_intent_deadlines[key] = (
            now + LOCAL_TOGGLE_INTENT_MATCH_SECONDS
        )

    @callback
    def clear_local_toggle_intent(self, key: str) -> None:
        """Forget a local toggle whose transport write did not complete."""
        self._local_toggle_intent_deadlines.pop(key, None)

    def preferred_command_transport_for(self, key: str) -> str:
        """Return the transport that would be selected for a supported toggle."""
        return "lin" if key in LIN_CONTROL_KEYS and self.lin.output_control_available else "bluetooth"

    def last_command_transport_for(self, key: str) -> str | None:
        """Return the transport used for the most recent local command."""
        return self._last_command_transport.get(key)

    async def async_set_output(
        self,
        key: str,
        desired: bool,
        write_bluetooth: Callable[[], Awaitable[None]],
    ) -> None:
        """Set one of the PID32 outputs through LIN or the existing BLE writer."""
        async with self._preferred_toggle_lock:
            if self._stopped:
                raise HomeAssistantError("Precision Plex coordinator is stopped")

            if self.lin.output_control_available:
                # Keep the shared command lock until the bridge replies even if
                # the Home Assistant caller cancels after dispatch.
                command = asyncio.create_task(self.lin.async_set_output(key, desired))
                try:
                    confirmed = await asyncio.shield(command)
                except asyncio.CancelledError:
                    with suppress(HomeAssistantError):
                        await command
                    raise
                if confirmed:
                    self._last_command_transport[key] = "lin"
                    self.clear_provisional_state(key, notify=False)
                    self._notify_listeners()
                    return

            state = self.profile["state_bits"][key]
            bit = state["bit"]
            word_index = state.get("word_index", 0)
            # A BLE toggle needs a known starting state. Recheck after LIN's
            # explicit not-sent result in case a physical control changed it.
            if self.lin.output_control_capable:
                current = self.provisional_state_for(key)
                if current is None:
                    current = self.lin.fresh_output_value(key)
                if (
                    current is None
                    and self.available
                    and word_index < len(self.state_words)
                    and self.last_valid_02bb_time is not None
                    and (dt_util.utcnow() - self.last_valid_02bb_time).total_seconds()
                    <= BLUETOOTH_OUTPUT_MAX_AGE_SECONDS
                ):
                    current = bool(self.state_words[word_index] & bit)
            else:
                current = self.is_bit_on(bit, word_index)
            if current is desired:
                return
            if current is None:
                raise HomeAssistantError(f"Cannot toggle {key} without a known output state")
            self.set_local_provisional_state(key, desired)
            try:
                await write_bluetooth()
                self._last_command_transport[key] = "bluetooth"
                self._notify_listeners()
            except (Exception, asyncio.CancelledError):
                self.clear_local_toggle_intent(key)
                self.clear_provisional_state(key)
                raise

    @callback
    def set_provisional_states(
        self,
        values: dict[str, bool],
        timeout_seconds: float = PID32_COMMAND_CONFIRMATION_TIMEOUT_SECONDS,
        *,
        notify: bool = True,
        force: bool = False,
    ) -> None:
        """Publish several related requested states as one atomic update."""
        if getattr(self.lin, "command_intent_capable", False) and not force:
            return
        for key, value in values.items():
            description = self.profile["state_bits"].get(key)
            if description is None and key not in _LIN_ONLY_COMMAND_INTENT_KEYS:
                raise KeyError(f"Unknown Precision Plex state key: {key}")
            if description is None:
                lin_value = self.lin.value(key)
                confirmed = lin_value if isinstance(lin_value, bool) else None
            else:
                confirmed = self.confirmed_bit_on(
                    description["bit"],
                    description.get("word_index", 0),
                )
            self.clear_provisional_state(key, notify=False)
            if confirmed is value:
                continue

            self._provisional_states[key] = bool(value)
            self._provisional_expiry_unsubs[key] = async_call_later(
                self.hass,
                timeout_seconds,
                lambda _now, key=key: self._handle_provisional_state_expired(key),
            )
        if notify:
            self._notify_listeners()

    @callback
    def _handle_provisional_state_expired(self, key: str) -> None:
        """Return an unconfirmed command to authoritative telemetry."""
        self._provisional_expiry_unsubs.pop(key, None)
        if self._provisional_states.pop(key, None) is not None:
            _LOGGER.warning(
                "Precision Plex command state for %s was not confirmed within %.1f seconds; reverting to telemetry",
                key,
                PID32_COMMAND_CONFIRMATION_TIMEOUT_SECONDS,
            )
            self._notify_listeners()

    @callback
    def clear_provisional_state(self, key: str, notify: bool = True) -> None:
        """Clear one pending command state."""
        existed = key in self._provisional_states
        self._provisional_states.pop(key, None)
        unsub = self._provisional_expiry_unsubs.pop(key, None)
        if unsub is not None:
            unsub()
        if existed and notify:
            self._notify_listeners()

    @callback
    def clear_all_provisional_states(self, notify: bool = True) -> None:
        """Clear all pending command states."""
        existed = bool(self._provisional_states)
        for unsub in self._provisional_expiry_unsubs.values():
            unsub()
        self._provisional_expiry_unsubs.clear()
        self._provisional_states.clear()
        self._local_toggle_intent_deadlines.clear()
        if existed and notify:
            self._notify_listeners()

    def provisional_state_for(self, key: str) -> bool | None:
        """Return the requested state awaiting PID32/02BB confirmation."""
        return self._provisional_states.get(key)

    def effective_lin_binary_value(self, key: str) -> bool | None:
        """Return a LIN-only binary value with command intent overlaid."""
        lin_value = self.lin.value(key)
        confirmed = lin_value if isinstance(lin_value, bool) else None
        provisional = self._provisional_states.get(key)
        if provisional is None:
            return confirmed
        if confirmed is provisional:
            self.clear_provisional_state(key, notify=False)
            return confirmed
        return provisional

    def telemetry_source_for(self, key: str) -> str | None:
        """Return the currently selected transport for one telemetry field."""
        if self.lin.value(key) is not None:
            return "lin"
        if self.available:
            return "bluetooth"
        return None

    @callback
    def set_generator_command_pending(
        self, status: str, confirmation_keys: set[str]
    ) -> None:
        """Publish command acknowledgement while waiting for generator telemetry."""
        self.clear_generator_command_pending(notify=False)
        self._generator_command_pending_status = status
        self._generator_command_confirmation_keys = set(confirmation_keys)
        self._generator_command_baseline_key = self.generator_status_key_value
        self._generator_command_expiry_unsub = async_call_later(
            self.hass,
            GENERATOR_COMMAND_FEEDBACK_TIMEOUT_SECONDS,
            self._handle_generator_command_pending_expired,
        )
        self._notify_listeners()

    @callback
    def _handle_generator_command_pending_expired(self, _now) -> None:
        """Return the generator status sensor to authoritative telemetry."""
        self._generator_command_expiry_unsub = None
        self._generator_command_pending_status = None
        self._generator_command_confirmation_keys.clear()
        self._generator_command_baseline_key = None
        self._notify_listeners()

    @callback
    def clear_generator_command_pending(self, notify: bool = True) -> None:
        """Clear a pending generator command acknowledgement."""
        existed = self._generator_command_pending_status is not None
        self._generator_command_pending_status = None
        self._generator_command_confirmation_keys.clear()
        self._generator_command_baseline_key = None
        if self._generator_command_expiry_unsub is not None:
            self._generator_command_expiry_unsub()
            self._generator_command_expiry_unsub = None
        if existed and notify:
            self._notify_listeners()

    @property
    def generator_command_pending_status(self) -> str | None:
        """Return an unconfirmed generator command acknowledgement."""
        return self._generator_command_pending_status

    @property
    def telemetry_transport(self) -> str:
        """Return the preferred live coach telemetry transport."""
        if self.lin.active:
            return "lin"
        if self.available:
            return "bluetooth"
        return "unavailable"

    @property
    def coach_voltage_value(self) -> float | None:
        value = self.lin.value("coach_voltage")
        return float(value) if isinstance(value, (int, float)) else (self.coach_voltage if self.available else None)

    @property
    def fresh_water_level_value(self) -> int | None:
        value = self.lin.value("fresh_water_level")
        return round(value) if isinstance(value, (int, float)) else (self.fresh_water_level if self.available else None)

    @property
    def grey_water_level_value(self) -> int | None:
        value = self.lin.value("grey_water_level")
        return round(value) if isinstance(value, (int, float)) else (self.grey_water_level if self.available else None)

    @property
    def black_water_level_value(self) -> int | None:
        value = self.lin.value("black_water_level")
        return round(value) if isinstance(value, (int, float)) else (self.black_water_level if self.available else None)

    @property
    def lp_gas_level_value(self) -> int | None:
        value = self.lin.value("lp_gas_level")
        return round(value) if isinstance(value, (int, float)) else (self.lp_gas_level if self.available else None)

    @property
    def generator_running_value(self) -> bool | None:
        value = self.lin.value("generator_running")
        return value if isinstance(value, bool) else (self.generator_running if self.available else None)

    @property
    def generator_runtime_hours_value(self) -> float | None:
        """Prefer validated LIN generator runtime, with BLE fallback."""
        value = self.lin.value("generator_runtime_hours")
        if isinstance(value, (int, float)):
            lin_hours = float(value)
            # Match the existing BLE guard until the PIDBA BCD counter has been
            # observed through a whole-hour rollover in this coach.
            if 0.0 <= lin_hours <= GENERATOR_RUNTIME_MAX_PLAUSIBLE_TENTHS / 10:
                if (
                    self.generator_runtime_hours is None
                    or abs(lin_hours - self.generator_runtime_hours)
                    <= GENERATOR_RUNTIME_MAX_JUMP_TENTHS / 10
                ):
                    return lin_hours
        return self.generator_runtime_hours if self.available else None

    @property
    def generator_runtime_source(self) -> str | None:
        """Return the transport whose validated runtime is currently selected."""
        value = self.lin.value("generator_runtime_hours")
        if isinstance(value, (int, float)):
            lin_hours = float(value)
            if (
                0.0 <= lin_hours <= GENERATOR_RUNTIME_MAX_PLAUSIBLE_TENTHS / 10
                and (
                    self.generator_runtime_hours is None
                    or abs(lin_hours - self.generator_runtime_hours)
                    <= GENERATOR_RUNTIME_MAX_JUMP_TENTHS / 10
                )
            ):
                return "lin"
        return "bluetooth" if self.available and self.generator_runtime_hours is not None else None

    @property
    def generator_status_value(self) -> str | None:
        confirmed_key = self.generator_status_key_value
        if (
            self._generator_command_pending_status is not None
            and confirmed_key in self._generator_command_confirmation_keys
            and confirmed_key != self._generator_command_baseline_key
        ):
            self.clear_generator_command_pending(notify=False)
        if self._generator_command_pending_status is not None:
            return self._generator_command_pending_status
        value = self.lin.value("generator_status")
        return str(value) if value is not None else (self.generator_status if self.available else None)

    @property
    def generator_status_key_value(self) -> str | None:
        value = self.lin.value("generator_status")
        if value is None:
            return self.generator_status_key if self.available else None
        return {
            "idle_off": "stopped",
            "running": "running",
            "manual_starting": "manual_starting",
            "manual_stopping": "manual_stopping",
            "auto_starting": "auto_starting",
            "auto_stopping": "auto_stopping",
        }.get(str(value), str(value))

    @property
    def ble_connected(self) -> bool:
        """Return whether the BLE client is currently connected and healthy."""
        return bool(self._client is not None and self._client.is_connected and self.available)

    @property
    def packets_received_count(self) -> int:
        """Return total accepted Precision Plex notification packets."""
        return self.received_02aa_count + self.received_02bb_count

    @property
    def packets_rejected_count(self) -> int:
        """Return total rejected Precision Plex notification packets."""
        return self.rejected_02aa_count + self.rejected_02bb_count

    @property
    def packet_acceptance_percent(self) -> float | None:
        """Return percentage of Precision Plex packets accepted."""
        total = self.packets_received_count + self.packets_rejected_count
        if total <= 0:
            return None
        return round((self.packets_received_count / total) * 100, 1)

    @property
    def packet_rejection_percent(self) -> float | None:
        """Return percentage of Precision Plex packets rejected."""
        total = self.packets_received_count + self.packets_rejected_count
        if total <= 0:
            return None
        return round((self.packets_rejected_count / total) * 100, 1)

    def reset_ble_diagnostics(self) -> None:
        """Reset BLE packet health counters while keeping current telemetry state."""
        self.rejected_02aa_count = 0
        self.rejected_02bb_count = 0
        self.received_02aa_count = 0
        self.received_02bb_count = 0
        self.suppressed_02bb_glitch_count = 0
        self.ble_reconnect_count = 0
        self.ble_disconnect_count = 0
        self.hold_stream_recoveries = 0
        self.hold_stream_interruption_count = 0
        self.last_rejected_packet_reason = None
        self.last_rejected_packet_source = None
        self.last_rejected_packet_hex = None
        self.last_rejected_packet_type = None
        self.last_rejected_packet_length = None
        self.last_rejected_packet_sender = None
        self.last_rejected_02aa_hex = None
        self.last_rejected_02aa_length = None
        self.last_rejected_02bb_hex = None
        self.last_rejected_02bb_length = None
        self.reject_reason_counts = {}
        self.packet_length_counts = {}
        self.packet_type_counts = {}
        self.rejected_packet_log = []
        self.last_rejected_packet_changed_byte_indices = []
        self.last_rejected_packet_changed_byte_count = None
        self.last_rejected_packet_changed_bytes = []
        self.last_rejected_packet_seconds_since_last_good = None
        self.last_rejected_packet_seconds_since_connect = None
        self.rejected_packet_changed_byte_counts = {}
        self.rejected_packet_changed_value_counts = {}
        self.last_rejected_packet_variant = None
        self.rejected_packet_variant_counts = {}
        self.last_hold_stream_error = None
        if not self.hass.loop.is_closed():
            self.hass.loop.call_soon_threadsafe(self._notify_listeners)

    @property
    def last_valid_packet_age_seconds(self) -> int | None:
        """Return age of the last accepted packet in seconds."""
        if self.last_valid_packet_time is None:
            return None
        return max(0, int((dt_util.utcnow() - self.last_valid_packet_time).total_seconds()))

    @property
    def command_stream_active(self) -> bool:
        """Return true while a long-running cover command stream owns BLE."""
        return self._active_command_streams > 0

    def _begin_command_stream(self, label: str) -> None:
        """Mark BLE as owned by a long-running command stream."""
        self._active_command_streams += 1
        _LOGGER.info(
            "Precision Plex BLE command stream started (%s); suspending monitor reconnects; active_streams=%s",
            label,
            self._active_command_streams,
        )

    def _end_command_stream(self, label: str) -> None:
        """Release BLE ownership after a command stream ends."""
        self._active_command_streams = max(0, self._active_command_streams - 1)
        _LOGGER.info(
            "Precision Plex BLE command stream ended (%s); monitor reconnects may resume; active_streams=%s",
            label,
            self._active_command_streams,
        )

    @callback
    def _refresh_lin_command_health(
        self, *, notify: bool = True, confirmed_path: str | None = None
    ) -> bool:
        """Return live command availability and publish independent diagnostics."""
        if self._stopped:
            return False
        if self.lin.full_command_support:
            self.lin_commands_expected = True
        if not self.lin_commands_expected:
            return False

        live_problems = self.lin.command_path_problems
        previous_problems = self.lin_command_problems
        reported_problems = previous_problems.copy()
        for path, problems in live_problems.items():
            previous = previous_problems[path]
            if problems and not previous and path != confirmed_path:
                # An established bridge already has heartbeat and bus timeouts.
                # Allow startup one heartbeat window and filter short feedback gaps.
                if path != "bridge":
                    self._schedule_lin_command_alert(path, LIN_FEEDBACK_ALERT_DELAY_SECONDS)
                    continue
                if self.lin.bridge_id is None:
                    self._schedule_lin_command_alert(path, SNAPSHOT_MAX_AGE_SECONDS)
                    continue

            if cancel := self._lin_command_alert_unsubs.pop(path, None):
                cancel()
            reported_problems[path] = problems
            if problems and not previous:
                _LOGGER.warning("Precision Plex LIN %s problem: %s", path, ", ".join(problems))
            elif previous and problems == ():
                _LOGGER.info("Precision Plex LIN %s recovered", path)

        if reported_problems != previous_problems:
            self.lin_command_problems = reported_problems
            if notify:
                self._notify_listeners()
        return not any(live_problems.values())

    @callback
    def _schedule_lin_command_alert(self, path: str, delay: float) -> None:
        """Start one confirmation timer for the affected path."""
        if path in self._lin_command_alert_unsubs:
            return

        @callback
        def confirm(_now: datetime) -> None:
            self._lin_command_alert_unsubs.pop(path, None)
            self._refresh_lin_command_health(confirmed_path=path)

        self._lin_command_alert_unsubs[path] = async_call_later(self.hass, delay, confirm)

    async def _connection_loop(self) -> None:
        """Keep Bluetooth available only while the LIN command path needs fallback."""
        try:
            while not self._stopped:
                failed = False
                try:
                    self._refresh_lin_command_health()
                    if not self.command_stream_active:
                        async with self._write_lock:
                            # A hold stream can acquire ownership while the monitor waits.
                            if not self.command_stream_active:
                                await self._finish_ble_command()
                                if self._refresh_lin_command_health():
                                    if self._client is not None:
                                        await self._async_disconnect()
                                        self.available = False
                                        self._notify_listeners()
                                elif not self.ble_connected:
                                    await self._connect_and_subscribe()
                except asyncio.CancelledError:
                    raise
                except BLE_EXCEPTIONS as err:
                    self.available = False
                    _LOGGER.debug("Precision Plex monitor BLE error: %r", err)
                    self._notify_listeners()
                    failed = True
                except Exception as err:
                    self.available = False
                    _LOGGER.warning("Precision Plex monitor unexpected error: %r", err)
                    self._notify_listeners()
                    failed = True

                if failed and not self.command_stream_active:
                    async with self._write_lock:
                        if not self.command_stream_active and not self.available:
                            await self._async_disconnect()
                await asyncio.sleep(RECONNECT_DELAY_SECONDS if failed else 1.0)
        finally:
            await self._async_disconnect()
            self.available = False
            self._notify_listeners()

    def _disconnected_callback(self, client: BleakClientWithServiceCache) -> None:
        """Handle BLE disconnection."""
        self.ble_disconnect_count += 1
        self.last_ble_disconnect_time = dt_util.utcnow()

        if client is self._command_client:
            return

        if self.command_stream_active:
            # A command stream may reconnect and continue writing immediately.
            # Do not bounce cover entities unavailable mid-motion; let the
            # stream report a write failure/timeout if recovery fails.
            _LOGGER.info("Precision Plex BLE disconnected during active command stream; deferring monitor unavailable state")
            return

        self.available = False

        if self._stopped or self.hass.loop.is_closed():
            return

        self.hass.loop.call_soon_threadsafe(self._notify_listeners)

    async def _connect_and_subscribe(self) -> None:
        """Connect, read current state, then subscribe to notifications."""
        if self._stopped:
            raise BleakError("Precision Plex coordinator is stopping")

        if self._client is not None and self._client.is_connected:
            self.available = True
            self._notify_listeners()
            return

        self._client = await self._connect_ble()

        if self._stopped:
            await self._async_disconnect()
            raise BleakError("Precision Plex coordinator stopped during connect")

        await asyncio.sleep(0.25)

        # The monitor needs these notifications for BLE telemetry fallback.
        await self._async_start_state_notify(self._client)
        await self._async_start_battery_notify(self._client)

        self.available = True
        self._notify_listeners()

    async def _connect_ble(self) -> BleakClientWithServiceCache:
        """Open the existing bonded connection and resolve its GATT services."""
        ble_device = bluetooth.async_ble_device_from_address(
            self.hass,
            self.address,
            connectable=True,
        )
        if ble_device is None:
            raise BleakError(f"Precision Plex device {self.address} is not reachable")

        self.ble_reconnect_count += 1
        self.last_ble_connect_time = dt_util.utcnow()
        return await establish_connection(
            BleakClientWithServiceCache,
            ble_device,
            self.address,
            self._disconnected_callback,
            max_attempts=1,
            timeout=CONNECT_TIMEOUT,
        )

    async def _finish_ble_command(self) -> None:
        """Wait for BlueZ to release a command-only client before reusing BLE."""
        client = self._command_client
        if client is None:
            return
        if client.is_connected:
            disconnect = asyncio.create_task(
                asyncio.wait_for(client.disconnect(), timeout=GATT_TIMEOUT)
            )
            try:
                await asyncio.shield(disconnect)
            except asyncio.CancelledError:
                with suppress(*BLE_EXCEPTIONS):
                    await disconnect
                raise
        if client.is_connected:
            raise BleakError("Precision Plex command session did not disconnect")
        self._command_client = None

    @asynccontextmanager
    async def _ble_command_session(self, feedback_key: str | None, *, require_short_lived: bool = False):
        """Serialize a complete write or hold with the appropriate BLE lifetime."""
        async with self._write_lock:
            if self._stopped:
                raise BleakError("Precision Plex coordinator is stopped")
            await self._finish_ble_command()
            command_only = (
                (self._client is None or not self._client.is_connected)
                and (
                    self.lin.has_command_feedback(feedback_key)
                    if feedback_key is not None
                    else self._refresh_lin_command_health(notify=False)
                )
            )
            if require_short_lived and not command_only:
                raise HomeAssistantError(
                    "The HVAC command needs live PID37 feedback and an idle BLE monitor"
                )
            try:
                yield command_only
            finally:
                if command_only:
                    try:
                        await self._finish_ble_command()
                    except BLE_EXCEPTIONS as err:
                        # An acknowledged toggle must never be reported as unsent
                        # because cleanup failed. Keep the client for the next cleanup.
                        _LOGGER.warning("Precision Plex command disconnect failed: %r", err)

    async def async_write_command(
        self,
        payload: bytes | Callable[[], bytes],
        *,
        local_toggle_key: str | None = None,
        feedback_key: str | None = None,
        require_short_lived: bool = False,
    ) -> None:
        """Write a known-good Precision Plex command payload."""
        async with self._ble_command_session(
            feedback_key or local_toggle_key, require_short_lived=require_short_lived
        ) as command_only:
            client, control_char = await self._async_get_control_char(command_only=command_only)
            data = payload() if callable(payload) else payload
            if local_toggle_key is not None:
                self._arm_local_toggle_intent(local_toggle_key)
            await asyncio.wait_for(
                client.write_gatt_char(control_char, data, response=True),
                timeout=GATT_TIMEOUT,
            )

    async def async_hvac_via_bridge(self, zone: int, data: dict[str, int]) -> bool:
        """Reserve Wireless TP access while the bridge runs the HVAC transaction."""
        async with self._write_lock:
            if self._stopped:
                raise HomeAssistantError("Precision Plex coordinator is stopped")
            await self._finish_ble_command()
            if self._client is not None and self._client.is_connected:
                raise HomeAssistantError("The HVAC command needs an idle Pi BLE monitor")
            return await self.lin.async_hvac_ble_command(zone, data)

    @asynccontextmanager
    async def async_hvac_command_session(self, feedback_key: str):
        """Keep one command-only client for a PID37-confirmed HVAC request."""
        async with self._ble_command_session(feedback_key, require_short_lived=True):
            client, control_char = await self._async_get_control_char(command_only=True)

            async def write(prepare: Callable[[], bytes]) -> None:
                if self._stopped or not client.is_connected:
                    raise BleakError("Precision Plex HVAC connection closed")
                await asyncio.wait_for(
                    client.write_gatt_char(control_char, prepare(), response=True),
                    timeout=GATT_TIMEOUT,
                )

            yield write

    async def async_write_command_sequence(
        self,
        payloads: list[bytes],
        delay_seconds: float = 0.25,
        *,
        local_toggle_key: str | None = None,
        toggle_index: int | None = None,
        feedback_key: str | None = None,
    ) -> None:
        """Write a sequence of known-good Precision Plex command payloads."""
        async with self._ble_command_session(feedback_key or local_toggle_key) as command_only:
            client, control_char = await self._async_get_control_char(command_only=command_only)

            for index, payload in enumerate(payloads):
                if local_toggle_key is not None and index == (
                    len(payloads) - 1 if toggle_index is None else toggle_index
                ):
                    self._arm_local_toggle_intent(local_toggle_key)
                await asyncio.wait_for(
                    client.write_gatt_char(control_char, payload, response=True),
                    timeout=GATT_TIMEOUT,
                )
                if index < len(payloads) - 1:
                    await asyncio.sleep(delay_seconds)

    async def async_repeat_command_for_duration(
        self,
        hold_payload: bytes,
        release_payload: bytes,
        duration_seconds: float = 1.0,
        interval_seconds: float = 0.30,
    ) -> None:
        """Repeat a hold payload for a short duration, then send release."""
        if self._stopped:
            raise BleakError("Precision Plex coordinator is stopped")

        async with self._ble_command_session(None) as command_only:
            client, control_char = await self._async_get_control_char(command_only=command_only)

            end_time = asyncio.get_running_loop().time() + duration_seconds
            try:
                while asyncio.get_running_loop().time() < end_time:
                    await asyncio.wait_for(
                        client.write_gatt_char(control_char, hold_payload, response=True),
                        timeout=GATT_TIMEOUT,
                    )
                    await asyncio.sleep(interval_seconds)
            finally:
                await asyncio.wait_for(
                    client.write_gatt_char(control_char, release_payload, response=True),
                    timeout=GATT_TIMEOUT,
                )

    async def async_write_hold_stream(
        self,
        release_payload: bytes,
        hold_payload: bytes,
        stop_event: asyncio.Event,
        interval_seconds: float = 0.30,
        max_duration_seconds: float = 30.0,
        *,
        lin_direction: str | None = None,
        lin_motion_key: str = "awning",
        feedback_key: str | None = None,
        can_full: bool = False,
    ) -> MotionResult:
        """Select a transport and report how the hold ended."""
        if self._stopped:
            raise BleakError("Precision Plex coordinator is stopped")

        if lin_direction is not None:
            async with self._lin_motion_lock:
                if stop_event.is_set():
                    return MotionResult(MotionEnd.CANCELED)
                guard = (
                    DriveGuard(self.hass, lin_motion_key, lin_direction == "out")
                    if can_full
                    else None
                )
                service = self.lin.motion_action(lin_motion_key)
                if service is not None:
                    end = await self.lin.async_motion_hold(
                        lin_motion_key,
                        service,
                        lin_direction == "out",
                        stop_event,
                        max_duration_seconds,
                        **({"guard": guard} if guard else {}),
                    )
                    if guard and end is not MotionEnd.NOT_SENT:
                        if (
                            end is MotionEnd.CAN_STOPPED
                            and guard.stopped
                            and await guard.inferred(stop_event)
                        ):
                            return MotionResult(MotionEnd.CAN_ENDPOINT, "lin")
                        return MotionResult(MotionEnd.STOPPED, "lin")
                    if end is not MotionEnd.NOT_SENT:
                        return MotionResult(end, "lin")
                if stop_event.is_set():
                    return MotionResult(MotionEnd.CANCELED)
                if can_full:
                    # Fallback only before LIN dispatch or on explicit NOT_SENT.
                    guard = DriveGuard(
                        self.hass, lin_motion_key, lin_direction == "out"
                    )
                    self._begin_command_stream("hold_stream")
                    try:
                        result = await self._async_write_hold_stream_locked(
                            release_payload,
                            hold_payload,
                            stop_event,
                            interval_seconds,
                            guard.limit,
                            feedback_key,
                            guard=guard,
                        )
                    finally:
                        self._end_command_stream("hold_stream")
                    if result.end is MotionEnd.CAN_STOPPED and await guard.inferred(
                        stop_event
                    ):
                        return MotionResult(MotionEnd.CAN_ENDPOINT, "bluetooth")
                    return result
                return await self.async_write_hold_stream(
                    release_payload,
                    hold_payload,
                    stop_event,
                    interval_seconds,
                    max_duration_seconds,
                    feedback_key=feedback_key,
                )

        self._begin_command_stream("hold_stream")
        try:
            return await self._async_write_hold_stream_locked(
                release_payload=release_payload,
                hold_payload=hold_payload,
                stop_event=stop_event,
                interval_seconds=interval_seconds,
                max_duration_seconds=max_duration_seconds,
                feedback_key=feedback_key,
            )
        finally:
            self._end_command_stream("hold_stream")

    async def _async_write_hold_stream_locked(
        self,
        release_payload: bytes,
        hold_payload: bytes,
        stop_event: asyncio.Event,
        interval_seconds: float = 0.30,
        max_duration_seconds: float = 30.0,
        feedback_key: str | None = None,
        guard: DriveGuard | None = None,
    ) -> MotionResult:
        """Send a hold stream while BLE ownership has already been marked."""
        async with self._ble_command_session(feedback_key) as command_only:
            if stop_event.is_set():
                return MotionResult(MotionEnd.CANCELED)

            hold_attempted = False

            async def _write(payload: bytes, *, until: float | None = None) -> bool:
                nonlocal hold_attempted
                for attempt in range(2):
                    if until is not None and (
                        stop_event.is_set()
                        or asyncio.get_running_loop().time() >= until
                    ):
                        return False
                    try:
                        client, control_char = await self._async_get_control_char(
                            command_only=command_only
                        )
                        if until is not None and (
                            stop_event.is_set()
                            or asyncio.get_running_loop().time() >= until
                        ):
                            return False
                        if until is not None:
                            if guard:
                                if not hold_attempted:
                                    guard.arm()
                                elif guard.poll() == "can_end":
                                    return False
                            hold_attempted = True
                        await asyncio.wait_for(
                            client.write_gatt_char(
                                control_char, payload, response=True
                            ),
                            timeout=0.8
                            if guard and until is not None
                            else GATT_TIMEOUT,
                        )
                        return True
                    except BLE_EXCEPTIONS as err:
                        self.last_hold_stream_error = repr(err)
                        self.hold_stream_recoveries += 1
                        _LOGGER.debug(
                            "Precision Plex motion write failed on attempt %s: %r",
                            attempt + 1,
                            err,
                        )
                        if command_only:
                            await self._finish_ble_command()
                        else:
                            await self._async_disconnect()
                        if (
                            attempt
                            or self._stopped
                            or (guard and until is not None and hold_attempted)
                        ):
                            raise
                        await asyncio.sleep(0.20)
                return False

            async def _best_effort_release() -> bool:
                try:
                    if not self._stopped:
                        await _write(release_payload)
                        return True
                except Exception as err:
                    self.last_hold_stream_error = repr(err)
                    _LOGGER.warning(
                        "Precision Plex hold stream release failed: %r", err
                    )
                return False

            try:
                await _write(release_payload)

                end_time = asyncio.get_running_loop().time() + max_duration_seconds

                while (
                    not stop_event.is_set()
                    and asyncio.get_running_loop().time() < end_time
                ):
                    if not await _write(hold_payload, until=end_time):
                        break

                    next_hold = asyncio.get_running_loop().time() + interval_seconds
                    while not stop_event.is_set():
                        if guard and guard.poll() == "can_end":
                            break
                        left = next_hold - asyncio.get_running_loop().time()
                        if left <= 0:
                            break
                        try:
                            await asyncio.wait_for(
                                stop_event.wait(),
                                timeout=min(0.05, left) if guard else left,
                            )
                        except asyncio.TimeoutError:
                            pass
                    if guard and guard.stopped:
                        break

            except Exception as err:
                self.hold_stream_interruption_count += 1
                self.last_hold_stream_error = repr(err)
                raise HomeAssistantError(
                    "Precision Plex Bluetooth hold stream failed"
                ) from err
            finally:
                released = await _best_effort_release()

            if not released:
                self.hold_stream_interruption_count += 1
                raise HomeAssistantError(
                    "Precision Plex Bluetooth release write failed"
                )
            if not hold_attempted:
                return MotionResult(MotionEnd.CANCELED, "bluetooth")
            if guard:
                if guard.stopped:
                    return MotionResult(MotionEnd.CAN_STOPPED, "bluetooth")
                if not stop_event.is_set():
                    raise HomeAssistantError("Bluetooth CAN watchdog")
            end = (
                MotionEnd.STOPPED
                if stop_event.is_set()
                else MotionEnd.DURATION_COMPLETE
            )
            return MotionResult(end, "bluetooth")

    async def _async_get_control_char(self, *, command_only: bool = False):
        """Return the control characteristic for this command session."""
        if self._stopped:
            raise BleakError("Precision Plex coordinator is stopped")
        if command_only:
            client = self._command_client
            if client is None or not client.is_connected:
                client = self._command_client = await self._connect_ble()
        else:
            client = self._client
            if client is None or not client.is_connected:
                await self._connect_and_subscribe()
                client = self._client

        if self._stopped:
            raise BleakError("Precision Plex coordinator is stopped")
        if client is None or not client.is_connected:
            raise BleakError("Precision Plex is not connected")

        control_char = client.services.get_characteristic(CONTROL_CHARACTERISTIC_UUID)
        if control_char is None:
            raise BleakError(f"Control characteristic {CONTROL_CHARACTERISTIC_UUID} not found")

        return client, control_char

    async def _async_prime_session(self, client: BleakClientWithServiceCache) -> None:
        """Prime bonded BLE session."""
        init_char = client.services.get_characteristic(PAIRING_CHARACTERISTIC_UUID)
        if init_char is None:
            _LOGGER.debug("Precision Plex monitor init characteristic not found")
            return

        await asyncio.wait_for(
            client.write_gatt_char(init_char, PAIRING_INIT_PAYLOAD, response=False),
            timeout=GATT_TIMEOUT,
        )
        await asyncio.sleep(0.25)

    async def _async_read_state(self, client: BleakClientWithServiceCache) -> None:
        """Read initial state from 02BB."""
        state_char = client.services.get_characteristic(STATE_CHARACTERISTIC_UUID)
        if state_char is None:
            raise BleakError(f"State characteristic {STATE_CHARACTERISTIC_UUID} not found")

        data = await asyncio.wait_for(client.read_gatt_char(state_char), timeout=GATT_TIMEOUT)
        self._apply_state(bytes(data), "02BB read", None)

    async def _async_read_battery_state(self, client: BleakClientWithServiceCache) -> None:
        """Read initial coach battery telemetry from 02AA."""
        battery_char = client.services.get_characteristic(BATTERY_CHARACTERISTIC_UUID)
        if battery_char is None:
            _LOGGER.warning("Precision Plex battery characteristic not found: %s", BATTERY_CHARACTERISTIC_UUID)
            return

        try:
            data = await asyncio.wait_for(client.read_gatt_char(battery_char), timeout=GATT_TIMEOUT)
        except BLE_EXCEPTIONS as err:
            _LOGGER.warning("Precision Plex battery read failed: %r", err)
            return

        self._apply_battery_state(bytes(data), "02AA read", getattr(battery_char, "handle", None))

    async def _async_start_state_notify(self, client: BleakClientWithServiceCache) -> None:
        """Subscribe to 02BB wall-panel/control state notifications."""
        state_char = client.services.get_characteristic(STATE_CHARACTERISTIC_UUID)
        if state_char is None:
            raise BleakError(f"State characteristic {STATE_CHARACTERISTIC_UUID} not found")

        try:
            await asyncio.wait_for(
                client.start_notify(state_char, self._notification_handler),
                timeout=GATT_TIMEOUT,
            )
        except BleakError as err:
            if "Notify acquired" not in repr(err) and "NotPermitted" not in repr(err):
                raise
            _LOGGER.warning("Precision Plex 02BB notification already active; continuing")

    async def _async_start_battery_notify(self, client: BleakClientWithServiceCache) -> None:
        """Subscribe to 02AA coach battery telemetry notifications."""
        battery_char = client.services.get_characteristic(BATTERY_CHARACTERISTIC_UUID)
        if battery_char is None:
            _LOGGER.warning("Precision Plex battery characteristic not found: %s", BATTERY_CHARACTERISTIC_UUID)
            return

        try:
            await asyncio.wait_for(
                client.start_notify(battery_char, self._battery_notification_handler),
                timeout=GATT_TIMEOUT,
            )
        except BleakError as err:
            if "Notify acquired" not in repr(err) and "NotPermitted" not in repr(err):
                raise
            _LOGGER.warning("Precision Plex 02AA battery notification already active; continuing")

    def _notification_handler(self, sender, data: bytearray) -> None:
        """Handle Precision Plex notifications.

        Bleak may pass either an integer handle or a BleakGATTCharacteristic
        object as sender, depending on the Home Assistant/Bleak version.
        Normalize it so handle-based telemetry decoding works reliably.
        """
        if self._stopped:
            return

        sender_handle = sender if isinstance(sender, int) else getattr(sender, "handle", None)
        self._apply_state(bytes(data), "02BB notify", sender_handle)

    def _battery_notification_handler(self, sender, data: bytearray) -> None:
        """Handle Precision Plex 02AA coach battery telemetry notifications."""
        if self._stopped:
            return

        sender_handle = sender if isinstance(sender, int) else getattr(sender, "handle", None)
        self._apply_battery_state(bytes(data), "02AA notify", sender_handle)

    def _increment_bounded_counter(self, counter: dict[str, int], key: str, max_keys: int = 100) -> None:
        """Increment a small diagnostic counter without allowing unbounded growth."""
        counter[key] = counter.get(key, 0) + 1
        if len(counter) <= max_keys:
            return

        # Drop the least frequent key that is not the key we just updated. These
        # are diagnostics only; bounded summaries are more important than exact
        # long-tail accounting during extended field tests.
        drop_candidates = [item for item in counter.items() if item[0] != key]
        if not drop_candidates:
            return
        drop_key, _ = min(drop_candidates, key=lambda item: item[1])
        counter.pop(drop_key, None)

    def _classify_rejected_packet_variant(
        self,
        packet_type: str,
        reason: str,
        changed_byte_indices: list[int],
        changed_bytes: list[dict[str, object]],
    ) -> str:
        """Classify rejected packets into stable buckets for field forensics."""
        if not changed_byte_indices:
            return f"{packet_type.lower()}_no_baseline_or_no_byte_delta"

        index_key = ",".join(str(index) for index in changed_byte_indices)
        value_parts: list[str] = []
        for item in changed_bytes[:4]:
            index = item.get("index")
            expected = item.get("expected")
            actual = item.get("actual")
            value_parts.append(f"{index}:{expected}->{actual}")
        value_key = "|".join(value_parts)

        if packet_type == "02AA":
            if reason.startswith("voltage_out_of_range"):
                return f"02aa_voltage_variant_{value_key}"
            if len(changed_byte_indices) == 1:
                return f"02aa_single_byte_{index_key}_{value_key}"
            if len(changed_byte_indices) == 2 and changed_byte_indices[1] - changed_byte_indices[0] == 5:
                return f"02aa_pair_plus5_{index_key}_{value_key}"
            if len(changed_byte_indices) == 2 and changed_byte_indices[1] - changed_byte_indices[0] == 6:
                return f"02aa_pair_plus6_{index_key}_{value_key}"
            return f"02aa_multi_byte_{index_key}_{value_key}"

        if packet_type == "02BB":
            return f"02bb_{reason}_{index_key}"

        return f"{packet_type.lower()}_{reason}_{index_key}"

    def _reject_packet(self, packet_type: str, raw: bytes, source: str, reason: str, sender: int | None = None) -> None:
        """Record and log a rejected BLE packet without updating user-facing state.

        The rolling forensic metadata is intentionally bounded. It compares a
        rejected frame against the last accepted frame of the same type and
        stores only summary fields plus the capped raw-packet buffer. That makes
        long field runs safe while still giving enough detail to spot repeated
        byte/nibble patterns.
        """
        now = dt_util.utcnow()

        if packet_type == "02AA":
            self.rejected_02aa_count += 1
            self.last_rejected_02aa_hex = raw.hex(" ")
            self.last_rejected_02aa_length = len(raw)
            baseline = self.raw_battery_state
            last_good_time = self.last_valid_02aa_time
        elif packet_type == "02BB":
            self.rejected_02bb_count += 1
            self.last_rejected_02bb_hex = raw.hex(" ")
            self.last_rejected_02bb_length = len(raw)
            baseline = self.raw_state
            last_good_time = self.last_valid_02bb_time
        else:
            baseline = None
            last_good_time = self.last_valid_packet_time

        raw_hex = raw.hex(" ")
        raw_len = len(raw)
        sender_text = f"0x{sender:04X}" if isinstance(sender, int) else None

        changed_byte_indices: list[int] = []
        changed_bytes: list[dict[str, object]] = []
        if baseline is not None:
            max_len = max(len(raw), len(baseline))
            for index in range(max_len):
                expected = baseline[index] if index < len(baseline) else None
                actual = raw[index] if index < len(raw) else None
                if expected != actual:
                    changed_byte_indices.append(index)
                    changed_bytes.append(
                        {
                            "index": index,
                            "expected": f"0x{expected:02X}" if expected is not None else None,
                            "actual": f"0x{actual:02X}" if actual is not None else None,
                        }
                    )

        seconds_since_last_good = (
            round((now - last_good_time).total_seconds(), 3)
            if last_good_time is not None
            else None
        )
        seconds_since_connect = (
            round((now - self.last_ble_connect_time).total_seconds(), 3)
            if self.last_ble_connect_time is not None
            else None
        )

        changed_byte_key = ",".join(str(i) for i in changed_byte_indices) if changed_byte_indices else "none"
        self._increment_bounded_counter(self.rejected_packet_changed_byte_counts, changed_byte_key)

        changed_value_keys: list[str] = []
        for item in changed_bytes[:16]:
            value_key = f"{item.get('index')}:{item.get('expected')}->{item.get('actual')}"
            changed_value_keys.append(value_key)
            self._increment_bounded_counter(self.rejected_packet_changed_value_counts, value_key, max_keys=150)

        variant = self._classify_rejected_packet_variant(packet_type, reason, changed_byte_indices, changed_bytes)
        self._increment_bounded_counter(self.rejected_packet_variant_counts, variant, max_keys=100)

        self.last_rejected_packet_reason = reason
        self.last_rejected_packet_source = source
        self.last_rejected_packet_hex = raw_hex
        self.last_rejected_packet_type = packet_type
        self.last_rejected_packet_length = raw_len
        self.last_rejected_packet_sender = sender_text
        self.last_rejected_packet_changed_byte_indices = changed_byte_indices
        self.last_rejected_packet_changed_byte_count = len(changed_byte_indices)
        self.last_rejected_packet_changed_bytes = changed_bytes[:16]
        self.last_rejected_packet_seconds_since_last_good = seconds_since_last_good
        self.last_rejected_packet_seconds_since_connect = seconds_since_connect
        self.last_rejected_packet_variant = variant

        self.reject_reason_counts[reason] = self.reject_reason_counts.get(reason, 0) + 1
        self.packet_length_counts[f"{packet_type}_len_{raw_len}"] = self.packet_length_counts.get(f"{packet_type}_len_{raw_len}", 0) + 1
        self.packet_type_counts[packet_type] = self.packet_type_counts.get(packet_type, 0) + 1

        self.rejected_packet_log.append(
            {
                "timestamp": now.isoformat(),
                "packet_type": packet_type,
                "reason": reason,
                "source": source,
                "sender": sender_text,
                "length": raw_len,
                "seconds_since_last_good": seconds_since_last_good,
                "seconds_since_connect": seconds_since_connect,
                "changed_byte_indices": changed_byte_indices,
                "changed_byte_count": len(changed_byte_indices),
                "changed_bytes": changed_bytes[:16],
                "changed_value_keys": changed_value_keys,
                "variant": variant,
                "hex": raw_hex,
            }
        )
        if len(self.rejected_packet_log) > self.max_rejected_packet_log_entries:
            self.rejected_packet_log = self.rejected_packet_log[-self.max_rejected_packet_log_entries :]

        _LOGGER.debug(
            "Precision Plex rejected %s packet from %s sender=%s reason=%s variant=%s raw_len=%s changed=%s seconds_since_last_good=%s raw=%s",
            packet_type,
            source,
            f"0x{sender:04X}" if isinstance(sender, int) else None,
            reason,
            variant,
            len(raw),
            changed_byte_indices,
            seconds_since_last_good,
            raw.hex(" "),
        )

        if not self.hass.loop.is_closed():
            self.hass.loop.call_soon_threadsafe(self._notify_listeners)

    def _is_valid_02bb_frame(self, raw: bytes) -> tuple[bool, str | None]:
        """Validate a 02BB state frame before publishing decoded state bits.

        02BB carries app-visible state words. A single malformed 02BB sample can
        briefly flip switches such as the water heater off/on in Home Assistant
        history. Keep validation conservative: accept normal even-length state
        frames and let the state-word confirmation filter below suppress
        one-frame ghosts.
        """
        if len(raw) < STATE_FRAME_MIN_LEN:
            return False, "too_short"
        if len(raw) > STATE_FRAME_MAX_LEN:
            return False, "too_long"
        if len(raw) % 2 != 0:
            return False, "odd_length"
        if raw == self.raw_battery_state:
            return False, "matches_last_02aa"
        return True, None

    def _apply_state(self, raw: bytes, source: str, sender: int | None = None) -> None:
        """Decode and store state from Precision Plex monitor notifications."""
        if self._stopped:
            return

        valid, reason = self._is_valid_02bb_frame(raw)
        if not valid:
            self._reject_packet("02BB", raw, source, reason or "invalid", sender)
            return

        candidate_words = [
            int.from_bytes(raw[index:index + 2], "big")
            for index in range(0, len(raw) - 1, 2)
        ]

        # Publish the first valid state frame immediately at startup. Once a
        # stable state exists, require a changed 02BB frame to repeat once before
        # publishing it. That filters ON/OFF/ON one-sample ghosts while still
        # allowing real wall-panel/app state changes through on the next frame.
        if self.state_words and candidate_words != self.state_words:
            if self.pending_02bb_words == candidate_words:
                self.pending_02bb_confirmations += 1
            else:
                self.pending_02bb_words = candidate_words
                self.pending_02bb_confirmations = 1
                _LOGGER.debug(
                    "Precision Plex 02BB changed state pending confirmation from %s sender=%s candidate=%s current=%s raw=%s",
                    source,
                    f"0x{sender:04X}" if isinstance(sender, int) else None,
                    [f"0x{word:04X}" for word in candidate_words],
                    [f"0x{word:04X}" for word in self.state_words],
                    raw.hex(" "),
                )
                return

            if self.pending_02bb_confirmations < 2:
                return
        elif self.pending_02bb_words is not None:
            self.suppressed_02bb_glitch_count += 1
            rejected = b"".join(word.to_bytes(2, "big") for word in self.pending_02bb_words)
            self._reject_packet("02BB", rejected, source, "single_sample_state_glitch", sender)

        self.pending_02bb_words = None
        self.pending_02bb_confirmations = 0
        self.raw_state = raw
        self.state_words = candidate_words
        self.state_word = self.state_words[0] if self.state_words else None
        self.available = True
        self.received_02bb_count += 1
        self.last_valid_02bb_time = dt_util.utcnow()
        self.last_valid_packet_time = self.last_valid_02bb_time
        self.last_valid_packet_source = source

        _LOGGER.debug(
            "Precision Plex 02BB %s sender=%s raw=%s state_words=%s coach_voltage=%s",
            source,
            f"0x{sender:04X}" if isinstance(sender, int) else None,
            raw.hex(" "),
            [f"0x{word:04X}" for word in self.state_words],
            self.coach_voltage,
        )

        if not self.hass.loop.is_closed():
            self.hass.loop.call_soon_threadsafe(self._notify_listeners)

    def _is_likely_shifted_02aa_frame(self, raw: bytes) -> bool:
        """Return True when a 02AA telemetry frame appears unsafe to decode.

        The confirmed 02AA telemetry layout for this coach is a 20-byte,
        fixed-position battery/tank/LP/generator frame. Long-duration logging
        showed that the Wireless TP stream can occasionally emit malformed
        samples. Some malformed frames still contain plausible-looking values at
        individual offsets, so reject the entire frame when the surrounding
        frame shape does not match the known telemetry layout.

        Known-good frames for this coach preserve:
          - byte 2 high nibble as 0x0 while fresh uses the low nibble
          - byte 3 low nibble as 0xF while grey uses the high nibble
          - byte 4 low nibble as 0xF while black uses the high nibble

        These checks intentionally validate the frame shape, not the individual
        telemetry values. Field-level validation still happens below.
        """
        if len(raw) != 20:
            return True

        raw_voltage = int.from_bytes(raw[0:2], "big")
        if not 80 <= raw_voltage <= 180:
            return True

        # Observed one-byte-shifted frames can end with 0x55 and otherwise look
        # partially valid. Do not decode them as user-facing telemetry.
        if raw[-1] == 0x55:
            return True

        # Fresh occupies byte 2 low nibble. The high nibble has been 0x0 in all
        # confirmed tank/LP frames for the tested coach. A non-zero high nibble
        # is a strong sign that the frame is shifted or contaminated.
        if (raw[2] & 0xF0) != 0x00:
            return True

        if (raw[3] & 0x0F) != 0x0F:
            return True

        if (raw[4] & 0x0F) != 0x0F:
            return True

        return False

    def _apply_battery_state(self, raw: bytes, source: str, sender: int | None = None) -> None:
        """Decode and store coach battery voltage and tank levels from 02AA telemetry."""
        if self._stopped or len(raw) < 2:
            return

        if self._is_likely_shifted_02aa_frame(raw):
            self._reject_packet("02AA", raw, source, "misaligned_or_invalid_shape", sender)
            return

        raw_voltage = int.from_bytes(raw[0:2], "big")

        # Confirmed captures:
        #   00 88 -> 136 -> 13.6 V
        #   00 7D -> 125 -> 12.5 V
        #   00 83 -> 131 -> 13.1 V
        voltage_accepted = False
        if COACH_VOLTAGE_MIN_TENTHS <= raw_voltage <= COACH_VOLTAGE_MAX_TENTHS:
            previous_voltage_tenths = (
                int(round(self.coach_voltage * 10)) if self.coach_voltage is not None else None
            )
            voltage_jump = (
                abs(raw_voltage - previous_voltage_tenths)
                if previous_voltage_tenths is not None
                else 0
            )

            if previous_voltage_tenths is None or voltage_jump <= COACH_VOLTAGE_MAX_UNCONFIRMED_JUMP_TENTHS:
                voltage_accepted = True
            elif self.pending_coach_voltage_tenths == raw_voltage:
                self.pending_coach_voltage_confirmations += 1
                voltage_accepted = self.pending_coach_voltage_confirmations >= 2
            else:
                self.pending_coach_voltage_tenths = raw_voltage
                self.pending_coach_voltage_confirmations = 1
                self.rejected_coach_voltage_tenths = raw_voltage
                self.rejected_coach_voltage_reason = "pending_jump_confirmation"
                _LOGGER.debug(
                    "Precision Plex 02AA voltage jump pending confirmation from %s sender=%s raw=%s candidate=%.1f previous=%s",
                    source,
                    f"0x{sender:04X}" if isinstance(sender, int) else None,
                    raw.hex(" "),
                    raw_voltage / 10,
                    self.coach_voltage,
                )

            if voltage_accepted:
                self.coach_voltage = raw_voltage / 10
                self.pending_coach_voltage_tenths = None
                self.pending_coach_voltage_confirmations = 0
                self.rejected_coach_voltage_tenths = None
                self.rejected_coach_voltage_reason = None
                self.raw_battery_state = raw
                self.available = True
        else:
            self.rejected_coach_voltage_tenths = raw_voltage
            self.rejected_coach_voltage_reason = "out_of_range"
            self._reject_packet("02AA", raw, source, f"voltage_out_of_range_0x{raw_voltage:04X}", sender)

        tank_map = {0x00: 0, 0x03: 33, 0x06: 67, 0x0A: 100}

        if len(raw) >= 3:
            # Controlled jumper/app captures from 2026-06-02:
            #   00 83 00 0F... -> Fresh Empty
            #   00 83 03 0F... -> Fresh 1/3
            #   00 83 06 0F... -> Fresh 2/3
            #   00 83 0A 0F... -> Fresh Full
            # Fresh is the low nibble of byte index 2.
            raw_fresh = raw[2] & 0x0F
            if raw_fresh in tank_map:
                self.raw_fresh_level = raw_fresh
                self.fresh_water_level = tank_map[raw_fresh]
                self.raw_battery_state = raw
                self.available = True
            else:
                _LOGGER.debug(
                    "Precision Plex 02AA fresh nibble ignored from %s sender=%s raw=%s raw_fresh=0x%X",
                    source,
                    f"0x{sender:04X}" if isinstance(sender, int) else None,
                    raw.hex(" "),
                    raw_fresh,
                )

        if len(raw) >= 4:
            # Controlled Grey app captures from 2026-06-02:
            #   00 83 00 0F... -> Grey Empty
            #   00 83 00 3F... -> Grey 1/3
            # Grey is the high nibble of byte index 3.
            raw_grey = (raw[3] & 0xF0) >> 4
            if raw_grey in tank_map:
                self.raw_grey_level = raw_grey
                self.grey_water_level = tank_map[raw_grey]
                self.raw_battery_state = raw
                self.available = True
            else:
                _LOGGER.debug(
                    "Precision Plex 02AA grey nibble ignored from %s sender=%s raw=%s raw_grey=0x%X",
                    source,
                    f"0x{sender:04X}" if isinstance(sender, int) else None,
                    raw.hex(" "),
                    raw_grey,
                )

        if len(raw) >= 5:
            # Controlled Black app captures from 2026-06-02:
            #   00 83 00 0F 0F 50... -> Black Empty
            #   00 83 00 0F 3F 50... -> Black 1/3
            # Assuming same tank nibble scale as Fresh/Grey:
            #   0x0=Empty, 0x3=1/3, 0x6=2/3, 0xA=Full
            # Black is the high nibble of byte index 4.
            raw_black = (raw[4] & 0xF0) >> 4
            if raw_black in tank_map:
                self.raw_black_level = raw_black
                self.black_water_level = tank_map[raw_black]
                self.raw_battery_state = raw
                self.available = True
            else:
                _LOGGER.debug(
                    "Precision Plex 02AA black nibble ignored from %s sender=%s raw=%s raw_black=0x%X",
                    source,
                    f"0x{sender:04X}" if isinstance(sender, int) else None,
                    raw.hex(" "),
                    raw_black,
                )


        if len(raw) >= 6:
            # Controlled LP app captures from 2026-06-02:
            #   00 83 06 3F 3F 00... -> LP Empty
            #   00 83 06 3F 3F 20... -> LP 1/4
            #   00 83 06 3F 3F 50... -> LP 1/2
            #   00 83 06 3F 3F 70... -> LP 3/4
            #   00 83 06 3F 3F A0... -> LP Full
            # LP is the high nibble of byte index 5, but the known-good LP
            # captures always carry a clean zero low nibble. Live captures have
            # shown transient byte-5 values such as 0x28, 0x0A, and 0x05 while
            # the coach is otherwise steady. Treat those as invalid LP field
            # encodings and retain the last known good LP percentage instead of
            # publishing suspicious 25%/0% blips.
            lp_map = {0x00: 0, 0x02: 25, 0x05: 50, 0x07: 75, 0x0A: 100}
            valid_lp_bytes = {0x00, 0x20, 0x50, 0x70, 0xA0}
            raw_lp_byte = raw[5]
            raw_lp = (raw_lp_byte & 0xF0) >> 4
            raw_lp_low = raw_lp_byte & 0x0F

            if raw_lp_low != 0:
                self.last_rejected_lp_byte = raw_lp_byte
                self.last_rejected_lp_reason = "nonzero_low_nibble"
                self.pending_lp_gas_level = None
                self.pending_lp_confirmations = 0
                _LOGGER.debug(
                    "Precision Plex 02AA LP byte rejected from %s sender=%s raw=%s raw_lp_byte=0x%02X raw_lp_hi=0x%X raw_lp_low=0x%X previous_lp=%s",
                    source,
                    f"0x{sender:04X}" if isinstance(sender, int) else None,
                    raw.hex(" "),
                    raw_lp_byte,
                    raw_lp,
                    raw_lp_low,
                    self.lp_gas_level,
                )
            elif raw_lp_byte in valid_lp_bytes and raw_lp in lp_map:
                decoded_lp_level = lp_map[raw_lp]

                # The LP sender is an analog/mechanical pickup, and both our
                # diagnostics and the official app behavior suggest the Wireless
                # TP stream can briefly emit clean-looking but incorrect LP
                # samples. Once a stable LP value is known, require a changed
                # clean LP value to appear in two consecutive accepted 02AA
                # frames before publishing it. This preserves immediate startup
                # population while preventing one-sample 0%/25% blips.
                lp_change_confirmed = (
                    self.lp_gas_level is None
                    or decoded_lp_level == self.lp_gas_level
                    or (
                        self.pending_lp_gas_level == decoded_lp_level
                        and self.pending_lp_confirmations >= 1
                    )
                )

                if lp_change_confirmed:
                    self.raw_lp_byte = raw_lp_byte
                    self.raw_lp_level = raw_lp
                    self.lp_gas_level = decoded_lp_level
                    self.pending_lp_gas_level = None
                    self.pending_lp_confirmations = 0
                    self.last_rejected_lp_reason = None
                    self.raw_battery_state = raw
                    self.available = True
                else:
                    self.pending_lp_gas_level = decoded_lp_level
                    self.pending_lp_confirmations = 1
                    self.last_rejected_lp_byte = raw_lp_byte
                    self.last_rejected_lp_reason = "pending_confirmation"
                    _LOGGER.debug(
                        "Precision Plex 02AA LP clean candidate pending confirmation from %s sender=%s raw=%s raw_lp_byte=0x%02X candidate_lp=%s previous_lp=%s",
                        source,
                        f"0x{sender:04X}" if isinstance(sender, int) else None,
                        raw.hex(" "),
                        raw_lp_byte,
                        decoded_lp_level,
                        self.lp_gas_level,
                    )
            else:
                self.last_rejected_lp_byte = raw_lp_byte
                self.last_rejected_lp_reason = "unknown_high_nibble"
                self.pending_lp_gas_level = None
                self.pending_lp_confirmations = 0
                _LOGGER.debug(
                    "Precision Plex 02AA LP nibble rejected from %s sender=%s raw=%s raw_lp_byte=0x%02X raw_lp_hi=0x%X",
                    source,
                    f"0x{sender:04X}" if isinstance(sender, int) else None,
                    raw.hex(" "),
                    raw_lp_byte,
                    raw_lp,
                )

        if len(raw) >= 9:
            # Controlled Generator app captures from 2026-06-03:
            #   ... 00 04 B5 ... -> Stopped, 120.5 hours
            #   ... 10 04 B5 ... -> Running, 120.5 hours
            #   ... 00 A0 B5 ... -> AutoStart command accepted / transition begins
            #   ... 60 04 B5 ... -> Performing Generator AutoStart
            #   ... 70 04 B5 ... -> Performing Generator AutoStop
            #   ... 20 04 B6 ... -> Will Not Start after failed AutoStart attempts
            # Generator status lives primarily in byte index 6. During one
            # AutoStart transition, the 16-bit word at bytes 6-7 becomes 0x00A0.
            # Generator run time is normally bytes 7-8, big-endian tenths of hours.
            raw_generator_status = raw[6]
            raw_generator_status_word = int.from_bytes(raw[6:8], "big")
            raw_generator_runtime_tenths = int.from_bytes(raw[7:9], "big")

            self.raw_generator_status = raw_generator_status
            self.raw_generator_status_word = raw_generator_status_word

            # Some coaches intermittently set status flag bits while the underlying
            # generator state remains stopped. Known stopped/resting values observed:
            #   0x00 = stopped / recently stopped
            #   0x40 = stopped with idle/resting flag
            #   0x80 = stopped with idle/resting flag
            #   0xC0 = stopped with both observed idle/resting flags
            # Keep raw values for diagnostics, but map these flagged idle states to
            # the same command eligibility as normal stopped.
            generator_status_code = raw_generator_status & 0x7F

            runtime_high_byte = None
            if self.raw_generator_runtime_tenths is not None:
                runtime_high_byte = (self.raw_generator_runtime_tenths >> 8) & 0xFF

            status_is_runtime_artifact = (
                runtime_high_byte is not None
                and raw_generator_status == runtime_high_byte
                and (raw_generator_status_word & 0xFF)
                == (self.raw_generator_runtime_tenths & 0xFF)
            )

            if status_is_runtime_artifact:
                _LOGGER.debug(
                    "Ignoring generator status artifact raw_status=0x%02X runtime=0x%04X raw_word=0x%04X",
                    raw_generator_status,
                    self.raw_generator_runtime_tenths,
                    raw_generator_status_word,
                )
            elif raw_generator_status_word == 0x00A0:
                self.generator_status_key = "auto_start_accepted"
                self.generator_status = "AutoStart Accepted"
            elif raw_generator_status in (0x00, 0x40, 0x80, 0xC0):
                self.generator_status_key = "stopped"
                self.generator_status = "Stopped"
            elif raw_generator_status in (0x10, 0x90):
                self.generator_status_key = "running"
                self.generator_status = "Running"
            elif generator_status_code == 0x50:
                self.generator_status_key = "stop_accepted"
                self.generator_status = "Stop Accepted"
            elif generator_status_code == 0x60:
                self.generator_status_key = "auto_starting"
                self.generator_status = "Performing Generator AutoStart"
            elif generator_status_code == 0x70:
                self.generator_status_key = "auto_stopping"
                self.generator_status = "Performing Generator AutoStop"
            elif generator_status_code == 0x20:
                self.generator_status_key = "will_not_start"
                self.generator_status = "Will Not Start"
            else:
                _LOGGER.warning(
                    "Precision Plex unknown generator status raw_status=0x%02X decoded_status=0x%02X raw_word=0x%04X raw=%s",
                    raw_generator_status,
                    generator_status_code,
                    raw_generator_status_word,
                    raw.hex(" "),
                )

            # Preserve the already-confirmed binary running behavior while the new
            # status sensor exposes managed transitions separately.
            self.generator_running = raw_generator_status in (0x10, 0x90)

            # Avoid overwriting the runtime with transitional command/status words
            # like 0x00A0, which are not actual hour-counter values. v4.3.9 keeps
            # the masked/runtime-stabilized decoder. Field diagnostics showed
            # frames such as 0x04B6 and 0x60B6 where the low byte remained the real
            # runtime low byte while status/flag bits contaminated the high byte.
            if raw_generator_status_word != 0x00A0:
                previous_runtime_tenths = self.raw_generator_runtime_tenths

                b6 = raw[6] if len(raw) > 6 else None
                b7 = raw[7] if len(raw) > 7 else None
                b8 = raw[8] if len(raw) > 8 else None
                b9 = raw[9] if len(raw) > 9 else None

                candidate_6_8 = int.from_bytes(raw[6:8], "big") if len(raw) >= 8 else None
                candidate_7_9 = int.from_bytes(raw[7:9], "big") if len(raw) >= 9 else None
                candidate_8_10 = int.from_bytes(raw[8:10], "big") if len(raw) >= 10 else None
                candidate_7_9_low12 = (((b7 or 0) & 0x0F) << 8 | (b8 or 0)) if b7 is not None and b8 is not None else None
                candidate_7_9_low13 = (((b7 or 0) & 0x1F) << 8 | (b8 or 0)) if b7 is not None and b8 is not None else None
                candidate_7_9_low14 = (((b7 or 0) & 0x3F) << 8 | (b8 or 0)) if b7 is not None and b8 is not None else None

                previous_high_with_current_low = None
                if previous_runtime_tenths is not None and b8 is not None:
                    previous_high_with_current_low = ((previous_runtime_tenths >> 8) << 8) | b8

                accepted_runtime_tenths = raw_generator_runtime_tenths
                decode_mode = "raw_7_9"

                # When the raw 16-bit candidate is implausible but the low byte is
                # consistent with the previously accepted counter high byte, treat
                # byte 7 as status/flag-contaminated and preserve the previous high
                # byte. This is intentionally conservative: it only activates when
                # there is already a valid previous runtime and the reconstructed
                # value is monotonic with a plausible live delta.
                if previous_high_with_current_low is not None:
                    reconstructed_delta = previous_high_with_current_low - previous_runtime_tenths
                    raw_delta = raw_generator_runtime_tenths - previous_runtime_tenths
                    raw_implausible = (
                        raw_generator_runtime_tenths > GENERATOR_RUNTIME_MAX_PLAUSIBLE_TENTHS
                        or raw_delta > GENERATOR_RUNTIME_MAX_JUMP_TENTHS
                    )
                    reconstructed_plausible = (
                        previous_high_with_current_low >= previous_runtime_tenths
                        and reconstructed_delta <= GENERATOR_RUNTIME_MAX_JUMP_TENTHS
                    )
                    if raw_implausible and reconstructed_plausible:
                        accepted_runtime_tenths = previous_high_with_current_low
                        decode_mode = "previous_high_current_low"

                ignore_runtime_reason: str | None = None
                if accepted_runtime_tenths > GENERATOR_RUNTIME_MAX_PLAUSIBLE_TENTHS:
                    ignore_runtime_reason = "implausibly_high"
                elif previous_runtime_tenths is not None and accepted_runtime_tenths < previous_runtime_tenths:
                    ignore_runtime_reason = "decreasing"
                elif (
                    previous_runtime_tenths is not None
                    and accepted_runtime_tenths - previous_runtime_tenths
                    > GENERATOR_RUNTIME_MAX_JUMP_TENTHS
                ):
                    ignore_runtime_reason = "implausible_jump"

                decision = ignore_runtime_reason or "accepted"

                previous_low_byte = (previous_runtime_tenths & 0xFF) if previous_runtime_tenths is not None else None
                low_byte_delta = (b8 - previous_low_byte) if b8 is not None and previous_low_byte is not None else None

                # Keep runtime validation conservative. Dirty 02AA samples can
                # briefly produce decreasing or implausibly high runtime candidates.
                # Retain the last known good runtime unless the candidate is monotonic
                # and plausible.
                # Runtime recovery is normal production behavior.
                # Diagnostic logging for candidate selection was intentionally removed
                # after validation to keep normal Home Assistant logs quiet.

                if ignore_runtime_reason is None:
                    self.raw_generator_runtime_tenths = accepted_runtime_tenths
                    self.generator_runtime_hours = accepted_runtime_tenths / 10
                    self.ignored_generator_runtime_tenths = None
                    self.ignored_generator_runtime_reason = None
                else:
                    self.ignored_generator_runtime_tenths = raw_generator_runtime_tenths
                    self.ignored_generator_runtime_reason = ignore_runtime_reason

            self.raw_battery_state = raw
            self.available = True

        self.received_02aa_count += 1
        self.last_valid_02aa_time = dt_util.utcnow()
        self.last_valid_packet_time = self.last_valid_02aa_time
        self.last_valid_packet_source = source

        _LOGGER.debug(
            "Precision Plex 02AA decoded from %s sender=%s raw=%s coach_voltage=%s fresh_water_level=%s raw_fresh=%s grey_water_level=%s raw_grey=%s black_water_level=%s raw_black=%s lp_gas_level=%s raw_lp=%s generator_running=%s generator_runtime_hours=%s raw_generator_status=%s raw_generator_status_word=%s raw_generator_runtime_tenths=%s",
            source,
            f"0x{sender:04X}" if isinstance(sender, int) else None,
            raw.hex(" "),
            self.coach_voltage,
            self.fresh_water_level,
            f"0x{self.raw_fresh_level:X}" if isinstance(self.raw_fresh_level, int) else None,
            self.grey_water_level,
            f"0x{self.raw_grey_level:X}" if isinstance(self.raw_grey_level, int) else None,
            self.black_water_level,
            f"0x{self.raw_black_level:X}" if isinstance(self.raw_black_level, int) else None,
            self.lp_gas_level,
            f"0x{self.raw_lp_level:X}" if isinstance(self.raw_lp_level, int) else None,
            self.generator_running,
            self.generator_runtime_hours,
            f"0x{self.raw_generator_status:02X}" if isinstance(self.raw_generator_status, int) else None,
            f"0x{self.raw_generator_status_word:04X}" if isinstance(self.raw_generator_status_word, int) else None,
            self.raw_generator_runtime_tenths,
        )

        if not self.hass.loop.is_closed():
            self.hass.loop.call_soon_threadsafe(self._notify_listeners)

    async def _async_disconnect(self) -> None:
        """Disconnect the BLE client."""
        client = self._client
        self._client = None

        if client is not None and client.is_connected:
            try:
                _LOGGER.debug("Disconnecting Precision Plex BLE client")
                await client.disconnect()
            except BLE_EXCEPTIONS as err:
                _LOGGER.debug(
                    "Error disconnecting from Precision Plex %s: %r",
                    self.address,
                    err,
                )
