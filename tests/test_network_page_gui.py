"""Opt-in Broadway widgets with every network service operation replaced."""

import gc
import os
import weakref
from dataclasses import replace
from unittest.mock import Mock
from uuid import uuid4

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
AP = network.NetworkAccessPoint(
    path="/org/freedesktop/NetworkManager/AccessPoint/1",
    bssid="00:11:22:33:44:55",
    ssid=b"Nearby <b>Wi-Fi</b> & text",
    strength=73,
    security="wpa2-personal",
    flags=1,
    wpa_flags=0,
    rsn_flags=0x188,
    mode=2,
    last_seen=100,
    device_path=DEVICE.path,
    interface=DEVICE.interface,
    owner=SNAPSHOT.owner,
    fresh=True,
)
NEARBY_DEVICE = replace(DEVICE, access_points=(AP,), last_scan=1000)
NEARBY = replace(SNAPSHOT, devices=(NEARBY_DEVICE,))
JOINED_PROFILE = replace(SECOND, ssid=AP.ssid, security=AP.security)
JOINED = replace(
    NEARBY,
    devices=(
        replace(
            NEARBY_DEVICE,
            active_uuid=JOINED_PROFILE.uuid,
            active_ap_path=AP.path,
            profiles=(FIRST, JOINED_PROFILE),
        ),
    ),
    observed_at="connected and saved observation",
)
RADIO_DEVICE = replace(
    NEARBY_DEVICE,
    active_path="/org/freedesktop/NetworkManager/ActiveConnection/1",
    autoconnect=True,
    wireless_present=True,
)
RADIO = replace(
    NEARBY,
    devices=(RADIO_DEVICE,),
    wireless_enabled=True,
    wireless_hardware_enabled=True,
    wireless_control_available=True,
)
DISCONNECTED = replace(
    RADIO,
    devices=(
        replace(
            RADIO_DEVICE,
            state="disconnected",
            active_path=None,
            active_uuid=None,
            active_ap_path=None,
            autoconnect=False,
        ),
    ),
    observed_at="verified inactive observation",
)
RADIO_OFF = replace(
    DISCONNECTED,
    wireless_enabled=False,
    devices=(replace(DISCONNECTED.devices[0], available=False, state="unavailable"),),
)
RADIO_BLOCKED = replace(RADIO_OFF, wireless_hardware_enabled=False)


class FakeService:
    def __init__(self):
        self.callbacks = []
        self.refresh = Mock(side_effect=self._request)
        self.activate = Mock(side_effect=lambda _s, _d, _p, cb: self._request(cb))
        self.scan = Mock(side_effect=lambda _s, _d, cb: self._request(cb))
        self.join = Mock(side_effect=lambda _s, _d, _a, cb, **_kw: self._request(cb))
        self.disconnect = Mock(side_effect=lambda _s, _d, cb: self._request(cb))
        self.set_wireless = Mock(side_effect=lambda _s, _enabled, cb: self._request(cb))
        self.cancel = Mock(side_effect=self._cancel)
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

    def _cancel(self):
        if self.callbacks:
            self.callbacks.pop(0)(None, "Stopped waiting locally; profile may already be saved.")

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
        services[0].scan.assert_not_called()
        services[0].join.assert_not_called()
        services[0].disconnect.assert_not_called()
        services[0].set_wireless.assert_not_called()
        services[0].cancel.assert_not_called()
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
        assert "persistent profile private to your user" in warnings[0]
        assert "saved for the selected interface" in warnings[0]
        assert (
            "NetworkManager may also restrict the saved profile to the selected access point"
            in warnings[0]
        )
        assert "Only Open, WPA2 Personal and WPA3 Personal" in warnings[0]
        assert "without fallback to WPA2" in warnings[0]
        assert "No credentials are collected or stored by Attune" in warnings[0]
        assert "not guarantee saved on disk" in page._devices.get_description()
        assert "Cached observations, not a live scan" in page._nearby.get_description()
        assert set(buttons) == {
            "Refresh",
            "Connect",
            "Disconnect",
            "Scan",
            "Stop waiting",
            "Wi-Fi (all adapters)",
            "Request Wi-Fi off",
        }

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

    @pytest.mark.parametrize("name", ["<b>literal</b>", "Name<b>literal</b> & text", "<invalid>&"])
    def test_dynamic_rows_render_literal_internal_labels_without_markup_warnings(
        self, built, capfd, name
    ):
        page, _, services, _ = built
        profile = replace(FIRST, name=name)
        ap = replace(AP, ssid=name.encode())
        device = replace(NEARBY_DEVICE, profiles=(profile, SECOND), access_points=(ap,))
        load(built, replace(NEARBY, devices=(device,)))
        page._render()

        def label_texts(widget):
            texts = [widget.get_text()] if isinstance(widget, Gtk.Label) else []
            child = widget.get_first_child()
            while child is not None:
                texts.extend(label_texts(child))
                child = child.get_next_sibling()
            return texts

        for row in (*page._rows, *page._nearby_rows):
            texts = label_texts(row)
            assert row.get_title() in texts
            assert row.get_subtitle() in texts
        assert page._rows[0].get_title() == DEVICE.interface
        assert page._rows[1].get_title() == name
        assert page._nearby_rows[2].get_title() == name
        captured = capfd.readouterr()
        assert "Failed to set text" not in captured.out + captured.err
        services[0].scan.assert_not_called()
        services[0].join.assert_not_called()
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

    @pytest.mark.parametrize("with_device", [False, True])
    def test_new_widget_callbacks_do_not_retain_or_dispatch_after_page_collection(
        self, monkeypatch, with_device
    ):
        Adw.init()
        service = FakeService()
        monkeypatch.setattr(network, "NetworkService", Mock(return_value=service))
        page = NetworkPage()
        page.build(Adw.HeaderBar())
        if with_device:
            page.ensure_loaded()
            service.finish(
                replace(
                    RADIO,
                    devices=(
                        replace(
                            RADIO_DEVICE,
                            kind="802-3-ethernet",
                            profiles=(),
                            access_points=(),
                            wireless_present=False,
                        ),
                    ),
                )
            )
        buttons = (page._wireless_toggle, page._wireless_off_button, *page._disconnect_buttons)
        page.ensure_loaded()
        reference = weakref.ref(page)
        page.close()
        del page
        gc.collect()
        assert reference() is None
        for button in buttons:
            button.emit("clicked")
        service.finish(CONNECTED)
        service.set_wireless.assert_not_called()
        service.disconnect.assert_not_called()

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
        app = Gtk.Application(application_id=f"org.attune.NetworkPageTest.t{uuid4().hex}")
        windows: list[Gtk.ApplicationWindow] = []
        try:
            app.register(None)
            window = Gtk.ApplicationWindow(application=app)
            windows.append(window)
            other = Gtk.ApplicationWindow(application=app)
            windows.append(other)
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
            for owned_window in windows:
                owned_window.set_child(None)
                if owned_window in app.get_windows():
                    app.remove_window(owned_window)
                owned_window.destroy()
            app.quit()


class TestNearbyNetworks:
    def test_observation_and_programmatic_widgets_never_scan_or_write(self, built):
        page, _, services, _ = built
        service = services[0]
        load(built, NEARBY)
        assert page._autoconnect_checks[0].get_active()
        page._autoconnect_checks[0].set_active(False)
        for row in page._nearby_rows:
            assert not row.get_use_markup()
            assert row.get_activatable_widget() is None
            row.emit("activated")
            row.grab_focus()
        page._render()
        page.build(Adw.HeaderBar())
        page._refresh_button.emit("clicked")
        service.finish(NEARBY)
        page.ensure_loaded()
        service.finish(NEARBY)
        assert service.refresh.call_count == 3
        service.scan.assert_not_called()
        service.join.assert_not_called()
        service.activate.assert_not_called()
        assert not page._autoconnect_checks[0].get_active()

    @pytest.mark.parametrize(
        "ssid, display",
        [
            (b"<b>A&B</b>", "<b>A&B</b>"),
            (b"binary\xff\xfe", r"binary\xff\xfe"),
            (b"nul\x00line\n\t\r\x1b\x7f", r"nul\x00line\n\t\r\x1b\x7f"),
            ("caf\u00e9\u0085\u202e".encode(), "caf\u00e9" + r"\x85\u202e"),
        ],
    )
    def test_ssid_is_safe_literal_display_but_join_uses_original_bytes(self, built, ssid, display):
        page, _, services, _ = built
        ap = replace(AP, ssid=ssid)
        device = replace(NEARBY_DEVICE, access_points=(ap,))
        snapshot = replace(NEARBY, devices=(device,))
        load(built, snapshot)
        row = page._nearby_rows[2]
        assert row.get_title() == display
        assert not row.get_use_markup()
        for value in (ap.interface, ap.bssid, ap.security, "73%", "Cached"):
            assert value in row.get_subtitle()
        assert page._join_buttons[0].get_tooltip_text() == (
            f"Connect to {ap.bssid} and save a private user profile for selected "
            f"interface {device.interface}. NetworkManager may also restrict the saved profile "
            "to the selected access point."
        )
        assert (
            f"Save a private user profile for selected interface {device.interface}."
            in page._nearby_rows[1].get_subtitle()
        )
        page._join_buttons[0].emit("clicked")
        args = services[0].join.call_args.args
        assert args[0] is snapshot
        assert args[1] is device
        assert args[2] is ap
        assert args[2].ssid is ssid

    @pytest.mark.parametrize(
        "changes, device_changes, reason, enabled",
        [
            ({"security": "open"}, {}, "Available", True),
            ({}, {}, "Available", True),
            ({"security": "wpa3-personal", "rsn_flags": 0x488}, {}, "Available", True),
            ({"security": "wpa3-personal", "rsn_flags": 0x588}, {}, "Available", True),
            ({"security": "unsupported", "rsn_flags": 0x288}, {}, "Unsupported security", False),
            ({"security": "unsupported", "rsn_flags": 0x888}, {}, "Unsupported security", False),
            ({"security": "unknown"}, {}, "Unsupported security", False),
            ({"ssid": b"", "security": "hidden-unsupported"}, {}, "Hidden SSID", False),
            ({"ssid": b"\0", "security": "hidden-unsupported"}, {}, "Hidden SSID", False),
            ({"fresh": False}, {}, "Stale access point", False),
            ({}, {"active_ap_path": AP.path}, "Connected: current access point", False),
            ({}, {"profiles": (JOINED_PROFILE,)}, "Use configured profiles above", False),
            ({}, {"available": False}, "Device unavailable", False),
        ],
    )
    def test_supported_and_blocked_access_points_remain_visible(
        self, built, changes, device_changes, reason, enabled
    ):
        page, _, services, _ = built
        ap = replace(AP, **changes)
        device = replace(NEARBY_DEVICE, access_points=(ap,), **device_changes)
        load(built, replace(NEARBY, devices=(device,)))
        assert reason in page._nearby_rows[2].get_subtitle()
        assert page._join_buttons[0].get_sensitive() is enabled
        if not enabled:
            page._join_buttons[0].emit("clicked")
            services[0].join.assert_not_called()

    @pytest.mark.parametrize("state", ["need-auth", "prepare", "disconnected", "activated"])
    def test_current_ap_only_claims_connected_when_device_is_activated(self, built, state):
        page, _, services, _ = built
        device = replace(NEARBY_DEVICE, active_ap_path=AP.path, state=state)
        load(built, replace(NEARBY, devices=(device,)))
        subtitle = page._nearby_rows[2].get_subtitle()
        tooltip = page._join_buttons[0].get_tooltip_text()
        if state == "activated":
            assert "Connected: current access point" in subtitle
            assert "Connected: current access point" in tooltip
        else:
            assert "Connected" not in subtitle
            assert "Connected" not in tooltip
            assert f"Current access point; device state: {state}" in subtitle
            assert "Connection not verified; no new join" in subtitle
            assert "Connection not verified; no new join" in tooltip
        assert not page._join_buttons[0].get_sensitive()
        page._join_buttons[0].emit("clicked")
        services[0].join.assert_not_called()
        services[0].activate.assert_not_called()
        services[0].scan.assert_not_called()

    @pytest.mark.parametrize("last_scan", [-1, 0, 1000])
    @pytest.mark.parametrize("empty", [False, True])
    def test_cache_header_is_readable_and_empty_cache_has_no_synthetic_ap(
        self, built, last_scan, empty
    ):
        page, _, services, _ = built
        device = replace(
            NEARBY_DEVICE,
            last_scan=last_scan,
            access_points=() if empty else (AP,),
            active_ap_path=AP.path,
        )
        snapshot = replace(NEARBY, devices=(device,))
        load(built, snapshot)
        subtitle = page._nearby_rows[0].get_subtitle()
        assert (
            "No completed scan reported"
            if last_scan < 0
            else "Cached results from a completed scan"
        ) in subtitle
        assert "Last scan marker" not in subtitle
        assert str(last_scan) not in subtitle
        assert AP.path not in subtitle
        assert "Current access point:" not in subtitle
        if empty:
            assert "No nearby networks in cache; use Scan" in subtitle
        else:
            assert "No nearby networks in cache" not in subtitle
        assert len(page._join_buttons) == (0 if empty else 1)
        assert len(page._nearby_rows) == (2 if empty else 3)
        assert page._snapshot is snapshot
        assert device.last_scan == last_scan
        services[0].scan.assert_not_called()
        services[0].join.assert_not_called()
        services[0].activate.assert_not_called()

    def test_unsupported_new_join_does_not_block_configured_profile(self, built):
        page, _, services, _ = built
        ap = replace(AP, security="unsupported", rsn_flags=0x288)
        profile = replace(SECOND, ssid=ap.ssid, security=ap.security)
        device = replace(NEARBY_DEVICE, profiles=(FIRST, profile), access_points=(ap,))
        load(built, replace(NEARBY, devices=(device,)))
        assert "Unsupported security" in page._nearby_rows[2].get_subtitle()
        assert not page._join_buttons[0].get_sensitive()
        assert page._buttons[1].get_sensitive()
        page._buttons[1].emit("clicked")
        assert services[0].activate.call_args.args[2] is profile
        services[0].join.assert_not_called()

    def test_matching_uses_raw_ssid_and_security_not_display_or_profile_name(self, built):
        page = built[0]
        profile = replace(SECOND, name=AP.ssid.decode(), ssid=AP.ssid, security="open")
        load(built, replace(NEARBY, devices=(replace(NEARBY_DEVICE, profiles=(profile,)),)))
        assert page._join_buttons[0].get_sensitive()

    @pytest.mark.parametrize("rsn_flags", [0x488, 0x588], ids=["sae", "psk-sae-transition"])
    def test_wpa3_join_forwards_exact_ap_without_security_overrides(self, built, rsn_flags):
        page, _, services, _ = built
        service = services[0]
        ap = replace(AP, security="wpa3-personal", rsn_flags=rsn_flags)
        device = replace(NEARBY_DEVICE, access_points=(ap,))
        snapshot = replace(NEARBY, devices=(device,))
        load(built, snapshot)
        assert "Security: wpa3-personal" in page._nearby_rows[2].get_subtitle()
        assert page._join_buttons[0].get_sensitive()
        page._autoconnect_checks[0].set_active(False)
        service.join.assert_not_called()
        page._join_buttons[0].emit("clicked")
        service.join.assert_called_once()
        args = service.join.call_args.args
        assert len(args) == 4
        assert args[0] is snapshot
        assert args[1] is device
        assert args[2] is ap
        assert callable(args[3])
        assert args[2].security == "wpa3-personal"
        assert args[2].rsn_flags == rsn_flags
        assert service.join.call_args.kwargs == {"autoconnect": False}
        service.activate.assert_not_called()
        service.scan.assert_not_called()

    @pytest.mark.parametrize(
        "rsn_flags, profile_security, blocked",
        [
            (0x488, "wpa3-personal", True),
            (0x588, "wpa3-personal", True),
            (0x588, "wpa2-personal", True),
            (0x488, "wpa2-personal", False),
            (0x588, "unsupported", False),
            (0x588, "", False),
        ],
    )
    def test_wpa3_configured_matching_uses_shared_helper_without_silent_activation(
        self, built, rsn_flags, profile_security, blocked
    ):
        page, _, services, _ = built
        ap = replace(AP, security="wpa3-personal", rsn_flags=rsn_flags)
        profile = replace(SECOND, ssid=ap.ssid, security=profile_security)
        device = replace(NEARBY_DEVICE, access_points=(ap,), profiles=(FIRST, profile))
        load(built, replace(NEARBY, devices=(device,)))
        assert page._join_buttons[0].get_sensitive() is not blocked
        assert page._buttons[1].get_sensitive()
        if blocked:
            assert "Use configured profiles above" in page._nearby_rows[2].get_subtitle()
            page._join_buttons[0].emit("clicked")
        services[0].join.assert_not_called()
        services[0].activate.assert_not_called()

    @pytest.mark.parametrize("rsn_flags", [0x488, 0x588])
    def test_stale_wpa3_ap_still_blocks_new_join(self, built, rsn_flags):
        page, _, services, _ = built
        ap = replace(AP, security="wpa3-personal", rsn_flags=rsn_flags, fresh=False)
        device = replace(NEARBY_DEVICE, access_points=(ap,))
        load(built, replace(NEARBY, devices=(device,)))
        assert "Stale access point" in page._nearby_rows[2].get_subtitle()
        assert not page._join_buttons[0].get_sensitive()
        page._join_buttons[0].emit("clicked")
        services[0].join.assert_not_called()

    @pytest.mark.parametrize("selection", [0, 1, 2])
    def test_identical_ssids_and_bssids_on_multiple_adapters_keep_exact_identity(
        self, built, selection
    ):
        page, _, services, _ = built
        second_ap = replace(AP, path=AP.path + "2", bssid="00:11:22:33:44:66")
        first = replace(NEARBY_DEVICE, access_points=(AP, second_ap))
        other = replace(NEARBY_DEVICE, path=DEVICE.path + "2", interface="wlan1")
        other_ap = replace(AP, device_path=other.path, interface=other.interface)
        other = replace(other, access_points=(other_ap,))
        snapshot = replace(NEARBY, devices=(first, other))
        load(built, snapshot)
        assert len(page._join_buttons) == 3
        assert [page._nearby_rows[i].get_title() for i in (2, 3, 6)] == [AP.ssid.decode()] * 3
        for index, ap in zip((2, 3, 6), (AP, second_ap, other_ap), strict=True):
            assert ap.bssid in page._nearby_rows[index].get_subtitle()
            assert ap.interface in page._nearby_rows[index].get_subtitle()
        page._autoconnect_checks[0].set_active(False)
        page._join_buttons[selection].emit("clicked")
        args = services[0].join.call_args.args
        assert args[0] is snapshot
        assert args[1] is (first if selection < 2 else other)
        assert args[2] is (AP, second_ap, other_ap)[selection]
        assert services[0].join.call_args.kwargs == {"autoconnect": selection == 2}

    def test_ethernet_has_no_wifi_controls(self, built):
        page, _, services, _ = built
        wired = replace(DEVICE, kind="802-3-ethernet", interface="eth0")
        assert wired.access_points == ()
        assert wired.last_scan == -1
        assert wired.active_ap_path is None
        load(built, replace(SNAPSHOT, devices=(wired,)))
        assert not page._nearby_rows
        assert not page._scan_buttons
        assert not page._join_buttons
        assert not page._autoconnect_checks
        page._buttons[1].emit("clicked")
        services[0].activate.assert_called_once()

    def test_false_autoconnect_survives_scan_refresh_rebuild_and_only_reaches_join(self, built):
        page, _, services, _ = built
        service = services[0]
        load(built, NEARBY)
        page._autoconnect_checks[0].set_active(False)
        for _ in range(2):
            page._scan_buttons[0].emit("clicked")
            assert service.scan.call_args.args[:2] == (NEARBY, NEARBY_DEVICE)
            assert service.scan.call_args.kwargs == {}
            service.finish(NEARBY)
            assert "Scan finished. No connection requested" in page._status.get_label()
            assert "Connect verified" not in page._status.get_label()
            assert not page._autoconnect_checks[0].get_active()
        page.refresh()
        service.finish(replace(NEARBY, observed_at="new observation"))
        page.build(Adw.HeaderBar())
        assert not page._autoconnect_checks[0].get_active()
        service.join.assert_not_called()
        service.activate.assert_not_called()
        page._join_buttons[0].emit("clicked")
        assert service.join.call_args.kwargs == {"autoconnect": False}
        assert "Waiting for verified connection and saved profile" in page._status.get_label()
        service.finish(JOINED)
        assert "Connected and saved. Verified by NetworkManager" in page._status.get_label()
        assert not page._join_buttons[0].get_sensitive()
        assert "Connected: current access point" in page._nearby_rows[2].get_subtitle()

    @pytest.mark.parametrize("change", ["owner", "device", "removed"])
    def test_staging_is_pruned_when_identity_retires(self, built, change):
        page, _, services, _ = built
        load(built, NEARBY)
        page._autoconnect_checks[0].set_active(False)
        old_key = (NEARBY.owner, NEARBY_DEVICE.path, NEARBY_DEVICE.interface)
        new = (
            replace(NEARBY, owner=":1.99")
            if change == "owner"
            else replace(NEARBY, devices=(replace(NEARBY_DEVICE, path=DEVICE.path + "2"),))
            if change == "device"
            else replace(NEARBY, devices=())
        )
        page.refresh()
        services[0].finish(new)
        assert old_key not in page._autoconnect
        if page._autoconnect_checks:
            assert page._autoconnect_checks[0].get_active()

    @pytest.mark.parametrize("action", ["scan", "join"])
    @pytest.mark.parametrize("immediate", [False, True])
    def test_busy_before_dispatch_no_dialog_single_operation(
        self, built, monkeypatch, action, immediate
    ):
        page, _, services, _ = built
        service = services[0]
        load(built, NEARBY)
        dialog = Mock(side_effect=AssertionError("No password or confirmation form"))
        for cls, name in (
            (Adw, "AlertDialog"),
            (Adw, "MessageDialog"),
            (Gtk, "Dialog"),
            (Gtk, "PasswordEntry"),
        ):
            monkeypatch.setattr(cls, name, dialog)
        service.immediate = immediate
        service.result = NEARBY if action == "scan" else JOINED

        def busy():
            assert page._loading
            assert page._operation is not None
            assert not page._refresh_button.get_sensitive()
            assert page._stop_button.get_sensitive()
            assert all(
                not w.get_sensitive()
                for w in (
                    *page._buttons,
                    *page._scan_buttons,
                    *page._join_buttons,
                    *page._autoconnect_checks,
                )
            )

        service.on_request = busy
        button = (page._scan_buttons if action == "scan" else page._join_buttons)[0]
        button.emit("clicked")
        if not immediate:
            button.emit("clicked")
            page._buttons[1].emit("clicked")
            page._scan_buttons[0].emit("clicked")
            page._join_buttons[0].emit("clicked")
            page.refresh()
            page.ensure_loaded()
            page._autoconnect_checks[0].set_active(False)
            assert list(page._autoconnect.values()) == [True]
            service.finish(service.result)
        assert service.scan.call_count == (action == "scan")
        assert service.join.call_count == (action == "join")
        assert service.refresh.call_count == 1
        service.activate.assert_not_called()
        dialog.assert_not_called()
        assert not page._loading
        assert not page._stop_button.get_sensitive()
        assert page._snapshot is service.result

    @pytest.mark.parametrize("action", ["refresh", "activate", "scan", "join"])
    @pytest.mark.parametrize("immediate", [False, True])
    def test_errors_block_scan_and_join_until_explicit_successful_refresh(
        self, built, action, immediate
    ):
        page, _, services, _ = built
        service = services[0]
        load(built, NEARBY)
        page._autoconnect_checks[0].set_active(False)
        error = "Desktop secret agent denied/cancelled. Profile may already be saved."
        service.immediate = immediate
        service.error = error
        if action == "refresh":
            page._refresh_button.emit("clicked")
        elif action == "activate":
            page._buttons[1].emit("clicked")
        else:
            (page._scan_buttons if action == "scan" else page._join_buttons)[0].emit("clicked")
        if not immediate:
            service.finish(None, error)
        assert error in page._status.get_label()
        assert "Stale observation retained" in page._status.get_label()
        assert page._snapshot is NEARBY
        assert page._stale
        assert not page._loading
        assert not page._join_buttons[0].get_sensitive()
        assert not page._scan_buttons[0].get_sensitive()
        assert "Refresh successfully" in page._scan_buttons[0].get_tooltip_text()
        refresh_count = service.refresh.call_count
        page._scan_buttons[0].emit("clicked")
        page._join_buttons[0].emit("clicked")
        assert service.scan.call_count == (action == "scan")
        assert service.join.call_count == (action == "join")
        assert service.refresh.call_count == refresh_count
        assert not page._autoconnect_checks[0].get_active()
        service.immediate = False
        page._refresh_button.emit("clicked")
        service.finish(None, "Refresh still unavailable.")
        assert page._stale
        assert not page._join_buttons[0].get_sensitive()
        assert not page._scan_buttons[0].get_sensitive()
        page._scan_buttons[0].emit("clicked")
        assert service.scan.call_count == (action == "scan")
        page._refresh_button.emit("clicked")
        service.finish(NEARBY)
        assert not page._stale
        assert page._join_buttons[0].get_sensitive()
        assert page._scan_buttons[0].get_sensitive()
        assert not page._autoconnect_checks[0].get_active()
        assert service.scan.call_count == (action == "scan")
        page._scan_buttons[0].emit("clicked")
        assert service.scan.call_count == (action == "scan") + 1
        service.finish(NEARBY)
        assert not page._autoconnect_checks[0].get_active()

    @pytest.mark.parametrize("action", ["scan", "join"])
    def test_dispatch_exception_releases_operation(self, built, action):
        page, _, services, _ = built
        load(built, NEARBY)
        getattr(services[0], action).side_effect = RuntimeError("<dispatch failed> & retry")
        (page._scan_buttons if action == "scan" else page._join_buttons)[0].emit("clicked")
        assert "<dispatch failed> & retry" in page._status.get_label()
        assert not page._loading
        assert page._operation is None
        assert page._stale
        assert page._refresh_button.get_sensitive()

    @pytest.mark.parametrize("action", ["refresh", "scan", "join"])
    def test_stop_waiting_is_not_undo_and_late_completion_cannot_release_refresh(
        self, built, action
    ):
        page, _, services, _ = built
        service = services[0]
        load(built, NEARBY)
        page._autoconnect_checks[0].set_active(False)
        if action == "refresh":
            page.refresh()
        else:
            (page._scan_buttons if action == "scan" else page._join_buttons)[0].emit("clicked")
        callback = service.callbacks[0]
        tooltip = page._stop_button.get_tooltip_text()
        assert "local waiting only" in tooltip
        assert "may continue" in tooltip
        assert "profile may already be saved" in tooltip
        assert "Refresh" in tooltip
        page._stop_button.emit("clicked")
        service.cancel.assert_called_once_with()
        assert not page._loading
        assert page._operation is None
        assert page._stale
        assert "No connection or profile was undone" in page._status.get_label()
        assert not page._autoconnect_checks[0].get_active()
        assert not page._join_buttons[0].get_sensitive()
        assert not page._scan_buttons[0].get_sensitive()
        refresh_count = service.refresh.call_count
        page._scan_buttons[0].emit("clicked")
        page._join_buttons[0].emit("clicked")
        assert service.scan.call_count == (action == "scan")
        assert service.join.call_count == (action == "join")
        assert service.refresh.call_count == refresh_count
        text = page._status.get_label()
        page._stop_button.emit("clicked")
        service.cancel.assert_called_once_with()
        callback(JOINED, None)
        assert page._status.get_label() == text
        page.refresh()
        operation = page._operation
        callback(None, "late failure")
        assert page._operation is operation
        assert page._loading
        service.finish(NEARBY)
        assert not page._loading
        assert page._snapshot is NEARBY
        assert page._scan_buttons[0].get_sensitive()
        assert page._join_buttons[0].get_sensitive()
        assert not page._autoconnect_checks[0].get_active()

    @pytest.mark.parametrize("action", ["scan", "join"])
    @pytest.mark.parametrize("retire", ["refresh", "rebuild", "close"])
    def test_retired_controls_and_completions_cannot_dispatch_or_adopt(self, built, action, retire):
        page, _, services, _ = built
        service = services[0]
        load(built, NEARBY)
        old_scan, old_join = page._scan_buttons[0], page._join_buttons[0]
        old_check = page._autoconnect_checks[0]
        old_refresh, old_stop = page._refresh_button, page._stop_button
        old_check.set_active(False)
        (old_scan if action == "scan" else old_join).emit("clicked")
        callback = service.callbacks[0]
        if retire == "refresh":
            service.finish(NEARBY)
            page.refresh()
        elif retire == "rebuild":
            page.build(Adw.HeaderBar())
            page.refresh()
        else:
            page.close()
        operation = page._operation
        text = page._status.get_label()
        old_scan.emit("clicked")
        old_join.emit("clicked")
        old_check.set_active(True)
        if retire == "rebuild":
            old_refresh.emit("clicked")
            old_stop.emit("clicked")
        callback(JOINED, None)
        callback(None, "retired failure")
        assert page._operation is operation
        assert page._status.get_label() == text
        assert page._snapshot is NEARBY
        assert list(page._autoconnect.values()) == [False]
        assert service.scan.call_count == (action == "scan")
        assert service.join.call_count == (action == "join")
        if retire != "close":
            services[-1].finish(NEARBY)
            assert not page._autoconnect_checks[0].get_active()

    @pytest.mark.parametrize("action", ["scan", "join", "disconnect", "wireless", "wireless-off"])
    @pytest.mark.parametrize("signal", ["unrealize", "destroy", "window-removed"])
    def test_lifecycle_retires_nearby_operations_safely(self, built, action, signal):
        page, view, services, _ = built
        snapshot = RADIO_OFF if action == "wireless-off" else RADIO
        load(built, snapshot)
        app = Gtk.Application(application_id=f"org.attune.NearbyNetworkPageTest.t{uuid4().hex}")
        windows: list[Gtk.ApplicationWindow] = []
        try:
            app.register(None)
            window = Gtk.ApplicationWindow(application=app)
            windows.append(window)
            window.set_child(view)
            if signal == "window-removed":
                page.bind_lifecycle(window)

                def hook():
                    app.remove_window(window)

            else:
                fake = Mock(spec=Gtk.Window)
                fake.get_application.return_value = None
                page.bind_lifecycle(fake)
                hooks = dict(call.args for call in fake.connect.call_args_list)

                def hook():
                    hooks[signal](fake)

            button = {
                "scan": page._scan_buttons[0],
                "join": page._join_buttons[0],
                "disconnect": page._disconnect_buttons[0],
                "wireless": page._wireless_toggle,
                "wireless-off": page._wireless_off_button,
            }[action]
            button.emit("clicked")
            callback = services[0].callbacks[0]
            hook()
            assert page._closed
            assert page._operation is None
            assert not page._loading
            assert not page._stop_button.get_sensitive()
            callback(JOINED, None)
            assert page._snapshot is snapshot
            assert not page._wireless_off_button.get_sensitive()
            services[0].close.assert_called_once_with()
        finally:
            for owned_window in windows:
                owned_window.set_child(None)
                if owned_window in app.get_windows():
                    app.remove_window(owned_window)
                owned_window.destroy()
            app.quit()


class TestDisconnectAndWireless:
    @pytest.mark.parametrize("kind", ["802-3-ethernet", "802-11-wireless"])
    def test_disconnect_is_explicit_device_action_without_profile_edit_or_dialog(
        self, built, monkeypatch, kind
    ):
        page, _, services, _ = built
        service = services[0]
        device = replace(RADIO_DEVICE, kind=kind)
        snapshot = replace(RADIO, devices=(device,))
        load(built, snapshot)
        dialog = Mock(side_effect=AssertionError("No extra confirmation or credential form"))
        for cls, name in (
            (Adw, "AlertDialog"),
            (Adw, "MessageDialog"),
            (Gtk, "Dialog"),
            (Gtk, "PasswordEntry"),
        ):
            monkeypatch.setattr(cls, name, dialog)
        page._rows[0].emit("activated")
        service.disconnect.assert_not_called()
        assert len(page._disconnect_buttons) == 1
        assert len(page._buttons) == 2
        page._disconnect_buttons[0].emit("clicked")
        assert service.disconnect.call_args.args[:2] == (snapshot, device)
        assert service.disconnect.call_args.args[0] is snapshot
        assert service.disconnect.call_args.args[1] is device
        assert "Disconnect in flight" in page._status.get_label()
        assert device.state in page._rows[0].get_subtitle()
        assert device.active_uuid in page._rows[0].get_subtitle()
        assert page._snapshot is snapshot
        service.finish(
            replace(DISCONNECTED, devices=(replace(DISCONNECTED.devices[0], kind=kind),))
        )
        assert "Disconnect verified" in page._status.get_label()
        assert "Saved profiles retained" in page._status.get_label()
        assert not page._disconnect_buttons[0].get_sensitive()
        assert page._snapshot.devices[0].profiles == device.profiles
        assert "Runtime automatic activation: False" in page._rows[0].get_subtitle()
        service.activate.assert_not_called()
        service.join.assert_not_called()
        service.set_wireless.assert_not_called()
        dialog.assert_not_called()

    @pytest.mark.parametrize(
        "changes", [{"active_path": None}, {"available": False}, {"kind": "unsupported"}]
    )
    def test_disconnect_requires_supported_available_device_with_active_identity(
        self, built, changes
    ):
        page, _, services, _ = built
        device = replace(RADIO_DEVICE, **changes)
        snapshot = replace(RADIO, devices=(device,))
        load(built, snapshot)
        assert all(not b.get_sensitive() for b in page._disconnect_buttons)
        for button in page._disconnect_buttons:
            button.emit("clicked")
        page._disconnect(snapshot, device, page._generation)
        services[0].disconnect.assert_not_called()

    def test_global_toggle_only_clicked_not_programmatic_changes_or_observation(self, built):
        page, _, services, _ = built
        service = services[0]
        other = replace(RADIO_DEVICE, path=DEVICE.path + "2", interface="wlan1")
        snapshot = replace(RADIO, devices=(RADIO_DEVICE, other))
        load(built, snapshot)
        assert page._wireless_toggle.get_label() == "Wi-Fi (all adapters)"
        page._wireless_toggle.set_active(False)
        page._wireless_toggle.set_active(True)
        page._render()
        page.build(Adw.HeaderBar())
        page.refresh()
        service.finish(snapshot)
        service.set_wireless.assert_not_called()
        service.disconnect.assert_not_called()
        assert page._wireless_toggle.get_active()
        # The target derives from the observation, not a programmatically changed widget.
        page._wireless_toggle.set_active(False)
        page._wireless_toggle.emit("clicked")
        assert service.set_wireless.call_args.args[:2] == (snapshot, False)
        assert service.set_wireless.call_args.args[0] is snapshot
        assert page._wireless_toggle.get_active()
        assert page._snapshot is snapshot
        assert "in flight for all adapters" in page._status.get_label()
        assert "Stale cached" in page._wireless_status.get_label()
        assert all(d.active_path is not None for d in page._snapshot.devices)
        # No callback means no terminal proof, even if a backend request was acknowledged.
        assert page._loading
        assert "verified." not in page._status.get_label()
        service.finish(RADIO_OFF)
        assert (
            "Wi-Fi request completed; manager-reported state observed" in page._status.get_label()
        )
        assert "All connections disconnected" not in page._status.get_label()
        assert not page._wireless_toggle.get_active()

    @pytest.mark.parametrize(
        "snapshot, sensitive, off_sensitive, target, status",
        [
            (RADIO, True, False, False, "On"),
            (RADIO_OFF, True, True, True, "Off"),
            (RADIO_BLOCKED, False, True, None, "hardware-blocked"),
            (replace(RADIO_OFF, devices=()), False, False, None, "No real Wi-Fi adapter"),
            (replace(RADIO_OFF, wireless_enabled=None), False, False, None, "unknown"),
            (replace(RADIO_OFF, wireless_hardware_enabled=None), False, False, None, "unknown"),
            (replace(RADIO_OFF, wireless_control_available=None), False, False, None, "unknown"),
            (replace(RADIO_OFF, wireless_control_available=False), False, False, None, "not ready"),
            (SNAPSHOT, False, False, None, "unknown"),
        ],
    )
    def test_radio_presence_unknown_and_hardware_guards(
        self, built, snapshot, sensitive, off_sensitive, target, status
    ):
        page, _, services, _ = built
        load(built, snapshot)
        assert page._wireless_toggle.get_sensitive() is sensitive
        assert page._wireless_off_button.get_sensitive() is off_sensitive
        assert status in page._wireless_status.get_label()
        assert "Manager-reported Wi-Fi state" in page._wireless_status.get_label()
        assert "not authorization" in page._wireless_status.get_label()
        assert "do not prove preference persistence" in page._wireless_status.get_label()
        if not off_sensitive:
            page._wireless_off_button.emit("clicked")
            services[0].set_wireless.assert_not_called()
        page._wireless_toggle.emit("clicked")
        if sensitive:
            assert services[0].set_wireless.call_args.args[:2] == (snapshot, target)
        else:
            services[0].set_wireless.assert_not_called()

    @pytest.mark.parametrize("snapshot", [RADIO_OFF, RADIO_BLOCKED])
    def test_explicit_off_while_reported_off_waits_for_terminal_callback(self, built, snapshot):
        page, _, services, _ = built
        load(built, snapshot)
        page._wireless_toggle.set_active(True)
        page._wireless_toggle.set_active(False)
        page._render()
        page.build(Adw.HeaderBar())
        services[0].set_wireless.assert_not_called()
        assert page._wireless_off_button.get_label() == "Request Wi-Fi off"
        assert page._wireless_off_button.get_sensitive()
        if snapshot is RADIO_BLOCKED:
            assert not page._wireless_toggle.get_sensitive()
            page._wireless_toggle.emit("clicked")
            services[0].set_wireless.assert_not_called()
        page._wireless_off_button.emit("clicked")
        assert services[0].set_wireless.call_args.args[:2] == (snapshot, False)
        assert services[0].set_wireless.call_args.args[0] is snapshot
        assert page._loading
        assert page._snapshot is snapshot
        assert "request in flight" in page._status.get_label()
        assert "completed" not in page._status.get_label()
        assert not page._wireless_toggle.get_active()
        assert not page._wireless_off_button.get_sensitive()
        assert not page._wireless_toggle.get_sensitive()
        assert page._stop_button.get_sensitive()
        assert not page._refresh_button.get_sensitive()
        assert all(
            not control.get_sensitive()
            for control in (
                *page._buttons,
                *page._disconnect_buttons,
                *page._scan_buttons,
                *page._join_buttons,
                *page._autoconnect_checks,
            )
        )
        # FakeService only invokes the UI callback at the backend's terminal boundary.
        services[0].finish(snapshot)
        assert "request completed; manager-reported state observed" in page._status.get_label()
        assert "disconnected" not in page._status.get_label().lower()
        assert page._snapshot is snapshot
        assert services[0].set_wireless.call_count == 1
        page._wireless_off_button.emit("clicked")
        assert services[0].set_wireless.call_count == 2
        assert services[0].set_wireless.call_args.args[:2] == (snapshot, False)
        services[0].finish(snapshot)

    def test_off_to_on_with_unavailable_adapters_waits_for_setting_not_connection(self, built):
        page, _, services, _ = built
        load(built, RADIO_OFF)
        assert not RADIO_OFF.devices[0].available
        assert page._wireless_toggle.get_sensitive()
        page._wireless_toggle.emit("clicked")
        assert services[0].set_wireless.call_args.args[:2] == (RADIO_OFF, True)
        assert not page._wireless_toggle.get_active()
        assert page._loading
        software_on_without_connection = replace(RADIO_OFF, wireless_enabled=True)
        services[0].finish(software_on_without_connection)
        assert page._wireless_toggle.get_active()
        assert "request completed; manager-reported state observed" in page._status.get_label()
        assert "Connected" not in page._status.get_label()
        assert "unavailable" in page._rows[0].get_subtitle()
        services[0].activate.assert_not_called()
        services[0].disconnect.assert_not_called()

    @pytest.mark.parametrize("snapshot", [RADIO_OFF, RADIO_BLOCKED])
    def test_denied_off_request_stales_observation_without_compensating_write(
        self, built, snapshot
    ):
        page, _, services, _ = built
        load(built, snapshot)
        page._wireless_off_button.emit("clicked")
        services[0].finish(None, "Wi-Fi request authorization denied; outcome uncertain. Refresh.")
        assert page._snapshot is snapshot
        assert page._stale
        assert not page._loading
        assert "authorization denied" in page._status.get_label()
        assert "Stale observation retained" in page._status.get_label()
        assert not page._wireless_toggle.get_active()
        assert not page._wireless_toggle.get_sensitive()
        assert not page._wireless_off_button.get_sensitive()
        page._wireless_off_button.emit("clicked")
        page._wireless_toggle.set_active(True)
        page._wireless_toggle.set_active(False)
        page._wireless_toggle.emit("clicked")
        assert services[0].set_wireless.call_count == 1
        page.refresh()
        services[0].finish(snapshot)
        assert page._wireless_off_button.get_sensitive()
        assert not page._wireless_toggle.get_active()
        assert services[0].set_wireless.call_count == 1

    @pytest.mark.parametrize("retire", ["stop", "rebuild", "close", "refresh"])
    def test_off_request_retirement_and_late_callbacks_do_not_release_new_operation(
        self, built, retire
    ):
        page, _, services, _ = built
        load(built, RADIO_BLOCKED)
        old_off = page._wireless_off_button
        old_off.emit("clicked")
        callback = services[0].callbacks[0]
        if retire == "stop":
            page._stop_button.emit("clicked")
        elif retire == "rebuild":
            page.build(Adw.HeaderBar())
        elif retire == "close":
            page.close()
        else:
            services[0].finish(RADIO_BLOCKED)
        if retire != "close":
            page.refresh()
        operation, text = page._operation, page._status.get_label()
        assert not old_off.get_sensitive()
        old_off.emit("clicked")
        page._wireless_off_button.emit("clicked")
        callback(RADIO_OFF, None)
        callback(None, "retired error")
        assert page._operation is operation
        assert page._status.get_label() == text
        assert services[0].set_wireless.call_count == 1
        if retire != "close":
            assert page._loading
            services[-1].finish(RADIO_BLOCKED)
            old_off.emit("clicked")
            assert page._wireless_off_button.get_sensitive()
            for service in services:
                assert service.set_wireless.call_count == (service is services[0])

    @pytest.mark.parametrize("change", ["snapshot", "owner", "generation"])
    def test_off_button_rejects_retired_observation_binding(self, built, change):
        page, _, services, _ = built
        load(built, RADIO_BLOCKED)
        if change == "generation":
            page._generation += 1
        else:
            page._snapshot = replace(
                RADIO_BLOCKED, owner=":1.99" if change == "owner" else RADIO_BLOCKED.owner
            )
        page._wireless_off_button.emit("clicked")
        services[0].set_wireless.assert_not_called()

    def test_fresh_rerender_refresh_and_rebuild_retire_old_controls_without_writes(self, built):
        page, _, services, _ = built
        load(built, RADIO)
        for rebuild in (False, True):
            old_disconnect, old_toggle = page._disconnect_buttons[0], page._wireless_toggle
            if rebuild:
                page.build(Adw.HeaderBar())
            else:
                page.refresh()
                services[0].finish(replace(RADIO))
            assert not old_disconnect.get_sensitive()
            assert not old_toggle.get_sensitive()
            old_disconnect.emit("clicked")
            old_toggle.emit("clicked")
            assert page._wireless_toggle.get_sensitive()
            assert page._disconnect_buttons[0].get_sensitive()
        services[0].disconnect.assert_not_called()
        services[0].set_wireless.assert_not_called()

    @pytest.mark.parametrize("action", ["disconnect", "wireless"])
    @pytest.mark.parametrize("immediate", [False, True])
    def test_single_operation_busy_before_dispatch_and_terminal_callback(
        self, built, action, immediate
    ):
        page, _, services, _ = built
        service = services[0]
        load(built, RADIO)
        service.immediate = immediate
        service.result = DISCONNECTED if action == "disconnect" else RADIO_OFF

        def busy():
            assert page._loading
            assert page._stop_button.get_sensitive()
            assert not page._refresh_button.get_sensitive()
            assert not page._wireless_toggle.get_sensitive()
            assert not page._wireless_off_button.get_sensitive()
            assert all(
                not b.get_sensitive()
                for b in (
                    *page._buttons,
                    *page._disconnect_buttons,
                    *page._scan_buttons,
                    *page._join_buttons,
                    *page._autoconnect_checks,
                )
            )

        service.on_request = busy
        button = page._disconnect_buttons[0] if action == "disconnect" else page._wireless_toggle
        button.emit("clicked")
        if not immediate:
            for control in (
                *page._buttons,
                *page._disconnect_buttons,
                *page._scan_buttons,
                *page._join_buttons,
                page._wireless_toggle,
                page._wireless_off_button,
            ):
                control.emit("clicked")
            page.refresh()
            assert page._snapshot is RADIO
            service.finish(service.result)
        assert service.disconnect.call_count == (action == "disconnect")
        assert service.set_wireless.call_count == (action == "wireless")
        assert service.refresh.call_count == 1
        service.scan.assert_not_called()
        service.join.assert_not_called()
        service.activate.assert_not_called()
        assert page._snapshot is service.result
        assert not page._loading
        assert page._refresh_button.get_sensitive()

    @pytest.mark.parametrize("action", ["disconnect", "wireless"])
    @pytest.mark.parametrize("failure", ["error", "exception", "wrong-owner", "old-snapshot"])
    def test_failure_stales_controls_restores_observed_toggle_and_refresh_recovers(
        self, built, action, failure
    ):
        page, _, services, _ = built
        service = services[0]
        load(built, RADIO)
        method = service.disconnect if action == "disconnect" else service.set_wireless
        if failure == "exception":
            method.side_effect = RuntimeError("Uncertain <outcome> & Refresh")
        button = page._disconnect_buttons[0] if action == "disconnect" else page._wireless_toggle
        button.emit("clicked")
        if failure == "wrong-owner":
            service.finish(replace(RADIO_OFF, owner=":1.99"))
        elif failure == "old-snapshot":
            page._snapshot = replace(RADIO)
            service.finish(RADIO_OFF)
        elif failure == "error":
            service.finish(None, "Uncertain <outcome> & Refresh")
        assert page._stale
        assert not page._loading
        assert "failed" in page._status.get_label()
        assert page._wireless_toggle.get_active()
        assert not page._wireless_toggle.get_sensitive()
        assert all(not b.get_sensitive() for b in page._disconnect_buttons)
        calls = method.call_count
        button.emit("clicked")
        page._wireless_toggle.emit("clicked")
        page._disconnect_buttons[0].emit("clicked")
        assert method.call_count == calls
        page.refresh()
        service.finish(RADIO)
        assert page._wireless_toggle.get_active()
        assert page._wireless_toggle.get_sensitive()
        assert page._disconnect_buttons[0].get_sensitive()
        assert method.call_count == calls

    @pytest.mark.parametrize("action", ["disconnect", "wireless"])
    @pytest.mark.parametrize("retire", ["stop", "rebuild", "close", "refresh"])
    def test_retired_widgets_and_late_callbacks_cannot_mutate_or_release_new_owner(
        self, built, action, retire
    ):
        page, _, services, _ = built
        service = services[0]
        load(built, RADIO)
        old_disconnect, old_toggle = page._disconnect_buttons[0], page._wireless_toggle
        (old_disconnect if action == "disconnect" else old_toggle).emit("clicked")
        callback = service.callbacks[0]
        if retire == "stop":
            page._stop_button.emit("clicked")
            service.cancel.assert_called_once_with()
            assert "No radio setting was undone" in page._status.get_label()
        elif retire == "rebuild":
            page.build(Adw.HeaderBar())
            service.close.assert_called_once_with()
        elif retire == "close":
            page.close()
        else:
            service.finish(DISCONNECTED if action == "disconnect" else RADIO_OFF)
        if retire != "close":
            page.refresh()
        operation, text = page._operation, page._status.get_label()
        old_disconnect.emit("clicked")
        old_toggle.set_active(False)
        old_toggle.emit("clicked")
        callback(RADIO_OFF, None)
        callback(None, "retired error")
        assert page._operation is operation
        assert page._status.get_label() == text
        assert service.disconnect.call_count == (action == "disconnect")
        assert service.set_wireless.call_count == (action == "wireless")
        if retire != "close":
            assert page._loading
            services[-1].finish(RADIO)
            assert page._snapshot is RADIO
            assert not page._loading

    @pytest.mark.parametrize("change", ["owner", "snapshot", "generation"])
    def test_new_actions_reject_retired_observation_bindings(self, built, change):
        page, _, services, _ = built
        load(built, RADIO)
        if change == "owner":
            page._snapshot = replace(RADIO, owner=":1.99")
        elif change == "snapshot":
            page._snapshot = replace(RADIO)
        else:
            page._generation += 1
        page._disconnect_buttons[0].emit("clicked")
        page._wireless_toggle.emit("clicked")
        services[0].disconnect.assert_not_called()
        services[0].set_wireless.assert_not_called()
