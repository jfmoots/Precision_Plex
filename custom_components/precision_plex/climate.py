"""Home Assistant thermostats for Precision Plex coaches with verified HVAC controls."""

from __future__ import annotations

from typing import Any

import voluptuous as vol

from homeassistant.components.climate import ClimateEntity, ClimateEntityFeature, HVACAction, HVACMode
from homeassistant.components.climate.const import (
    ATTR_FAN_MODE,
    ATTR_HVAC_MODE,
    DOMAIN as CLIMATE_DOMAIN,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import ATTR_TEMPERATURE, UnitOfTemperature
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_platform, service
from homeassistant.helpers.device_registry import CONNECTION_BLUETOOTH
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN
from .hvac import FAN_MODES, HEAT_SOURCES, MAX_SETPOINT, MIN_SETPOINT, PrecisionPlexHvacControl

_SET_HVAC_SCHEMA = {
    vol.Optional(ATTR_HVAC_MODE): vol.In((HVACMode.OFF, HVACMode.COOL, HVACMode.HEAT)),
    vol.Optional("temperature_f"): vol.All(
        vol.Coerce(int), vol.Range(min=MIN_SETPOINT, max=MAX_SETPOINT),
    ),
    vol.Optional(ATTR_FAN_MODE): vol.In(tuple(FAN_MODES.values())),
}


def async_register_hvac_action(hass: HomeAssistant) -> None:
    """Register a single action for coordinated HVAC changes."""
    if hasattr(service, "async_register_platform_entity_service"):
        service.async_register_platform_entity_service(
            hass, DOMAIN, "set_hvac", entity_domain=CLIMATE_DOMAIN,
            func="async_set_hvac", schema=_SET_HVAC_SCHEMA,
        )


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback,
) -> None:
    """Add one climate entity for each verified zone on this coach."""
    if not hasattr(service, "async_register_platform_entity_service"):
        entity_platform.async_get_current_platform().async_register_entity_service(
            "set_hvac", _SET_HVAC_SCHEMA, "async_set_hvac",
        )
    coordinator = hass.data[DOMAIN][entry.entry_id]
    control = PrecisionPlexHvacControl(coordinator)
    async_add_entities(
        PrecisionPlexClimate(control, coordinator, zone) for zone in control.zones
    )


class PrecisionPlexClimate(ClimateEntity):
    """Thermostat with LIN-reported state and Bluetooth commands."""

    _attr_has_entity_name = True
    _attr_should_poll = False
    _attr_hvac_modes = [HVACMode.OFF, HVACMode.COOL, HVACMode.HEAT]
    _attr_min_temp = MIN_SETPOINT
    _attr_max_temp = MAX_SETPOINT
    _attr_target_temperature_step = 1
    _attr_precision = 1
    _enable_turn_on_off_backwards_compatibility = False

    def __init__(self, control: PrecisionPlexHvacControl, coordinator: Any, zone: int) -> None:
        self._control = control
        self._coordinator = coordinator
        self._zone = zone
        profile = control.zones[zone]
        cycle = profile["mode_cycle"]
        self._cool = cycle[0]
        self._off = cycle[1]
        self._heat_sources = {label: code for code, label in HEAT_SOURCES.items() if code in cycle}
        self._attr_name = f"{profile['name']} HVAC"
        self._attr_unique_id = f"{coordinator.address}_hvac_zone_{zone}"
        self._attr_device_info = {
            "identifiers": {(DOMAIN, coordinator.address)},
            "connections": {(CONNECTION_BLUETOOTH, coordinator.address)},
            "name": "Precision Plex",
            "manufacturer": "Precision Circuits",
        }

    async def async_added_to_hass(self) -> None:
        """Follow live LIN state, including edits at the touchscreen."""
        await super().async_added_to_hass()
        self.async_on_remove(self._coordinator.async_add_listener(self.async_write_ha_state))

    @property
    def available(self) -> bool:
        state = self._control.state(self._zone)
        return state is not None and state.mode in self._control.zones[self._zone]["mode_cycle"]

    def _room_temperature(self) -> float | None:
        state = self._control.state(self._zone)
        return state.room if state is not None else None

    def _target_temperature(self) -> float | None:
        state = self._control.state(self._zone)
        return state.target if state is not None else None

    if hasattr(ClimateEntity, "native_current_temperature"):
        _attr_native_temperature_unit = UnitOfTemperature.FAHRENHEIT
        native_current_temperature = property(_room_temperature)
        native_target_temperature = property(_target_temperature)
    else:
        _attr_temperature_unit = UnitOfTemperature.FAHRENHEIT
        current_temperature = property(_room_temperature)
        target_temperature = property(_target_temperature)

    @property
    def hvac_mode(self) -> HVACMode | None:
        state = self._control.state(self._zone)
        if state is None:
            return None
        if state.mode == self._off:
            return HVACMode.OFF
        if state.mode == self._cool:
            return HVACMode.COOL
        return HVACMode.HEAT if state.mode in self._heat_sources.values() else None

    @property
    def hvac_action(self) -> HVACAction | None:
        state = self._control.state(self._zone)
        if state is None:
            return None
        if state.mode == self._off:
            return HVACAction.FAN if state.operating_state in (
                "fan_low_running", "fan_high_running",
            ) else HVACAction.OFF
        if state.operating_state in ("cooling_active_low", "cooling_active_high"):
            return HVACAction.COOLING
        if state.request_phase == "furnace_heat_active" or state.operating_state in (
            "heat_pump_active_low", "heat_pump_active_high_candidate",
        ):
            return HVACAction.HEATING
        if state.operating_state in ("fan_low_running", "fan_high_running"):
            return HVACAction.FAN
        return HVACAction.IDLE

    @property
    def fan_modes(self) -> list[str] | None:
        state = self._control.state(self._zone)
        return [FAN_MODES[code] for code in state.fan_cycle] if state and state.fan_cycle else None

    @property
    def fan_mode(self) -> str | None:
        state = self._control.state(self._zone)
        if state is not None and state.selected_fan in state.fan_cycle:
            return FAN_MODES[state.selected_fan]
        return None

    @property
    def preset_modes(self) -> list[str] | None:
        return list(self._heat_sources) if len(self._heat_sources) > 1 else None

    @property
    def preset_mode(self) -> str | None:
        state = self._control.state(self._zone)
        return HEAT_SOURCES.get(state.mode) if state and self.preset_modes else None

    @property
    def supported_features(self) -> ClimateEntityFeature:
        features = ClimateEntityFeature.TARGET_TEMPERATURE | ClimateEntityFeature.TURN_OFF
        if self.fan_modes:
            features |= ClimateEntityFeature.FAN_MODE
        if self.preset_modes:
            features |= ClimateEntityFeature.PRESET_MODE
        return features

    def _mode_target(self, hvac_mode: HVACMode) -> str | int:
        try:
            return {HVACMode.OFF: self._off, HVACMode.COOL: self._cool, HVACMode.HEAT: "heat"}[hvac_mode]
        except KeyError as err:
            raise HomeAssistantError("This HVAC mode is unavailable") from err

    async def async_set_hvac_mode(self, hvac_mode: HVACMode) -> None:
        await self._control.async_set_mode(self._zone, self._mode_target(hvac_mode))

    async def async_turn_off(self) -> None:
        await self.async_set_hvac_mode(HVACMode.OFF)

    async def async_set_temperature(self, **kwargs: Any) -> None:
        mode = kwargs.get(ATTR_HVAC_MODE)
        if (temperature := kwargs.get(ATTR_TEMPERATURE)) is None:
            if mode is not None:
                await self.async_set_hvac_mode(mode)
            return
        await self._control.async_set_temperature(
            self._zone, round(temperature), self._mode_target(mode) if mode is not None else None,
        )

    @staticmethod
    def _fan_target(fan_mode: str) -> int:
        for code, label in FAN_MODES.items():
            if label == fan_mode:
                return code
        raise HomeAssistantError("This fan mode is unavailable")

    async def async_set_hvac(
        self, *, hvac_mode: HVACMode | None = None, temperature_f: int | None = None,
        fan_mode: str | None = None,
    ) -> None:
        """Apply the supplied settings as one confirmed request."""
        if hvac_mode is None and temperature_f is None and fan_mode is None:
            raise HomeAssistantError("Select at least one HVAC setting")
        await self._control.async_apply(
            self._zone,
            mode=self._mode_target(hvac_mode) if hvac_mode is not None else None,
            target=temperature_f,
            fan=self._fan_target(fan_mode) if fan_mode is not None else None,
        )

    async def async_set_fan_mode(self, fan_mode: str) -> None:
        await self._control.async_set_fan(self._zone, self._fan_target(fan_mode))

    async def async_set_preset_mode(self, preset_mode: str) -> None:
        if not self.preset_modes or preset_mode not in self._heat_sources:
            raise HomeAssistantError("This heat source is unavailable")
        await self._control.async_set_mode(self._zone, self._heat_sources[preset_mode])
