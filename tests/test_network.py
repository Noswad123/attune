"""Network tests use fake clients and bus-free local serialization only."""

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


class DeviceState(IntEnum):
    UNKNOWN = 0
    UNMANAGED = 10
    UNAVAILABLE = 20
    DISCONNECTED = 30
    NEED_AUTH = 60
    ACTIVATED = 100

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

    def to_dbus(self, flags):
        self.serializations.append(flags)
        return SimpleNamespace(unpack=lambda: deepcopy(self.settings))

    def get_uuid(self):
        return self.settings["connection"]["uuid"]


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


class Active(Signals):
    def __init__(self, device, connection):
        super().__init__()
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

    def get_nm_running(self):
        return self.running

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

    nm = SimpleNamespace(
        Client=SimpleNamespace(new_async=new_async, new_finish=MagicMock(side_effect=new_finish)),
        Object=SimpleNamespace(get_path=lambda obj: obj.path),
        DeviceType=SimpleNamespace(ETHERNET=1, WIFI=2),
        DeviceState=DeviceState,
        ActiveConnectionState=ActiveState,
        ActiveConnectionStateReason=SimpleNamespace(NO_SECRETS=9, LOGIN_FAILED=10),
        DeviceStateReason=SimpleNamespace(NO_SECRETS=7),
        ConnectionSerializationFlags=SimpleNamespace(WITH_NON_SECRET=1),
        ManagerError=SimpleNamespace(PERMISSION_DENIED=1),
        AgentManagerError=SimpleNamespace(
            NO_SECRETS=4,
            NOT_REGISTERED=3,
            USER_CANCELED=5,
            PERMISSION_DENIED=1,
        ),
        manager_error_quark=lambda: 101,
        agent_manager_error_quark=lambda: 102,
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
