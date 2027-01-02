"""Check both cover variants with a simulated transport and clock."""
import asyncio
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, Mock, patch

from custom_components.precision_plex import cover
from custom_components.precision_plex.motion import MotionEnd, MotionResult


class TimedSlides(IsolatedAsyncioTestCase):
    async def test_timed_controls(self):
        for cls in (cover.PrecisionPlexTimedCover, cover.PrecisionPlexCleanNativeCover):
            for d in cover.COVERS:
                if d.key == "awning":
                    continue
                with self.subTest(key=d.key, entity=cls.__name__), patch.object(cover, "time") as clock:
                    clock.monotonic.return_value = 100.0
                    durations = []

                    async def send(**kwargs):
                        durations.append(kwargs["max_duration_seconds"])
                        clock.monotonic.return_value += durations[-1] + 0.4
                        return MotionResult(MotionEnd.DURATION_COMPLETE, "lin")

                    coordinator = SimpleNamespace(
                        address="offline", set_provisional_states=Mock(),
                        async_write_hold_stream=send, is_bit_on=Mock(return_value=False),
                        runtime_settings={d.out_seconds_setting_key: 40, d.in_seconds_setting_key: 20},
                    )
                    coordinator.runtime_settings[d.key + "_open_padding_seconds"] = 2
                    coordinator.runtime_settings[d.key + "_close_padding_seconds"] = 1
                    entity = cls(coordinator, None, d)
                    entity.async_write_ha_state = Mock()
                    entity.async_get_last_state = AsyncMock(return_value=SimpleNamespace(
                        attributes={"current_position": 25, "quadrature_signed_extended_counts": [10, 20],
                                    "quadrature_signed_retracted_counts": [0, 0]}))
                    await entity._async_restore_last_position()
                    self.assertFalse(entity.assumed_state)
                    await entity.async_open_cover()
                    await entity._hold_task
                    self.assertEqual(entity.current_cover_position, 100)
                    await entity.async_open_cover()
                    await entity.async_set_cover_position(position=50)
                    await entity._hold_task
                    self.assertEqual(entity.current_cover_position, 50)
                    await entity.async_close_cover()
                    await entity._hold_task
                    await entity.async_close_cover()
                    self.assertEqual(durations, [32, 10, 11])
                    for endpoint in (100, 0):
                        await entity.async_set_cover_position(position=endpoint)
                        await entity._hold_task
                    self.assertEqual(durations[-2:], [42, 21])
                    await entity.async_jog("out")
                    await entity._hold_task
                    self.assertEqual(durations[-1], 5)
                    await entity.async_reset_estimated_position(25)

                    async def wait_for_stop(**kwargs):
                        await kwargs["stop_event"].wait()
                        return MotionResult(MotionEnd.STOPPED, "lin")

                    coordinator.async_write_hold_stream = wait_for_stop
                    await entity.async_open_cover()
                    await asyncio.sleep(0)
                    clock.monotonic.return_value += 4
                    await entity.async_stop_cover()
                    self.assertEqual(entity.current_cover_position, 35)
                    self.assertIsNone(entity._hold_task)

    async def test_position_storage(self):
        for d in cover.COVERS[1:]:
            with self.subTest(key=d.key):
                disk = {}
                store = SimpleNamespace(
                    async_load=AsyncMock(side_effect=lambda: disk.copy()),
                    async_delay_save=lambda fn, delay: disk.update(fn()),
                )
                def fresh(attrs):
                    entity = cover.PrecisionPlexCleanNativeCover(
                        SimpleNamespace(address="offline", runtime_settings={}), None, d)
                    entity.async_write_ha_state = Mock()
                    entity._position_store = store
                    entity.async_get_last_state = AsyncMock(return_value=SimpleNamespace(
                        state="unavailable", attributes=attrs))
                    return entity

                entity = fresh({"estimated_position": 93.3, "current_position": 93})
                await entity._async_restore_last_position()
                entity._queue_position_save()
                self.assertEqual(disk["position"], 93.3)
                await entity.async_reset_estimated_position(100)
                for attrs in ({}, {"current_position": 0}):
                    restored = fresh(attrs)
                    await restored._async_restore_last_position()
                    self.assertEqual(restored.current_cover_position, 100)
                    self.assertIsNone(restored._hold_task)
                await restored.async_reset_estimated_position(0)
                self.assertEqual(disk["position"], 0)

    async def test_adaptive_positioning(self):
        for cls in (cover.PrecisionPlexTimedCover, cover.PrecisionPlexCleanNativeCover):
            for d in cover.COVERS:
                with self.subTest(key=d.key, entity=cls.__name__):
                    coordinator = SimpleNamespace(
                        address="offline", lin=SimpleNamespace(can_full_installation=True),
                        runtime_settings={d.out_seconds_setting_key: 40, d.in_seconds_setting_key: 20},
                    )
                    entity = cls(coordinator, None, d)
                    name = "bedroom" if d.key == "bed_slide" else d.key.split("_")[0]
                    obs = SimpleNamespace(state="Interrupted", attributes={
                        "source": f"sensor.precision_plex_lin_receiver_{name}_can_travel",
                        "extend_runs": [29, 30, 31], "extend": 30,
                        "retract_runs": [15, 16], "retract": 16,
                    })
                    get = Mock(return_value=obs)
                    entity.hass = SimpleNamespace(states=SimpleNamespace(get=get))
                    if d.key == "awning":
                        self.assertEqual(entity._out_full_seconds(), 40)
                        get.assert_not_called()
                        continue
                    entity._async_start_hold = AsyncMock()
                    entity._estimated_position = 25
                    await entity.async_set_cover_position(position=75)
                    args = entity._async_start_hold.await_args.kwargs
                    self.assertEqual(args["max_duration_seconds"], 15)
                    get.assert_called_with(f"sensor.precision_plex_{name}_travel_observer")
                    self.assertEqual(entity._in_full_seconds(), 20)
                    obs.attributes["retract_runs"].append(17)
                    await entity.async_set_cover_position(position=15)
                    self.assertAlmostEqual(entity._async_start_hold.await_args.kwargs["max_duration_seconds"], 1.6)
                    with patch.object(cover, "time") as clock:
                        entity._last_position_update_at = 100
                        entity._motion_direction = "out"
                        clock.monotonic.return_value = 103
                        entity._update_estimated_position()
                        self.assertAlmostEqual(entity._estimated_position, 35)
                        entity._motion_direction = "in"
                        clock.monotonic.return_value = 104.6
                        entity._update_estimated_position()
                        self.assertAlmostEqual(entity._estimated_position, 25)
                    entity._motion_direction = None
                    self.assertAlmostEqual(entity._remaining_open_seconds(), 30)
                    self.assertAlmostEqual(entity._remaining_close_seconds(), 5)
                    for bad in (None, [30,30,42], [30,30,float("nan")], [30,30,"x"]):
                        obs.attributes["extend_runs"] = bad
                        self.assertEqual(entity._out_full_seconds(), 40)
                    obs.state = "unavailable"
                    self.assertEqual(entity._in_full_seconds(), 20)
