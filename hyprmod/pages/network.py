"""Explicit live network actions, outside compositor drafts and persistence."""

import weakref

from gi.repository import Adw, Gtk

from hyprmod.core import network
from hyprmod.ui import make_page_layout


class NetworkPage:
    def __init__(self) -> None:
        self._service = network.NetworkService()
        self._snapshot: network.NetworkSnapshot | None = None
        self._operation: object | None = None
        self._generation = 0
        self._loading = False
        self._closed = False
        self._stale = False
        self._buttons: list[Gtk.Button] = []
        self._disconnect_buttons: list[Gtk.Button] = []
        self._scan_buttons: list[Gtk.Button] = []
        self._join_buttons: list[Gtk.Button] = []
        self._autoconnect_checks: list[Gtk.CheckButton] = []
        self._autoconnect: dict[tuple[str, str, str], bool] = {}
        self._rows: list[Adw.ActionRow] = []
        self._nearby_rows: list[Adw.ActionRow] = []

    def build(self, header: Adw.HeaderBar) -> Adw.ToolbarView:
        message = (
            self._status.get_label()
            if hasattr(self, "_status")
            else "Not observed yet. Enter this page or Refresh to read NetworkManager devices."
        )
        if hasattr(self, "_refresh_button"):
            self._refresh_button.set_sensitive(False)
            self._stop_button.set_sensitive(False)
        self._generation += 1
        for button in (
            *self._buttons,
            *self._disconnect_buttons,
            *self._scan_buttons,
            *self._join_buttons,
            *self._autoconnect_checks,
        ):
            button.set_sensitive(False)
        if hasattr(self, "_wireless_toggle"):
            self._wireless_toggle.set_sensitive(False)
            self._wireless_off_button.set_sensitive(False)
        if self._operation is not None:
            # Retire before close: cancellation can complete synchronously.
            self._operation = None
            self._loading = False
            self._stale = True
            self._service.close()
            self._service = network.NetworkService()
            message = (
                "Stopped local waiting on rebuild. Requests may continue and a profile may "
                "already be saved. No connection, radio setting or profile was undone. "
                "Refresh successfully before another live action."
            )
        self._rows = []
        self._nearby_rows = []
        toolbar, _, content, _ = make_page_layout(header=header)
        self._refresh_button = Gtk.Button(label="Refresh")
        self._refresh_button.connect(
            "clicked", lambda button: self.refresh() if button is self._refresh_button else None
        )
        header.pack_end(self._refresh_button)
        self._stop_button = Gtk.Button(label="Stop waiting")
        self._stop_button.set_tooltip_text(
            "Stop local waiting only. The request may continue and a profile may already be saved. "
            "This does not undo a connection, radio setting or profile. "
            "Refresh to see actual state."
        )
        self._stop_button.connect(
            "clicked", lambda button: self._stop() if button is self._stop_button else None
        )
        header.pack_end(self._stop_button)
        content.append(
            Gtk.Label(
                label="Connect is live and may interrupt your network. NetworkManager's normal "
                "permissions and existing desktop authentication/secret agents remain in effect "
                "and may prompt after Connect. Attune adds no password or confirmation step. "
                "Connect and save creates a persistent profile private to your user, saved for "
                "the selected interface. NetworkManager may also restrict the saved profile to "
                "the selected access point. Only Open, "
                "WPA2 Personal and WPA3 Personal support new joins here; other security remains "
                "visible. WPA3 transition networks use SAE with required protected management "
                "frames, without fallback to WPA2. "
                "Your existing desktop credential agent handles secrets and whether they are "
                "remembered across sessions. No credentials are collected or stored by Attune. "
                "These actions are not part of Pending Changes, Save or Undo.",
                use_markup=False,
                xalign=0,
                wrap=True,
            )
        )
        self._status = Gtk.Label(
            label=message,
            use_markup=False,
            xalign=0,
            wrap=True,
            selectable=True,
        )
        content.append(self._status)
        content.append(
            Gtk.Label(
                label="Disconnect affects the selected device's current activity, not saved "
                "profiles. Runtime automatic activation may be suppressed until user or policy "
                "intervention; this is not a permanent guarantee. Wi-Fi On/Off requests affect "
                "all adapters. On may trigger normal NetworkManager autoconnect and does not "
                "prove a connection or Internet access. No saved profile autoconnect settings "
                "are edited. Existing system permissions apply without extra Attune dialogs.",
                use_markup=False,
                xalign=0,
                wrap=True,
            )
        )
        self._wireless_controls = Gtk.Box()
        content.append(self._wireless_controls)
        self._wireless_status = Gtk.Label(use_markup=False, xalign=0, wrap=True)
        content.append(self._wireless_status)
        self._devices = Adw.PreferencesGroup(
            title="Devices and Configured Profiles",
            description="Existing supported profiles available to each device. Configured does "
            "not guarantee saved on disk. Use Connect for an existing configured profile.",
        )
        content.append(self._devices)
        self._nearby = Adw.PreferencesGroup(
            title="Nearby Wi-Fi (cached)",
            description="Cached observations, not a live scan. Scan explicitly requests nearby "
            "networks on the selected adapter; Refresh only reads NetworkManager's cache. "
            "Connect and save is a live connection and new saved user profile for the selected "
            "interface, not Attune Save.",
        )
        content.append(self._nearby)
        self._render()
        return toolbar

    def ensure_loaded(self) -> None:
        self.refresh()

    def bind_lifecycle(self, window: Gtk.Window) -> None:
        window.connect("unrealize", self.close)
        window.connect("destroy", self.close)
        application = window.get_application()
        if application is not None:

            def removed(app: Gtk.Application, removed_window: Gtk.Window) -> None:
                if removed_window is window:
                    self.close()
                    app.disconnect(handler)

            handler = application.connect("window-removed", removed)

    def _render(self) -> None:
        self._generation += 1
        for button in (
            *self._buttons,
            *self._disconnect_buttons,
            *self._scan_buttons,
            *self._join_buttons,
            *self._autoconnect_checks,
        ):
            button.set_sensitive(False)
        self._buttons = []
        self._disconnect_buttons = []
        self._scan_buttons = []
        self._join_buttons = []
        self._autoconnect_checks = []
        for row in self._rows:
            self._devices.remove(row)
        self._rows = []
        for row in self._nearby_rows:
            self._nearby.remove(row)
        self._nearby_rows = []
        snapshot = self._snapshot
        if hasattr(self, "_wireless_toggle"):
            self._wireless_toggle.set_sensitive(False)
            self._wireless_off_button.set_sensitive(False)
            if self._wireless_toggle.get_parent() is self._wireless_controls:
                self._wireless_controls.remove(self._wireless_toggle)
                self._wireless_controls.remove(self._wireless_off_button)
        self._wireless_toggle = Gtk.ToggleButton(label="Wi-Fi (all adapters)")
        self._wireless_toggle.set_active(snapshot is not None and snapshot.wireless_enabled is True)
        generation = self._generation
        page_ref = weakref.ref(self)

        def wireless_clicked(button: Gtk.Button) -> None:
            page = page_ref()
            if page is not None:
                page._wireless_clicked(button, snapshot, generation)

        self._wireless_toggle.connect("clicked", wireless_clicked)
        self._wireless_controls.append(self._wireless_toggle)
        self._wireless_off_button = Gtk.Button(label="Request Wi-Fi off")
        self._wireless_off_button.connect("clicked", wireless_clicked)
        self._wireless_controls.append(self._wireless_off_button)
        self._render_wireless()
        if snapshot is not None:
            keys = {
                (snapshot.owner, d.path, d.interface)
                for d in snapshot.devices
                if d.kind == "802-11-wireless"
            }
            self._autoconnect = {k: v for k, v in self._autoconnect.items() if k in keys}
            for device in snapshot.devices:
                active = next((p for p in device.profiles if p.uuid == device.active_uuid), None)
                current = (
                    f"{active.name} ({active.uuid})"
                    if active is not None
                    else f"{device.active_uuid} (not in supported profile inventory)"
                    if device.active_uuid
                    else "None reported"
                )
                details = (
                    f"Kind: {device.kind} | State: {device.state} | Current connection: {current}"
                )
                details += (
                    " | Runtime automatic activation: "
                    + ("unknown" if device.autoconnect is None else str(device.autoconnect))
                    + " (not saved profile autoconnect)"
                )
                if not device.available:
                    details += " | Unavailable for Connect (unsupported, unmanaged or unavailable)."
                elif not device.profiles:
                    details += " | No supported available configured profiles."
                row = Adw.ActionRow(use_markup=False)
                row.set_title(device.interface)
                row.set_subtitle(details)
                row.set_subtitle_lines(0)
                if device.kind in ("802-3-ethernet", "802-11-wireless"):
                    button = Gtk.Button(label="Disconnect", valign=Gtk.Align.CENTER)
                    button.set_tooltip_text(
                        f"Disconnect current activity on {device.interface}; retain saved profiles."
                    )
                    button.set_sensitive(
                        not self._closed
                        and not self._loading
                        and not self._stale
                        and device.available
                        and device.active_path is not None
                    )

                    def disconnect_clicked(
                        _button: Gtk.Button, device: network.NetworkDevice = device
                    ) -> None:
                        page = page_ref()
                        if page is not None:
                            page._disconnect(snapshot, device, generation)

                    button.connect("clicked", disconnect_clicked)
                    row.add_suffix(button)
                    self._disconnect_buttons.append(button)
                self._rows.append(row)
                self._devices.add(row)
                for profile in device.profiles:
                    connected = device.active_uuid == profile.uuid and device.state == "activated"
                    row = Adw.ActionRow(use_markup=False)
                    row.set_title(profile.name)
                    row.set_subtitle(
                        f"{device.interface} | UUID: {profile.uuid} | "
                        + ("Connected" if connected else "Configured profile")
                    )
                    row.set_subtitle_lines(0)
                    button = Gtk.Button(label="Connect", valign=Gtk.Align.CENTER)
                    button.set_tooltip_text(f"Connect {device.interface} using UUID {profile.uuid}")
                    button.set_sensitive(
                        not self._closed
                        and not self._loading
                        and not self._stale
                        and device.available
                        and not connected
                    )
                    button.connect(
                        "clicked",
                        lambda _button, device=device, profile=profile: self._connect(
                            snapshot, device, profile, generation
                        ),
                    )
                    row.add_suffix(button)
                    self._buttons.append(button)
                    self._rows.append(row)
                    self._devices.add(row)
                if device.kind == "802-11-wireless":
                    self._render_nearby(snapshot, device, generation)
        self._refresh_button.set_sensitive(not self._closed and not self._loading)
        self._stop_button.set_sensitive(not self._closed and self._loading)

    def _render_wireless(self) -> None:
        snapshot = self._snapshot
        reported = snapshot.wireless_enabled if snapshot is not None else None
        hardware = snapshot.wireless_hardware_enabled if snapshot is not None else None
        readiness = snapshot.wireless_control_available if snapshot is not None else None
        present = snapshot is not None and any(d.wireless_present for d in snapshot.devices)
        actionable = (
            not self._closed
            and not self._loading
            and not self._stale
            and present
            and reported is not None
            and hardware is not None
            and readiness is True
        )
        self._wireless_toggle.set_active(reported is True)
        self._wireless_toggle.set_sensitive(actionable and (reported is True or hardware is True))
        self._wireless_off_button.set_sensitive(actionable and reported is False)
        reported_text = "unknown" if reported is None else "On" if reported else "Off"
        hardware_text = (
            "unknown" if hardware is None else "not blocked" if hardware else "hardware-blocked"
        )
        readiness_text = "unknown" if readiness is None else "ready" if readiness else "not ready"
        self._wireless_status.set_label(
            f"Manager-reported Wi-Fi state: {reported_text} | Hardware: {hardware_text} | "
            f"Radio control readiness: {readiness_text} (not authorization). "
            + ("No real Wi-Fi adapter observed. " if not present else "")
            + ("Stale cached observation; Refresh required. " if self._stale else "")
            + "Reported Off can mask a retained On preference due to hardware or kernel software "
            "blocks. Request Wi-Fi off explicitly requests Off without overriding hardware. "
            "Reported state and acknowledged requests do not prove preference persistence, "
            "physical RF state, usable Wi-Fi, a connection or Internet access. "
            "Attune will not wake NetworkManager or enable global networking."
        )

    def _wireless_clicked(
        self, button: Gtk.Button, snapshot: network.NetworkSnapshot | None, generation: int
    ) -> None:
        if (
            (button is not self._wireless_toggle and button is not self._wireless_off_button)
            or self._closed
            or self._loading
            or self._stale
            or snapshot is None
            or self._snapshot is not snapshot
            or generation != self._generation
            or not any(d.wireless_present for d in snapshot.devices)
            or snapshot.wireless_enabled is None
            or snapshot.wireless_hardware_enabled is None
            or snapshot.wireless_control_available is not True
        ):
            return
        if button is self._wireless_off_button and snapshot.wireless_enabled is not False:
            return
        enabled = button is self._wireless_toggle and not snapshot.wireless_enabled
        if enabled and not snapshot.wireless_hardware_enabled:
            return
        self._start(action="wireless", enabled=enabled)

    def _disconnect(
        self, snapshot: network.NetworkSnapshot, device: network.NetworkDevice, generation: int
    ) -> None:
        if (
            self._closed
            or self._loading
            or self._stale
            or self._snapshot is not snapshot
            or generation != self._generation
            or device not in snapshot.devices
            or not device.available
            or device.kind not in ("802-3-ethernet", "802-11-wireless")
            or device.active_path is None
        ):
            return
        self._start(device, action="disconnect")

    def _render_nearby(
        self, snapshot: network.NetworkSnapshot, device: network.NetworkDevice, generation: int
    ) -> None:
        details = (
            "No completed scan reported"
            if device.last_scan < 0
            else "Cached results from a completed scan"
        )
        if not device.access_points:
            details += " | No nearby networks in cache; use Scan."
        row = Adw.ActionRow(use_markup=False)
        row.set_title(device.interface)
        row.set_subtitle(details)
        row.set_subtitle_lines(0)
        button = Gtk.Button(label="Scan", valign=Gtk.Align.CENTER)
        button.set_tooltip_text(
            "Refresh successfully before scanning."
            if self._stale
            else f"Scan for nearby Wi-Fi on {device.interface}"
        )
        button.set_sensitive(
            not self._closed and not self._loading and not self._stale and device.available
        )
        button.connect(
            "clicked",
            lambda _button: self._scan(snapshot, device, generation),
        )
        row.add_suffix(button)
        self._scan_buttons.append(button)
        self._nearby_rows.append(row)
        self._nearby.add(row)

        key = (snapshot.owner, device.path, device.interface)
        check = Gtk.CheckButton(label="Connect automatically in future")
        check.set_active(self._autoconnect.setdefault(key, True))
        check.set_sensitive(not self._closed and not self._loading and device.available)

        def staged(widget: Gtk.CheckButton) -> None:
            if (
                not self._closed
                and not self._loading
                and self._snapshot is snapshot
                and generation == self._generation
            ):
                self._autoconnect[key] = widget.get_active()

        check.connect("toggled", staged)
        choice = Adw.ActionRow(use_markup=False)
        choice.set_title("New saved user profile")
        choice.set_subtitle(
            f"Save a private user profile for selected interface {device.interface}. "
            "This choice applies only to Connect and save, not configured profiles. "
            "The desktop credential agent may prompt after Connect and save."
        )
        choice.set_subtitle_lines(0)
        choice.add_suffix(check)
        self._autoconnect_checks.append(check)
        self._nearby_rows.append(choice)
        self._nearby.add(choice)
        for ap in device.access_points:
            title = network.ssid_label(ap.ssid)
            reason = self._join_blocker(device, ap)
            row = Adw.ActionRow(use_markup=False)
            row.set_title(title)
            row.set_subtitle(
                f"{ap.interface} | BSSID: {ap.bssid} | Security: {ap.security} | "
                f"Strength: {ap.strength}% | Cached | {reason or 'Available for a new saved join'}"
            )
            row.set_subtitle_lines(0)
            button = Gtk.Button(label="Connect and save", valign=Gtk.Align.CENTER)
            button.set_sensitive(
                not self._closed and not self._loading and not self._stale and not reason
            )
            button.set_tooltip_text(
                reason
                or f"Connect to {ap.bssid} and save a private user profile for selected "
                f"interface {device.interface}. NetworkManager may also restrict the saved profile "
                "to the selected access point."
            )
            button.connect(
                "clicked",
                lambda _button, ap=ap: self._join(snapshot, device, ap, generation),
            )
            row.add_suffix(button)
            self._join_buttons.append(button)
            self._nearby_rows.append(row)
            self._nearby.add(row)

    def _join_blocker(self, device: network.NetworkDevice, ap: network.NetworkAccessPoint) -> str:
        if device.active_ap_path == ap.path:
            if device.state == "activated":
                return "Connected: current access point. Use configured profiles above."
            return (
                f"Current access point; device state: {device.state}. "
                "Connection not verified; no new join."
            )
        if any(network.profile_matches_access_point(p, ap) for p in device.profiles):
            return "Use configured profiles above; a matching profile already exists."
        if not device.available:
            return "Device unavailable for a new join."
        if not ap.ssid or not any(ap.ssid):
            return "Hidden SSID: new joins are unsupported."
        if ap.security not in ("open", "wpa2-personal", "wpa3-personal"):
            return "Unsupported security for new joins; no automatic downgrade."
        if not ap.joinable:
            return "Stale access point. Scan for fresh observations."
        return ""

    def _scan(
        self, snapshot: network.NetworkSnapshot, device: network.NetworkDevice, generation: int
    ) -> None:
        if (
            self._closed
            or self._loading
            or self._stale
            or self._snapshot is not snapshot
            or generation != self._generation
            or not device.available
        ):
            return
        self._start(device, action="scan")

    def _join(
        self,
        snapshot: network.NetworkSnapshot,
        device: network.NetworkDevice,
        ap: network.NetworkAccessPoint,
        generation: int,
    ) -> None:
        if (
            self._closed
            or self._loading
            or self._stale
            or self._snapshot is not snapshot
            or generation != self._generation
            or self._join_blocker(device, ap)
        ):
            return
        self._start(device, ap=ap, action="join")

    def _stop(self) -> None:
        if self._closed or not self._loading:
            return
        # Retire first, including synchronous cancellation and late daemon completions.
        self._operation = None
        self._loading = False
        self._stale = True
        try:
            self._service.cancel()
        finally:
            self._status.set_label(
                "Stopped local waiting only. The request may continue and a profile may already "
                "be saved. No connection or profile was undone. No radio setting was undone. "
                "Refresh to see actual state."
            )
            self._render()

    def refresh(self) -> None:
        self._start()

    def _connect(
        self,
        snapshot: network.NetworkSnapshot,
        device: network.NetworkDevice,
        profile: network.NetworkProfile,
        generation: int,
    ) -> None:
        if (
            self._closed
            or self._loading
            or self._stale
            or self._snapshot is not snapshot
            or generation != self._generation
            or not device.available
            or (device.active_uuid == profile.uuid and device.state == "activated")
        ):
            return
        self._start(device, profile)

    def _start(
        self,
        device: network.NetworkDevice | None = None,
        profile: network.NetworkProfile | None = None,
        *,
        ap: network.NetworkAccessPoint | None = None,
        action: str = "activate",
        enabled: bool | None = None,
    ) -> None:
        if self._closed or self._loading:
            return
        snapshot = self._snapshot
        self._loading = True
        self._stale = True
        self._generation += 1
        operation = object()
        self._operation = operation
        self._refresh_button.set_sensitive(False)
        self._stop_button.set_sensitive(True)
        for button in (
            *self._buttons,
            *self._disconnect_buttons,
            *self._scan_buttons,
            *self._join_buttons,
            *self._autoconnect_checks,
        ):
            button.set_sensitive(False)
        self._render_wireless()
        self._status.set_label(
            "Wi-Fi request in flight for all adapters; waiting for request completion and "
            "manager-reported state. Previous device states are stale, not proof of cleared "
            "connections."
            if action == "wireless"
            else f"Disconnect in flight on {device.interface}; waiting for verified inactivity. "
            "Previous results are stale."
            if action == "disconnect" and device is not None
            else "Reading NetworkManager devices... Previous results are stale."
            if device is None
            else f"Scan in flight on {device.interface}; waiting for scan completion. "
            "No connection requested. Previous results are stale."
            if action == "scan"
            else f"Connect and save in flight on {device.interface}; the desktop credential agent "
            "may prompt. Waiting for verified connection and saved profile. "
            "Previous results are stale."
            if action == "join"
            else f"Connect in flight on {device.interface}; waiting for verified device state. "
            "Previous results are stale."
        )
        page_ref = weakref.ref(self)

        def complete(result: network.NetworkSnapshot | None, error: str | None) -> None:
            page = page_ref()
            if page is None or page._closed or page._operation is not operation:
                return
            page._operation = None
            page._loading = False
            if action in ("disconnect", "wireless") and (
                page._snapshot is not snapshot
                or (result is not None and snapshot is not None and result.owner != snapshot.owner)
            ):
                result = None
                error = "The network observation or daemon changed. Refresh first."
            if error is not None or result is None:
                previous = (
                    f" Stale observation retained: {page._snapshot.observed_at}."
                    if page._snapshot is not None
                    else " No observation available."
                )
                label = (
                    "Wi-Fi request"
                    if action == "wireless"
                    else "Disconnect"
                    if action == "disconnect"
                    else "Refresh"
                    if device is None
                    else "Scan"
                    if action == "scan"
                    else "Connect and save"
                    if action == "join"
                    else "Connect"
                )
                page._status.set_label(
                    f"{label} failed: {error or 'No network observation returned.'}"
                    f"{previous} Refresh before another attempt."
                )
            else:
                page._snapshot = result
                page._stale = False
                prefix = (
                    "Wi-Fi request completed; manager-reported state observed. "
                    if action == "wireless"
                    else "Disconnect verified. Saved profiles retained. "
                    if action == "disconnect"
                    else ""
                    if device is None
                    else "Scan finished. No connection requested. "
                    if action == "scan"
                    else "Connected and saved. Verified by NetworkManager. "
                    if action == "join"
                    else "Connect verified. "
                )
                empty = "No network devices reported. " if not result.devices else ""
                page._status.set_label(f"{prefix}{empty}Observed: {result.observed_at}.")
            page._render()

        try:
            if snapshot is not None and action == "wireless" and enabled is not None:
                self._service.set_wireless(snapshot, enabled, complete)
            elif snapshot is not None and device is not None and action == "disconnect":
                self._service.disconnect(snapshot, device, complete)
            elif device is None:
                self._service.refresh(complete)
            elif snapshot is not None and action == "scan":
                self._service.scan(snapshot, device, complete)
            elif snapshot is not None and ap is not None:
                self._service.join(
                    snapshot,
                    device,
                    ap,
                    complete,
                    autoconnect=self._autoconnect[(snapshot.owner, device.path, device.interface)],
                )
            elif snapshot is not None and profile is not None:
                self._service.activate(snapshot, device, profile, complete)
        except Exception as exc:
            complete(None, str(exc))

    def close(self, *_args) -> None:
        if self._closed:
            return
        self._closed = True
        self._generation += 1
        self._operation = None
        self._loading = False
        for button in (
            *self._buttons,
            *self._disconnect_buttons,
            *self._scan_buttons,
            *self._join_buttons,
            *self._autoconnect_checks,
        ):
            button.set_sensitive(False)
        if hasattr(self, "_refresh_button"):
            self._wireless_toggle.set_sensitive(False)
            self._wireless_off_button.set_sensitive(False)
            self._refresh_button.set_sensitive(False)
            self._stop_button.set_sensitive(False)
        self._service.close()
