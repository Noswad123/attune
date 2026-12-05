"""Live connection of existing profiles, outside compositor drafts and persistence."""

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
        self._rows: list[Adw.ActionRow] = []

    def build(self, header: Adw.HeaderBar) -> Adw.ToolbarView:
        message = (
            self._status.get_label()
            if hasattr(self, "_status")
            else "Not observed yet. Enter this page or Refresh to read NetworkManager devices."
        )
        if hasattr(self, "_refresh_button"):
            self._refresh_button.set_sensitive(False)
        self._generation += 1
        for button in self._buttons:
            button.set_sensitive(False)
        if self._operation is not None:
            # Retire before close: cancellation can complete synchronously.
            self._operation = None
            self._loading = False
            self._stale = True
            self._service.close()
            self._service = network.NetworkService()
            message = "Local tracking cancelled on rebuild. Refresh before connecting."
        self._rows = []
        toolbar, _, content, _ = make_page_layout(header=header)
        self._refresh_button = Gtk.Button(label="Refresh")
        self._refresh_button.connect(
            "clicked", lambda button: self.refresh() if button is self._refresh_button else None
        )
        header.pack_end(self._refresh_button)
        content.append(
            Gtk.Label(
                label="Connect is live and may interrupt your network. NetworkManager's normal "
                "permissions and existing desktop authentication/secret agents remain in effect "
                "and may prompt after Connect. Attune adds no password or confirmation step. "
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
            "not guarantee saved on disk. No scanning or new connections.",
        )
        content.append(self._devices)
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
        for button in self._buttons:
            button.set_sensitive(False)
        self._buttons = []
        for row in self._rows:
            self._devices.remove(row)
        self._rows = []
        snapshot = self._snapshot
        if snapshot is not None:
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
                row = Adw.ActionRow(title=device.interface, subtitle=details, use_markup=False)
                row.set_subtitle_lines(0)
                self._rows.append(row)
                self._devices.add(row)
                for profile in device.profiles:
                    connected = device.active_uuid == profile.uuid and device.state == "activated"
                    row = Adw.ActionRow(title=profile.name, use_markup=False)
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
        self._refresh_button.set_sensitive(not self._closed and not self._loading)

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
        for button in self._buttons:
            button.set_sensitive(False)
        self._status.set_label(
            "Reading NetworkManager devices... Previous results are stale."
            if device is None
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
                action = "Refresh" if device is None else "Connect"
                page._status.set_label(
                    f"{action} failed: {error or 'No network observation returned.'}"
                    f"{previous} Refresh before another attempt."
                )
            else:
                page._snapshot = result
                page._stale = False
                prefix = "Connect verified. " if device is not None else ""
                empty = "No network devices reported. " if not result.devices else ""
                page._status.set_label(f"{prefix}{empty}Observed: {result.observed_at}.")
            page._render()

        try:
            if device is None:
                self._service.refresh(complete)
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
        for button in self._buttons:
            button.set_sensitive(False)
        if hasattr(self, "_refresh_button"):
            self._refresh_button.set_sensitive(False)
        self._service.close()
