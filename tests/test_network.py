"""Network tests use fake clients and bus-free local serialization only."""

import ast
import sys
from copy import deepcopy
from dataclasses import FrozenInstanceError, replace
from enum import IntEnum
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Any
from unittest.mock import MagicMock

import pytest
from gi.repository import GLib

from hyprmod.core import network

WIRED = "802-3-ethernet"
WIFI = "802-11-wireless"
ROOT = "/org/freedesktop/NetworkManager/"
UUID = "11111111-1111-4111-8111-111111111111"


class State(IntEnum):
    UNKNOWN = 0
    ASLEEP = 10
    DISCONNECTED = 20
    DISCONNECTING = 30
    CONNECTING = 40
    CONNECTED_LOCAL = 50
    CONNECTED_SITE = 60
    CONNECTED_GLOBAL = 70


class DeviceState(IntEnum):
    UNKNOWN = 0
    UNMANAGED = 10
    UNAVAILABLE = 20
    DISCONNECTED = 30
    PREPARE = 40
    NEED_AUTH = 60
    ACTIVATED = 100
    FAILED = 120

    @property
    def value_nick(self):
        return self.name.lower().replace("_", "-")


class ActiveState(IntEnum):
    ACTIVATING = 1
    ACTIVATED = 2
    DEACTIVATED = 4


class Signals:
    def __init__(self):
        self.handlers = {}
        self.next_handler = 1
        self.removed_handlers = []

    def connect(self, signal, callback):
        handler = self.next_handler
        self.next_handler += 1
        self.handlers[handler] = (signal, callback)
        return handler

    def handler_disconnect(self, handler):
        del self.handlers[handler]
        self.removed_handlers.append(handler)

    def emit(self, signal):
        for name, callback in list(self.handlers.values()):
            if name == signal or name == "notify" and signal.startswith("notify::"):
                callback(self, None)


class Connection(Signals):
    def __init__(self, kind=WIRED, suffix="1"):
        super().__init__()
        self.path = ROOT + "Settings/" + suffix
        self.settings: dict[str, Any] = {
            "connection": {"id": "Configured connection", "uuid": UUID, "type": kind},
            kind: {"ssid": [116, 101, 115, 116]} if kind == WIFI else {},
            "ipv4": {"method": "auto"},
            "ipv6": {"method": "auto"},
        }
        self.serializations = []
        self.unsaved = False
        self.flags = 0

    def to_dbus(self, flags):
        self.serializations.append(flags)
        return SimpleNamespace(unpack=lambda: deepcopy(self.settings))

    def get_uuid(self):
        return self.settings["connection"]["uuid"]

    def get_unsaved(self):
        return self.unsaved

    def get_flags(self):
        return self.flags


class AccessPoint(Signals):
    def __init__(self, suffix="1", ssid=b"nearby\xff", bssid="02:00:00:00:00:01"):
        super().__init__()
        self.path = ROOT + "AccessPoint/" + suffix
        self.ssid = ssid
        self.bssid = bssid
        self.strength = 70
        self.flags = 1
        self.wpa = 0
        self.rsn = 0x188
        self.mode = 2
        self.seen = 995

    def get_ssid(self):
        return GLib.Bytes.new(self.ssid) if self.ssid else None

    def get_bssid(self):
        return self.bssid

    def get_strength(self):
        return self.strength

    def get_flags(self):
        return self.flags

    def get_wpa_flags(self):
        return self.wpa

    def get_rsn_flags(self):
        return self.rsn

    def get_mode(self):
        return self.mode

    def get_last_seen(self):
        return self.seen


class Device(Signals):
    def __init__(self, connection):
        super().__init__()
        self.path = ROOT + "Devices/1"
        self.interface = "eth0"
        self.kind = 1
        self.state = DeviceState.DISCONNECTED
        self.reason = 0
        self.real = True
        self.managed = True
        self.ports = []
        self.active: Any = None
        self.connections = [connection]
        self.disconnect_calls = 0
        self.disconnects = []
        self.disconnect_finishes = 0
        self.autoconnect = True
        self.aps = []
        self.last_scan = 990000
        self.active_ap = None
        self.scans = []
        self.scan_finishes = 0
        self.compatibility_checks = []
        self.compatibility_error: Exception | None = None
        self.compatibility_result = True

    def disconnect(self, cancellable=None):
        self.disconnect_calls += 1
        pytest.fail("NetworkManager Device.Disconnect must never be invoked")

    def get_path(self):
        pytest.fail("NM.Device.get_path is a udev path, not a D-Bus identity")

    def get_iface(self):
        return self.interface

    def get_device_type(self):
        return self.kind

    def get_state(self):
        return self.state

    def get_managed(self):
        return self.managed

    def get_autoconnect(self):
        return self.autoconnect

    def disconnect_async(self, cancellable, callback, data):
        self.disconnects.append((cancellable, callback, data))

    def disconnect_finish(self, result):
        self.disconnect_finishes += 1
        if isinstance(result, Exception):
            raise result
        return result

    def get_state_reason(self):
        return self.reason

    def is_real(self):
        return self.real

    def get_ports(self):
        return self.ports

    def get_active_connection(self):
        return self.active

    def get_available_connections(self):
        return self.connections

    def connection_compatible(self, connection):
        self.compatibility_checks.append(connection)
        if self.compatibility_error is not None:
            raise self.compatibility_error
        interface = connection.settings["connection"].get("interface-name")
        if interface is not None and interface != self.interface:
            raise GLib.Error.new_literal(
                GLib.quark_from_string("attune-test-device-error"),
                "Offline incompatible interface",
                3,
            )
        return self.compatibility_result

    def get_access_points(self):
        return self.aps

    def get_access_point_by_path(self, path):
        return next((ap for ap in self.aps if ap.path == path), None)

    def get_last_scan(self):
        return self.last_scan

    def get_active_access_point(self):
        return self.active_ap

    def request_scan_async(self, cancel, callback, data):
        self.scans.append((cancel, callback, data))

    def request_scan_finish(self, result):
        self.scan_finishes += 1
        if isinstance(result, Exception):
            raise result
        return result


class Active(Signals):
    def __init__(self, device, connection):
        super().__init__()
        self.path = ROOT + "ActiveConnection/1"
        self.state = ActiveState.ACTIVATING
        self.connection = connection
        self.devices = [device]
        self.controller: Any = None
        self.reason = 0

    def get_state(self):
        return self.state

    def get_state_reason(self):
        return self.reason

    def get_connection(self):
        return self.connection

    def get_uuid(self):
        return self.connection.get_uuid()

    def get_devices(self):
        return self.devices

    def get_controller(self):
        return self.controller


class Client(Signals):
    def __init__(self, device):
        super().__init__()
        self.owner = ":1.42"
        self.running = True
        self.devices = [device]
        self.connections = list(device.connections)
        self.actives = []
        self.requests = []
        self.finish_calls = 0
        self.start_error: Exception | None = None
        self.joins = []
        self.join_finishes = 0
        self.user_enabled = True
        self.hardware = True
        self.kernel_sw_enabled = True
        self.state = State.DISCONNECTED
        self.networking_enabled = True
        self.radio_requests = []
        self.radio_finishes = 0

    @property
    def wireless(self):
        flags = (self.user_enabled, self.hardware, self.kernel_sw_enabled)
        return None if None in flags else all(flags)

    @wireless.setter
    def wireless(self, enabled):
        # Legacy fixture assignments select the preference, never override rfkill flags.
        self.user_enabled = enabled

    def apply_radio_request(self):
        if self.state == State.ASLEEP or not self.networking_enabled:
            return
        enabled = self.radio_requests[-1][3].unpack()
        old_enabled = self.wireless
        self.user_enabled = enabled
        new_enabled = enabled and self.hardware
        if new_enabled != old_enabled:
            self.kernel_sw_enabled = new_enabled

    def dbus_set_property(
        self, path, interface, property_name, value, timeout, cancellable, callback, data
    ):
        self.radio_requests.append(
            (path, interface, property_name, value, timeout, cancellable, callback, data)
        )

    def dbus_set_property_finish(self, result):
        self.radio_finishes += 1
        if isinstance(result, Exception):
            raise result
        return result

    def wireless_set_enabled(self, enabled):
        pytest.fail("Optimistic void radio setter must never be used")

    def get_nm_running(self):
        return self.running

    def get_state(self):
        return self.state

    def networking_get_enabled(self):
        return self.networking_enabled

    def networking_set_enabled(self, enabled):
        pytest.fail("Attune must never enable networking or wake NetworkManager")

    def get_dbus_name_owner(self):
        return self.owner

    def get_devices(self):
        return self.devices

    def get_device_by_path(self, path):
        return next((d for d in self.devices if d.path == path), None)

    def get_connection_by_path(self, path):
        return next((c for c in self.connections if c.path == path), None)

    def get_active_connections(self):
        return self.actives

    def get_connections(self):
        return self.connections

    def wireless_get_enabled(self):
        return self.wireless

    def wireless_hardware_get_enabled(self):
        return self.hardware

    def add_and_activate_connection2(
        self, partial, device, specific, options, cancel, callback, data
    ):
        if self.start_error:
            raise self.start_error
        self.joins.append((partial, device, specific, options, cancel, callback, data))

    def add_and_activate_connection2_finish(self, result):
        self.join_finishes += 1
        if isinstance(result, Exception):
            raise result
        return result

    def activate_connection_async(self, connection, device, specific, cancel, callback, data):
        if self.start_error:
            raise self.start_error
        self.requests.append((connection, device, specific, cancel, callback, data))

    def activate_connection_finish(self, result):
        self.finish_calls += 1
        if isinstance(result, Exception):
            raise result
        return result


@pytest.fixture
def backend(monkeypatch):
    sources = {}
    new_requests = []
    cancellations = []
    connection = Connection()
    device = Device(connection)
    client = Client(device)

    def timeout(seconds, callback):
        source = max(sources, default=0) + 1
        sources[source] = (seconds, callback)
        return source

    def new_async(cancel, callback, data):
        new_requests.append((cancel, callback, data))

    def new_finish(result):
        if isinstance(result, Exception):
            raise result
        return result

    def cancellable():
        cancel = MagicMock(spec=["cancel"])
        cancellations.append(cancel)
        return cancel

    def partial_from_dbus(variant):
        connection = Connection(WIFI, "new")
        connection.settings = variant.unpack()
        return connection

    nm = SimpleNamespace(
        Client=SimpleNamespace(new_async=new_async, new_finish=MagicMock(side_effect=new_finish)),
        Object=SimpleNamespace(get_path=lambda obj: obj.path),
        DeviceType=SimpleNamespace(ETHERNET=1, WIFI=2),
        DeviceState=DeviceState,
        State=State,
        ActiveConnectionState=ActiveState,
        ActiveConnectionStateReason=SimpleNamespace(NO_SECRETS=9, LOGIN_FAILED=10),
        DeviceStateReason=SimpleNamespace(NO_SECRETS=7),
        DeviceError=SimpleNamespace(FAILED=0, INVALIDCONNECTION=2, INCOMPATIBLECONNECTION=3),
        device_error_quark=lambda: GLib.quark_from_string("attune-test-device-error"),
        ConnectionSerializationFlags=SimpleNamespace(WITH_NON_SECRET=1),
        ManagerError=SimpleNamespace(PERMISSIONDENIED=1),
        AgentManagerError=SimpleNamespace(
            NOSECRETS=4,
            NOTREGISTERED=3,
            USERCANCELED=5,
            PERMISSIONDENIED=1,
        ),
        manager_error_quark=lambda: 101,
        agent_manager_error_quark=lambda: 102,
        SimpleConnection=SimpleNamespace(new_from_dbus=partial_from_dbus),
        SettingSecretFlags=SimpleNamespace(AGENT_OWNED=1),
        SettingWirelessSecurityPmf=SimpleNamespace(REQUIRED=3),
        SettingsConnectionFlags=SimpleNamespace(UNSAVED=1, VOLATILE=4),
        utils_get_timestamp_msec=lambda: 1000000,
    )
    monkeypatch.setattr(network, "NM", nm)
    monkeypatch.setattr(
        network,
        "Gio",
        SimpleNamespace(
            Cancellable=SimpleNamespace(new=cancellable),
            dbus_error_quark=lambda: 103,
            DBusError=SimpleNamespace(ACCESS_DENIED=9),
        ),
    )
    monkeypatch.setattr(network.GLib, "timeout_add_seconds", timeout)
    monkeypatch.setattr(network.GLib, "source_remove", lambda source: sources.pop(source))
    service = network.NetworkService()
    result = SimpleNamespace(
        service=service,
        connection=connection,
        device=device,
        client=client,
        sources=sources,
        new_requests=new_requests,
        cancellations=cancellations,
        nm=nm,
    )
    yield result
    service.close()
    assert not sources
    assert not client.handlers and not device.handlers and not connection.handlers
    assert device.disconnect_calls == 0
    assert all(not active.handlers for active in client.actives)
    assert all(not ap.handlers for d in client.devices for ap in d.aps)
    assert all(not c.handlers for c in client.connections)
    for cancel in cancellations:
        cancel.cancel.assert_called_once()


def observed(backend):
    calls = []
    backend.service.refresh(lambda *args: calls.append(args))
    _, callback, data = backend.new_requests[-1]
    callback(None, backend.client, data)
    assert len(calls) == 1 and calls[0][1] is None
    return calls[0][0]


def activate(backend):
    snapshot = observed(backend)
    device = snapshot.devices[0]
    calls = []
    backend.service.activate(snapshot, device, device.profiles[0], lambda *args: calls.append(args))
    return calls


def accepted(backend):
    active = Active(backend.device, backend.connection)
    backend.client.actives.append(active)
    backend.device.active = active
    *_, callback, data = backend.client.requests[-1]
    callback(backend.client, active, data)
    return active


@pytest.fixture
def profile_variant():
    return GLib.Variant(
        "a{sa{sv}}",
        {
            "connection": {
                "id": GLib.Variant("s", "Offline variant fixture"),
                "uuid": GLib.Variant("s", UUID),
                "type": GLib.Variant("s", WIFI),
            },
            WIFI: {
                "ssid": GLib.Variant("ay", [116, 101, 115, 116, 0, 255]),
                "mode": GLib.Variant("s", "infrastructure"),
            },
            "ipv4": {
                "method": GLib.Variant("s", "manual"),
                "address-data": GLib.Variant(
                    "aa{sv}",
                    [
                        {
                            "address": GLib.Variant("s", "192.0.2.10"),
                            "prefix": GLib.Variant("u", 24),
                        }
                    ],
                ),
                "route-data": GLib.Variant(
                    "aa{sv}",
                    [
                        {
                            "dest": GLib.Variant("s", "198.51.100.0"),
                            "prefix": GLib.Variant("u", 24),
                            "next-hop": GLib.Variant("s", "192.0.2.1"),
                            "metric": GLib.Variant("u", 100),
                        }
                    ],
                ),
            },
            "ipv6": {
                "method": GLib.Variant("s", "manual"),
                "address-data": GLib.Variant(
                    "aa{sv}",
                    [
                        {
                            "address": GLib.Variant("s", "2001:db8::10"),
                            "prefix": GLib.Variant("u", 64),
                        }
                    ],
                ),
            },
        },
    )


class TestSerialization:
    def test_real_nested_variant_bytes_roundtrip(self, profile_variant):
        restored = GLib.Variant.new_from_bytes(
            GLib.VariantType.new("a{sa{sv}}"),
            profile_variant.get_data_as_bytes(),
            False,
        )
        settings = restored.unpack()
        assert settings == profile_variant.unpack()
        assert isinstance(settings[WIFI]["ssid"], list)
        assert settings[WIFI]["ssid"] == [116, 101, 115, 116, 0, 255]
        assert settings["ipv4"]["address-data"] == [{"address": "192.0.2.10", "prefix": 24}]
        assert settings["ipv4"]["route-data"][0]["metric"] == 100
        assert settings["ipv6"]["address-data"] == [{"address": "2001:db8::10", "prefix": 64}]
        assert network.profile_eligible(settings, WIFI)
        fingerprint = network.profile_fingerprint(settings)
        assert fingerprint == network.profile_fingerprint(profile_variant.unpack())
        settings["ipv4"]["route-data"][0]["metric"] = 200
        assert fingerprint != network.profile_fingerprint(settings)

    def test_profile_consumes_real_variant_with_nonsecret_flag(
        self,
        backend,
        monkeypatch,
        profile_variant,
    ):
        serialize = MagicMock(return_value=profile_variant)
        monkeypatch.setattr(backend.connection, "to_dbus", serialize)
        profile = network._profile(backend.connection, WIFI)
        assert profile == network.NetworkProfile(
            backend.connection.path,
            UUID,
            "Offline variant fixture",
            network.profile_fingerprint(profile_variant.unpack()),
            bytes(profile_variant.unpack()[WIFI]["ssid"]),
            "open",
        )
        serialize.assert_called_once_with(backend.nm.ConnectionSerializationFlags.WITH_NON_SECRET)

    @pytest.mark.parametrize("agent_owned", [False, True])
    def test_optional_real_libnm_nonsecret_serialization(self, agent_owned):
        nm = network.NM
        if nm is None:
            pytest.skip("Optional libnm GI namespace is unavailable")
        flags = nm.SettingSecretFlags.AGENT_OWNED if agent_owned else nm.SettingSecretFlags.NONE
        fixture_secret = "offline-fixture-only-not-a-real-password"
        variant = GLib.Variant(
            "a{sa{sv}}",
            {
                "connection": {
                    "id": GLib.Variant("s", "Offline secret-flags fixture"),
                    "uuid": GLib.Variant("s", UUID),
                    "type": GLib.Variant("s", WIFI),
                },
                WIFI: {
                    "ssid": GLib.Variant("ay", [116, 101, 115, 116]),
                    "mode": GLib.Variant("s", "infrastructure"),
                },
                "802-11-wireless-security": {
                    "key-mgmt": GLib.Variant("s", "wpa-psk"),
                    "psk": GLib.Variant("s", fixture_secret),
                    "psk-flags": GLib.Variant("u", int(flags)),
                },
                "ipv4": {"method": GLib.Variant("s", "auto")},
                "ipv6": {"method": GLib.Variant("s", "auto")},
            },
        )
        connection = nm.SimpleConnection.new_from_dbus(variant)
        complete = connection.to_dbus(nm.ConnectionSerializationFlags.ALL).unpack()
        assert complete["802-11-wireless-security"]["psk"] == fixture_secret
        nonsecret = connection.to_dbus(nm.ConnectionSerializationFlags.WITH_NON_SECRET).unpack()
        assert "psk" not in nonsecret["802-11-wireless-security"]
        assert fixture_secret not in str(nonsecret)
        assert nonsecret[WIFI]["ssid"] == variant.unpack()[WIFI]["ssid"]
        assert network.profile_eligible(nonsecret, WIFI)
        assert len(network.profile_fingerprint(nonsecret)) == 64


class TestPureProfiles:
    def test_daemon_activation_timestamp_is_not_configuration(self):
        settings = Connection().settings
        before = network.profile_fingerprint(settings)
        settings["connection"]["timestamp"] = 1234567
        assert network.profile_fingerprint(settings) == before

    @pytest.mark.parametrize("kind", [WIRED, WIFI])
    def test_standalone_profile_and_order_independent_fingerprint(self, kind):
        settings = Connection(kind).settings
        assert network.profile_eligible(settings, kind)
        reversed_settings = dict(reversed(list(settings.items())))
        assert network.profile_fingerprint(settings) == network.profile_fingerprint(
            reversed_settings
        )
        changed = deepcopy(settings)
        changed["ipv4"]["method"] = "manual"
        assert network.profile_fingerprint(settings) != network.profile_fingerprint(changed)

    @pytest.mark.parametrize(
        "key,value",
        [
            ("controller", "bridge0"),
            ("master", "bridge0"),
            ("port-type", "bridge"),
            ("slave-type", "team"),
            ("secondaries", [UUID]),
            ("autoconnect-ports", 1),
            ("autoconnect-slaves", 1),
        ],
    )
    def test_reject_relationships_and_secondary_vpn(self, key, value):
        settings = Connection().settings
        settings["connection"][key] = value
        assert not network.profile_eligible(settings, WIRED)

    @pytest.mark.parametrize(
        "setting", ["vpn", "bridge", "bridge-port", "team-port", "bond", "dcb"]
    )
    def test_reject_nonstandalone_setting_even_with_ethernet_type(self, setting):
        settings = Connection().settings
        settings[setting] = {}
        assert not network.profile_eligible(settings, WIRED)

    @pytest.mark.parametrize("mode", ["ap", "adhoc", "mesh", "", "unknown"])
    def test_reject_noninfrastructure_wifi(self, mode):
        settings = Connection(WIFI).settings
        settings[WIFI]["mode"] = mode
        assert not network.profile_eligible(settings, WIFI)

    @pytest.mark.parametrize("ssid", [None, [], [True], [-1], [256], [0] * 33])
    def test_reject_malformed_or_missing_wifi_identity(self, ssid):
        settings = Connection(WIFI).settings
        settings[WIFI]["ssid"] = ssid
        assert not network.profile_eligible(settings, WIFI)

    @pytest.mark.parametrize("ip", ["ipv4", "ipv6"])
    def test_reject_shared_ip(self, ip):
        settings = Connection().settings
        settings[ip]["method"] = "shared"
        assert not network.profile_eligible(settings, WIRED)

    @pytest.mark.parametrize("settings", [None, [], {}, {"connection": []}])
    def test_malformed_settings(self, settings):
        assert not network.profile_eligible(settings, WIRED)


class TestObservation:
    def test_only_eligible_wifi_profiles_are_observed_without_scanning(self, backend):
        wifi = Connection(WIFI)
        hotspot = Connection(WIFI, suffix="2")
        hotspot.settings[WIFI]["mode"] = "ap"
        backend.device.kind = 2
        backend.device.interface = "wlan0"
        backend.device.connections = [wifi, hotspot]
        snapshot = observed(backend)
        device = snapshot.devices[0]
        assert device.kind == WIFI and device.available
        assert len(device.profiles) == 1 and device.profiles[0].path == wifi.path
        assert not backend.client.requests

    def test_construction_does_nothing_and_refresh_is_fresh(self, backend):
        assert not backend.new_requests and not backend.sources
        first = observed(backend)
        second = observed(backend)
        assert first is not second and len(backend.new_requests) == 2
        assert first.owner == ":1.42"
        assert first.devices[0].interface == "eth0"
        assert first.devices[0].state == "disconnected"
        assert backend.connection.serializations == [1, 1]
        assert not backend.client.requests
        with pytest.raises(FrozenInstanceError):
            setattr(first, "owner", ":1.99")

    def test_missing_namespace(self, backend, monkeypatch):
        monkeypatch.setattr(network, "NM", None)
        calls = []
        backend.service.refresh(lambda *args: calls.append(args))
        assert "namespace" in calls[0][1]
        assert not backend.new_requests and not backend.sources

    @pytest.mark.parametrize("failure", ["require_version", "import_module"])
    def test_import_without_optional_namespace(self, backend, monkeypatch, failure):
        module = ModuleType("attune_network_without_nm")
        source = Path(network.__file__).read_text()
        with monkeypatch.context() as scoped:
            require_version = MagicMock(
                side_effect=ValueError("missing") if failure == "require_version" else None
            )
            import_module = MagicMock(side_effect=ImportError("missing namespace"))
            scoped.setattr(network.gi, "require_version", require_version)
            scoped.setattr(network.importlib, "import_module", import_module)
            scoped.setitem(sys.modules, module.__name__, module)
            exec(compile(source, network.__file__, "exec"), module.__dict__)
            require_version.assert_called_once_with("NM", "1.0")
            if failure == "import_module":
                import_module.assert_called_once_with("gi.repository.NM")
            else:
                import_module.assert_not_called()
        assert module.__dict__["NM"] is None
        module.__dict__["NetworkService"]().close()
        assert not backend.new_requests

    def test_missing_daemon(self, backend):
        backend.client.running = False
        calls = []
        backend.service.refresh(lambda *args: calls.append(args))
        backend.new_requests[0][1](None, backend.client, None)
        assert "not running" in calls[0][1] and "will not start" in calls[0][1]
        assert not backend.client.requests and not backend.sources

    @pytest.mark.parametrize("phase", ["start", "finish"])
    def test_bus_and_initialization_failure_are_sanitized(self, backend, monkeypatch, phase):
        calls = []
        if phase == "start":
            monkeypatch.setattr(
                backend.nm.Client,
                "new_async",
                MagicMock(
                    side_effect=RuntimeError("PRIVATE-DATA"),
                ),
            )
        backend.service.refresh(lambda *args: calls.append(args))
        if phase == "finish":
            backend.new_requests[0][1](None, RuntimeError("PRIVATE-DATA"), None)
        assert len(calls) == 1 and "PRIVATE" not in calls[0][1]
        assert not backend.sources

    @pytest.mark.parametrize(
        "attribute,value",
        [
            ("managed", False),
            ("real", False),
            ("kind", 13),
            ("state", DeviceState.UNAVAILABLE),
            ("ports", [object()]),
        ],
    )
    def test_unavailable_devices_are_honest_and_not_selectable(self, backend, attribute, value):
        setattr(backend.device, attribute, value)
        device = observed(backend).devices[0]
        assert not device.available and not device.profiles

    def test_controller_device_is_not_selectable(self, backend):
        active = Active(backend.device, backend.connection)
        active.controller = object()
        backend.device.active = active
        assert not observed(backend).devices[0].available

    def test_identical_labels_keep_distinct_paths_and_uuids(self, backend):
        second = Connection(suffix="2")
        second.settings["connection"]["uuid"] = "22222222-2222-4222-8222-222222222222"
        backend.device.connections.append(second)
        profiles = observed(backend).devices[0].profiles
        assert profiles[0].name == profiles[1].name
        assert profiles[0].path != profiles[1].path and profiles[0].uuid != profiles[1].uuid

    @pytest.mark.parametrize("key,value", [("uuid", "invalid"), ("id", "bad\nlabel")])
    def test_invalid_metadata_fails_closed(self, backend, key, value):
        backend.connection.settings["connection"][key] = value
        calls = []
        backend.service.refresh(lambda *args: calls.append(args))
        backend.new_requests[0][1](None, backend.client, None)
        assert calls[0][0] is None and calls[0][1]

    @pytest.mark.parametrize("change", ["duplicate_device", "duplicate_profile", "path", "iface"])
    def test_malformed_boundary_identities_fail_closed(self, backend, change):
        if change == "duplicate_device":
            backend.client.devices.append(backend.device)
        elif change == "duplicate_profile":
            backend.device.connections.append(backend.connection)
        elif change == "path":
            backend.device.path = ROOT + "Devices//1"
        else:
            backend.device.interface = "eth\n0"
        calls = []
        backend.service.refresh(lambda *a: calls.append(a))
        backend.new_requests[0][1](None, backend.client, None)
        assert len(calls) == 1 and calls[0][0] is None and calls[0][1]
        assert not backend.client.requests


class TestActivation:
    @pytest.mark.parametrize("missing_bssid", [None, ""])
    @pytest.mark.parametrize("resolution", ["populated", "replaced"])
    def test_configured_hidden_activation_survives_synthetic_ap(
        self, backend, missing_bssid, resolution
    ):
        wifi = Connection(WIFI)
        wifi.settings[WIFI]["hidden"] = True
        backend.device.kind, backend.device.interface = 2, "wlan0"
        backend.device.connections = [wifi]
        wired = Connection(suffix="2")
        wired.settings["connection"]["uuid"] = "22222222-2222-4222-8222-222222222222"
        ethernet = Device(wired)
        ethernet.path, ethernet.interface = ROOT + "Devices/2", "eth0"
        backend.client.devices.append(ethernet)
        backend.client.connections = [wifi, wired]
        backend.connection = wifi
        calls = activate(backend)
        placeholder = AccessPoint(ssid=b"test", bssid=missing_bssid)
        placeholder.flags, placeholder.rsn = 0, 0
        placeholder.seen = -1
        backend.device.aps = [placeholder]
        backend.device.active_ap = placeholder
        backend.device.state = DeviceState.PREPARE
        active = accepted(backend)
        backend.device.emit("notify::active-access-point")
        assert not calls
        current = backend.service._observe()
        assert current.devices[0].access_points == ()
        assert current.devices[0].profiles and current.devices[0].active_ap_path == placeholder.path
        assert current.devices[1].available and current.devices[1].profiles[0].path == wired.path
        if resolution == "replaced":
            real_ap = AccessPoint("2", ssid=b"test")
            real_ap.flags, real_ap.rsn = 0, 0
            backend.device.aps = [real_ap]
            backend.device.active_ap = real_ap
        else:
            placeholder.bssid, placeholder.seen = "02:00:00:00:00:01", 995
        backend.device.emit("notify::active-access-point")
        assert not calls
        active.state = ActiveState.ACTIVATED
        backend.device.state = DeviceState.ACTIVATED
        active.emit("notify::state")
        assert len(calls) == 1 and calls[0][1] is None
        assert len(calls[0][0].devices[0].access_points) == 1
        assert calls[0][0].devices[1].available
        assert backend.client.requests[0][:3] == (wifi, backend.device, None)
        assert not backend.client.joins and not backend.device.scans

    def test_infrastructure_wifi_uses_existing_profile_without_specific_ap_or_scan(self, backend):
        wifi = Connection(WIFI)
        backend.device.kind = 2
        backend.device.interface = "wlan0"
        backend.device.connections = [wifi]
        backend.client.connections = [wifi]
        backend.connection = wifi
        calls = activate(backend)
        assert backend.client.requests[0][:3] == (wifi, backend.device, None)
        active = accepted(backend)
        active.state = ActiveState.ACTIVATED
        backend.device.state = DeviceState.ACTIVATED
        active.emit("notify::state")
        assert len(calls) == 1 and calls[0][1] is None

    def test_lookup_argument_must_match_observed_uuid_path_and_settings(self, backend):
        replacement = Connection()
        replacement.settings["connection"]["uuid"] = "22222222-2222-4222-8222-222222222222"
        backend.client.connections = [replacement]
        calls = activate(backend)
        assert len(calls) == 1 and calls[0][1]
        assert not backend.client.requests

    @pytest.mark.parametrize("change", ["owner", "settings", "interface", "device", "profile"])
    def test_changed_identity_or_settings_prevents_dispatch(self, backend, change):
        snapshot = observed(backend)
        device = snapshot.devices[0]
        if change == "owner":
            backend.client.owner = ":1.99"
        elif change == "settings":
            backend.connection.settings["ipv4"]["method"] = "manual"
        elif change == "interface":
            backend.device.interface = "eth99"
        elif change == "device":
            backend.client.devices.clear()
        else:
            backend.device.connections.clear()
        calls = []
        backend.service.activate(snapshot, device, device.profiles[0], lambda *a: calls.append(a))
        assert len(calls) == 1 and calls[0][1]
        assert not backend.client.requests and not backend.sources
        assert "uncertain" not in calls[0][1]

    def test_equal_but_not_current_generation_is_rejected(self, backend):
        snapshot = observed(backend)
        copied = replace(snapshot)
        device = snapshot.devices[0]
        calls = []
        backend.service.activate(copied, device, device.profiles[0], lambda *a: calls.append(a))
        assert "stale" in calls[0][1] and not backend.client.requests

    def test_verified_already_activated_is_noop(self, backend):
        active = Active(backend.device, backend.connection)
        active.state = ActiveState.ACTIVATED
        backend.device.state = DeviceState.ACTIVATED
        backend.device.active = active
        backend.client.actives.append(active)
        calls = activate(backend)
        assert len(calls) == 1 and calls[0][1] is None
        assert not backend.client.requests and not backend.sources

    def test_finish_is_only_started_then_terminal_success(self, backend):
        calls = activate(backend)
        request = backend.client.requests[0]
        assert request[:3] == (backend.connection, backend.device, None)
        active = accepted(backend)
        assert not calls
        active.state = ActiveState.ACTIVATED
        backend.device.state = DeviceState.ACTIVATED
        backend.connection.settings["connection"]["timestamp"] = 1234567
        active.emit("notify::state")
        assert len(calls) == 1 and calls[0][1] is None
        assert calls[0][0].devices[0].active_uuid == UUID
        assert not active.handlers and not backend.sources

    def test_accepted_then_deactivated_with_no_secrets(self, backend):
        calls = activate(backend)
        active = accepted(backend)
        active.state = ActiveState.DEACTIVATED
        active.reason = 9
        active.emit("notify::state")
        assert len(calls) == 1
        assert "needs secrets" in calls[0][1] and "uncertain" in calls[0][1]
        assert not active.handlers

    def test_device_no_secrets_reason_is_reported_without_agent_interception(self, backend):
        calls = activate(backend)
        active = accepted(backend)
        backend.device.reason = 7
        active.state = ActiveState.DEACTIVATED
        active.emit("notify::state")
        assert "needs secrets" in calls[0][1]
        assert not active.handlers

    def test_handler_setup_failure_is_pre_dispatch_and_cleans_previous_handlers(
        self,
        backend,
        monkeypatch,
    ):
        monkeypatch.setattr(
            backend.device,
            "connect",
            MagicMock(
                side_effect=RuntimeError("handler setup failed"),
            ),
        )
        calls = activate(backend)
        assert len(calls) == 1 and "uncertain" not in calls[0][1]
        assert not backend.client.requests and not backend.client.handlers

    @pytest.mark.parametrize("change", ["owner", "settings", "association", "removed"])
    def test_tracking_fails_on_changed_target(self, backend, change):
        calls = activate(backend)
        active = accepted(backend)
        if change == "owner":
            backend.client.owner = ":1.99"
        elif change == "settings":
            backend.connection.settings["connection"]["secondaries"] = [UUID]
        elif change == "association":
            active.devices.clear()
        else:
            backend.client.actives.clear()
        active.emit("notify::state")
        assert len(calls) == 1 and "uncertain" in calls[0][1]
        assert not active.handlers

    def test_activated_state_requires_device_verification(self, backend):
        calls = activate(backend)
        active = accepted(backend)
        active.state = ActiveState.ACTIVATED
        active.emit("notify::state")
        assert not calls
        backend.device.state = DeviceState.ACTIVATED
        backend.device.emit("notify::state")
        assert len(calls) == 1 and calls[0][1] is None

    @pytest.mark.parametrize("phase", ["start", "finish"])
    def test_dispatch_failures_are_uncertain_and_cleaned(self, backend, phase):
        if phase == "start":
            backend.client.start_error = RuntimeError("PRIVATE-DATA")
        calls = activate(backend)
        if phase == "finish":
            *_, callback, data = backend.client.requests[0]
            callback(backend.client, RuntimeError("PRIVATE-DATA"), data)
        assert len(calls) == 1 and "uncertain" in calls[0][1]
        assert "PRIVATE" not in calls[0][1]
        assert not backend.sources and not backend.client.handlers


class TestLifetime:
    @pytest.mark.parametrize("terminal", ["success", "timeout", "close", "partial_setup"])
    def test_cleanup_removes_signal_handlers_without_device_disconnect(
        self,
        backend,
        monkeypatch,
        terminal,
    ):
        if terminal == "partial_setup":
            monkeypatch.setattr(
                backend.connection,
                "connect",
                MagicMock(
                    side_effect=RuntimeError("profile handler setup failed"),
                ),
            )
        calls = activate(backend)
        active = None
        if terminal != "partial_setup":
            active = accepted(backend)
            assert backend.device.handlers
            if terminal == "success":
                active.state = ActiveState.ACTIVATED
                backend.device.state = DeviceState.ACTIVATED
                active.emit("notify::state")
            elif terminal == "timeout":
                source, (_, expired) = next(iter(backend.sources.items()))
                del backend.sources[source]
                expired()
            else:
                backend.service.close()
        assert len(calls) == 1
        assert (calls[0][1] is None) == (terminal == "success")
        assert backend.device.disconnect_calls == 0
        assert backend.device.removed_handlers
        assert backend.client.removed_handlers
        assert not backend.device.handlers and not backend.client.handlers
        assert not backend.connection.handlers and not backend.sources
        if active is not None:
            assert active.removed_handlers and not active.handlers

    def test_deadline_setup_failure_completes_and_cancels(self, backend, monkeypatch):
        monkeypatch.setattr(
            network.GLib,
            "timeout_add_seconds",
            MagicMock(
                side_effect=RuntimeError("source setup failed"),
            ),
        )
        calls = []
        backend.service.refresh(lambda *a: calls.append(a))
        assert len(calls) == 1 and "deadline" in calls[0][1]
        assert not backend.new_requests and not backend.sources
        backend.cancellations[0].cancel.assert_called_once()

    def test_refresh_timeout_and_stale_completion(self, backend):
        calls = []
        backend.service.refresh(lambda *a: calls.append(a))
        source, (seconds, expired) = next(iter(backend.sources.items()))
        assert seconds == 10
        del backend.sources[source]
        expired()
        backend.new_requests[0][1](None, backend.client, None)
        assert len(calls) == 1 and "timed out" in calls[0][1]
        assert "uncertain" not in calls[0][1]
        backend.nm.Client.new_finish.assert_called_once()

    @pytest.mark.parametrize("close", [False, True])
    def test_activation_timeout_or_close_never_retries_and_drains_finish(self, backend, close):
        calls = activate(backend)
        request = backend.client.requests[0]
        if close:
            backend.service.close()
        else:
            source, (seconds, expired) = next(iter(backend.sources.items()))
            assert seconds == 60
            del backend.sources[source]
            expired()
        request[-2](backend.client, Active(backend.device, backend.connection), request[-1])
        assert len(calls) == 1 and "uncertain" in calls[0][1]
        assert backend.client.finish_calls == 1
        assert len(backend.client.requests) == 1
        request[3].cancel.assert_called_once()

    def test_stale_completion_cannot_finish_new_operation(self, backend):
        first = activate(backend)
        old = backend.client.requests[0]
        source, (_, expired) = next(iter(backend.sources.items()))
        del backend.sources[source]
        expired()
        second = activate(backend)
        old[-2](backend.client, RuntimeError("lost reply"), old[-1])
        assert len(first) == 1 and not second and len(backend.sources) == 1
        active = accepted(backend)
        backend.service.close()
        assert len(second) == 1 and not active.handlers

    def test_busy_rejection_does_not_cancel_first_operation(self, backend):
        first = []
        second = []
        backend.service.refresh(lambda *a: first.append(a))
        backend.service.refresh(lambda *a: second.append(a))
        assert not first and len(second) == 1 and "progress" in second[0][1]
        backend.service.close()
        assert len(first) == 1

    def test_need_auth_waits_for_agent_and_is_reported_on_timeout(self, backend):
        calls = activate(backend)
        active = accepted(backend)
        backend.device.state = DeviceState.NEED_AUTH
        backend.device.emit("notify::state")
        assert not calls
        source, (_, expired) = next(iter(backend.sources.items()))
        del backend.sources[source]
        expired()
        assert "needs secrets" in calls[0][1]
        assert not active.handlers


class TestSafeErrors:
    def test_optional_real_error_enum_abi_is_sanitized(self):
        nm = network.NM
        if nm is None:
            pytest.skip("Optional libnm GI namespace is unavailable")
        for domain, code, expected in (
            (nm.manager_error_quark(), nm.ManagerError.PERMISSIONDENIED, "authorization"),
            (nm.agent_manager_error_quark(), nm.AgentManagerError.NOSECRETS, "needs secrets"),
            (nm.agent_manager_error_quark(), nm.AgentManagerError.NOTREGISTERED, "no registered"),
            (nm.agent_manager_error_quark(), nm.AgentManagerError.USERCANCELED, "cancelled"),
        ):
            error = GLib.Error.new_literal(domain, "PRIVATE-CREDENTIAL", int(code))
            message = network._error(error)
            assert expected in message and "PRIVATE" not in message

    @pytest.mark.parametrize(
        "domain,code,expected",
        [
            (103, 9, "authorization"),
            (101, 1, "authorization"),
            (102, 4, "needs secrets"),
            (102, 3, "no registered"),
            (102, 5, "cancelled"),
        ],
    )
    def test_permission_and_secret_agent_errors_without_raw_message(
        self,
        backend,
        monkeypatch,
        domain,
        code,
        expected,
    ):
        class FakeError(Exception):
            def matches(self, candidate_domain, candidate_code):
                return (domain, code) == (candidate_domain, candidate_code)

        error = FakeError("PRIVATE-CREDENTIAL")
        with monkeypatch.context() as scoped:
            scoped.setattr(network.GLib, "Error", FakeError)
            calls = activate(backend)
            *_, callback, data = backend.client.requests[0]
            callback(backend.client, error, data)
        assert expected in calls[0][1] and "PRIVATE" not in calls[0][1]


class TestDisconnect:
    def start(self, backend):
        active = Active(backend.device, backend.connection)
        active.state = ActiveState.ACTIVATED
        backend.device.active = active
        backend.device.state = DeviceState.ACTIVATED
        backend.client.actives.append(active)
        return observed(backend)

    def request(self, backend, snapshot):
        calls = []
        backend.service.disconnect(snapshot, snapshot.devices[0], lambda *a: calls.append(a))
        return calls

    @pytest.mark.parametrize("kind", [WIRED, WIFI])
    @pytest.mark.parametrize("ack_first", [True, False])
    def test_ack_and_all_cached_postconditions_required(self, backend, kind, ack_first):
        if kind == WIFI:
            backend.device.kind, backend.device.interface = 2, "wlan0"
            backend.connection.settings = Connection(WIFI).settings
        before = deepcopy(backend.connection.settings)
        snapshot = self.start(backend)
        assert snapshot.devices[0].active_path == ROOT + "ActiveConnection/1"
        calls = self.request(backend, snapshot)
        cancel, callback, data = backend.device.disconnects[0]
        if ack_first:
            callback(backend.device, True, data)
            assert not calls
        backend.device.state = DeviceState.DISCONNECTED
        backend.device.emit("notify::state")
        assert not calls
        backend.device.active = None
        backend.device.emit("notify::active-connection")
        assert not calls
        backend.device.autoconnect = False
        backend.device.emit("notify::autoconnect")
        if not ack_first:
            assert not calls
            callback(backend.device, True, data)
        assert len(calls) == 1 and calls[0][1] is None
        assert calls[0][0].devices[0].autoconnect is False
        assert backend.connection.settings == before
        assert backend.client.connections == [backend.connection]
        assert not backend.client.requests and not backend.client.joins
        assert not backend.client.radio_requests and not backend.device.scans
        cancel.cancel.assert_called_once()

    @pytest.mark.parametrize("was_active", [True, False])
    def test_fresh_inactive_is_readonly_noop_without_suppressing_autoconnect(
        self, backend, was_active
    ):
        snapshot = self.start(backend) if was_active else observed(backend)
        backend.device.active = None
        backend.device.state = DeviceState.DISCONNECTED
        calls = self.request(backend, snapshot)
        assert len(calls) == 1 and calls[0][1] is None
        assert calls[0][0].devices[0].autoconnect is True
        assert not backend.device.disconnects

    @pytest.mark.parametrize(
        "change",
        [
            "generation",
            "owner",
            "path",
            "uuid",
            "state",
            "unavailable",
            "managed",
            "real",
            "ports",
            "controller",
            "kind",
            "interface",
            "removed",
            "appeared",
        ],
    )
    def test_preflight_rejects_changed_or_unsupported_activity(self, backend, change):
        snapshot = self.start(backend) if change != "appeared" else observed(backend)
        if change == "generation":
            snapshot = replace(snapshot)
        elif change == "owner":
            backend.client.owner = ":1.99"
        elif change == "path":
            backend.device.active.path = ROOT + "ActiveConnection/2"
        elif change == "uuid":
            backend.connection.settings["connection"]["uuid"] = (
                "22222222-2222-4222-8222-222222222222"
            )
        elif change == "state":
            backend.device.state = DeviceState.PREPARE
        elif change == "unavailable":
            backend.device.state = DeviceState.UNAVAILABLE
        elif change == "managed":
            backend.device.managed = False
        elif change == "real":
            backend.device.real = False
        elif change == "ports":
            backend.device.ports = [object()]
        elif change == "controller":
            backend.device.active.controller = object()
        elif change == "kind":
            backend.device.kind = 13
        elif change == "interface":
            backend.device.interface = "eth99"
        elif change == "removed":
            backend.client.devices.clear()
        else:
            backend.device.active = Active(backend.device, backend.connection)
            backend.device.state = DeviceState.PREPARE
        calls = self.request(backend, snapshot)
        assert len(calls) == 1 and calls[0][1]
        assert "uncertain" not in calls[0][1] and not backend.device.disconnects

    @pytest.mark.parametrize("change", ["path", "uuid", "owner", "removed", "unmanaged"])
    def test_post_dispatch_identity_loss_is_uncertain(self, backend, change):
        snapshot = self.start(backend)
        calls = self.request(backend, snapshot)
        if change == "path":
            replacement = Active(backend.device, backend.connection)
            replacement.path = ROOT + "ActiveConnection/2"
            backend.device.active = replacement
        elif change == "uuid":
            backend.connection.settings["connection"]["uuid"] = (
                "22222222-2222-4222-8222-222222222222"
            )
        elif change == "owner":
            backend.client.owner = ":1.99"
        elif change == "removed":
            backend.client.devices.clear()
        else:
            backend.device.managed = False
        backend.device.emit("notify::active-connection")
        assert len(calls) == 1 and "Disconnect outcome is uncertain" in calls[0][1]
        assert "new profile" not in calls[0][1]
        assert len(backend.device.disconnects) == 1 and not backend.client.requests


class TestWireless:
    def request(self, backend, enabled, snapshot=None):
        if snapshot is None:
            snapshot = observed(backend)
        calls = []
        backend.service.set_wireless(snapshot, enabled, lambda *a: calls.append(a))
        return calls

    @pytest.mark.parametrize("ack_first", [False, True])
    def test_on_from_software_off_unavailable_requires_ack_and_cache(self, backend, ack_first):
        nearby(backend)
        backend.client.wireless = False
        backend.device.state = DeviceState.UNAVAILABLE
        snapshot = observed(backend)
        assert not snapshot.devices[0].available
        assert snapshot.devices[0].wireless_present
        assert snapshot.wireless_enabled is False
        assert snapshot.wireless_hardware_enabled is True
        assert snapshot.wireless_control_available is True
        calls = self.request(backend, True, snapshot)
        path, interface, prop, value, timeout, cancel, callback, data = (
            backend.client.radio_requests[0]
        )
        assert (path, interface, prop, timeout) == (
            ROOT[:-1],
            "org.freedesktop.NetworkManager",
            "WirelessEnabled",
            30000,
        )
        assert value.get_type_string() == "b" and value.unpack() is True
        if ack_first:
            callback(backend.client, True, data)
            assert not calls and backend.client.wireless is False
        backend.client.wireless = True
        backend.client.emit("notify::wireless-enabled")
        if not ack_first:
            assert not calls
            callback(backend.client, True, data)
        assert len(calls) == 1 and calls[0][1] is None
        assert calls[0][0].devices[0].state == "unavailable"
        assert not backend.client.requests and not backend.client.joins and not backend.device.scans
        cancel.cancel.assert_called_once()

    @pytest.mark.parametrize("hardware", [False, True])
    def test_off_waits_for_all_managed_wifi_inactive_including_added_device(
        self, backend, hardware
    ):
        nearby(backend)
        backend.client.hardware = hardware
        backend.device.active = Active(backend.device, backend.connection)
        backend.device.state = DeviceState.ACTIVATED
        before = deepcopy(backend.connection.settings)
        calls = self.request(backend, False)
        *_, callback, data = backend.client.radio_requests[0]
        callback(backend.client, True, data)
        backend.client.wireless = False
        backend.client.emit("notify::wireless-enabled")
        assert not calls
        second = Device(Connection(WIFI))
        second.kind, second.path, second.interface = 2, ROOT + "Devices/2", "wlan1"
        second.state = DeviceState.PREPARE
        backend.client.devices.append(second)
        backend.client.emit("device-added")
        assert second.handlers
        backend.device.active = None
        backend.device.state = DeviceState.UNAVAILABLE
        backend.device.emit("notify::state")
        assert not calls
        second.state = DeviceState.UNAVAILABLE
        second.emit("notify::state")
        assert len(calls) == 1 and calls[0][1] is None
        assert calls[0][0].wireless_enabled is False
        assert calls[0][0].wireless_hardware_enabled is hardware
        assert not second.handlers and not backend.device.disconnects
        assert backend.connection.settings == before and not backend.client.requests

    def test_removed_busy_adapter_no_longer_blocks_other_present_wifi(self, backend):
        nearby(backend)
        second = Device(Connection(WIFI))
        second.kind, second.path, second.interface = 2, ROOT + "Devices/2", "wlan1"
        second.state = DeviceState.PREPARE
        backend.client.devices.append(second)
        calls = self.request(backend, False)
        *_, callback, data = backend.client.radio_requests[0]
        callback(backend.client, True, data)
        backend.client.wireless = False
        backend.client.emit("notify::wireless-enabled")
        assert not calls
        backend.client.devices.remove(second)
        backend.client.emit("device-removed")
        assert len(calls) == 1 and calls[0][1] is None and not second.handlers

    def test_effective_on_is_readonly(self, backend):
        nearby(backend)
        calls = self.request(backend, True)
        assert len(calls) == 1 and calls[0][1] is None
        assert not backend.client.radio_requests

    def test_retained_on_with_kernel_block_is_not_an_on_noop(self, backend):
        nearby(backend)
        backend.client.kernel_sw_enabled = False
        assert backend.client.user_enabled is True and backend.client.wireless is False
        calls = self.request(backend, True)
        assert not calls and len(backend.client.radio_requests) == 1
        *_, callback, data = backend.client.radio_requests[0]
        callback(backend.client, True, data)
        assert not calls
        backend.client.apply_radio_request()
        backend.client.emit("notify::wireless-enabled")
        assert len(calls) == 1 and calls[0][1] is None
        assert calls[0][0].wireless_enabled is True

    def test_unchanged_software_on_does_not_hide_hardware_block(self, backend):
        nearby(backend)
        backend.client.hardware = False
        calls = self.request(backend, True)
        assert len(calls) == 1 and "hardware-blocked" in calls[0][1]
        assert not backend.client.radio_requests

    def test_already_off_still_writes_and_waits_for_managed_connections_cleared(self, backend):
        nearby(backend)
        backend.client.wireless = False
        backend.device.active = Active(backend.device, backend.connection)
        backend.device.state = DeviceState.ACTIVATED
        calls = self.request(backend, False)
        assert not calls and len(backend.client.radio_requests) == 1
        *_, callback, data = backend.client.radio_requests[0]
        backend.client.apply_radio_request()
        callback(backend.client, True, data)
        assert not calls
        backend.device.active = None
        backend.device.state = DeviceState.UNAVAILABLE
        backend.device.emit("notify::state")
        assert len(calls) == 1 and calls[0][1] is None
        assert calls[0][0].devices[0].active_path is None
        assert len(backend.client.radio_requests) == 1 and not backend.device.disconnects

    @pytest.mark.parametrize("block", ["hardware", "kernel_sw"])
    def test_off_records_hidden_on_preference_only_with_confirmed_write(self, backend, block):
        backend.device.kind, backend.device.interface = 2, "wlan0"
        backend.connection.settings = Connection(WIFI).settings
        before = deepcopy(backend.connection.settings)
        if block == "hardware":
            backend.client.hardware = False
        else:
            backend.client.kernel_sw_enabled = False
        backend.device.state = DeviceState.UNAVAILABLE
        snapshot = observed(backend)
        assert backend.client.user_enabled is True
        assert snapshot.wireless_enabled is False
        assert snapshot.wireless_hardware_enabled is (block != "hardware")
        calls = self.request(backend, False, snapshot)
        assert not calls and len(backend.client.radio_requests) == 1
        path, interface, prop, value, _, _, callback, data = backend.client.radio_requests[0]
        assert (path, interface, prop) == (
            ROOT[:-1],
            "org.freedesktop.NetworkManager",
            "WirelessEnabled",
        )
        assert value.get_type_string() == "b" and value.unpack() is False
        backend.client.emit("notify::wireless-enabled")
        assert not calls and backend.client.user_enabled is True
        backend.client.apply_radio_request()
        backend.client.emit("notify::wireless-enabled")
        assert not calls and backend.client.user_enabled is False
        callback(backend.client, True, data)
        assert len(calls) == 1 and calls[0][1] is None
        assert calls[0][0].wireless_enabled is False
        backend.client.hardware = True
        backend.client.kernel_sw_enabled = True
        backend.client.emit("notify::wireless-hardware-enabled")
        after = backend.service._observe()
        assert after.wireless_enabled is False and after.wireless_hardware_enabled is True
        assert backend.client.connections == [backend.connection]
        assert backend.device.connections == [backend.connection]
        assert backend.connection.settings == before
        assert len(backend.client.radio_requests) == 1
        assert not backend.client.requests and not backend.client.joins
        assert not backend.device.disconnects and not backend.device.scans

    def test_asleep_manager_refuses_off_without_dispatch(self, backend):
        nearby(backend)
        backend.client.hardware = False
        backend.client.state = State.ASLEEP
        snapshot = observed(backend)
        assert snapshot.wireless_control_available is False
        calls = self.request(backend, False, snapshot)
        assert len(calls) == 1 and "not ready" in calls[0][1]
        assert "uncertain" not in calls[0][1] and not backend.client.radio_requests
        assert backend.client.user_enabled is True

    @pytest.mark.parametrize("enabled", [False, True])
    @pytest.mark.parametrize("change", ["asleep", "networking_disabled", "unknown", "invalid"])
    def test_not_ready_preflight_refuses_write_and_effective_on_noop(
        self, backend, enabled, change
    ):
        nearby(backend)
        snapshot = observed(backend)
        assert snapshot.wireless_control_available is True
        if change == "networking_disabled":
            backend.client.networking_enabled = False
        else:
            backend.client.state = {
                "asleep": State.ASLEEP,
                "unknown": State.UNKNOWN,
                "invalid": 999,
            }[change]
        assert backend.service._observe().wireless_control_available is False
        calls = self.request(backend, enabled, snapshot)
        assert len(calls) == 1 and "not ready" in calls[0][1]
        assert "uncertain" not in calls[0][1]
        assert not backend.client.radio_requests and not backend.client.requests
        assert not backend.client.joins and not backend.device.disconnects
        assert backend.client.state != State.DISCONNECTED or not backend.client.networking_enabled

    @pytest.mark.parametrize("enabled", [False, True])
    @pytest.mark.parametrize("change", ["asleep", "networking_disabled", "unknown"])
    @pytest.mark.parametrize("phase", ["signal_before_ack", "signal_after_ack", "reply_only"])
    def test_manager_not_ready_after_dispatch_is_uncertain_even_with_ack_and_effective_match(
        self, backend, enabled, change, phase
    ):
        nearby(backend)
        backend.client.wireless = not enabled
        calls = self.request(backend, enabled)
        assert not calls and len(backend.client.radio_requests) == 1
        *_, callback, data = backend.client.radio_requests[0]
        if phase == "signal_after_ack":
            callback(backend.client, True, data)
            assert not calls
        if change == "networking_disabled":
            backend.client.networking_enabled = False
            signal = "notify::networking-enabled"
        else:
            backend.client.state = State.ASLEEP if change == "asleep" else State.UNKNOWN
            signal = "notify::state"
        backend.client.wireless = enabled
        if phase != "reply_only":
            backend.client.emit(signal)
        if phase != "signal_after_ack":
            callback(backend.client, True, data)
        assert len(calls) == 1 and "not ready" in calls[0][1]
        assert "Global Wi-Fi software setting outcome is uncertain" in calls[0][1]
        assert calls[0][0] is None and len(backend.client.radio_requests) == 1
        assert not backend.client.handlers and not backend.device.handlers

    @pytest.mark.parametrize(
        "change",
        [
            "blocked",
            "unknown_software",
            "unknown_hardware",
            "no_wifi",
            "placeholder",
            "removed",
            "owner",
            "generation",
            "no_async_api",
        ],
    )
    def test_preflight_refusal_without_write(self, backend, monkeypatch, change):
        nearby(backend)
        backend.client.wireless = False
        snapshot = observed(backend)
        if change == "blocked":
            backend.client.hardware = False
        elif change == "unknown_software":
            backend.client.wireless = None
        elif change == "unknown_hardware":
            backend.client.hardware = None
        elif change == "no_wifi":
            backend.device.kind = 1
        elif change == "placeholder":
            backend.device.real = False
        elif change == "removed":
            backend.client.devices.clear()
        elif change == "owner":
            backend.client.owner = ":1.99"
        elif change == "generation":
            snapshot = replace(snapshot)
        else:
            monkeypatch.setattr(backend.client, "dbus_set_property", None)
        calls = self.request(backend, True, snapshot)
        assert len(calls) == 1 and calls[0][1]
        assert "uncertain" not in calls[0][1] and not backend.client.radio_requests

    @pytest.mark.parametrize("enabled", [0, 1, None, "false", [], object()])
    def test_non_boolean_input_is_not_coerced(self, backend, enabled):
        nearby(backend)
        calls = self.request(backend, enabled)
        assert len(calls) == 1 and "boolean" in calls[0][1]
        assert not backend.client.radio_requests

    @pytest.mark.parametrize("change", ["owner", "hardware", "removed"])
    def test_post_dispatch_context_loss_is_uncertain(self, backend, change):
        nearby(backend)
        backend.client.wireless = False
        calls = self.request(backend, True)
        if change == "owner":
            backend.client.owner = ":1.99"
        elif change == "hardware":
            backend.client.hardware = False
        else:
            backend.client.devices.clear()
        backend.client.emit("notify::wireless-hardware-enabled")
        assert len(calls) == 1
        assert "Global Wi-Fi software setting outcome is uncertain" in calls[0][1]
        assert "profile" not in calls[0][1] and len(backend.client.radio_requests) == 1


class TestControlLifetime:
    def test_explicit_mutator_allowlist_and_no_secret_requests(self):
        tree = ast.parse(Path(network.__file__).read_text())
        mutators = {
            node.func.attr
            for node in ast.walk(tree)
            if isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr.startswith(
                (
                    "activate_connection",
                    "add_and_activate",
                    "request_scan",
                    "disconnect",
                    "dbus_set",
                    "wireless_set",
                    "networking_set",
                    "set_",
                    "update",
                    "delete",
                    "save",
                    "get_secrets",
                )
            )
            and not node.func.attr.endswith("_finish")
        }
        assert mutators == {
            "activate_connection_async",
            "add_and_activate_connection2",
            "request_scan_async",
            "disconnect_async",
            "dbus_set_property",
        }

    @pytest.mark.parametrize("action", ["disconnect", "wireless"])
    @pytest.mark.parametrize(
        "terminal", ["timeout", "cancel", "close", "denied", "false", "ack_only", "cache_only"]
    )
    def test_no_retry_late_reply_drained_and_action_specific_uncertainty(
        self, backend, monkeypatch, action, terminal
    ):
        if action == "disconnect":
            snapshot = TestDisconnect().start(backend)
            calls = TestDisconnect().request(backend, snapshot)
            request = backend.device.disconnects[0]
            source = backend.device
        else:
            nearby(backend)
            backend.client.wireless = False
            calls = TestWireless().request(backend, True)
            request = backend.client.radio_requests[0]
            source = backend.client
        callback, data = request[-2:]
        if terminal == "denied":
            domain = GLib.quark_from_string("attune-test-manager-permission")
            monkeypatch.setattr(backend.nm, "manager_error_quark", lambda: domain)
            error = GLib.Error.new_literal(domain, "PRIVATE-CREDENTIAL", 1)
            callback(source, error, data)
            assert "authorization" in calls[0][1]
        elif terminal == "false":
            callback(source, False, data)
        elif terminal in ("cancel", "close"):
            getattr(backend.service, terminal)()
        else:
            if terminal == "ack_only":
                callback(source, True, data)
                assert not calls
            elif terminal == "cache_only":
                backend.device.active = None
                backend.device.state = DeviceState.DISCONNECTED
                backend.device.autoconnect = False
                backend.client.wireless = True
                backend.device.emit("notify::state")
                backend.client.emit("notify::wireless-enabled")
                assert not calls
            timer, (_, expired) = next(iter(backend.sources.items()))
            del backend.sources[timer]
            expired()
        callback(source, True, data)
        assert len(calls) == 1 and "uncertain" in calls[0][1]
        assert "PRIVATE" not in calls[0][1] and "new profile" not in calls[0][1]
        assert not backend.client.handlers and not backend.device.handlers
        assert not backend.client.requests and not backend.client.joins
        assert not backend.device.scans and not backend.sources
        assert len(backend.device.disconnects) + len(backend.client.radio_requests) == 1
        if action == "disconnect":
            assert backend.device.disconnect_finishes >= 1
        else:
            assert backend.client.radio_finishes >= 1

    def test_optional_real_gi_argument_shapes_without_client_construction(self):
        nm = network.NM
        if nm is None:
            pytest.skip("Optional libnm GI namespace is unavailable")
        for function, names in (
            (nm.Device.disconnect_async, ["cancellable", "callback", "user_data"]),
            (nm.Device.disconnect_finish, ["result"]),
            (
                nm.Client.dbus_set_property,
                [
                    "object_path",
                    "interface_name",
                    "property_name",
                    "value",
                    "timeout_msec",
                    "cancellable",
                    "callback",
                    "user_data",
                ],
            ),
            (nm.Client.dbus_set_property_finish, ["result"]),
        ):
            assert [arg.get_name() for arg in function.get_arguments()] == names
        assert "-> bool" in nm.Device.disconnect_finish.__doc__
        assert "-> bool" in nm.Client.dbus_set_property_finish.__doc__


def nearby(backend):
    backend.device.kind = 2
    backend.device.interface = "wlan0"
    backend.device.connections = []
    backend.client.connections = []
    ap = AccessPoint()
    backend.device.aps = [ap]
    return ap


def join(backend, *, autoconnect=True):
    snapshot = observed(backend)
    device = snapshot.devices[0]
    calls = []
    backend.service.join(
        snapshot,
        device,
        device.access_points[0],
        lambda *a: calls.append(a),
        autoconnect=autoconnect,
    )
    return calls


def joined(backend, *, publish=True, lock_bssid=False):
    partial, device, _path, _options, _cancel, callback, data = backend.client.joins[-1]
    remote = Connection(WIFI, "42")
    remote.settings = deepcopy(partial.settings)
    remote.settings["connection"]["interface-name"] = device.interface
    if lock_bssid:
        selected = device.get_access_point_by_path(_path)
        remote.settings[WIFI]["bssid"] = list(bytes.fromhex(selected.bssid.replace(":", "")))
    if publish:
        backend.client.connections.append(remote)
        device.connections.append(remote)
    active = Active(device, remote)
    backend.client.actives.append(active)
    device.active = active
    callback(backend.client, (active, GLib.Variant("a{sv}", {})), data)
    return active, remote


def connected(backend, active):
    active.state = ActiveState.ACTIVATED
    backend.device.state = DeviceState.ACTIVATED
    backend.device.active_ap = backend.device.aps[0]
    active.emit("notify::state")


class TestNearby:
    @pytest.mark.parametrize("missing_bssid", [None, ""])
    def test_synthetic_ap_does_not_hide_real_nearby_or_ethernet(self, backend, missing_bssid):
        ap = nearby(backend)
        placeholder = AccessPoint("2", ssid=b"configured", bssid=missing_bssid)
        backend.device.aps.append(placeholder)
        backend.device.active_ap = placeholder
        wired = Connection(suffix="2")
        ethernet = Device(wired)
        ethernet.path, ethernet.interface = ROOT + "Devices/2", "eth0"
        backend.client.devices.append(ethernet)
        snapshot = observed(backend)
        assert len(snapshot.devices[0].access_points) == 1
        assert snapshot.devices[0].access_points[0].path == ap.path
        assert snapshot.devices[0].active_ap_path == placeholder.path
        assert snapshot.devices[1].available and snapshot.devices[1].profiles[0].path == wired.path
        assert not backend.device.scans and not backend.client.requests and not backend.client.joins

    @pytest.mark.parametrize("bssid", ["invalid", " ", "02:00:00:00:00", "02:00:00:00:00:GG", 0])
    def test_nonempty_malformed_ap_bssid_is_not_silently_ignored(self, backend, bssid):
        nearby(backend).bssid = bssid
        calls = []
        backend.service.refresh(lambda *args: calls.append(args))
        _, callback, data = backend.new_requests[-1]
        callback(None, backend.client, data)
        assert len(calls) == 1 and calls[0][0] is None
        assert "invalid access point BSSID" in calls[0][1]

    @pytest.mark.parametrize(
        "ssid,label",
        [(b"Cafe", "Cafe"), (b"Cafe\n", "Cafe\\n"), (b"\xff", "\\xff"), (b"", "Hidden SSID")],
    )
    def test_ssid_label_is_readable_without_using_display_text_as_identity(self, ssid, label):
        assert network.ssid_label(ssid) == label

    @pytest.mark.parametrize(
        "ssid,mode,flags,wpa,rsn,expected",
        [
            (b"a", 2, 0, 0, 0, "open"),
            (b"a", 2, 8, 0, 0, "open"),
            (b"a", 2, 1, 0, 0x188, "wpa2-personal"),
            (b"a", 2, 1, 0x1CC, 0x188, "wpa2-personal"),
            (b"a", 2, 1, 0, 0x488, "wpa3-personal"),
            (b"a", 2, 1, 0, 0x588, "wpa3-personal"),
            (b"a", 2, 1, 0x1CC, 0x588, "wpa3-personal"),
            (b"a", 2, 0, 0, 0x488, "unsupported"),
            (b"a", 2, 1, 0, 0x408, "unsupported"),
            (b"a", 2, 1, 0, 0x480, "unsupported"),
            (b"a", 2, 1, 0, 0x444, "unsupported"),
            (b"a", 2, 1, 0, 0x688, "unsupported"),
            (b"a", 2, 1, 0, 0xC88, "unsupported"),
            (b"a", 2, 1, 0, 0x1488, "unsupported"),
            (b"a", 2, 1, 0, 0x2488, "unsupported"),
            (b"a", 2, 1, 0, 0x4488, "unsupported"),
            (b"a", 2, 1, 0x288, 0x488, "unsupported"),
            (b"a", 2, 1, 0x488, 0x188, "unsupported"),
            (b"a", 2, 1, 0, 0, "unsupported"),
            (b"a", 2, 1, 0x144, 0, "unsupported"),
            (b"a", 2, 1, 0, 0x288, "unsupported"),
            (b"a", 2, 0, 0, 0x888, "unsupported"),
            (b"a", 2, 0, 0, 0x1000, "unsupported"),
            (b"a", 2, 1, 0, 0x2188, "unsupported"),
            (b"a", 2, 0x10, 0, 0, "unsupported"),
            (b"a", 2, 1, 0, 0x4188, "unsupported"),
            (b"a", 2, 0, 0, 0x188, "unsupported"),
            (b"a", 1, 0, 0, 0, "unsupported"),
            (b"a", 3, 0, 0, 0, "unsupported"),
            (b"", 2, 0, 0, 0, "hidden-unsupported"),
            (b"\0\0", 2, 0, 0, 0, "hidden-unsupported"),
        ],
    )
    def test_security_never_infers_open_or_downgrades(self, ssid, mode, flags, wpa, rsn, expected):
        assert network.access_point_security(ssid, mode, flags, wpa, rsn) == expected

    def test_cached_raw_identity_per_ap_and_adapter(self, backend):
        ap = nearby(backend)
        second = AccessPoint("2", ap.ssid, "02:00:00:00:00:02")
        backend.device.aps.append(second)
        other = Device(Connection(WIFI))
        other.path, other.interface, other.kind = ROOT + "Devices/2", "wlan1", 2
        other.aps = [ap]
        backend.client.devices.append(other)
        snapshot = observed(backend)
        first, another = snapshot.devices
        assert len(first.access_points) == 2
        a, b = first.access_points
        assert a.ssid == b.ssid == b"nearby\xff"
        assert a.bssid != b.bssid and a.path != b.path
        assert a.strength == 70 and a.fresh and a.joinable
        assert a.device_path != another.access_points[0].device_path
        assert first.last_scan == 990000 and first.active_ap_path is None
        assert not backend.device.scans and not other.scans and not backend.client.joins
        with pytest.raises(FrozenInstanceError):
            setattr(a, "ssid", b"wrong")

    @pytest.mark.parametrize("seen,fresh", [(-1, False), (879, False), (880, True), (1001, False)])
    def test_freshness_uses_boottime_seconds(self, backend, seen, fresh):
        nearby(backend).seen = seen
        assert observed(backend).devices[0].access_points[0].fresh is fresh

    def test_ethernet_has_semantically_empty_wifi_fields(self, backend):
        device = observed(backend).devices[0]
        assert device.access_points == () and device.last_scan == -1
        assert device.active_ap_path is None


class TestScan:
    def test_ack_is_not_completion_last_scan_must_advance(self, backend):
        nearby(backend)
        snapshot = observed(backend)
        calls = []
        backend.service.scan(snapshot, snapshot.devices[0], lambda *a: calls.append(a))
        cancel, callback, data = backend.device.scans[0]
        callback(backend.device, True, data)
        assert not calls
        backend.device.emit("notify::last-scan")
        assert not calls
        backend.device.last_scan += 1000
        backend.device.emit("notify::last-scan")
        assert len(calls) == 1 and calls[0][1] is None
        assert calls[0][0].devices[0].last_scan == 991000
        assert not backend.client.requests and not backend.client.joins
        cancel.cancel.assert_called_once()

    def test_scan_before_ack_is_observed_after_acceptance(self, backend):
        nearby(backend)
        snapshot = observed(backend)
        calls = []
        backend.service.scan(snapshot, snapshot.devices[0], lambda *a: calls.append(a))
        backend.device.last_scan += 1
        backend.device.emit("notify::last-scan")
        assert not calls
        _, callback, data = backend.device.scans[0]
        callback(backend.device, True, data)
        assert len(calls) == 1 and calls[0][1] is None

    @pytest.mark.parametrize("change", ["owner", "gone", "unmanaged", "rfkill"])
    def test_scan_tracking_identity_failures(self, backend, change):
        nearby(backend)
        snapshot = observed(backend)
        calls = []
        backend.service.scan(snapshot, snapshot.devices[0], lambda *a: calls.append(a))
        if change == "owner":
            backend.client.owner = ":1.99"
        elif change == "gone":
            backend.client.devices.clear()
        elif change == "unmanaged":
            backend.device.managed = False
        else:
            backend.client.hardware = False
        backend.client.emit("device-removed")
        assert len(calls) == 1 and calls[0][1]
        assert "uncertain" not in calls[0][1] and "no connection" in calls[0][1]
        assert not backend.device.handlers

    @pytest.mark.parametrize("terminal", ["timeout", "cancel", "close", "denied", "false"])
    def test_scan_terminal_and_late_callbacks(self, backend, terminal):
        nearby(backend)
        snapshot = observed(backend)
        calls = []
        backend.service.scan(snapshot, snapshot.devices[0], lambda *a: calls.append(a))
        _, callback, data = backend.device.scans[0]
        if terminal == "timeout":
            source, (seconds, expired) = next(iter(backend.sources.items()))
            assert seconds == 30
            del backend.sources[source]
            expired()
        elif terminal == "denied":
            callback(backend.device, RuntimeError("PRIVATE"), data)
        elif terminal == "false":
            callback(backend.device, False, data)
        else:
            getattr(backend.service, terminal)()
        callback(backend.device, True, data)
        assert len(calls) == 1 and calls[0][1]
        assert "PRIVATE" not in calls[0][1] and "uncertain" not in calls[0][1]
        assert backend.device.scan_finishes >= 1
        assert not backend.client.joins and not backend.client.requests


class TestJoin:
    @pytest.mark.parametrize("rsn", [0, 0x188, 0x488, 0x588])
    def test_default_ssid_completed_selected_bssid_lock_is_preserved(self, backend, rsn):
        ap = nearby(backend)
        ap.ssid, ap.rsn = b"NETGEAR", rsn
        if rsn == 0:
            ap.flags = 0
        calls = join(backend, autoconnect=False)
        partial = backend.client.joins[0][0]
        assert "bssid" not in partial.settings[WIFI]
        active, remote = joined(backend, lock_bssid=True)
        expected = [2, 0, 0, 0, 0, 1]
        assert remote.settings[WIFI]["bssid"] == expected and not calls
        remote.unsaved = True
        connected(backend, active)
        assert not calls
        remote.unsaved = False
        remote.emit("notify::unsaved")
        assert len(calls) == 1 and calls[0][1] is None
        assert remote.settings[WIFI]["bssid"] == expected
        assert remote.settings["connection"]["interface-name"] == backend.device.interface
        assert remote.settings["connection"]["autoconnect"] is False
        assert remote.settings["connection"]["permissions"] == [f"user:{GLib.get_user_name()}:"]
        assert backend.client.joins[0][3].unpack() == {"persist": "disk"}
        assert not backend.client.requests and not backend.device.scans

    @pytest.mark.parametrize(
        "bssid",
        [
            [2, 0, 0, 0, 0, 99],
            "02:00:00:00:00:01",
            None,
            [],
            [2, 0, 0, 0, 0],
            [2, 0, 0, 0, 0, 1, 0],
            [2, 0, 0, 0, 0, True],
            [2, 0, 0, 0, 0, -1],
            [2, 0, 0, 0, 0, 256],
        ],
    )
    def test_foreign_or_malformed_completed_bssid_lock_fails(self, backend, bssid):
        nearby(backend).ssid = b"NETGEAR"
        calls = join(backend)
        active, remote = joined(backend, lock_bssid=True)
        remote.settings[WIFI]["bssid"] = bssid
        active.emit("notify::state")
        assert len(calls) == 1 and "device policy changed" in calls[0][1]
        assert "uncertain" in calls[0][1]
        assert len(backend.client.joins) == 1 and not backend.client.requests
        assert not active.handlers and not remote.handlers

    @pytest.mark.parametrize("missing_bssid", [None, ""])
    @pytest.mark.parametrize("stage", ["before_join", "lookup", "active"])
    def test_new_join_never_accepts_placeholder_identity(
        self, backend, monkeypatch, missing_bssid, stage
    ):
        ap = nearby(backend)
        snapshot = observed(backend)
        device = snapshot.devices[0]
        placeholder = AccessPoint("2", ssid=ap.ssid, bssid=missing_bssid)
        if stage == "before_join":
            ap.bssid = missing_bssid
        elif stage == "lookup":
            monkeypatch.setattr(
                backend.device, "get_access_point_by_path", lambda _path: placeholder
            )
        calls = []
        backend.service.join(
            snapshot,
            device,
            device.access_points[0],
            lambda *args: calls.append(args),
            autoconnect=True,
        )
        if stage != "active":
            assert len(calls) == 1 and "access point" in calls[0][1]
            assert "uncertain" not in calls[0][1] and not backend.client.joins
            return
        active, _remote = joined(backend)
        backend.device.aps.append(placeholder)
        backend.device.active_ap = placeholder
        backend.device.state = DeviceState.ACTIVATED
        active.state = ActiveState.ACTIVATED
        active.emit("notify::state")
        assert not calls
        backend.device.active_ap = ap
        backend.device.emit("notify::active-access-point")
        assert len(calls) == 1 and calls[0][1] is None

    @pytest.mark.parametrize(
        "kind", ["hidden", "mixed_sae_eap", "enterprise", "owe", "wep", "adhoc"]
    )
    def test_unsupported_networks_never_dispatch(self, backend, kind):
        ap = nearby(backend)
        if kind == "hidden":
            ap.ssid = b""
        elif kind == "mixed_sae_eap":
            ap.rsn = 0x688
        elif kind == "enterprise":
            ap.rsn = 0x288
        elif kind == "owe":
            ap.rsn = 0x888
        elif kind == "wep":
            ap.rsn = 0
        else:
            ap.mode = 1
        calls = join(backend)
        assert len(calls) == 1 and calls[0][1]
        assert not backend.client.joins and not backend.device.scans

    @pytest.mark.parametrize("autoconnect", [True, False])
    @pytest.mark.parametrize("security", ["open", "wpa2-personal", "wpa3-personal"])
    def test_private_partial_no_secret_and_explicit_disk(self, backend, autoconnect, security):
        ap = nearby(backend)
        if security == "open":
            ap.flags, ap.rsn = 0, 0
        elif security == "wpa3-personal":
            ap.rsn = 0x488
        calls = join(backend, autoconnect=autoconnect)
        partial, device, path, options, *_ = backend.client.joins[0]
        settings = partial.settings
        assert device is backend.device and path == ap.path
        assert options.unpack() == {"persist": "disk"}
        assert settings["connection"]["permissions"] == [f"user:{GLib.get_user_name()}:"]
        assert settings["connection"]["autoconnect"] is autoconnect
        assert settings["connection"]["uuid"] != UUID
        assert settings["connection"]["interface-name"] == backend.device.interface
        assert settings[WIFI] == {"ssid": list(ap.ssid), "mode": "infrastructure"}
        if security != "open":
            sec = settings["802-11-wireless-security"]
            assert sec["psk-flags"] == 1 and "psk" not in sec
            assert sec["proto"] == ["rsn"] and sec["pairwise"] == ["ccmp"]
            assert sec["group"] == ["ccmp"]
            if security == "wpa3-personal":
                assert sec["key-mgmt"] == "sae"
                assert sec["pmf"] == backend.nm.SettingWirelessSecurityPmf.REQUIRED
            else:
                assert sec["key-mgmt"] == "wpa-psk" and "pmf" not in sec
        else:
            assert "802-11-wireless-security" not in settings
        active, remote = joined(backend)
        assert not calls
        assert remote.settings["connection"]["interface-name"] == backend.device.interface
        connected(backend, active)
        assert len(calls) == 1 and calls[0][1] is None
        assert calls[0][0].devices[0].active_ap_path == ap.path
        assert not remote.handlers and not ap.handlers
        assert not backend.device.scans and not backend.client.requests

    @pytest.mark.parametrize("rsn", [0x488, 0x588])
    @pytest.mark.parametrize("change", ["failed", "pmf", "key_mgmt", "flags"])
    def test_sae_join_never_downgrades_or_retries(self, backend, rsn, change):
        ap = nearby(backend)
        ap.rsn = rsn
        calls = join(backend)
        partial = backend.client.joins[0][0]
        assert partial.settings["802-11-wireless-security"]["key-mgmt"] == "sae"
        active, remote = joined(backend)
        assert not calls
        if change == "failed":
            active.state, active.reason = ActiveState.DEACTIVATED, 10
        elif change == "pmf":
            remote.settings["802-11-wireless-security"]["pmf"] = 2
        elif change == "key_mgmt":
            remote.settings["802-11-wireless-security"]["key-mgmt"] = "wpa-psk"
        else:
            ap.rsn = 0x188
        active.emit("notify::state")
        assert len(calls) == 1 and "uncertain" in calls[0][1]
        assert len(backend.client.joins) == 1 and not backend.client.requests
        assert not active.handlers and not remote.handlers and not ap.handlers

    def test_transition_join_completes_as_sae(self, backend):
        nearby(backend).rsn = 0x588
        calls = join(backend)
        active, remote = joined(backend)
        connected(backend, active)
        assert len(calls) == 1 and calls[0][1] is None
        assert remote.settings["802-11-wireless-security"]["key-mgmt"] == "sae"

    @pytest.mark.parametrize("rsn,key_mgmt", [(0x488, "sae"), (0x588, "sae"), (0x588, "wpa-psk")])
    def test_sae_duplicate_guard_agrees_with_public_matching(self, backend, rsn, key_mgmt):
        ap = nearby(backend)
        ap.rsn = rsn
        matching = Connection(WIFI)
        matching.settings[WIFI]["ssid"] = list(ap.ssid)
        matching.settings["802-11-wireless-security"] = {
            "key-mgmt": key_mgmt,
            "proto": ["rsn"],
        }
        backend.device.connections = [matching]
        backend.client.connections = [matching]
        snapshot = observed(backend)
        device = snapshot.devices[0]
        assert device.profiles[0].security == (
            "wpa3-personal" if key_mgmt == "sae" else "wpa2-personal"
        )
        assert network.profile_matches_access_point(device.profiles[0], device.access_points[0])
        calls = []
        backend.service.join(
            snapshot,
            device,
            device.access_points[0],
            lambda *a: calls.append(a),
            autoconnect=True,
        )
        assert len(calls) == 1 and "configured profiles" in calls[0][1]
        assert not backend.client.joins and not backend.client.requests

    @pytest.mark.parametrize(
        "change",
        [
            "generation",
            "ssid",
            "bssid",
            "security",
            "path",
            "mode",
            "stale",
            "unknown_seen",
            "owner",
            "interface",
            "gone",
            "unmanaged",
            "rfkill",
            "other_adapter",
        ],
    )
    def test_pre_dispatch_revalidates_exact_selection(self, backend, change):
        ap = nearby(backend)
        snapshot = observed(backend)
        device = snapshot.devices[0]
        if change == "generation":
            snapshot = replace(snapshot)
        elif change == "ssid":
            ap.ssid = b"changed"
        elif change == "bssid":
            ap.bssid = "02:00:00:00:00:02"
        elif change == "security":
            ap.rsn = 0x588
        elif change == "path":
            ap.path = ROOT + "AccessPoint/99"
        elif change == "mode":
            ap.mode = 1
        elif change == "stale":
            ap.seen = 879
        elif change == "unknown_seen":
            ap.seen = -1
        elif change == "owner":
            backend.client.owner = ":1.99"
        elif change == "interface":
            backend.device.interface = "wlan99"
        elif change == "gone":
            backend.client.devices.clear()
        elif change == "unmanaged":
            backend.device.managed = False
        elif change == "rfkill":
            backend.client.hardware = False
        else:
            backend.device.aps.clear()
            other = Device(Connection(WIFI))
            other.path, other.interface, other.kind = ROOT + "Devices/2", "wlan1", 2
            other.aps = [ap]
            backend.client.devices.append(other)
        calls = []
        backend.service.join(
            snapshot,
            device,
            device.access_points[0],
            lambda *a: calls.append(a),
            autoconnect=True,
        )
        assert len(calls) == 1 and calls[0][1]
        assert "uncertain" not in calls[0][1]
        assert not backend.client.joins
        assert not backend.client.requests and not backend.device.scans

    def test_advancing_last_seen_and_strength_are_not_identity_changes(self, backend):
        ap = nearby(backend)
        snapshot = observed(backend)
        ap.seen, ap.strength = 1000, 20
        device = snapshot.devices[0]
        calls = []
        backend.service.join(
            snapshot,
            device,
            device.access_points[0],
            lambda *a: calls.append(a),
            autoconnect=True,
        )
        assert backend.client.joins and not calls

    @pytest.mark.parametrize("appeared", [False, True])
    def test_existing_profile_guard_uses_actual_ssid_and_security(self, backend, appeared):
        ap = nearby(backend)
        matching = Connection(WIFI)
        matching.settings[WIFI]["ssid"] = list(ap.ssid)
        matching.settings["802-11-wireless-security"] = {"key-mgmt": "wpa-psk"}
        if not appeared:
            backend.client.connections.append(matching)
        snapshot = observed(backend)
        if appeared:
            backend.client.connections.append(matching)
        calls = []
        device = snapshot.devices[0]
        backend.service.join(
            snapshot,
            device,
            device.access_points[0],
            lambda *a: calls.append(a),
            autoconnect=True,
        )
        assert "configured profiles" in calls[0][1] and not backend.client.joins

    @pytest.mark.parametrize("existing_interface", ["wlan0", "wlan1", None])
    def test_duplicate_guard_checks_selected_adapter_compatibility(
        self, backend, existing_interface
    ):
        ap = nearby(backend)
        backend.device.interface = "wlan1"
        matching = Connection(WIFI)
        matching.settings[WIFI]["ssid"] = list(ap.ssid)
        matching.settings["802-11-wireless-security"] = {"key-mgmt": "wpa-psk"}
        if existing_interface is not None:
            matching.settings["connection"]["interface-name"] = existing_interface
        previous = deepcopy(matching.settings)
        other = Device(matching)
        other.path, other.interface, other.kind = ROOT + "Devices/2", "wlan0", 2
        backend.client.devices.append(other)
        backend.client.connections = [matching]
        if existing_interface != "wlan0":
            backend.device.connections = [matching]
            other.connections = []
        calls = join(backend)
        assert backend.device.compatibility_checks == [matching]
        if existing_interface != "wlan0":
            assert len(calls) == 1 and "configured profiles" in calls[0][1]
            assert not backend.client.joins
        else:
            assert not calls and len(backend.client.joins) == 1
            active, remote = joined(backend)
            assert remote.settings["connection"]["interface-name"] == "wlan1"
            remote.unsaved = True
            connected(backend, active)
            assert not calls
            remote.unsaved = False
            remote.emit("notify::unsaved")
            assert len(calls) == 1 and calls[0][1] is None
        assert matching.settings == previous
        assert not backend.client.requests and not backend.device.scans

    @pytest.mark.parametrize("unsupported", ["secondaries", "shared_ip"])
    def test_compatible_existing_profile_outside_ui_scope_blocks_with_clear_guidance(
        self, backend, unsupported
    ):
        ap = nearby(backend)
        matching = Connection(WIFI)
        matching.settings[WIFI]["ssid"] = list(ap.ssid)
        matching.settings["802-11-wireless-security"] = {"key-mgmt": "wpa-psk"}
        matching.settings["connection"]["interface-name"] = backend.device.interface
        if unsupported == "secondaries":
            matching.settings["connection"]["secondaries"] = [
                "22222222-2222-4222-8222-222222222222"
            ]
        else:
            matching.settings["ipv4"]["method"] = "shared"
        previous = deepcopy(matching.settings)
        backend.device.connections = [matching]
        backend.client.connections = [matching]
        calls = join(backend)
        assert len(calls) == 1 and "outside Attune's supported standalone profiles" in calls[0][1]
        assert "system network settings" in calls[0][1]
        assert "use configured profiles" not in calls[0][1]
        assert backend.device.compatibility_checks == [matching]
        assert matching.settings == previous
        assert not backend.client.joins and not backend.client.requests

    @pytest.mark.parametrize(
        "error_kind", ["incompatible", "invalid", "failed", "other_domain", "unexpected", "false"]
    )
    def test_compatibility_only_skips_known_incompatible_error(self, backend, error_kind):
        ap = nearby(backend)
        matching = Connection(WIFI)
        matching.settings[WIFI]["ssid"] = list(ap.ssid)
        matching.settings["802-11-wireless-security"] = {"key-mgmt": "wpa-psk"}
        backend.client.connections = [matching]
        if error_kind == "false":
            backend.device.compatibility_result = False
        elif error_kind == "unexpected":
            backend.device.compatibility_error = RuntimeError("PRIVATE-COMPATIBILITY")
        else:
            domain = backend.nm.device_error_quark()
            code = backend.nm.DeviceError.INCOMPATIBLECONNECTION
            if error_kind == "invalid":
                code = backend.nm.DeviceError.INVALIDCONNECTION
            elif error_kind == "failed":
                code = backend.nm.DeviceError.FAILED
            elif error_kind == "other_domain":
                domain = GLib.quark_from_string("attune-test-unexpected-error")
            backend.device.compatibility_error = GLib.Error.new_literal(
                domain, "PRIVATE-COMPATIBILITY", code
            )
        calls = join(backend)
        assert backend.device.compatibility_checks == [matching]
        if error_kind == "incompatible":
            assert not calls and len(backend.client.joins) == 1
            active, _remote = joined(backend)
            connected(backend, active)
            assert len(calls) == 1 and calls[0][1] is None
        else:
            assert len(calls) == 1 and calls[0][1]
            assert "PRIVATE" not in calls[0][1] and "uncertain" not in calls[0][1]
            assert not backend.client.joins
        assert not backend.client.requests and not backend.device.scans

    def test_display_name_not_duplicate_identity_and_public_matching_helper(self, backend):
        ap = nearby(backend)
        unrelated = Connection(WIFI)
        unrelated.settings["connection"]["id"] = ap.ssid.decode(errors="replace")
        backend.client.connections.append(unrelated)
        backend.device.connections.append(unrelated)
        snapshot = observed(backend)
        device = snapshot.devices[0]
        assert not network.profile_matches_access_point(device.profiles[0], device.access_points[0])
        matching = replace(device.profiles[0], ssid=ap.ssid, security="wpa2-personal")
        assert network.profile_matches_access_point(matching, device.access_points[0])
        calls = []
        backend.service.join(
            snapshot,
            device,
            device.access_points[0],
            lambda *a: calls.append(a),
            autoconnect=False,
        )
        assert not calls and len(backend.client.joins) == 1

    @pytest.mark.parametrize("terminal", ["cancel", "close", "timeout", "agent_cancel"])
    def test_stop_waiting_and_late_finish_are_uncertain_without_retry(self, backend, terminal):
        nearby(backend)
        calls = join(backend)
        *_, callback, data = backend.client.joins[0]
        if terminal == "timeout":
            source, (_, expired) = next(iter(backend.sources.items()))
            del backend.sources[source]
            expired()
        elif terminal == "agent_cancel":
            callback(backend.client, RuntimeError("PRIVATE-CREDENTIAL"), data)
        else:
            getattr(backend.service, terminal)()
        callback(backend.client, (Active(backend.device, backend.connection), None), data)
        assert len(calls) == 1 and "uncertain" in calls[0][1]
        assert "already be saved" in calls[0][1] and "may continue" in calls[0][1]
        assert "PRIVATE" not in calls[0][1] and len(backend.client.joins) == 1
        assert backend.client.join_finishes >= 1 and not backend.device.handlers

    @pytest.mark.parametrize(
        "change",
        [
            "uuid",
            "ssid",
            "permissions",
            "security",
            "autoconnect",
            "ap",
            "owner",
            "association",
            "deactivated",
            "device_failed",
            "ineligible",
            "interface",
            "missing_interface",
            "mac",
            "bssid",
            "hidden",
        ],
    )
    def test_started_then_failure_or_post_mismatch(self, backend, change):
        ap = nearby(backend)
        calls = join(backend)
        active, remote = joined(backend)
        assert not calls
        if change == "uuid":
            remote.settings["connection"]["uuid"] = UUID
        elif change == "ssid":
            remote.settings[WIFI]["ssid"] = list(b"wrong")
        elif change == "permissions":
            remote.settings["connection"]["permissions"] = []
        elif change == "security":
            remote.settings["802-11-wireless-security"]["proto"] = ["wpa"]
        elif change == "autoconnect":
            remote.settings["connection"]["autoconnect"] = False
        elif change == "ap":
            backend.device.active_ap = AccessPoint("2", ap.ssid, "02:00:00:00:00:02")
            active.state = ActiveState.ACTIVATED
            backend.device.state = DeviceState.ACTIVATED
        elif change == "owner":
            backend.client.owner = ":1.99"
        elif change == "association":
            active.devices.clear()
        elif change == "deactivated":
            active.state, active.reason = ActiveState.DEACTIVATED, 10
        elif change == "device_failed":
            backend.device.state = DeviceState.FAILED
        elif change == "interface":
            remote.settings["connection"]["interface-name"] = "wlan99"
        elif change == "missing_interface":
            del remote.settings["connection"]["interface-name"]
        elif change == "mac":
            remote.settings[WIFI]["mac-address"] = [2, 0, 0, 0, 0, 99]
        elif change == "bssid":
            remote.settings[WIFI]["bssid"] = [2, 0, 0, 0, 0, 99]
        elif change == "hidden":
            remote.settings[WIFI]["hidden"] = True
        else:
            remote.settings["ipv4"]["method"] = "shared"
        active.emit("notify::state")
        assert len(calls) == 1 and "uncertain" in calls[0][1]
        assert not active.handlers and not remote.handlers and not ap.handlers

    def test_wait_for_remote_cache_publication_then_verify(self, backend):
        nearby(backend)
        calls = join(backend)
        active, remote = joined(backend, publish=False)
        connected(backend, active)
        assert not calls
        backend.client.connections.append(remote)
        backend.device.connections.append(remote)
        backend.client.emit("connection-added")
        assert len(calls) == 1 and calls[0][1] is None

    def test_serialization_omits_default_true_autoconnect(self, backend):
        nearby(backend)
        calls = join(backend)
        active, remote = joined(backend)
        del remote.settings["connection"]["autoconnect"]
        connected(backend, active)
        assert len(calls) == 1 and calls[0][1] is None

    @pytest.mark.parametrize("unsaved,flags", [(True, 0), (False, 1), (False, 4)])
    def test_activated_without_disk_persistence_is_not_success(self, backend, unsaved, flags):
        nearby(backend)
        calls = join(backend)
        active, remote = joined(backend)
        remote.unsaved, remote.flags = unsaved, flags
        connected(backend, active)
        assert not calls
        remote.unsaved, remote.flags = False, 0
        remote.emit("notify::unsaved")
        assert len(calls) == 1 and calls[0][1] is None

    def test_optional_real_compatibility_raises_known_error_without_client(self):
        nm = network.NM
        if nm is None:
            pytest.skip("Optional libnm GI namespace is unavailable")
        variant = GLib.Variant(
            "a{sa{sv}}",
            {
                "connection": {
                    "id": GLib.Variant("s", "Offline interface compatibility"),
                    "uuid": GLib.Variant("s", UUID),
                    "type": GLib.Variant("s", WIFI),
                    "interface-name": GLib.Variant("s", "offline0"),
                },
                WIFI: {
                    "ssid": GLib.Variant("ay", b"offline"),
                    "mode": GLib.Variant("s", "infrastructure"),
                },
            },
        )
        connection = nm.SimpleConnection.new_from_dbus(variant)
        assert connection.verify()
        # This unattached local GObject has no client, bus or host-device state.
        device = nm.DeviceWifi()
        with pytest.raises(GLib.Error) as caught:
            device.connection_compatible(connection)
        assert caught.value.matches(nm.device_error_quark(), nm.DeviceError.INCOMPATIBLECONNECTION)

    def test_optional_real_completed_bssid_serializes_as_ay(self):
        nm = network.NM
        if nm is None:
            pytest.skip("Optional libnm GI namespace is unavailable")
        expected = [2, 0, 0, 0, 0, 1]
        variant = GLib.Variant(
            "a{sa{sv}}",
            {
                "connection": {
                    "id": GLib.Variant("s", "Offline completed profile"),
                    "uuid": GLib.Variant("s", UUID),
                    "type": GLib.Variant("s", WIFI),
                    "interface-name": GLib.Variant("s", "offline0"),
                    "permissions": GLib.Variant("as", [f"user:{GLib.get_user_name()}:"]),
                    "autoconnect": GLib.Variant("b", False),
                },
                WIFI: {
                    "ssid": GLib.Variant("ay", b"NETGEAR"),
                    "mode": GLib.Variant("s", "infrastructure"),
                    "bssid": GLib.Variant("ay", expected),
                },
            },
        )
        connection = nm.SimpleConnection.new_from_dbus(variant)
        assert connection.verify()
        serialized = connection.to_dbus(nm.ConnectionSerializationFlags.WITH_NON_SECRET)
        group = serialized.lookup_value(WIFI, None)
        if group is None:
            pytest.fail("Local serialized connection lost the wireless setting")
        bssid = group.lookup_value("bssid", None)
        if bssid is None:
            pytest.fail("Local serialized connection lost its selected BSSID binding")
        assert bssid.get_type_string() == "ay" and bssid.unpack() == expected
        assert serialized.unpack()[WIFI]["bssid"] == expected
        assert connection.get_setting_wireless().get_bssid() == "02:00:00:00:00:01"

    @pytest.mark.parametrize("key_mgmt", ["wpa-psk", "sae"])
    def test_optional_real_simple_connection_partial_profile(self, key_mgmt):
        nm = network.NM
        if nm is None:
            pytest.skip("Optional libnm GI namespace is unavailable")
        variant = GLib.Variant(
            "a{sa{sv}}",
            {
                "connection": {
                    "id": GLib.Variant("s", "Offline new profile"),
                    "uuid": GLib.Variant("s", UUID),
                    "type": GLib.Variant("s", WIFI),
                    "interface-name": GLib.Variant("s", "offline0"),
                    "permissions": GLib.Variant("as", [f"user:{GLib.get_user_name()}:"]),
                    "autoconnect": GLib.Variant("b", False),
                },
                WIFI: {
                    "ssid": GLib.Variant("ay", b"raw\xff"),
                    "mode": GLib.Variant("s", "infrastructure"),
                },
                "802-11-wireless-security": {
                    "key-mgmt": GLib.Variant("s", key_mgmt),
                    "proto": GLib.Variant("as", ["rsn"]),
                    "pairwise": GLib.Variant("as", ["ccmp"]),
                    "group": GLib.Variant("as", ["ccmp"]),
                    "pmf": GLib.Variant("i", int(nm.SettingWirelessSecurityPmf.REQUIRED)),
                    "psk-flags": GLib.Variant("u", int(nm.SettingSecretFlags.AGENT_OWNED)),
                },
            },
        )
        partial = nm.SimpleConnection.new_from_dbus(variant)
        assert partial.verify()
        settings = partial.to_dbus(nm.ConnectionSerializationFlags.WITH_NON_SECRET).unpack()
        assert settings[WIFI]["ssid"] == list(b"raw\xff")
        assert settings["connection"]["autoconnect"] is False
        assert settings["connection"]["permissions"] == [f"user:{GLib.get_user_name()}:"]
        assert settings["connection"]["interface-name"] == "offline0"
        assert "psk" not in settings["802-11-wireless-security"]
        assert settings["802-11-wireless-security"]["key-mgmt"] == key_mgmt
        assert settings["802-11-wireless-security"]["pmf"] == int(
            nm.SettingWirelessSecurityPmf.REQUIRED
        )
        assert settings["802-11-wireless-security"]["psk-flags"] == int(
            nm.SettingSecretFlags.AGENT_OWNED
        )
