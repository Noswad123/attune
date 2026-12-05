"""Transient libnm observations and explicit activation of existing standalone profiles.

Call all service methods on GTK's default GLib context, which must keep running
after close to drain libnm's cancelled asynchronous work. No secrets are requested
by Attune; NetworkManager's normal authorization and desktop agents still apply.
"""

import hashlib
import importlib
import json
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

import gi
from gi.repository import Gio, GLib

NM: Any = None
try:
    gi.require_version("NM", "1.0")
    NM = importlib.import_module("gi.repository.NM")
except (ImportError, ValueError):
    pass

_WIRED = "802-3-ethernet"
_WIFI = "802-11-wireless"
_PATH = re.compile(r"/org/freedesktop/NetworkManager(?:/[A-Za-z0-9_]+)+")
_UNCERTAIN = (
    " Activation outcome is uncertain and may have applied. Refresh before another attempt; "
    "Attune will not retry, roll back or disconnect."
)


@dataclass(frozen=True)
class NetworkProfile:
    path: str
    uuid: str
    name: str
    fingerprint: str


@dataclass(frozen=True)
class NetworkDevice:
    path: str
    interface: str
    kind: str
    state: str
    active_uuid: str | None
    profiles: tuple[NetworkProfile, ...]
    available: bool


@dataclass(frozen=True)
class NetworkSnapshot:
    owner: str
    devices: tuple[NetworkDevice, ...]
    observed_at: str


NetworkCallback = Callable[[NetworkSnapshot | None, str | None], None]


class NetworkError(Exception):
    """Observation or activation could not be verified."""


def profile_eligible(settings: dict[str, Any], kind: str) -> bool:
    """Inspect only the nonsecret serialization of an existing profile."""
    if kind not in (_WIRED, _WIFI) or not isinstance(settings, dict):
        return False
    allowed = {"connection", kind, "802-1x", "ipv4", "ipv6", "proxy", "match", "user", "tc"}
    allowed |= {"ethtool"} if kind == _WIRED else {"802-11-wireless-security"}
    if not settings.keys() <= allowed or any(not isinstance(v, dict) for v in settings.values()):
        return False
    connection = settings.get("connection", {})
    if connection.get("type") != kind or kind not in settings:
        return False
    if any(
        connection.get(key)
        for key in (
            "controller",
            "master",
            "port-type",
            "slave-type",
            "secondaries",
        )
    ):
        return False
    if any(
        connection.get(key, -1) not in (-1, 0)
        for key in (
            "autoconnect-ports",
            "autoconnect-slaves",
        )
    ):
        return False
    if any(settings.get(ip, {}).get("method") == "shared" for ip in ("ipv4", "ipv6")):
        return False
    if kind == _WIFI:
        ssid = settings[kind].get("ssid")
        return (
            settings[kind].get("mode") in (None, "infrastructure")
            and isinstance(ssid, list)
            and 1 <= len(ssid) <= 32
            and all(type(byte) is int and 0 <= byte <= 255 for byte in ssid)
        )
    return True


def profile_fingerprint(settings: dict[str, Any]) -> str:
    # libnm WITH_NON_SECRET excludes passwords, including agent-owned secrets.
    # NM maintains last-activation time; it is not a configuration change.
    configuration = {
        group: {
            key: value
            for key, value in values.items()
            if (group, key) != ("connection", "timestamp")
        }
        for group, values in settings.items()
    }
    raw = json.dumps(configuration, sort_keys=True, separators=(",", ":"), allow_nan=False)
    if len(raw) > 1024 * 1024:
        raise NetworkError("NetworkManager returned oversized profile settings.")
    return hashlib.sha256(raw.encode()).hexdigest()


def _path(obj: Any) -> str:
    # NM.Device.get_path() is the udev path, NOT the D-Bus object identity.
    value = NM.Object.get_path(obj)
    if not isinstance(value, str) or not _PATH.fullmatch(value):
        raise NetworkError("NetworkManager returned an invalid object identity.")
    return value


def _profile(connection: Any, kind: str) -> NetworkProfile | None:
    settings = connection.to_dbus(NM.ConnectionSerializationFlags.WITH_NON_SECRET).unpack()
    if not profile_eligible(settings, kind):
        return None
    metadata = settings["connection"]
    uuid = metadata.get("uuid")
    name = metadata.get("id")
    if not isinstance(uuid, str) or str(UUID(uuid)) != uuid.lower():
        raise NetworkError("NetworkManager returned an invalid profile UUID.")
    if not isinstance(name, str) or not name or any(ord(c) < 32 for c in name):
        raise NetworkError("NetworkManager returned an invalid profile name.")
    return NetworkProfile(_path(connection), uuid, name, profile_fingerprint(settings))


def _error(exc: Exception) -> str:
    if isinstance(exc, NetworkError):
        return str(exc)
    if isinstance(exc, GLib.Error):
        for domain, code, message in (
            (
                Gio.dbus_error_quark(),
                Gio.DBusError.ACCESS_DENIED,
                "System bus authorization was denied.",
            ),
            (
                NM.manager_error_quark(),
                NM.ManagerError.PERMISSION_DENIED,
                "NetworkManager authorization was denied.",
            ),
            (
                NM.agent_manager_error_quark(),
                NM.AgentManagerError.NO_SECRETS,
                "NetworkManager needs secrets; no desktop secret agent supplied them.",
            ),
            (
                NM.agent_manager_error_quark(),
                NM.AgentManagerError.NOT_REGISTERED,
                "NetworkManager has no registered desktop secret agent.",
            ),
            (
                NM.agent_manager_error_quark(),
                NM.AgentManagerError.USER_CANCELED,
                "NetworkManager's desktop secret request was cancelled.",
            ),
            (
                NM.agent_manager_error_quark(),
                NM.AgentManagerError.PERMISSION_DENIED,
                "NetworkManager denied authorization for the desktop secret agent.",
            ),
        ):
            if exc.matches(domain, code):
                return message
    # Never return arbitrary D-Bus messages: these can contain private settings.
    return "NetworkManager request failed or returned invalid data. Refresh and try again."


@dataclass
class _Operation:
    callback: NetworkCallback
    cancellable: Any
    timeout: int = 0
    signals: list[tuple[Any, int]] = field(default_factory=list)
    dispatched: bool = False
    device: NetworkDevice | None = None
    profile: NetworkProfile | None = None
    active: Any = None
    needs_secrets: bool = False


class NetworkService:
    """One bounded operation at a time; construction has no bus effects or timers."""

    def __init__(self) -> None:
        self._client: Any = None
        self._snapshot: NetworkSnapshot | None = None
        self._operation: _Operation | None = None
        self._closed = False

    def _begin(self, callback: NetworkCallback, seconds: int) -> _Operation | None:
        if self._closed or self._operation is not None or NM is None:
            message = (
                "Network service is closed."
                if self._closed
                else "A network operation is already in progress."
                if self._operation
                else "NetworkManager's optional libnm GI namespace is unavailable."
            )
            callback(None, message)
            return None
        try:
            operation = _Operation(callback, Gio.Cancellable.new())
        except Exception:
            callback(None, "Could not initialize network cancellation.")
            return None
        self._operation = operation

        def expired() -> bool:
            operation.timeout = 0
            self._finish(operation, None, "Network operation timed out.")
            return False

        try:
            operation.timeout = GLib.timeout_add_seconds(seconds, expired)
        except Exception:
            self._finish(operation, None, "Could not establish the network operation deadline.")
            return None
        return operation

    def _finish(
        self,
        operation: _Operation,
        snapshot: NetworkSnapshot | None,
        error: str | None,
    ) -> None:
        if self._operation is not operation:
            return
        self._operation = None
        cleanup_failed = False
        if operation.timeout:
            try:
                GLib.source_remove(operation.timeout)
            except Exception:
                cleanup_failed = True
            operation.timeout = 0
        for obj, handler in operation.signals:
            try:
                # NM.Device.disconnect is a network mutator, not signal cleanup.
                obj.handler_disconnect(handler)
            except Exception:
                cleanup_failed = True
        operation.signals.clear()
        try:
            operation.cancellable.cancel()
        except Exception:
            cleanup_failed = True
        if cleanup_failed:
            snapshot = None
            error = (error + " " if error else "") + "Local network cleanup could not be confirmed."
        if error:
            self._snapshot = None
            self._client = None
            if operation.dispatched:
                if operation.needs_secrets:
                    error += " NetworkManager needs secrets from a desktop secret agent."
                error += _UNCERTAIN
        else:
            self._snapshot = snapshot
        operation.active = None
        operation.callback(snapshot, error)

    def refresh(self, callback: NetworkCallback) -> None:
        """Create a fresh async cache without starting NetworkManager or scanning Wi-Fi."""
        operation = self._begin(callback, 10)
        if operation is None:
            return
        self._snapshot = None
        self._client = None

        def initialized(_source: Any, result: Any, _data: Any = None) -> None:
            try:
                client = NM.Client.new_finish(result)
                if self._operation is not operation:
                    return
                self._client = client
                snapshot = self._observe()
            except Exception as exc:
                self._finish(
                    operation,
                    None,
                    "Could not observe NetworkManager on the system bus. " + _error(exc),
                )
                return
            self._finish(operation, snapshot, None)

        try:
            # 1.52.0 nm-client.c: GetNameOwner, then NO_AUTO_START GetManagedObjects
            # addressed to that unique owner. No StartServiceByName is used.
            NM.Client.new_async(operation.cancellable, initialized, None)
        except Exception as exc:
            self._finish(
                operation,
                None,
                "Could not observe NetworkManager on the system bus. " + _error(exc),
            )

    def _observe(self) -> NetworkSnapshot:
        client = self._client
        if client is None or not client.get_nm_running() or not client.get_dbus_name_owner():
            raise NetworkError("NetworkManager is not running. Attune will not start it.")
        owner = client.get_dbus_name_owner()
        if not isinstance(owner, str) or not owner.startswith(":"):
            raise NetworkError("NetworkManager returned an invalid daemon owner.")
        devices: list[NetworkDevice] = []
        paths: set[str] = set()
        for device in client.get_devices():
            path = _path(device)
            interface = device.get_iface()
            if (
                path in paths
                or not isinstance(interface, str)
                or not interface
                or any(ord(c) < 32 for c in interface)
            ):
                raise NetworkError("NetworkManager returned invalid device identities.")
            paths.add(path)
            kind = {
                NM.DeviceType.ETHERNET: _WIRED,
                NM.DeviceType.WIFI: _WIFI,
            }.get(device.get_device_type(), "unsupported")
            state = device.get_state()
            active = device.get_active_connection()
            available = bool(
                kind != "unsupported"
                and device.is_real()
                and device.get_managed()
                and state
                not in (
                    NM.DeviceState.UNKNOWN,
                    NM.DeviceState.UNMANAGED,
                    NM.DeviceState.UNAVAILABLE,
                )
                and not device.get_ports()
                and (active is None or active.get_controller() is None)
            )
            profiles: list[NetworkProfile] = []
            profile_paths: set[str] = set()
            profile_uuids: set[str] = set()
            if available:
                for connection in device.get_available_connections():
                    profile = _profile(connection, kind)
                    if profile is None:
                        continue
                    if profile.path in profile_paths or profile.uuid in profile_uuids:
                        raise NetworkError("NetworkManager returned duplicate profile identities.")
                    profile_paths.add(profile.path)
                    profile_uuids.add(profile.uuid)
                    profiles.append(profile)
            devices.append(
                NetworkDevice(
                    path,
                    interface,
                    kind,
                    state.value_nick,
                    active.get_uuid() if active is not None else None,
                    tuple(profiles),
                    available,
                )
            )
        if owner != client.get_dbus_name_owner():
            raise NetworkError("NetworkManager restarted during observation. Refresh first.")
        return NetworkSnapshot(owner, tuple(devices), datetime.now(UTC).isoformat())

    def _target(
        self,
        owner: str,
        device: NetworkDevice,
        profile: NetworkProfile,
    ) -> tuple[NetworkSnapshot, Any, Any]:
        current = self._observe()
        found = next(
            (
                d
                for d in current.devices
                if (d.path == device.path and d.interface == device.interface)
            ),
            None,
        )
        if current.owner != owner or found is None or not found.available:
            raise NetworkError("The selected daemon or device changed or is unavailable. Refresh.")
        if profile not in found.profiles:
            raise NetworkError("The configured profile changed or is no longer eligible. Refresh.")
        nm_device = self._client.get_device_by_path(device.path)
        connection = self._client.get_connection_by_path(profile.path)
        if (
            nm_device is None
            or connection is None
            or _path(nm_device) != device.path
            or nm_device.get_iface() != device.interface
            or _profile(connection, found.kind) != profile
        ):
            raise NetworkError("The selected device or configured profile changed. Refresh first.")
        return current, nm_device, connection

    def activate(
        self,
        snapshot: NetworkSnapshot,
        device: NetworkDevice,
        profile: NetworkProfile,
        callback: NetworkCallback,
    ) -> None:
        """Explicit Connect only. No credential collection or daemon-side atomicity claim."""
        operation = self._begin(callback, 60)
        if operation is None:
            return
        operation.device, operation.profile = device, profile
        try:
            # Object identity binds this selection to the service's current cache generation.
            if snapshot is not self._snapshot or device not in snapshot.devices:
                raise NetworkError("This network observation is stale. Refresh first.")
            if profile not in device.profiles:
                raise NetworkError("Invalid configured profile selection.")
            current, nm_device, connection = self._target(snapshot.owner, device, profile)
            active = nm_device.get_active_connection()
            if self._activated(active, nm_device, connection):
                self._finish(operation, current, None)
                return

            def changed(*_args: Any) -> None:
                self._check_activation(operation, snapshot.owner)

            for obj, signal in (
                (self._client, "notify::dbus-name-owner"),
                (self._client, "device-removed"),
                (self._client, "connection-removed"),
                (self._client, "active-connection-removed"),
                (nm_device, "notify"),
                (connection, "changed"),
            ):
                operation.signals.append((obj, obj.connect(signal, changed)))

            def started(client: Any, result: Any, _data: Any = None) -> None:
                try:
                    active = client.activate_connection_finish(result)
                    if self._operation is not operation:
                        return
                    if active is None:
                        raise NetworkError("NetworkManager returned no activation to verify.")
                    operation.active = active
                    operation.signals.append((active, active.connect("notify", changed)))
                except Exception as exc:
                    self._finish(operation, None, _error(exc))
                    return
                self._check_activation(operation, snapshot.owner)

            operation.dispatched = True
            self._client.activate_connection_async(
                connection,
                nm_device,
                None,
                operation.cancellable,
                started,
                None,
            )
        except Exception as exc:
            self._finish(operation, None, _error(exc))

    def _activated(self, active: Any, device: Any, connection: Any) -> bool:
        return bool(
            active is not None
            and active.get_state() == NM.ActiveConnectionState.ACTIVATED
            and device.get_state() == NM.DeviceState.ACTIVATED
            and active.get_connection() is not None
            and _path(active.get_connection()) == _path(connection)
            and active.get_uuid() == connection.get_uuid()
            and device.get_active_connection() == active
            and active in self._client.get_active_connections()
            and any(_path(d) == _path(device) for d in active.get_devices())
            and active.get_controller() is None
        )

    def _check_activation(self, operation: _Operation, owner: str) -> None:
        if self._operation is not operation:
            return
        try:
            device, profile = operation.device, operation.profile
            if device is None or profile is None:
                raise NetworkError("Invalid activation target.")
            _, nm_device, connection = self._target(owner, device, profile)
            active = operation.active
            operation.needs_secrets = (
                nm_device.get_state() == NM.DeviceState.NEED_AUTH
                or nm_device.get_state_reason() == NM.DeviceStateReason.NO_SECRETS
            )
            if active is None:
                return
            if active.get_state() == NM.ActiveConnectionState.DEACTIVATED:
                reason = active.get_state_reason()
                if reason == NM.ActiveConnectionStateReason.NO_SECRETS:
                    raise NetworkError(
                        "NetworkManager needs secrets; a desktop secret agent may be missing."
                    )
                if reason == NM.ActiveConnectionStateReason.LOGIN_FAILED:
                    raise NetworkError("NetworkManager rejected network authentication.")
                raise NetworkError("NetworkManager deactivated the requested connection.")
            if active.get_uuid() != profile.uuid or active.get_connection() is None:
                raise NetworkError("The returned activation has a different profile identity.")
            if _path(active.get_connection()) != profile.path:
                raise NetworkError("The returned activation has a different settings path.")
            if (
                active not in self._client.get_active_connections()
                or not any(_path(d) == device.path for d in active.get_devices())
                or active.get_controller() is not None
            ):
                raise NetworkError("The activation lost its standalone device association.")
            if active.get_state() == NM.ActiveConnectionState.ACTIVATED:
                # Device and active-state property notifications can arrive separately.
                if nm_device.get_state() != NM.DeviceState.ACTIVATED:
                    return
                if not self._activated(active, nm_device, connection):
                    raise NetworkError(
                        "Activated state did not verify the selected device/profile."
                    )
                # Re-read the live libnm cache, including settings and eligibility, on success.
                verified, _, _ = self._target(owner, device, profile)
                self._finish(operation, verified, None)
        except Exception as exc:
            self._finish(operation, None, _error(exc))

    def close(self) -> None:
        """Cancel local observation/tracking only; never undo a dispatched activation."""
        self._closed = True
        operation = self._operation
        self._snapshot = None
        self._client = None
        if operation is not None:
            self._finish(operation, None, "Network service closed; local tracking cancelled.")
