"""Opt-in audio widgets. All audio calls and worker scheduling are mocked."""

import os
from unittest.mock import Mock

import pytest
from gi.repository import Adw, GLib, Gtk

from hyprmod.core import audio
from hyprmod.pages.audio import AudioPage

pytestmark = pytest.mark.skipif(
    os.environ.get("ATTUNE_GUI_SMOKE") != "1" or os.environ.get("GDK_BACKEND") != "broadway",
    reason="opt-in isolated Broadway widgets",
)

SPEAKERS = audio.AudioSink(1, "speakers", "Same <b>name</b> & text", True)
HEADPHONES = audio.AudioSink(2, "headphones", SPEAKERS.description, True)
UNAVAILABLE = audio.AudioSink(3, "disconnected", "Disconnected", False)
SNAPSHOT = audio.AudioSnapshot((SPEAKERS, HEADPHONES, UNAVAILABLE), SPEAKERS.name, "first")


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
