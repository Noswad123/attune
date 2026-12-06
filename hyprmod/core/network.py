"""Cached libnm observations and explicit activation, scan, join, disconnect and Wi-Fi.

Call all service methods on GTK's default GLib context, which must keep running
after close to drain libnm's cancelled asynchronous work. No secrets are requested
by Attune; NetworkManager's normal authorization and desktop agents still apply.
Observations are cache-only; NetworkManager can scan or roam independently.
"""

import hashlib
import importlib
import json
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid4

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
_JOIN_UNCERTAIN = (
    " Join outcome is uncertain: the new profile may already be saved and connection may "
    "continue. Refresh and use configured profiles before another attempt. Attune will not "
    "retry, delete the profile, roll back or disconnect."
)
_CONTROL_UNCERTAIN = {
    "disconnect": (
        " Disconnect outcome is uncertain and may have applied. Refresh before another attempt; "
        "Attune will not retry or reconnect; this request does not edit saved profiles."
    ),
    "wireless": (
        " Global Wi-Fi software setting outcome is uncertain and may have applied. "
        "Refresh before another attempt; Attune will not retry or undo the setting."
    ),
}


@dataclass(frozen=True)
class NetworkProfile:
    path: str
    uuid: str
    name: str
    fingerprint: str
    ssid: bytes = b""
    security: str = ""


@dataclass(frozen=True)
class NetworkAccessPoint:
    path: str
    bssid: str
    ssid: bytes
    strength: int
    security: str
    flags: int
    wpa_flags: int
    rsn_flags: int
    mode: int
    last_seen: int
    device_path: str
    interface: str
    owner: str
    fresh: bool

    @property
    def joinable(self) -> bool:
        return self.fresh and self.security in ("open", "wpa2-personal", "wpa3-personal")


@dataclass(frozen=True)
class NetworkDevice:
    path: str
    interface: str
    kind: str
    state: str
    active_uuid: str | None
    profiles: tuple[NetworkProfile, ...]
    available: bool
    access_points: tuple[NetworkAccessPoint, ...] = ()
    last_scan: int = -1
    active_ap_path: str | None = None
    active_path: str | None = None
    autoconnect: bool | None = None
    wireless_present: bool = False


@dataclass(frozen=True)
class NetworkSnapshot:
    """wireless_enabled is reported/effective state, not the retained user preference.

    wireless_control_available is manager readiness only, never authorization.
    """

    owner: str
    devices: tuple[NetworkDevice, ...]
    observed_at: str
    wireless_enabled: bool | None = None
    wireless_hardware_enabled: bool | None = None
    wireless_control_available: bool | None = None


NetworkCallback = Callable[[NetworkSnapshot | None, str | None], None]


class NetworkError(Exception):
    """Observation or activation could not be verified."""


def ssid_label(ssid: bytes) -> str:
    return (
        "".join(
            char if char.isprintable() else ascii(char)[1:-1]
            for char in ssid.decode("utf-8", errors="backslashreplace")
        )
        or "Hidden SSID"
    )


def access_point_security(ssid: bytes, mode: int, flags: int, wpa: int, rsn: int) -> str:
    # NM 1.52 nm-dbus-interface.h: privacy=1, PSK=0x100, SAE=0x400,
    # cipher bits=0xff. Reject nonpersonal AKMs before selecting SAE, even in mixed beacons.
    if not 1 <= len(ssid) <= 32 or not any(ssid):
        return "hidden-unsupported"
    if mode != 2 or flags & ~0xF:
        return "unsupported"
    if not (flags & 1) and not (wpa | rsn):
        return "open"
    if wpa & ~0x1FF or rsn & ~0x5FF:
        return "unsupported"
    if not flags & 1 or rsn & 0x88 != 0x88:
        return "unsupported"
    if rsn & 0x400:
        return "wpa3-personal"
    if rsn & 0x100:
        return "wpa2-personal"
    return "unsupported"


def _profile_security(settings: dict[str, Any]) -> str:
    if "802-1x" in settings:
        return "unsupported"
    security = settings.get("802-11-wireless-security")
    if security is None:
        return "open"
    if security.get("key-mgmt") in ("wpa-psk", "sae") and (
        not security.get("proto") or "rsn" in security["proto"]
    ):
        return "wpa3-personal" if security["key-mgmt"] == "sae" else "wpa2-personal"
    return "unsupported"


def _security_matches_access_point(security: str, ap: NetworkAccessPoint) -> bool:
    # Recognize existing PSK transition profiles to prevent duplicates, not to downgrade Join.
    return security in ("open", "wpa2-personal", "wpa3-personal") and (
        security == ap.security
        or (
            security == "wpa2-personal"
            and ap.security == "wpa3-personal"
            and bool(ap.rsn_flags & 0x100)
        )
    )


def profile_matches_access_point(profile: NetworkProfile, ap: NetworkAccessPoint) -> bool:
    """Match configured choices by raw SSID and security, never display labels."""
    return profile.ssid == ap.ssid and _security_matches_access_point(profile.security, ap)


def _access_point(ap: Any, device: Any, owner: str) -> NetworkAccessPoint | None:
    bssid = ap.get_bssid()
    # NM exports synthetic APs while activating configured hidden networks.
    if bssid is None or bssid == "":
        return None
    if not isinstance(bssid, str) or not re.fullmatch(
        r"(?:[0-9A-Fa-f]{2}:){5}[0-9A-Fa-f]{2}", bssid
    ):
        raise NetworkError("NetworkManager returned an invalid access point BSSID.")
    value = ap.get_ssid()
    ssid = bytes(value.get_data()) if value is not None else b""
    flags, wpa, rsn = int(ap.get_flags()), int(ap.get_wpa_flags()), int(ap.get_rsn_flags())
    mode, seen = int(ap.get_mode()), ap.get_last_seen()
    age = NM.utils_get_timestamp_msec() // 1000 - seen
    return NetworkAccessPoint(
        _path(ap),
        bssid.upper(),
        ssid,
        int(ap.get_strength()),
        access_point_security(ssid, mode, flags, wpa, rsn),
        flags,
        wpa,
        rsn,
        mode,
        seen,
        _path(device),
        device.get_iface(),
        owner,
        seen >= 0 and 0 <= age <= 120,
    )


def _same_ap(selected: NetworkAccessPoint, current: NetworkAccessPoint) -> bool:
    # Signal strength and advancing last-seen are observations, not identity.
    return (
        all(
            getattr(selected, key) == getattr(current, key)
            for key in (
                "path",
                "bssid",
                "ssid",
                "security",
                "flags",
                "wpa_flags",
                "rsn_flags",
                "mode",
                "device_path",
                "interface",
                "owner",
            )
        )
        and current.last_seen >= selected.last_seen
    )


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
    return NetworkProfile(
        _path(connection),
        uuid,
        name,
        profile_fingerprint(settings),
        bytes(settings[kind]["ssid"]) if kind == _WIFI else b"",
        _profile_security(settings) if kind == _WIFI else "",
    )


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
                NM.ManagerError.PERMISSIONDENIED,
                "NetworkManager authorization was denied.",
            ),
            (
                NM.agent_manager_error_quark(),
                NM.AgentManagerError.NOSECRETS,
                "NetworkManager needs secrets; no desktop secret agent supplied them.",
            ),
            (
                NM.agent_manager_error_quark(),
                NM.AgentManagerError.NOTREGISTERED,
                "NetworkManager has no registered desktop secret agent.",
            ),
            (
                NM.agent_manager_error_quark(),
                NM.AgentManagerError.USERCANCELED,
                "NetworkManager's desktop secret request was cancelled.",
            ),
            (
                NM.agent_manager_error_quark(),
                NM.AgentManagerError.PERMISSIONDENIED,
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
    action: str = "refresh"
    ap: NetworkAccessPoint | None = None
    last_scan: int = -1
    accepted: bool = False
    intended: dict[str, Any] | None = None
    remote: Any = None


class NetworkService:
    """One bounded operation at a time; construction has no bus effects or timers."""

    def __init__(self) -> None:
        self._client: Any = None
        self._snapshot: NetworkSnapshot | None = None
        self._operation: _Operation | None = None
        self._closed = False

    def _begin(
        self, callback: NetworkCallback, seconds: int, action: str = "refresh"
    ) -> _Operation | None:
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
            operation = _Operation(callback, Gio.Cancellable.new(), action=action)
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
            if operation.dispatched and operation.action in ("activate", "join"):
                if operation.needs_secrets:
                    error += " NetworkManager needs secrets from a desktop secret agent."
                error += _JOIN_UNCERTAIN if operation.action == "join" else _UNCERTAIN
            elif operation.dispatched and operation.action == "scan":
                error += " The scan may still finish outside Attune; no connection was requested."
            elif operation.dispatched and operation.action in _CONTROL_UNCERTAIN:
                error += _CONTROL_UNCERTAIN[operation.action]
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
                    tuple(
                        point
                        for ap in device.get_access_points()
                        if (point := _access_point(ap, device, owner)) is not None
                    )
                    if kind == _WIFI
                    else (),
                    device.get_last_scan() if kind == _WIFI else -1,
                    _path(device.get_active_access_point())
                    if kind == _WIFI and device.get_active_access_point() is not None
                    else None,
                    _path(active) if active is not None else None,
                    device.get_autoconnect(),
                    kind == _WIFI and bool(device.is_real()),
                )
            )
        manager_state = client.get_state()
        wireless_control_available = client.networking_get_enabled() is True and manager_state in (
            NM.State.DISCONNECTED,
            NM.State.DISCONNECTING,
            NM.State.CONNECTING,
            NM.State.CONNECTED_LOCAL,
            NM.State.CONNECTED_SITE,
            NM.State.CONNECTED_GLOBAL,
        )
        if owner != client.get_dbus_name_owner():
            raise NetworkError("NetworkManager restarted during observation. Refresh first.")
        return NetworkSnapshot(
            owner,
            tuple(devices),
            datetime.now(UTC).isoformat(),
            client.wireless_get_enabled(),
            client.wireless_hardware_get_enabled(),
            wireless_control_available,
        )

    def disconnect(
        self, snapshot: NetworkSnapshot, device: NetworkDevice, callback: NetworkCallback
    ) -> None:
        """Retain profiles; verify inactivity and NM's runtime autoconnect suppression.

        Other apps or later policy changes can reconnect. Device.Disconnect has no
        activation-identity argument, so the final cache check is not a daemon-side lock.
        """
        operation = self._begin(callback, 30, "disconnect")
        if operation is None:
            return
        try:
            if snapshot is not self._snapshot or device not in snapshot.devices:
                raise NetworkError("This network observation is stale. Refresh first.")

            def target() -> tuple[NetworkSnapshot, NetworkDevice, Any]:
                current = self._observe()
                found = next((d for d in current.devices if d.path == device.path), None)
                nm_device = self._client.get_device_by_path(device.path)
                if (
                    current.owner != snapshot.owner
                    or found is None
                    or found.interface != device.interface
                    or found.kind != device.kind
                    or not found.available
                    or nm_device is None
                    or _path(nm_device) != device.path
                    or nm_device.get_iface() != device.interface
                ):
                    raise NetworkError("The selected standalone device changed or is unavailable.")
                if found.active_path is not None and (
                    found.active_path != device.active_path
                    or found.active_uuid != device.active_uuid
                ):
                    raise NetworkError("The selected activation was replaced. Refresh first.")
                return current, found, nm_device

            current, found, nm_device = target()
            if found.active_path is None and found.state == "disconnected":
                self._finish(operation, current, None)
                return
            if (
                device.active_path is None
                or found.active_path != device.active_path
                or found.active_uuid != device.active_uuid
                or found.state != device.state
            ):
                raise NetworkError(
                    "The selected activation or device state changed. Refresh first."
                )

            def changed(*_args: Any) -> None:
                if self._operation is not operation:
                    return
                try:
                    current, found, _ = target()
                    # NM 1.52 disconnect_cb sets MANUAL_DISCONNECT; exported Autoconnect
                    # reflects all runtime blocks, not connection.autoconnect in saved settings.
                    if (
                        operation.accepted
                        and found.state == "disconnected"
                        and found.active_path is None
                        and found.active_uuid is None
                        and found.autoconnect is False
                    ):
                        self._finish(operation, current, None)
                except Exception as exc:
                    self._finish(operation, None, _error(exc))

            for obj, signal in (
                (self._client, "notify::dbus-name-owner"),
                (self._client, "notify::nm-running"),
                (self._client, "device-removed"),
                (nm_device, "notify"),
            ):
                operation.signals.append((obj, obj.connect(signal, changed)))

            def requested(source: Any, result: Any, _data: Any = None) -> None:
                try:
                    accepted = source.disconnect_finish(result)
                    if self._operation is not operation:
                        return
                    if not accepted:
                        raise NetworkError("NetworkManager did not accept Disconnect.")
                    operation.accepted = True
                except Exception as exc:
                    self._finish(operation, None, _error(exc))
                    return
                changed()

            _, fresh, _ = target()
            if (fresh.active_path, fresh.active_uuid, fresh.state) != (
                device.active_path,
                device.active_uuid,
                device.state,
            ):
                raise NetworkError(
                    "The selected activation or device state changed. Refresh first."
                )
            operation.dispatched = True
            nm_device.disconnect_async(operation.cancellable, requested, None)
        except Exception as exc:
            self._finish(operation, None, _error(exc))

    def set_wireless(
        self, snapshot: NetworkSnapshot, enabled: bool, callback: NetworkCallback
    ) -> None:
        """Request global NM Wi-Fi software state, not networking or physical RF.

        Off always writes, then waits for ACK, effective False and inactive real
        managed Wi-Fi devices. Effective False can hide a retained On preference.
        Effective True permits a read-only On no-op only when the manager is ready.
        On is not connection proof; NM may autoconnect saved profiles. Readiness is
        required throughout tracking, but can race daemon execution. ACK and effective
        state cannot prove preference persistence. No hidden preference is read and
        no networking override is made.
        """
        operation = self._begin(callback, 30, "wireless")
        if operation is None:
            return
        try:
            if type(enabled) is not bool:
                raise NetworkError("Wi-Fi software state must be a boolean.")
            if snapshot is not self._snapshot:
                raise NetworkError("This network observation is stale. Refresh first.")
            if not any(d.wireless_present for d in snapshot.devices):
                raise NetworkError("No observed real Wi-Fi adapter. Refresh first.")

            def target() -> NetworkSnapshot:
                current = self._observe()
                if current.owner != snapshot.owner:
                    raise NetworkError("NetworkManager restarted. Refresh first.")
                if not any(d.wireless_present for d in current.devices):
                    raise NetworkError("No present real Wi-Fi adapter. Refresh first.")
                if current.wireless_control_available is not True:
                    raise NetworkError(
                        "NetworkManager is not ready: asleep, networking disabled "
                        "or state unknown. "
                        "Attune will not wake it or enable networking."
                    )
                if (
                    type(current.wireless_enabled) is not bool
                    or type(current.wireless_hardware_enabled) is not bool
                ):
                    raise NetworkError(
                        "Wi-Fi software or hardware state is unknown. Refresh first."
                    )
                if enabled and not current.wireless_hardware_enabled:
                    raise NetworkError("Wi-Fi is hardware-blocked. Attune will not unblock it.")
                return current

            current = target()
            if enabled and current.wireless_enabled is True:
                self._finish(operation, current, None)
                return
            if not callable(getattr(self._client, "dbus_set_property", None)) or not callable(
                getattr(self._client, "dbus_set_property_finish", None)
            ):
                raise NetworkError("libnm's confirmed asynchronous property API is unavailable.")

            def changed(*_args: Any) -> None:
                if self._operation is not operation:
                    return
                try:
                    current = target()
                    # Subscribe newly added adapters as well as those present at dispatch.
                    for nm_device in self._client.get_devices():
                        if not any(obj is nm_device for obj, _ in operation.signals):
                            operation.signals.append(
                                (nm_device, nm_device.connect("notify", changed))
                            )
                    inactive = all(
                        d.get_active_connection() is None
                        and d.get_state()
                        in (
                            NM.DeviceState.UNAVAILABLE,
                            NM.DeviceState.DISCONNECTED,
                            NM.DeviceState.FAILED,
                        )
                        for d in self._client.get_devices()
                        if d.get_device_type() == NM.DeviceType.WIFI
                        and d.is_real()
                        and d.get_managed()
                    )
                    if (
                        operation.accepted
                        and current.wireless_enabled is enabled
                        and (enabled or inactive)
                    ):
                        self._finish(operation, current, None)
                except Exception as exc:
                    self._finish(operation, None, _error(exc))

            for signal in (
                "notify::dbus-name-owner",
                "notify::nm-running",
                "notify::state",
                "notify::networking-enabled",
                "notify::wireless-enabled",
                "notify::wireless-hardware-enabled",
                "device-added",
                "device-removed",
            ):
                operation.signals.append((self._client, self._client.connect(signal, changed)))
            changed()
            if self._operation is not operation:
                return

            def requested(source: Any, result: Any, _data: Any = None) -> None:
                try:
                    accepted = source.dbus_set_property_finish(result)
                    if self._operation is not operation:
                        return
                    if not accepted:
                        raise NetworkError(
                            "NetworkManager did not accept the Wi-Fi software setting."
                        )
                    operation.accepted = True
                except Exception as exc:
                    self._finish(operation, None, _error(exc))
                    return
                changed()

            target()
            operation.dispatched = True
            # NM 1.52 nm-client.c: Properties.Set to the client's unique daemon owner;
            # unlike wireless_set_enabled this reports authorization errors, with no cache write.
            self._client.dbus_set_property(
                "/org/freedesktop/NetworkManager",
                "org.freedesktop.NetworkManager",
                "WirelessEnabled",
                GLib.Variant("b", enabled),
                30000,
                operation.cancellable,
                requested,
                None,
            )
        except Exception as exc:
            self._finish(operation, None, _error(exc))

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

    def _wifi_target(
        self, owner: str, device: NetworkDevice, ap: NetworkAccessPoint | None = None
    ) -> tuple[NetworkSnapshot, Any]:
        current = self._observe()
        found = next((d for d in current.devices if d.path == device.path), None)
        if (
            current.owner != owner
            or found is None
            or found.kind != _WIFI
            or found.interface != device.interface
            or not found.available
        ):
            raise NetworkError("The selected daemon or Wi-Fi device changed or is unavailable.")
        if (
            not self._client.wireless_get_enabled()
            or not self._client.wireless_hardware_get_enabled()
        ):
            raise NetworkError("Wi-Fi is disabled or hardware-blocked. Attune will not enable it.")
        nm_device = self._client.get_device_by_path(device.path)
        if (
            nm_device is None
            or _path(nm_device) != device.path
            or nm_device.get_iface() != device.interface
            or nm_device.get_device_type() != NM.DeviceType.WIFI
        ):
            raise NetworkError("The selected Wi-Fi device disappeared. Refresh first.")
        if ap is not None and not any(_same_ap(ap, item) for item in found.access_points):
            raise NetworkError("The selected access point identity or security changed. Refresh.")
        return current, nm_device

    def scan(
        self, snapshot: NetworkSnapshot, device: NetworkDevice, callback: NetworkCallback
    ) -> None:
        """Explicit per-device scan; acknowledgment alone is not completion."""
        operation = self._begin(callback, 30, "scan")
        if operation is None:
            return
        operation.device = device
        try:
            if snapshot is not self._snapshot or device not in snapshot.devices:
                raise NetworkError("This network observation is stale. Refresh first.")
            _, nm_device = self._wifi_target(snapshot.owner, device)
            operation.last_scan = nm_device.get_last_scan()

            def changed(*_args: Any) -> None:
                if self._operation is not operation:
                    return
                try:
                    current, target = self._wifi_target(snapshot.owner, device)
                    if operation.accepted and target.get_last_scan() > operation.last_scan:
                        self._finish(operation, current, None)
                except Exception as exc:
                    self._finish(operation, None, _error(exc))

            for obj, signal in (
                (self._client, "notify::dbus-name-owner"),
                (self._client, "device-removed"),
                (self._client, "notify::wireless-enabled"),
                (self._client, "notify::wireless-hardware-enabled"),
                (nm_device, "notify"),
            ):
                operation.signals.append((obj, obj.connect(signal, changed)))

            def requested(source: Any, result: Any, _data: Any = None) -> None:
                try:
                    accepted = source.request_scan_finish(result)
                    if self._operation is not operation:
                        return
                    if not accepted:
                        raise NetworkError("NetworkManager did not accept the Wi-Fi scan.")
                    operation.accepted = True
                except Exception as exc:
                    self._finish(operation, None, _error(exc))
                    return
                changed()

            operation.dispatched = True
            nm_device.request_scan_async(operation.cancellable, requested, None)
        except Exception as exc:
            self._finish(operation, None, _error(exc))

    def join(
        self,
        snapshot: NetworkSnapshot,
        device: NetworkDevice,
        ap: NetworkAccessPoint,
        callback: NetworkCallback,
        *,
        autoconnect: bool,
    ) -> None:
        """Create a private disk profile. Only the existing desktop agent handles secrets.

        The caller must disclose autoconnect (UI default True). Agent/keyring policy,
        not Attune, determines whether credentials are remembered across sessions.
        The new profile is bound to the selected interface, as in NM's normal completion.
        NM may also bind the completed profile to the selected BSSID.
        """
        operation = self._begin(callback, 60, "join")
        if operation is None:
            return
        operation.device, operation.ap = device, ap
        try:
            if snapshot is not self._snapshot or device not in snapshot.devices:
                raise NetworkError("This network observation is stale. Refresh first.")
            if ap not in device.access_points or type(autoconnect) is not bool:
                raise NetworkError("Invalid nearby network selection or autoconnect choice.")
            current, nm_device = self._wifi_target(snapshot.owner, device, ap)
            fresh = next(d for d in current.devices if d.path == device.path)
            current_ap = next(a for a in fresh.access_points if a.path == ap.path)
            if not ap.joinable or not current_ap.joinable:
                raise NetworkError(
                    "Access point is unsupported or stale; use Scan for fresh results."
                )
            for connection in self._client.get_connections():
                settings = connection.to_dbus(
                    NM.ConnectionSerializationFlags.WITH_NON_SECRET
                ).unpack()
                wifi = settings.get(_WIFI, {})
                if (
                    settings.get("connection", {}).get("type") == _WIFI
                    and wifi.get("mode") in (None, "infrastructure")
                    and wifi.get("ssid") == list(ap.ssid)
                    and _security_matches_access_point(_profile_security(settings), ap)
                ):
                    try:
                        if not nm_device.connection_compatible(connection):
                            raise NetworkError(
                                "Could not confirm matching profile compatibility. Refresh first."
                            )
                    except GLib.Error as exc:
                        if exc.matches(
                            NM.device_error_quark(), NM.DeviceError.INCOMPATIBLECONNECTION
                        ):
                            continue
                        raise NetworkError(
                            "Could not verify matching profile compatibility. Refresh first."
                        ) from None
                    if not profile_eligible(settings, _WIFI):
                        raise NetworkError(
                            "A matching profile already exists for this adapter, but is outside "
                            "Attune's supported standalone profiles. Manage it in your system "
                            "network settings instead of creating a duplicate."
                        )
                    raise NetworkError(
                        "A matching profile already exists for this adapter. Refresh and use "
                        "configured profiles. If unavailable in Attune, manage it in your system "
                        "network settings instead of creating a duplicate."
                    )
            user = GLib.get_user_name()
            if not user or ":" in user or any(ord(c) < 32 for c in user):
                raise NetworkError("Could not establish the current profile owner.")
            intended = {
                "connection": {
                    "id": GLib.Variant("s", "Wi-Fi " + ssid_label(ap.ssid)),
                    "uuid": GLib.Variant("s", str(uuid4())),
                    "type": GLib.Variant("s", _WIFI),
                    "interface-name": GLib.Variant("s", device.interface),
                    "permissions": GLib.Variant("as", [f"user:{user}:"]),
                    "autoconnect": GLib.Variant("b", autoconnect),
                },
                _WIFI: {
                    "ssid": GLib.Variant("ay", ap.ssid),
                    "mode": GLib.Variant("s", "infrastructure"),
                },
                "ipv4": {"method": GLib.Variant("s", "auto")},
                "ipv6": {"method": GLib.Variant("s", "auto")},
            }
            if ap.security in ("wpa2-personal", "wpa3-personal"):
                intended["802-11-wireless-security"] = {
                    "key-mgmt": GLib.Variant(
                        "s", "sae" if ap.security == "wpa3-personal" else "wpa-psk"
                    ),
                    "proto": GLib.Variant("as", ["rsn"]),
                    "pairwise": GLib.Variant("as", ["ccmp"]),
                    "group": GLib.Variant("as", ["ccmp"]),
                    "psk-flags": GLib.Variant("u", int(NM.SettingSecretFlags.AGENT_OWNED)),
                }
                if ap.security == "wpa3-personal":
                    intended["802-11-wireless-security"]["pmf"] = GLib.Variant(
                        "i", int(NM.SettingWirelessSecurityPmf.REQUIRED)
                    )
            variant = GLib.Variant("a{sa{sv}}", intended)
            operation.intended = variant.unpack()
            partial = NM.SimpleConnection.new_from_dbus(variant)

            def changed(*_args: Any) -> None:
                self._check_activation(operation, snapshot.owner)

            for obj, signal in (
                (self._client, "notify::dbus-name-owner"),
                (self._client, "device-removed"),
                (self._client, "connection-added"),
                (self._client, "connection-removed"),
                (self._client, "active-connection-removed"),
                (self._client, "notify::active-connections"),
                (self._client, "notify::wireless-enabled"),
                (self._client, "notify::wireless-hardware-enabled"),
                (nm_device, "notify"),
                (nm_device, "access-point-removed"),
            ):
                operation.signals.append((obj, obj.connect(signal, changed)))
            nm_ap = nm_device.get_access_point_by_path(ap.path)
            if (
                nm_ap is None
                or (current_ap := _access_point(nm_ap, nm_device, snapshot.owner)) is None
                or not _same_ap(ap, current_ap)
            ):
                raise NetworkError("The selected access point disappeared. Refresh first.")
            operation.signals.append((nm_ap, nm_ap.connect("notify", changed)))

            def started(client: Any, result: Any, _data: Any = None) -> None:
                try:
                    active, _extra = client.add_and_activate_connection2_finish(result)
                    if self._operation is not operation:
                        return
                    if active is None:
                        raise NetworkError("NetworkManager returned no activation to verify.")
                    operation.active = active
                    operation.signals.append((active, active.connect("notify", changed)))
                except Exception as exc:
                    self._finish(operation, None, _error(exc))
                    return
                changed()

            # Both the new profile and this request stay bound to the selected adapter.
            # Recheck after local preparation; no fallback to another AP or configured profile.
            self._wifi_target(snapshot.owner, device, ap)
            operation.dispatched = True
            self._client.add_and_activate_connection2(
                partial,
                nm_device,
                ap.path,
                GLib.Variant("a{sv}", {"persist": GLib.Variant("s", "disk")}),
                operation.cancellable,
                started,
                None,
            )
        except Exception as exc:
            self._finish(operation, None, _error(exc))

    def _join_connection(self, operation: _Operation, device: Any) -> Any:
        active, intended, ap = operation.active, operation.intended, operation.ap
        if intended is None or ap is None:
            raise NetworkError("Invalid new-profile target.")
        if active is None:
            return None
        if active.get_uuid() != intended["connection"]["uuid"]:
            raise NetworkError("The returned activation has a different new-profile UUID.")
        connection = active.get_connection()
        if connection is None:
            return None
        if operation.remote is None:
            operation.remote = connection

            def changed(*_args: Any) -> None:
                self._check_activation(operation, ap.owner)

            for signal in ("changed", "notify"):
                operation.signals.append((connection, connection.connect(signal, changed)))
        if _path(connection) != _path(operation.remote):
            raise NetworkError("The new settings path changed during activation.")
        published = self._client.get_connection_by_path(_path(connection))
        if published is None:
            return None
        settings = published.to_dbus(NM.ConnectionSerializationFlags.WITH_NON_SECRET).unpack()
        # libnm omits autoconnect=True because it is the setting's default.
        if not profile_eligible(settings, _WIFI) or any(
            settings.get(group, {}).get(
                key, True if (group, key) == ("connection", "autoconnect") else None
            )
            != value
            for group, values in intended.items()
            for key, value in values.items()
        ):
            raise NetworkError("The created profile does not match the private join request.")
        wifi = settings[_WIFI]
        bssid = wifi.get("bssid")
        if (
            _profile_security(settings) != ap.security
            or settings["connection"].get("interface-name") != ap.interface
            or wifi.get("mac-address")
            or (
                "bssid" in wifi
                and (
                    not isinstance(bssid, list)
                    or any(type(byte) is not int for byte in bssid)
                    or bssid != list(bytes.fromhex(ap.bssid.replace(":", "")))
                )
            )
            or wifi.get("hidden")
        ):
            raise NetworkError("The new profile security or device policy changed.")
        if (
            active.get_state() == NM.ActiveConnectionState.ACTIVATED
            and device.get_state() == NM.DeviceState.ACTIVATED
        ):
            selected = device.get_active_access_point()
            if selected is None:
                return None
            current_ap = _access_point(selected, device, ap.owner)
            if current_ap is None:
                return None
            if not _same_ap(ap, current_ap):
                raise NetworkError("Activation did not use the selected access point.")
            if published.get_unsaved() or published.get_flags() & (
                NM.SettingsConnectionFlags.UNSAVED | NM.SettingsConnectionFlags.VOLATILE
            ):
                return None
        return published

    def activate(
        self,
        snapshot: NetworkSnapshot,
        device: NetworkDevice,
        profile: NetworkProfile,
        callback: NetworkCallback,
    ) -> None:
        """Explicit Connect only. No credential collection or daemon-side atomicity claim."""
        operation = self._begin(callback, 60, "activate")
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
            if device is None:
                raise NetworkError("Invalid activation target.")
            if operation.action == "join":
                _, nm_device = self._wifi_target(owner, device, operation.ap)
                connection = self._join_connection(operation, nm_device)
            else:
                if profile is None:
                    raise NetworkError("Invalid activation target.")
                _, nm_device, connection = self._target(owner, device, profile)
            active = operation.active
            operation.needs_secrets = (
                nm_device.get_state() == NM.DeviceState.NEED_AUTH
                or nm_device.get_state_reason() == NM.DeviceStateReason.NO_SECRETS
            )
            if nm_device.get_state() == NM.DeviceState.FAILED:
                raise NetworkError("NetworkManager failed to connect the selected device.")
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
            if operation.action == "join" and connection is None:
                return
            if connection is None or active.get_uuid() != connection.get_uuid():
                raise NetworkError("The returned activation has a different profile identity.")
            if active.get_connection() is None or _path(active.get_connection()) != _path(
                connection
            ):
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
                if operation.action == "join":
                    verified, _ = self._wifi_target(owner, device, operation.ap)
                elif profile is not None:
                    verified, _, _ = self._target(owner, device, profile)
                else:
                    raise NetworkError("Invalid activation target.")
                self._finish(operation, verified, None)
        except Exception as exc:
            self._finish(operation, None, _error(exc))

    def cancel(self) -> None:
        """Stop local tracking, not a dispatched NetworkManager action."""
        if self._operation is not None:
            self._finish(self._operation, None, "Stopped waiting; local tracking cancelled.")

    def close(self) -> None:
        """Cancel local tracking only; never undo a dispatched NetworkManager action."""
        self._closed = True
        operation = self._operation
        self._snapshot = None
        self._client = None
        if operation is not None:
            self._finish(operation, None, "Network service closed; local tracking cancelled.")
