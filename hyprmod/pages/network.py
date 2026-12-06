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
            *self._scan_buttons,
            *self._join_buttons,
            *self._autoconnect_checks,
        ):
            button.set_sensitive(False)
        if self._operation is not None:
            # Retire before close: cancellation can complete synchronously.
            self._operation = None
            self._loading = False
            self._stale = True
            self._service.close()
            self._service = network.NetworkService()
            message = (
                "Stopped local waiting on rebuild. Requests may continue and a profile may "
                "already be saved. Refresh successfully before scanning or connecting."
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
            "This does not undo a connection or profile. Refresh to see actual state."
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
            *self._scan_buttons,
            *self._join_buttons,
            *self._autoconnect_checks,
        ):
            button.set_sensitive(False)
        self._buttons = []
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
        if snapshot is not None:
            keys = {
                (snapshot.owner, d.path, d.interface)
                for d in snapshot.devices
                if d.kind == "802-11-wireless"
            }
            self._autoconnect = {k: v for k, v in self._autoconnect.items() if k in keys}
            generation = self._generation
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
                if not device.available:
                    details += " | Unavailable for Connect (unsupported, unmanaged or unavailable)."
                elif not device.profiles:
                    details += " | No supported available configured profiles."
                row = Adw.ActionRow(use_markup=False)
                row.set_title(device.interface)
                row.set_subtitle(details)
                row.set_subtitle_lines(0)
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
                "be saved. No connection or profile was undone. Refresh to see actual state."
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
            *self._scan_buttons,
            *self._join_buttons,
            *self._autoconnect_checks,
        ):
            button.set_sensitive(False)
        self._status.set_label(
            "Reading NetworkManager devices... Previous results are stale."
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
            if error is not None or result is None:
                previous = (
                    f" Stale observation retained: {page._snapshot.observed_at}."
                    if page._snapshot is not None
                    else " No observation available."
                )
                label = (
                    "Refresh"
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
                    ""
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
            if device is None:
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
            *self._scan_buttons,
            *self._join_buttons,
            *self._autoconnect_checks,
        ):
            button.set_sensitive(False)
        if hasattr(self, "_refresh_button"):
            self._refresh_button.set_sensitive(False)
            self._stop_button.set_sensitive(False)
        self._service.close()
