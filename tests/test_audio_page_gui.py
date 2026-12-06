"""Opt-in audio widgets. All audio calls and worker scheduling are mocked."""

import os
from dataclasses import replace
from unittest.mock import Mock

import pytest
from gi.repository import Adw, GLib, Gtk

from hyprmod.core import audio
from hyprmod.pages.audio import AudioPage

pytestmark = pytest.mark.skipif(
    os.environ.get("ATTUNE_GUI_SMOKE") != "1" or os.environ.get("GDK_BACKEND") != "broadway",
    reason="opt-in isolated Broadway widgets",
)

SPEAKERS = audio.AudioSink(
    1,
    "speakers",
    "Same <b>name</b> & text",
    True,
    ("front-left", "front-right"),
    (32768, 16384),
    False,
)
HEADPHONES = audio.AudioSink(
    2,
    "headphones",
    SPEAKERS.description,
    True,
    ("front-left", "front-right"),
    (49152, 49152),
    True,
)
UNAVAILABLE = audio.AudioSink(3, "disconnected", "Disconnected", False, ("mono",), (65536,), False)
SNAPSHOT = audio.AudioSnapshot((SPEAKERS, HEADPHONES, UNAVAILABLE), SPEAKERS.name, "first")
WIDE_OUTPUT = replace(
    SPEAKERS,
    channels=tuple(f"aux{i}" for i in range(32)),
    volume=(88474, *range(1, 32)),
)


@pytest.fixture(autouse=True)
def level_writes(monkeypatch):
    volume = Mock(return_value=SNAPSHOT)
    mute = Mock(return_value=SNAPSHOT)
    monkeypatch.setattr(audio, "set_volume", volume)
    monkeypatch.setattr(audio, "set_mute", mute)
    return volume, mute


@pytest.fixture
def built(monkeypatch):
    Adw.init()
    observe = Mock(return_value=SNAPSHOT)
    select = Mock(return_value=audio.AudioSnapshot(SNAPSHOT.sinks, HEADPHONES.name, "second"))
    monkeypatch.setattr(audio, "observe", observe)
    monkeypatch.setattr(audio, "select_default", select)
    workers = []
    completions = []

    def thread(*, target, daemon):
        assert daemon is False
        return Mock(start=lambda: workers.append(target))

    def idle(callback, *args):
        completions.append(lambda: callback(*args))
        return len(completions)

    monkeypatch.setattr("hyprmod.pages.audio.threading.Thread", thread)
    monkeypatch.setattr(GLib, "idle_add", idle)
    page = AudioPage()
    view = page.build(Adw.HeaderBar())
    yield page, view, observe, select, workers, completions
    page.close()


def finish(built):
    *_, workers, completions = built
    workers.pop(0)()
    completions.pop(0)()


def load(built):
    built[0].ensure_loaded()
    finish(built)


class TestAudioPage:
    def test_sink_fixture_fields(self):
        assert tuple(SPEAKERS.__dataclass_fields__) == (
            "index",
            "name",
            "description",
            "available",
            "channels",
            "volume",
            "muted",
        )
        assert SPEAKERS.channels == ("front-left", "front-right")
        assert SPEAKERS.volume == (32768, 16384)
        assert SPEAKERS.muted is False

    def test_build_has_no_external_effect(self, built):
        page, view, observe, select, workers, completions = built
        assert isinstance(view, Adw.ToolbarView)
        assert "Not observed" in page._status.get_label()
        observe.assert_not_called()
        select.assert_not_called()
        assert not workers and not completions

    def test_loading_has_one_worker_and_no_gtk_completion_in_worker(self, built):
        page, _, observe, select, workers, completions = built
        page.ensure_loaded()
        page.refresh()
        page.ensure_loaded()
        assert len(workers) == 1
        assert not page._refresh_button.get_sensitive()
        workers.pop()()
        assert page._loading
        assert not page._buttons
        assert len(completions) == 1
        completions.pop()()
        assert not page._loading
        assert page._refresh_button.get_sensitive()
        observe.assert_called_once_with(cancel_event=page._cancel_event)
        select.assert_not_called()

    def test_literal_disambiguated_rows_and_only_button_writes(self, built):
        page, _, _, select, _, _ = built
        load(built)
        assert len(page._rows) == 3
        for row, sink in zip(page._rows, SNAPSHOT.sinks, strict=True):
            assert row.get_title() == sink.description
            assert not row.get_use_markup()
            assert sink.name in row.get_subtitle()
            assert row.get_activatable_widget() is None
            row.emit("activated")
            row.grab_focus()
        select.assert_not_called()
        assert "Current default" in page._rows[0].get_subtitle()
        assert "Available" in page._rows[1].get_subtitle()
        assert "Unavailable" in page._rows[2].get_subtitle()
        assert not page._buttons[2].get_sensitive()
        page._buttons[2].emit("clicked")
        assert not built[4]
        page._buttons[1].emit("clicked")
        assert all(not button.get_sensitive() for button in page._buttons)
        page._buttons[0].emit("clicked")
        page.refresh()
        assert len(built[4]) == 1
        finish(built)
        select.assert_called_once_with(HEADPHONES, cancel_event=page._cancel_event)
        assert page._snapshot.default_name == HEADPHONES.name
        assert "Live selection verified" in page._status.get_label()

    @pytest.mark.parametrize("default", [None, "outside_inventory"])
    @pytest.mark.parametrize("empty", [False, True])
    def test_unknown_missing_default_and_empty_inventory(self, built, default, empty):
        page, _, observe, *_ = built
        observe.return_value = audio.AudioSnapshot(() if empty else SNAPSHOT.sinks, default, "now")
        load(built)
        text = page._status.get_label()
        assert ("unknown" if default is None else "not in output inventory") in text
        assert ("No audio outputs reported" in text) is empty
        assert len(page._buttons) == (0 if empty else 3)

    @pytest.mark.parametrize(
        "error",
        [
            "Audio server unavailable <offline> & retry",
            "pactl returned malformed audio JSON.",
            "Audio selection outcome is unknown and may have applied.",
        ],
    )
    def test_failed_refresh_stales_old_results_and_retry_restores_actions(self, built, error):
        page, _, observe, select, *_ = built
        load(built)
        old_button = page._buttons[1]
        observe.side_effect = audio.AudioError(error)
        page.refresh()
        finish(built)
        assert page._stale
        assert "Stale observation retained" in page._status.get_label()
        assert error in page._status.get_label()
        assert not page._status.get_use_markup()
        assert all(not button.get_sensitive() for button in page._buttons)
        assert all(not control.get_sensitive() for control in page._level_controls)
        old_button.emit("clicked")
        page._buttons[1].emit("clicked")
        assert not built[4]
        select.assert_not_called()
        observe.side_effect = None
        page._refresh_button.emit("clicked")
        finish(built)
        assert not page._stale
        assert page._buttons[1].get_sensitive()
        old_button.emit("clicked")
        assert not built[4]

    def test_initial_failure_is_unknown_and_retryable(self, built):
        page, _, observe, *_ = built
        observe.side_effect = audio.AudioError("service unavailable")
        load(built)
        assert "No observation available; current default unknown" in page._status.get_label()
        assert not page._buttons
        assert page._refresh_button.get_sensitive()
        observe.side_effect = None
        load(built)
        assert page._snapshot is SNAPSHOT

    def test_entry_refreshes_external_changes_and_retires_old_buttons(self, built):
        page, _, observe, select, *_ = built
        load(built)
        old_button = page._buttons[1]
        changed = audio.AudioSnapshot((HEADPHONES,), HEADPHONES.name, "external")
        observe.return_value = changed
        page.ensure_loaded()
        old_button.emit("clicked")
        finish(built)
        old_button.emit("clicked")
        select.assert_not_called()
        assert observe.call_count == 2
        assert page._snapshot is changed
        assert "external" in page._status.get_label()

    def test_rebuild_retires_captured_row_callback_without_query(self, built):
        page, _, observe, select, *_ = built
        load(built)
        old_button = page._buttons[1]
        page.build(Adw.HeaderBar())
        old_button.emit("clicked")
        select.assert_not_called()
        assert observe.call_count == 1
        page._buttons[1].emit("clicked")
        finish(built)
        assert select.call_count == 1

    def test_already_default_uses_backend_verified_noop_snapshot(self, built):
        page, _, _, select, *_ = built
        load(built)
        fresh = audio.AudioSnapshot(SNAPSHOT.sinks, SPEAKERS.name, "verified no-op")
        select.return_value = fresh
        page._buttons[0].emit("clicked")
        finish(built)
        select.assert_called_once_with(SPEAKERS, cancel_event=page._cancel_event)
        assert page._snapshot is fresh
        assert "verified no-op" in page._status.get_label()

    def test_selection_failure_requires_refresh_not_blind_retry(self, built):
        page, _, _, select, *_ = built
        load(built)
        select.side_effect = audio.AudioError("Outcome unknown <may have applied> & refresh")
        page._buttons[1].emit("clicked")
        finish(built)
        assert "Outcome unknown <may have applied> & refresh" in page._status.get_label()
        assert "Live selection failed" in page._status.get_label()
        assert page._stale
        page._buttons[1].emit("clicked")
        assert not built[4]
        page.refresh()
        finish(built)
        assert not page._stale

    def test_thread_start_failure_is_retryable(self, built, monkeypatch):
        page = built[0]
        with monkeypatch.context() as scoped:
            scoped.setattr(
                "hyprmod.pages.audio.threading.Thread",
                Mock(return_value=Mock(start=Mock(side_effect=RuntimeError("<no thread>")))),
            )
            page.ensure_loaded()
            built[5].pop()()
        assert not page._loading
        assert "<no thread>" in page._status.get_label()
        assert page._refresh_button.get_sensitive()
        load(built)
        assert page._snapshot is SNAPSHOT

    @pytest.mark.parametrize("selection", [False, True])
    def test_close_cancels_and_ignores_late_completion(self, built, selection):
        page = built[0]
        if selection:
            load(built)
            old_button = page._buttons[1]
            old_button.emit("clicked")
        else:
            page.ensure_loaded()
        built[4].pop()()
        previous = page._snapshot
        text = page._status.get_label()
        page.close()
        assert page._cancel_event.is_set()
        built[5].pop()()
        page.refresh()
        page.ensure_loaded()
        for button in page._buttons:
            button.emit("clicked")
        assert not built[4]
        assert page._snapshot is previous
        assert page._status.get_label() == text
        assert not page._refresh_button.get_sensitive()

    def test_application_window_removal_closes_unrealized_page(self, built):
        page, view, *_ = built
        app = Gtk.Application(application_id="org.attune.AudioPageTest")
        app.register(None)
        window = Gtk.ApplicationWindow(application=app)
        window.set_child(view)
        page.bind_lifecycle(window)
        page.ensure_loaded()
        window.destroy()
        assert page._closed
        assert page._cancel_event.is_set()
        finish(built)
        assert page._snapshot is None

    def test_close_before_worker_returns_passes_cancellation_without_join(self, built):
        page, _, observe, _, workers, completions = built
        page.ensure_loaded()
        page.close()
        observe.side_effect = audio.AudioError("Audio operation cancelled.")
        workers.pop()()
        observe.assert_called_once_with(cancel_event=page._cancel_event)
        completions.pop()()
        assert page._snapshot is None
        assert not page._refresh_button.get_sensitive()

    def test_duplicate_completion_cannot_release_new_operation(self, built):
        page, _, observe, _, workers, completions = built
        page.ensure_loaded()
        workers.pop()()
        old_completion = completions.pop()
        old_completion()
        page.refresh()
        old_completion()
        assert page._loading
        assert not page._refresh_button.get_sensitive()
        finish(built)
        assert not page._loading
        assert observe.call_count == 2

    def test_programmatic_changes_refresh_and_rebuild_never_write(self, built, level_writes):
        page = built[0]
        volume, mute = level_writes
        volume.assert_not_called()
        mute.assert_not_called()
        load(built)
        assert page._volume_scale.get_value() == 50
        assert "Observed maximum channel volume: 50%" in page._level_status.get_label()
        assert SPEAKERS.description in page._level_status.get_label()
        assert not page._level_status.get_use_markup()
        page._volume_scale.set_value(31)
        page._mute_button.set_active(True)
        assert page._volume_staged.get_label() == "Staged volume: 31% (not applied)"
        page.refresh()
        finish(built)
        page.build(Adw.HeaderBar())
        volume.assert_not_called()
        mute.assert_not_called()
        built[3].assert_not_called()

    @pytest.mark.parametrize("percent", [0, 42, 100])
    def test_only_apply_sends_integer_volume_without_unmuting(self, built, level_writes, percent):
        page, _, observe, select, *_ = built
        volume, mute = level_writes
        sink = replace(SPEAKERS, muted=True)
        observe.return_value = audio.AudioSnapshot((sink,), sink.name, "muted")
        maximum = (percent * audio.VOLUME_NORMAL + 50) // 100
        expected = replace(sink, volume=(maximum, maximum // 2))
        volume.return_value = audio.AudioSnapshot((expected,), sink.name, "volume verified")
        load(built)
        page._volume_scale.set_value(percent)
        volume.assert_not_called()
        page._volume_apply.emit("clicked")
        assert all(not control.get_sensitive() for control in page._level_controls)
        assert all(not button.get_sensitive() for button in page._buttons)
        assert not page._refresh_button.get_sensitive()
        page._mute_button.emit("clicked")
        page._volume_apply.emit("clicked")
        assert len(built[4]) == 1
        finish(built)
        volume.assert_called_once_with(sink, percent, cancel_event=page._cancel_event)
        mute.assert_not_called()
        select.assert_not_called()
        assert page._snapshot is volume.return_value
        assert page._mute_button.get_active()
        assert "Live volume verified" in page._status.get_label()
        assert "Live selection verified" not in page._status.get_label()

    def test_boost_is_exact_and_refresh_and_mute_preserve_it(self, built, level_writes):
        page, _, observe, select, *_ = built
        volume, mute = level_writes
        boosted = replace(SPEAKERS, volume=(88474, 44237))
        snapshot = audio.AudioSnapshot((boosted,), boosted.name, "boosted")
        observe.return_value = snapshot
        mute.return_value = audio.AudioSnapshot(
            (replace(boosted, muted=True),), boosted.name, "mute verified"
        )
        load(built)
        for _ in range(2):
            assert page._snapshot.sinks[0].volume == (88474, 44237)
            assert page._volume_scale.get_value() == 100
            assert "135.0006103515625%" in page._level_status.get_label()
            assert "remains unchanged until Apply volume sets 0..100%" in (
                page._level_status.get_label()
            )
            page.refresh()
            finish(built)
        page._mute_button.emit("clicked")
        finish(built)
        mute.assert_called_once_with(boosted, True, cancel_event=page._cancel_event)
        assert page._snapshot.sinks[0].volume == boosted.volume
        assert "135.0006103515625%" in page._level_status.get_label()
        assert "Live mute verified" in page._status.get_label()
        assert "Live selection verified" not in page._status.get_label()
        volume.assert_not_called()
        select.assert_not_called()
        page._volume_apply.emit("clicked")
        finish(built)
        volume.assert_called_once_with(
            mute.return_value.sinks[0], 100, cancel_event=page._cancel_event
        )

    @pytest.mark.parametrize("default", [None, "missing", UNAVAILABLE.name])
    def test_no_level_controls_without_available_default(self, built, level_writes, default):
        page, _, observe, *_ = built
        observe.return_value = replace(SNAPSHOT, default_name=default)
        load(built)
        assert not page._level_controls
        assert ("unavailable" if default == UNAVAILABLE.name else "unknown") in (
            page._level_status.get_label()
        )
        for write in level_writes:
            write.assert_not_called()

    def test_32_channel_default_keeps_observation_and_mute_but_blocks_volume(
        self, built, level_writes
    ):
        page, _, observe, select, workers, _ = built
        volume, mute = level_writes
        snapshot = audio.AudioSnapshot((WIDE_OUTPUT,), WIDE_OUTPUT.name, "32 channels")
        observe.return_value = snapshot
        muted = replace(WIDE_OUTPUT, muted=True)
        mute.return_value = replace(snapshot, sinks=(muted,), observed_at="muted 32 channels")
        load(built)
        for rebuild in (False, True):
            if rebuild:
                page.build(Adw.HeaderBar())
            else:
                page.refresh()
                finish(built)
            assert page._snapshot is snapshot
            assert page._snapshot.sinks[0].channels == WIDE_OUTPUT.channels
            assert page._snapshot.sinks[0].volume == WIDE_OUTPUT.volume
            text = page._level_status.get_label()
            assert WIDE_OUTPUT.description in text
            assert "Observed maximum channel volume: 135.0006103515625%" in text
            assert "Volume adjustment unsupported by this client for 32 channels" in text
            assert f"maximum {audio.MAX_VOLUME_CHANNELS}" in text
            assert "Mute and output selection remain available" in text
            assert not page._level_status.get_use_markup()
            assert not page._volume_scale.get_sensitive()
            assert not page._volume_apply.get_sensitive()
            assert page._mute_button.get_sensitive()
            assert page._buttons[0].get_sensitive()
            page._volume_scale.set_value(0)
            page._volume_apply.emit("clicked")
            assert not workers
        volume.assert_not_called()
        mute.assert_not_called()
        select.assert_not_called()
        page._mute_button.emit("clicked")
        assert len(workers) == 1
        assert all(not control.get_sensitive() for control in page._level_controls)
        finish(built)
        mute.assert_called_once_with(WIDE_OUTPUT, True, cancel_event=page._cancel_event)
        assert page._snapshot.sinks[0] == muted
        assert page._mute_button.get_active()
        assert page._mute_button.get_sensitive()
        assert not page._volume_scale.get_sensitive()
        assert not page._volume_apply.get_sensitive()
        page._volume_apply.emit("clicked")
        assert not workers
        volume.assert_not_called()

    def test_selecting_32_channel_output_and_switching_away_remain_available(
        self, built, level_writes
    ):
        page, _, observe, select, workers, _ = built
        snapshot = audio.AudioSnapshot((HEADPHONES, WIDE_OUTPUT), HEADPHONES.name, "before")
        observe.return_value = snapshot
        select.return_value = replace(snapshot, default_name=WIDE_OUTPUT.name, observed_at="wide")
        load(built)
        page._buttons[1].emit("clicked")
        finish(built)
        select.assert_called_once_with(WIDE_OUTPUT, cancel_event=page._cancel_event)
        assert page._snapshot.sinks[1] is WIDE_OUTPUT
        assert not page._volume_scale.get_sensitive()
        assert not page._volume_apply.get_sensitive()
        assert page._mute_button.get_sensitive()
        page._volume_apply.emit("clicked")
        assert not workers
        select.return_value = snapshot
        page._buttons[0].emit("clicked")
        finish(built)
        assert select.call_count == 2
        select.assert_called_with(HEADPHONES, cancel_event=page._cancel_event)
        assert page._volume_scale.get_sensitive()
        assert page._volume_apply.get_sensitive()
        for write in level_writes:
            write.assert_not_called()

    def test_volume_channel_limit_boundary_still_allows_apply(self, built, level_writes):
        page, _, observe, *_ = built
        sink = replace(
            WIDE_OUTPUT, channels=WIDE_OUTPUT.channels[:-1], volume=WIDE_OUTPUT.volume[:-1]
        )
        assert len(sink.channels) == audio.MAX_VOLUME_CHANNELS
        snapshot = audio.AudioSnapshot((sink,), sink.name, "client limit")
        observe.return_value = snapshot
        volume, mute = level_writes
        volume.return_value = snapshot
        load(built)
        assert page._volume_scale.get_sensitive()
        assert page._volume_apply.get_sensitive()
        assert "unsupported" not in page._level_status.get_label()
        page._volume_apply.emit("clicked")
        finish(built)
        volume.assert_called_once_with(sink, 100, cancel_event=page._cancel_event)
        mute.assert_not_called()

    @pytest.mark.parametrize(
        ("raw", "observed", "staged"),
        [(0, "0", 0), (32769, "50.00152587890625", 50)],
    )
    def test_observed_fraction_and_zero_are_not_rounded_into_writes(
        self, built, level_writes, raw, observed, staged
    ):
        page, _, observe, *_ = built
        sink = replace(SPEAKERS, volume=(raw, 0))
        observe.return_value = audio.AudioSnapshot((sink,), sink.name, "fraction")
        load(built)
        assert f"Observed maximum channel volume: {observed}%" in page._level_status.get_label()
        assert page._volume_scale.get_value() == staged
        assert page._snapshot.sinks[0].volume == (raw, 0)
        page.build(Adw.HeaderBar())
        page.refresh()
        finish(built)
        for write in level_writes:
            write.assert_not_called()

    def test_default_switch_adopts_levels_and_retires_old_actions(self, built, level_writes):
        page = built[0]
        load(built)
        old_scale, old_apply, old_mute = page._level_controls
        page._buttons[1].emit("clicked")
        finish(built)
        assert page._volume_scale.get_value() == 75
        assert page._mute_button.get_active()
        old_scale.set_value(0)
        old_apply.emit("clicked")
        old_mute.emit("clicked")
        assert page._volume_staged.get_label() == "Staged volume: 75% (not applied)"
        assert not built[4]
        volume, mute = level_writes
        volume.assert_not_called()
        mute.assert_not_called()
        page._mute_button.emit("clicked")
        finish(built)
        mute.assert_called_once_with(HEADPHONES, False, cancel_event=page._cancel_event)

    @pytest.mark.parametrize("rebuild", [False, True])
    def test_refresh_and_rebuild_retire_old_level_callbacks(self, built, level_writes, rebuild):
        page = built[0]
        load(built)
        old_scale, old_apply, old_mute = page._level_controls
        old_refresh = page._refresh_button
        if rebuild:
            page.build(Adw.HeaderBar())
            old_refresh.emit("clicked")
            assert not built[4]
        else:
            page.refresh()
            finish(built)
        old_scale.set_value(0)
        old_apply.emit("clicked")
        old_mute.emit("clicked")
        assert not built[4]
        for write in level_writes:
            write.assert_not_called()
        assert page._volume_scale.get_value() == 50

    @pytest.mark.parametrize("action", ["volume", "mute"])
    def test_level_failure_requires_refresh_and_retires_callbacks(
        self, built, level_writes, action
    ):
        page = built[0]
        load(built)
        old_controls = list(page._level_controls)
        write = level_writes[0 if action == "volume" else 1]
        write.side_effect = audio.AudioError("Outcome unknown <may have applied> & refresh")
        (page._volume_apply if action == "volume" else page._mute_button).emit("clicked")
        finish(built)
        assert page._stale
        assert f"Live {action} failed" in page._status.get_label()
        assert "Stale observation" in page._level_status.get_label()
        assert not page._status.get_use_markup()
        assert all(not control.get_sensitive() for control in page._level_controls)
        assert all(not button.get_sensitive() for button in page._buttons)
        for controls in (old_controls, page._level_controls):
            controls[1].emit("clicked")
            controls[2].emit("clicked")
        assert not built[4]
        assert write.call_count == 1
        page.refresh()
        finish(built)
        old_controls[1].emit("clicked")
        old_controls[2].emit("clicked")
        assert not built[4]
        assert all(control.get_sensitive() for control in page._level_controls)

    @pytest.mark.parametrize("action", ["volume", "mute"])
    @pytest.mark.parametrize("worker_returned", [False, True])
    def test_level_close_cancels_and_ignores_late_callbacks(
        self, built, level_writes, action, worker_returned
    ):
        page = built[0]
        load(built)
        write = level_writes[0 if action == "volume" else 1]
        (page._volume_apply if action == "volume" else page._mute_button).emit("clicked")
        if worker_returned:
            built[4].pop()()
        previous = page._snapshot
        status = page._status.get_label()
        page.close()
        assert page._cancel_event.is_set()
        if not worker_returned:
            write.side_effect = audio.AudioError("Audio operation cancelled.")
            built[4].pop()()
        assert write.call_args.kwargs["cancel_event"] is page._cancel_event
        built[5].pop()()
        page._volume_apply.emit("clicked")
        page._mute_button.emit("clicked")
        page._refresh_button.emit("clicked")
        assert not built[4]
        assert page._snapshot is previous
        assert page._status.get_label() == status
        assert all(not control.get_sensitive() for control in page._level_controls)

    @pytest.mark.parametrize("action", ["volume", "mute"])
    def test_rebuild_during_level_worker_and_duplicate_completion(
        self, built, level_writes, action
    ):
        page = built[0]
        load(built)
        old_refresh = page._refresh_button
        old_apply = page._volume_apply
        old_mute = page._mute_button
        write = level_writes[0 if action == "volume" else 1]
        write.return_value = audio.AudioSnapshot((HEADPHONES,), HEADPHONES.name, "changed default")
        (old_apply if action == "volume" else old_mute).emit("clicked")
        page.build(Adw.HeaderBar())
        old_refresh.emit("clicked")
        old_apply.emit("clicked")
        old_mute.emit("clicked")
        assert len(built[4]) == 1
        assert all(not control.get_sensitive() for control in page._level_controls)
        built[4].pop()()
        completion = built[5].pop()
        completion()
        assert page._snapshot is write.return_value
        assert page._volume_scale.get_value() == 75
        assert page._mute_button.get_active()
        page.refresh()
        completion()
        assert page._loading
        assert not page._refresh_button.get_sensitive()
        assert all(not control.get_sensitive() for control in page._level_controls)
        finish(built)
        assert not page._loading
        assert write.call_count == 1
