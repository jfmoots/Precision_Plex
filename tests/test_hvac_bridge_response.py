"""Validate optional bridge HVAC responses without invoking real services."""

import asyncio
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, Mock, PropertyMock, patch

from homeassistant.exceptions import HomeAssistantError

from custom_components.precision_plex import climate, lin_transport


class TestHvacBridgeResponses(IsolatedAsyncioTestCase):
    def make_transport(self, response):
        transport = object.__new__(lin_transport.PrecisionPlexLinTelemetry)
        transport._command_action = Mock(return_value="bridge_hvac_ble")

        async def call(_domain, _service, data, **kwargs):
            self.assertTrue(kwargs["blocking"])
            self.assertTrue(kwargs["return_response"])
            return {"request_id": data["request_id"], **response}

        transport.hass = SimpleNamespace(services=SimpleNamespace(async_call=AsyncMock(side_effect=call)))
        return transport

    async def test_only_correlated_explicit_zero_write_not_sent_allows_fallback(self):
        transport = self.make_transport({"status": "not_sent", "writes": 0})
        self.assertFalse(await transport.async_hvac_ble_command(1, {"target": 73}))

    async def test_confirmed_and_already_results(self):
        for status, writes in (("confirmed", 1), ("confirmed", 7), ("already", 0)):
            with self.subTest(status=status, writes=writes):
                transport = self.make_transport({"status": status, "writes": writes})
                self.assertTrue(await transport.async_hvac_ble_command(1, {"target": 73}))

    async def test_uncertain_and_malformed_responses_fail_without_fallback(self):
        for response in (
            {"request_id": "another-request", "status": "not_sent", "writes": 0},
            {"status": "not_sent", "writes": 1},
            {"status": "confirmed", "writes": 0},
            {"status": "confirmed", "writes": 8},
            {"status": "already", "writes": 1},
            {"status": "not_sent", "writes": False},
            {"status": "not_sent", "writes": "0"},
            {"status": "unknown", "writes": 0},
            {},
        ):
            with self.subTest(response=response):
                transport = self.make_transport(response)
                with self.assertRaisesRegex(HomeAssistantError, "outcome is unknown"):
                    await transport.async_hvac_ble_command(1, {"target": 73})

    async def test_busy_and_rejected_do_not_enable_pi_fallback(self):
        for status in ("busy", "rejected"):
            transport = self.make_transport({"status": status, "writes": 0, "reason": "owner active"})
            with self.assertRaisesRegex(HomeAssistantError, "owner active"):
                await transport.async_hvac_ble_command(1, {"target": 73})

    async def test_timeout_is_unknown_and_never_retried(self):
        transport = self.make_transport({})
        transport.hass.services.async_call.side_effect = asyncio.TimeoutError
        with self.assertRaisesRegex(HomeAssistantError, "outcome is unknown"):
            await transport.async_hvac_ble_command(1, {"target": 73})
        transport.hass.services.async_call.assert_awaited_once()

    async def test_unavailable_action_does_not_dispatch(self):
        transport = self.make_transport({})
        transport._command_action.return_value = None
        with self.assertRaisesRegex(HomeAssistantError, "unavailable"):
            await transport.async_hvac_ble_command(1, {"target": 73})
        transport.hass.services.async_call.assert_not_awaited()

    async def test_bridge_capability_requires_a_fresh_explicit_advertisement(self):
        transport = self.make_transport({})
        for fresh, advertised, expected in ((True, True, True), (True, False, False), (False, True, False)):
            transport._snapshot = {"hvac_ble_capable": advertised}
            with patch.object(lin_transport.PrecisionPlexLinTelemetry, "snapshot_fresh", new_callable=PropertyMock, return_value=fresh):
                self.assertEqual(transport.hvac_ble_capable, expected)

    async def test_combined_action_registration(self):
        register = Mock()
        hass = object()
        with patch.object(climate, "service", SimpleNamespace(async_register_platform_entity_service=register)):
            climate.async_register_hvac_action(hass)
        args, kwargs = register.call_args
        self.assertEqual(args, (hass, "precision_plex", "set_hvac"))
        self.assertEqual(kwargs["func"], "async_set_hvac")
        self.assertEqual(kwargs["entity_domain"], "climate")
