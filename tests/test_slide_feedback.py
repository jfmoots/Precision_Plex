"""Stationary regression coverage for slide feedback loss and command gating."""

import asyncio
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, Mock, patch

from homeassistant.exceptions import HomeAssistantError

from custom_components.precision_plex import cover


class TestSlideFeedback(IsolatedAsyncioTestCase):
    def make_cover(self, key="sofa_slide"):
        entity = object.__new__(cover.PrecisionPlexTimedCover)
        entity._plex_description = SimpleNamespace(key=key, name=key)
        entity._signed_retracted_counts = (-1000, 1000)
        entity._signed_extended_counts = (1000, -1000)
        entity._quadrature_extended_total = None
        entity._read_signed_motor_counts = Mock(return_value=None)
        entity._estimated_position = 61.0
        entity._motion_direction = "in"
        entity._last_position_update_at = 0.0
        entity._motion_verification_failed = False
        entity._motion_verification_reason = None
        entity._motion_verification_failed_at = None
        entity.async_write_ha_state = Mock()
        entity._async_start_hold = AsyncMock()
        entity._command_lock = asyncio.Lock()
        return entity

    async def test_all_calibrated_slide_entry_points_reject_missing_feedback(self):
        for key in ("bed_slide", "sofa_slide", "wardrobe_slide"):
            for operation, kwargs in (
                ("async_open_cover", {}),
                ("async_close_cover", {}),
                ("async_set_cover_position", {"position": 0}),
            ):
                with self.subTest(slide=key, operation=operation):
                    entity = self.make_cover(key)
                    with self.assertRaisesRegex(HomeAssistantError, "encoder feedback is missing"):
                        await getattr(entity, operation)(**kwargs)
                    entity._async_start_hold.assert_not_awaited()
                    self.assertEqual(entity._estimated_position, 61)
                    self.assertEqual(entity._motion_verification_reason, "encoder_feedback_missing")

    async def test_shared_hold_entry_rejects_jog_before_dispatch(self):
        entity = self.make_cover()
        entity._async_stop_hold_task = AsyncMock()
        with self.assertRaises(HomeAssistantError):
            await cover.PrecisionPlexTimedCover._async_start_hold(
                entity, "in", b"release", b"hold", 5
            )
        entity._async_stop_hold_task.assert_not_awaited()

    async def test_missing_feedback_freezes_position_and_recovers_from_counts(self):
        entity = self.make_cover()
        entity._read_quadrature_sync_error = Mock(return_value=0)
        entity._last_quadrature_total = None
        entity._quadrature_full_travel = Mock(return_value=2000)
        entity._update_estimated_position()
        self.assertEqual(entity._estimated_position, 61)
        self.assertEqual(entity._position_source, "quadrature_unavailable")
        entity._read_signed_motor_counts.return_value = (0, 0)
        entity._update_estimated_position()
        self.assertEqual(entity._estimated_position, 50)
        self.assertEqual(entity._position_source, "quadrature")
        self.assertFalse(entity._encoder_feedback_missing())

    async def test_missing_feedback_aborts_even_a_short_command(self):
        entity = self.make_cover()
        stop = asyncio.Event()
        await entity._async_verify_quadrature_motion(stop, 0.5)
        self.assertTrue(stop.is_set())
        self.assertEqual(entity._motion_verification_reason, "encoder_feedback_missing")

    async def test_loss_after_successful_verification_stops_command(self):
        entity = self.make_cover()
        entity._read_signed_motor_counts.return_value = (-1000, 1000)
        stop = asyncio.Event()
        with patch.object(cover, "MOTION_VERIFICATION_SECONDS", 0.01):
            task = asyncio.create_task(entity._async_verify_quadrature_motion(stop, 10))
            await asyncio.sleep(0.02)
            entity._read_signed_motor_counts.return_value = (-900, 900)
            await asyncio.sleep(0.3)
            self.assertFalse(stop.is_set())
            entity._read_signed_motor_counts.return_value = None
            await asyncio.wait_for(task, 1)
        self.assertTrue(stop.is_set())
        self.assertEqual(entity._motion_verification_reason, "encoder_feedback_missing")

    async def test_failed_start_with_valid_counts_still_aborts(self):
        entity = self.make_cover()
        entity._read_signed_motor_counts.return_value = (0, 0)
        stop = asyncio.Event()
        with patch.object(cover, "MOTION_VERIFICATION_SECONDS", 0.01):
            await asyncio.wait_for(entity._async_verify_quadrature_motion(stop, 10), 1)
        self.assertTrue(stop.is_set())
        self.assertEqual(entity._motion_verification_reason, "no_quadrature_movement")

    async def test_uncalibrated_timed_cover_keeps_existing_behavior(self):
        entity = self.make_cover()
        entity._signed_retracted_counts = entity._signed_extended_counts = None
        entity._read_float_state = Mock(return_value=None)
        entity._require_encoder_feedback()
        stop = asyncio.Event()
        await entity._async_verify_quadrature_motion(stop, 10)
        self.assertFalse(stop.is_set())
