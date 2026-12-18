"""Opt-in isolated widgets with a narrow controller fake, no observation or launches."""

import os
from dataclasses import replace
from typing import cast
from unittest.mock import Mock

import pytest
from gi.repository import Adw, GLib

from hyprmod.core import remote_availability as r
from hyprmod.pages.power import WARNING, PowerPage
from tests.test_remote_availability import NOW, on_snapshot, parse, state

pytestmark = pytest.mark.skipif(
    os.environ.get("ATTUNE_GUI_SMOKE") != "1" or os.environ.get("GDK_BACKEND") != "broadway",
    reason="opt-in isolated Broadway widgets",
)


class FakeController:
    def __init__(self):
        self.view = r.View()
        self.callbacks = []
        self.refresh = Mock()
        self.turn_on = Mock()
        self.turn_off = Mock()
        self.close = Mock()

    def subscribe(self, callback):
        self.callbacks.append(callback)
        return lambda: self.callbacks.remove(callback)

    def emit(self, **changes):
        self.view = replace(self.view, generation=self.view.generation + 1, **changes)
        for callback in self.callbacks:
            callback(self.view)


@pytest.fixture
def built(monkeypatch):
    Adw.init()
    controller = FakeController()
    toast = Mock()
    completions = []
    timers = []
    monkeypatch.setattr(r, "_clock", lambda: NOW)
    monkeypatch.setattr(
        GLib,
        "timeout_add",
        Mock(
            side_effect=lambda interval, callback, *args: (
                timers.append((callback, args)) or len(timers)
            )
        ),
    )
    monkeypatch.setattr(GLib, "source_remove", Mock())
    monkeypatch.setattr(
        GLib, "idle_add", lambda callback, *args: completions.append(lambda: callback(*args))
    )
    for name in ("observe", "verify_installation"):
        monkeypatch.setattr(r, name, Mock(side_effect=AssertionError("No host interaction")))
    page = PowerPage(controller, toast=toast)
    widget = page.build(Adw.HeaderBar())
    yield page, controller, toast, completions, widget, timers
    page.close()


def deliver(built, **changes):
    built[1].emit(**changes)
    while built[3]:
        built[3].pop(0)()


def ready(built):
    deliver(built, snapshot=parse(state()), state="off", reason="off")


@pytest.fixture
def dialogs(monkeypatch):
    responses = []
    dialog = Mock()
    dialog.connect.side_effect = lambda signal, callback: responses.append(callback)
    monkeypatch.setattr(Adw, "AlertDialog", Mock(return_value=dialog))
    return dialog, responses


class TestPowerPage:
    def test_timer_uses_remaining_age_and_never_overwrites_a_queued_newer_terminal_view(
        self, built, monkeypatch
    ):
        page, controller, _, completions, *_ = built
        monkeypatch.setattr(r, "_clock", lambda: NOW + r.LEASE_NS - 250_000_000)
        deliver(built, snapshot=on_snapshot(), state="on")
        assert cast(Mock, GLib.timeout_add).call_args.args[0] == 250
        callback, args = built[5][-1]
        controller.emit(state="unknown", reason="Release confirmed; Refresh to observe")
        callback(*args)
        completions.pop(0)()
        assert page._status.get_label().startswith("Unknown:")
        assert page._expiry_source is None
        controller.refresh.assert_not_called()
        controller.turn_off.assert_not_called()

    @pytest.mark.parametrize("age", [r.LEASE_NS - 1, r.LEASE_NS, r.LEASE_NS * 100])
    def test_delayed_positive_update_checks_boottime_before_render(self, built, monkeypatch, age):
        page, controller, _, completions, *_ = built
        controller.emit(snapshot=on_snapshot(), state="on", owned=True)
        monkeypatch.setattr(r, "_clock", lambda: NOW + age)
        completions.pop(0)()
        expected = "On" if age < r.LEASE_NS else "Unknown"
        assert page._status.get_label().startswith(expected + ":")
        assert page._off.get_sensitive()
        controller.refresh.assert_not_called()
        controller.turn_off.assert_not_called()

    def test_visible_on_expires_on_resume_and_page_close_removes_timer(self, built, monkeypatch):
        page = built[0]
        deliver(built, snapshot=on_snapshot(), state="on")
        callback, args = built[5][-1]
        monkeypatch.setattr(r, "_clock", lambda: NOW + r.LEASE_NS)
        callback(*args)
        assert page._status.get_label().startswith("Unknown:")
        assert page._expiry_source is None
        monkeypatch.setattr(r, "_clock", lambda: NOW)
        deliver(built, snapshot=on_snapshot(), state="on")
        source = page._expiry_source
        page.close()
        cast(Mock, GLib.source_remove).assert_called_with(source)
        built[1].refresh.assert_not_called()
        built[1].turn_off.assert_not_called()

    def test_build_is_inert_and_page_entry_only_reads(self, built):
        page, controller, *_ = built
        controller.refresh.assert_not_called()
        controller.turn_on.assert_not_called()
        assert "Unknown" in page._status.get_label()
        page.ensure_loaded()
        controller.refresh.assert_called_once()
        page._refresh.emit("clicked")
        assert controller.refresh.call_count == 2
        controller.turn_on.assert_not_called()
        controller.turn_off.assert_not_called()

    def test_programmatic_updates_do_not_act(self, built):
        page, controller, *_ = built
        ready(built)
        assert page._on.get_sensitive() and not page._off.get_sensitive()
        assert "BAT0: 80%" in page._batteries.get_label()
        assert "30%" in page._batteries.get_label()
        controller.turn_on.assert_not_called()
        controller.turn_off.assert_not_called()

    def test_confirmation_cancel_and_warning(self, built, dialogs):
        ready(built)
        built[0]._on.emit("clicked")
        assert "bag" in WARNING and "SSH" in WARNING and "Manual Suspend" in WARNING
        dialogs[1].pop()(dialogs[0], "cancel")
        built[1].turn_on.assert_not_called()

    def test_confirmation_is_explicit_and_generation_bound(self, built, dialogs):
        ready(built)
        built[0]._on.emit("clicked")
        dialogs[1].pop()(dialogs[0], "on")
        built[1].turn_on.assert_called_once_with(built[1].view.generation)

    @pytest.mark.parametrize("stale", ["refresh", "close", "rebuild", "queued-update"])
    def test_stale_confirmation_never_arms(self, built, dialogs, stale):
        ready(built)
        page, controller, *_ = built
        page._on.emit("clicked")
        if stale == "refresh":
            deliver(built, busy=True)
        elif stale == "close":
            page.close()
        elif stale == "rebuild":
            page.build(Adw.HeaderBar())
        else:
            controller.emit(busy=True)
        dialogs[1].pop()(dialogs[0], "on")
        controller.turn_on.assert_not_called()

    def test_owned_off_survives_unknown_and_busy_read(self, built):
        page, controller, toast, *_ = built
        deliver(built, owned=True, busy=True, state="pending")
        deliver(built, owned=True, busy=True, state="unknown", reason="Read failed")
        assert page._off.get_sensitive() and not page._on.get_sensitive()
        page._off.emit("clicked")
        controller.turn_off.assert_called_once()
        toast.assert_called_once_with("Remote availability Unknown: Read failed")

    def test_close_and_rebuild_do_not_revoke_app_session(self, built):
        page, controller, *_ = built
        deliver(built, owned=True, state="on")
        old_off = page._off
        page.build(Adw.HeaderBar())
        old_off.emit("clicked")
        page.close()
        assert not controller.callbacks
        controller.turn_off.assert_not_called()
        controller.close.assert_not_called()

    def test_foreign_on_has_no_off(self, built):
        deliver(built, state="on", owned=False)
        assert not built[0]._off.get_sensitive()
