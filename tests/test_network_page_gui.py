"""Opt-in Broadway widgets with every network service operation replaced."""

import gc
import os
import weakref
from dataclasses import replace
from unittest.mock import Mock

import pytest
from gi.repository import Adw, Gtk

from hyprmod.core import network
from hyprmod.pages.network import NetworkPage

pytestmark = pytest.mark.skipif(
    os.environ.get("ATTUNE_GUI_SMOKE") != "1" or os.environ.get("GDK_BACKEND") != "broadway",
    reason="opt-in isolated Broadway widgets",
)

FIRST = network.NetworkProfile(
    "/org/freedesktop/NetworkManager/Settings/1",
    "11111111-1111-4111-8111-111111111111",
    "Same <b>name</b> & text",
    "first",
)
SECOND = replace(
    FIRST,
    path="/org/freedesktop/NetworkManager/Settings/2",
    uuid="22222222-2222-4222-8222-222222222222",
    fingerprint="second",
)
DEVICE = network.NetworkDevice(
    "/org/freedesktop/NetworkManager/Devices/1",
    "wlan<0>&",
    "802-11-wireless",
    "activated",
    FIRST.uuid,
    (FIRST, SECOND),
    True,
)
SNAPSHOT = network.NetworkSnapshot(":1.42", (DEVICE,), "first observation")
CONNECTED = replace(
    SNAPSHOT,
    devices=(replace(DEVICE, active_uuid=SECOND.uuid),),
    observed_at="verified observation",
)


class FakeService:
    def __init__(self):
        self.callbacks = []
        self.refresh = Mock(side_effect=self._request)
        self.activate = Mock(side_effect=lambda _s, _d, _p, cb: self._request(cb))
        self.close = Mock(side_effect=self._close)
        self.immediate = False
        self.result = SNAPSHOT
        self.error = None
        self.on_request = None

    def _request(self, callback):
        if self.on_request is not None:
            self.on_request()
        if self.immediate:
            callback(self.result, self.error)
        else:
            self.callbacks.append(callback)

    def _close(self):
        for callback in self.callbacks:
            callback(None, "Local tracking cancelled.")

    def finish(self, result=SNAPSHOT, error=None):
        callback = self.callbacks.pop(0)
        callback(result, error)
        return callback


@pytest.fixture
def built(monkeypatch):
    Adw.init()
    services = []

    def construct():
        service = FakeService()
        services.append(service)
        return service

    factory = Mock(side_effect=construct)
    monkeypatch.setattr(network, "NetworkService", factory)
    page = NetworkPage()
    view = page.build(Adw.HeaderBar())
    yield page, view, services, factory
    page.close()


def load(built, snapshot=SNAPSHOT):
    page, _, services, _ = built
    page.ensure_loaded()
    services[-1].finish(snapshot)


class TestNetworkPage:
    def test_construction_and_build_have_no_external_effects(self, built):
        page, view, services, factory = built
        assert isinstance(view, Adw.ToolbarView)
        factory.assert_called_once_with()
        services[0].refresh.assert_not_called()
        services[0].activate.assert_not_called()
        services[0].close.assert_not_called()
        assert "Not observed" in page._status.get_label()
        assert not page._buttons

    def test_warning_and_bounded_controls(self, built):
        page, view, _, _ = built
        load(built)
        labels = []
        buttons = []

        def walk(widget):
            if isinstance(widget, Gtk.Label):
                labels.append(widget.get_label())
            if isinstance(widget, Gtk.Button) and widget.get_label():
                buttons.append(widget.get_label())
            child = widget.get_first_child()
            while child is not None:
                walk(child)
                child = child.get_next_sibling()

        walk(view)
        warnings = [label for label in labels if "Connect is live" in label]
        assert len(warnings) == 1
        assert "may interrupt" in warnings[0]
        assert "may prompt after Connect" in warnings[0]
        assert "no password or confirmation step" in warnings[0]
        assert "Pending Changes, Save or Undo" in warnings[0]
        assert "not guarantee saved on disk" in page._devices.get_description()
        assert set(buttons) <= {"Refresh", "Connect"}

    def test_literal_device_and_disambiguated_profiles(self, built):
        page, _, services, _ = built
        load(built)
        device_row, first_row, second_row = page._rows
        assert device_row.get_title() == DEVICE.interface
        for value in (DEVICE.kind, DEVICE.state, FIRST.name, FIRST.uuid):
            assert value in device_row.get_subtitle()
        for row, profile in zip((first_row, second_row), DEVICE.profiles, strict=True):
            assert row.get_title() == profile.name
            assert DEVICE.interface in row.get_subtitle()
            assert profile.uuid in row.get_subtitle()
        for row in page._rows:
            assert not row.get_use_markup()
            assert row.get_activatable_widget() is None
            row.emit("activated")
            row.grab_focus()
        services[0].activate.assert_not_called()
        assert "Connected" in first_row.get_subtitle()
        assert not page._buttons[0].get_sensitive()
        page._buttons[0].emit("clicked")
        services[0].activate.assert_not_called()

    def test_only_explicit_connect_no_dialog_and_exact_identity(self, built, monkeypatch):
        page, _, services, _ = built
        service = services[0]
        load(built)
        dialog = Mock(side_effect=AssertionError("No Attune verification dialog"))
        monkeypatch.setattr(Adw, "AlertDialog", dialog)
        monkeypatch.setattr(Adw, "MessageDialog", dialog)
        monkeypatch.setattr(Gtk, "Dialog", dialog)
        monkeypatch.setattr(Gtk, "PasswordEntry", dialog)
        button = page._buttons[1]
        button.emit("clicked")
        args = service.activate.call_args.args
        assert args[0] is SNAPSHOT
        assert args[1] is DEVICE
        assert args[2] is SECOND
        assert page._loading
        assert "Connect in flight" in page._status.get_label()
        assert not page._refresh_button.get_sensitive()
        assert all(not b.get_sensitive() for b in page._buttons)
        button.emit("clicked")
        page.refresh()
        page.ensure_loaded()
        assert service.activate.call_count == 1
        assert service.refresh.call_count == 1
        service.finish(CONNECTED)
        assert page._snapshot is CONNECTED
        assert "Connect verified" in page._status.get_label()
        assert "activated" in page._rows[0].get_subtitle()
        assert SECOND.uuid in page._rows[0].get_subtitle()
        assert not page._buttons[1].get_sensitive()
        dialog.assert_not_called()

    @pytest.mark.parametrize("activation", [False, True])
    def test_busy_is_set_before_synchronous_completion(self, built, activation):
        page, _, services, _ = built
        service = services[0]
        if activation:
            load(built)
        service.immediate = True
        service.result = CONNECTED if activation else SNAPSHOT

        def check_busy():
            assert page._loading
            assert not page._refresh_button.get_sensitive()
            assert all(not b.get_sensitive() for b in page._buttons)
            if activation:
                assert "Connect in flight" in page._status.get_label()

        service.on_request = check_busy
        if activation:
            page._buttons[1].emit("clicked")
        else:
            page.ensure_loaded()
        assert not page._loading
        assert page._operation is None
        assert page._refresh_button.get_sensitive()
        assert page._snapshot is service.result

    def test_single_deferred_refresh_and_every_entry_observes(self, built):
        page, _, services, _ = built
        service = services[0]
        page.ensure_loaded()
        page.ensure_loaded()
        page.refresh()
        assert service.refresh.call_count == 1
        assert page._loading
        service.finish()
        old_button = page._buttons[1]
        page.ensure_loaded()
        old_button.emit("clicked")
        service.finish(CONNECTED)
        old_button.emit("clicked")
        assert service.refresh.call_count == 2
        service.activate.assert_not_called()
        assert page._snapshot is CONNECTED

    @pytest.mark.parametrize("activation", [False, True])
    def test_synchronous_validation_error_does_not_leave_busy(self, built, activation):
        page, _, services, _ = built
        service = services[0]
        if activation:
            load(built)
        service.immediate = True
        service.error = "This network observation is stale. Refresh first."
        if activation:
            page._buttons[1].emit("clicked")
        else:
            page.ensure_loaded()
        assert not page._loading
        assert page._operation is None
        assert page._stale
        assert service.error in page._status.get_label()
        assert page._refresh_button.get_sensitive()
        assert all(not b.get_sensitive() for b in page._buttons)

    def test_synchronous_verified_noop_adopts_exact_returned_snapshot(self, built):
        page, _, services, _ = built
        service = services[0]
        load(built)
        # Another client may have connected the selected profile after observation.
        service.immediate = True
        service.result = CONNECTED
        page._buttons[1].emit("clicked")
        assert page._snapshot is CONNECTED
        assert not page._loading
        assert "Connect verified" in page._status.get_label()

    @pytest.mark.parametrize(
        "error",
        [
            "NetworkManager's optional libnm GI namespace is unavailable.",
            "NetworkManager is not running. Attune will not start it.",
            "System bus authorization was denied.",
            "Unavailable <literal> & retry",
        ],
    )
    def test_initial_runtime_errors_are_literal_and_refreshable(self, built, error):
        page, _, services, _ = built
        page.ensure_loaded()
        services[0].finish(None, error)
        assert error in page._status.get_label()
        assert "No observation available" in page._status.get_label()
        assert "Refresh" in page._status.get_label()
        assert not page._status.get_use_markup()
        assert not page._buttons
        assert page._stale
        assert page._refresh_button.get_sensitive()
        page._refresh_button.emit("clicked")
        services[0].finish()
        assert page._snapshot is SNAPSHOT
        assert not page._stale

    @pytest.mark.parametrize("activation", [False, True])
    @pytest.mark.parametrize(
        "error",
        [
            "This network observation is stale. Refresh first.",
            "NetworkManager authorization was denied.",
            "NetworkManager needs secrets; no desktop secret agent supplied them.",
            "Activation outcome is uncertain and may have applied. Refresh.",
        ],
    )
    def test_failure_stales_inventory_and_retires_buttons(self, built, activation, error):
        page, _, services, _ = built
        service = services[0]
        load(built)
        old_button = page._buttons[1]
        if activation:
            old_button.emit("clicked")
        else:
            page.refresh()
        callback = service.finish(None, error)
        assert error in page._status.get_label()
        assert "Stale observation retained" in page._status.get_label()
        assert page._snapshot is SNAPSHOT
        assert page._stale
        assert all(not b.get_sensitive() for b in page._buttons)
        count = service.activate.call_count
        old_button.emit("clicked")
        page._buttons[1].emit("clicked")
        assert service.activate.call_count == count
        page.refresh()
        callback(CONNECTED, None)
        assert page._loading
        service.finish()
        old_button.emit("clicked")
        assert service.activate.call_count == count
        assert not page._stale

    def test_empty_inventory(self, built):
        page = built[0]
        load(built, replace(SNAPSHOT, devices=()))
        assert "No network devices reported" in page._status.get_label()
        assert not page._rows
        assert not page._buttons

    @pytest.mark.parametrize(
        "device, message",
        [
            (replace(DEVICE, profiles=(), active_uuid=None), "No supported available"),
            (replace(DEVICE, available=False, state="unmanaged"), "Unavailable for Connect"),
            (replace(DEVICE, available=False, state="unavailable"), "Unavailable for Connect"),
            (replace(DEVICE, available=False, kind="unsupported"), "unsupported"),
        ],
    )
    def test_unavailable_and_no_supported_profiles(self, built, device, message):
        page, _, services, _ = built
        load(built, replace(SNAPSHOT, devices=(device,)))
        assert message in page._rows[0].get_subtitle()
        assert device.state in page._rows[0].get_subtitle()
        assert all(not b.get_sensitive() for b in page._buttons)
        for button in page._buttons:
            button.emit("clicked")
        services[0].activate.assert_not_called()

    @pytest.mark.parametrize("active", [None, "outside-profile-inventory"])
    def test_current_connection_not_in_supported_inventory(self, built, active):
        page = built[0]
        load(built, replace(SNAPSHOT, devices=(replace(DEVICE, active_uuid=active),)))
        assert (
            "None reported" if active is None else "not in supported profile inventory"
        ) in page._rows[0].get_subtitle()

    def test_same_profile_names_on_different_devices(self, built):
        page = built[0]
        other = replace(DEVICE, path=DEVICE.path + "2", interface="eth0", active_uuid=None)
        load(built, replace(SNAPSHOT, devices=(DEVICE, other)))
        assert DEVICE.interface in page._rows[2].get_subtitle()
        assert other.interface in page._rows[5].get_subtitle()
        assert SECOND.uuid in page._rows[2].get_subtitle()
        assert SECOND.uuid in page._rows[5].get_subtitle()

    @pytest.mark.parametrize("activation", [False, True])
    def test_start_exception_releases_busy_and_requires_refresh(self, built, activation):
        page, _, services, _ = built
        service = services[0]
        if activation:
            load(built)
            service.activate.side_effect = RuntimeError("<start failed> & refresh")
            page._buttons[1].emit("clicked")
        else:
            service.refresh.side_effect = RuntimeError("<start failed> & refresh")
            page.ensure_loaded()
        assert not page._loading
        assert page._operation is None
        assert page._stale
        assert "<start failed> & refresh" in page._status.get_label()
        assert page._refresh_button.get_sensitive()
        service.refresh.side_effect = service._request
        load(built)
        assert not page._stale

    def test_duplicate_completion_cannot_release_new_operation(self, built):
        page, _, services, _ = built
        service = services[0]
        page.ensure_loaded()
        old_callback = service.finish()
        page._buttons[1].emit("clicked")
        old_callback(SNAPSHOT, None)
        assert page._loading
        assert not page._refresh_button.get_sensitive()
        service.finish(CONNECTED)
        old_callback(None, "old error")
        assert page._snapshot is CONNECTED
        assert not page._stale

    def test_rebuild_retires_buttons_without_query(self, built):
        page, _, services, _ = built
        load(built)
        old_button = page._buttons[1]
        old_refresh = page._refresh_button
        page.build(Adw.HeaderBar())
        old_button.emit("clicked")
        old_refresh.emit("clicked")
        assert not old_refresh.get_sensitive()
        services[0].activate.assert_not_called()
        assert services[0].refresh.call_count == 1
        page._buttons[1].emit("clicked")
        services[0].finish(CONNECTED)
        assert page._snapshot is CONNECTED

    @pytest.mark.parametrize("activation", [False, True])
    def test_rebuild_cancels_inflight_and_retires_completion(self, built, activation):
        page, _, services, factory = built
        service = services[0]
        if activation:
            load(built)
            page._buttons[1].emit("clicked")
        else:
            page.ensure_loaded()
        callback = service.callbacks[0]
        page.build(Adw.HeaderBar())
        service.close.assert_called_once_with()
        assert factory.call_count == 2
        assert page._stale
        assert not page._loading
        services[1].refresh.assert_not_called()
        text = page._status.get_label()
        callback(CONNECTED, None)
        assert page._status.get_label() == text
        page.ensure_loaded()
        callback(None, "retired error")
        assert page._loading
        services[1].finish()
        assert page._snapshot is SNAPSHOT

    @pytest.mark.parametrize("activation", [False, True])
    def test_close_cancels_synchronously_and_ignores_late_completion(self, built, activation):
        page, _, services, _ = built
        service = services[0]
        if activation:
            load(built)
            page._buttons[1].emit("clicked")
        else:
            page.ensure_loaded()
        callback = service.callbacks[0]
        snapshot = page._snapshot
        text = page._status.get_label()
        page.close()
        assert page._closed
        assert page._operation is None
        assert not page._loading
        assert page._status.get_label() == text
        callback(CONNECTED, None)
        page.refresh()
        page.ensure_loaded()
        for button in page._buttons:
            button.emit("clicked")
        page.close()
        service.close.assert_called_once_with()
        assert page._snapshot is snapshot
        assert page._status.get_label() == text
        assert not page._refresh_button.get_sensitive()
        assert all(not b.get_sensitive() for b in page._buttons)

    def test_completion_does_not_retain_page(self, monkeypatch):
        Adw.init()
        service = FakeService()
        monkeypatch.setattr(network, "NetworkService", Mock(return_value=service))
        page = NetworkPage()
        page.build(Adw.HeaderBar())
        page.ensure_loaded()
        reference = weakref.ref(page)
        page.close()
        del page
        gc.collect()
        assert reference() is None
        service.finish(CONNECTED)

    def test_close_before_build(self, monkeypatch):
        service = FakeService()
        monkeypatch.setattr(network, "NetworkService", Mock(return_value=service))
        page = NetworkPage()
        page.close()
        page.ensure_loaded()
        service.close.assert_called_once_with()
        service.refresh.assert_not_called()

    @pytest.mark.parametrize("signal", ["unrealize", "destroy"])
    def test_window_lifecycle_hooks_close_and_retire_callbacks(self, built, signal):
        page, _, services, _ = built
        # Invoke registered hooks without GTK's native lifecycle default handlers.
        window = Mock(spec=Gtk.Window)
        window.get_application.return_value = None
        page.bind_lifecycle(window)
        hooks = dict(call.args for call in window.connect.call_args_list)
        assert set(hooks) == {"unrealize", "destroy"}
        assert all(hook == page.close for hook in hooks.values())
        page.ensure_loaded()
        callback = services[0].callbacks[0]
        hooks[signal](window)
        assert page._closed
        assert page._operation is None
        assert not page._loading
        services[0].close.assert_called_once_with()
        callback(SNAPSHOT, None)
        assert page._snapshot is None

    def test_application_window_removal_closes_and_retires_callbacks(self, built):
        page, view, services, _ = built
        app = Gtk.Application(application_id="org.attune.NetworkPageTest")
        app.register(None)
        window = Gtk.ApplicationWindow(application=app)
        other = Gtk.ApplicationWindow(application=app)
        try:
            window.set_child(view)
            page.bind_lifecycle(window)
            page.ensure_loaded()
            callback = services[0].callbacks[0]
            app.remove_window(other)
            assert not page._closed
            services[0].close.assert_not_called()
            app.remove_window(window)
            assert page._closed
            assert page._operation is None
            assert not page._loading
            services[0].close.assert_called_once_with()
            callback(SNAPSHOT, None)
            assert page._snapshot is None
        finally:
            other.destroy()
            window.destroy()
