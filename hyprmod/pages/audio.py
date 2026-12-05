"""Live audio default selection, independent of saved compositor configuration."""

import threading
import weakref

from gi.repository import Adw, GLib, Gtk

from hyprmod.core import audio
from hyprmod.ui import make_page_layout


class AudioPage:
    def __init__(self) -> None:
        self._snapshot: audio.AudioSnapshot | None = None
        self._loading = False
        self._closed = False
        self._stale = False
        self._generation = 0
        self._operation: object | None = None
        self._cancel_event = threading.Event()
        self._buttons: list[Gtk.Button] = []
        self._rows: list[Adw.ActionRow] = []

    def build(self, header: Adw.HeaderBar) -> Adw.ToolbarView:
        self._generation += 1
        for button in self._buttons:
            button.set_sensitive(False)
        self._rows = []
        toolbar, _, content, _ = make_page_layout(header=header)
        self._refresh_button = Gtk.Button(label="Refresh")
        self._refresh_button.connect("clicked", lambda _button: self.refresh())
        header.pack_end(self._refresh_button)
        content.append(
            Gtk.Label(
                label="Live audio outputs. Use as default output requests the system default "
                "immediately. Existing playback follows application/session policy; Attune does "
                "not move streams or change volume or mute. These actions are not part of "
                "Pending Changes, Review, Save or Input Undo.",
                use_markup=False,
                xalign=0,
                wrap=True,
            )
        )
        self._status = Gtk.Label(
            label="Not observed yet. Enter this page or Refresh to read live audio outputs.",
            use_markup=False,
            xalign=0,
            wrap=True,
            selectable=True,
        )
        content.append(self._status)
        self._outputs = Adw.PreferencesGroup(title="Runtime Audio Outputs")
        content.append(self._outputs)
        self._render()
        return toolbar

    def ensure_loaded(self) -> None:
        # Each entry is a fresh observation, not a cached first-load hint.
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
        # PreferencesGroup owns rows through an internal list, not direct box children.
        for button in self._buttons:
            button.set_sensitive(False)
        self._buttons = []
        for row in self._rows:
            self._outputs.remove(row)
        self._rows = []
        snapshot = self._snapshot
        if snapshot is not None:
            generation = self._generation
            for sink in snapshot.sinks:
                state = "Available" if sink.available else "Unavailable"
                if sink.name == snapshot.default_name:
                    state = f"Current default; {state.lower()}"
                row = Adw.ActionRow(title=sink.description or sink.name, use_markup=False)
                row.set_subtitle(f"{sink.name} | {state}")
                row.set_subtitle_lines(0)
                button = Gtk.Button(label="Use as default output", valign=Gtk.Align.CENTER)
                button.set_tooltip_text("Live action: request the system default output")
                button.set_sensitive(
                    not self._closed and not self._loading and not self._stale and sink.available
                )
                button.connect(
                    "clicked",
                    lambda _button, sink=sink: self._select(sink, snapshot, generation),
                )
                row.add_suffix(button)
                self._buttons.append(button)
                self._rows.append(row)
                self._outputs.add(row)
        self._refresh_button.set_sensitive(not self._closed and not self._loading)

    def refresh(self) -> None:
        self._start(None)

    def _select(
        self, sink: audio.AudioSink, snapshot: audio.AudioSnapshot, generation: int
    ) -> None:
        if (
            self._closed
            or self._loading
            or self._stale
            or self._snapshot is not snapshot
            or self._generation != generation
            or not sink.available
        ):
            return
        self._start(sink)

    def _start(self, target: audio.AudioSink | None) -> None:
        if self._closed or self._loading:
            return
        self._loading = True
        self._generation += 1
        operation = object()
        self._operation = operation
        self._refresh_button.set_sensitive(False)
        for button in self._buttons:
            button.set_sensitive(False)
        self._status.set_label(
            "Reading live audio outputs... Previous results are stale."
            if target is None
            else "Requesting live system default output and verifying... "
            "Previous results are stale."
        )
        page_ref = weakref.ref(self)
        cancel_event = self._cancel_event

        def complete(snapshot: audio.AudioSnapshot | None, error: str | None) -> bool:
            page = page_ref()
            if page is None or page._closed or page._operation is not operation:
                return GLib.SOURCE_REMOVE
            page._operation = None
            page._loading = False
            if snapshot is None:
                page._stale = True
                previous = (
                    f" Stale observation retained: {page._snapshot.observed_at}."
                    if page._snapshot is not None
                    else " No observation available; current default unknown."
                )
                action = "Refresh" if target is None else "Live selection"
                page._status.set_label(f"{action} failed: {error}.{previous} Refresh to retry.")
            else:
                page._snapshot = snapshot
                page._stale = False
                current = next(
                    (sink for sink in snapshot.sinks if sink.name == snapshot.default_name), None
                )
                if snapshot.default_name is None:
                    default = "Current default unknown (not reported by the audio server)."
                elif current is None:
                    default = f"Current default: {snapshot.default_name} (not in output inventory)."
                else:
                    default = (
                        f"Current default: {current.description or current.name} ({current.name})."
                    )
                empty = " No audio outputs reported." if not snapshot.sinks else ""
                prefix = "Live selection verified. " if target is not None else ""
                page._status.set_label(
                    f"{prefix}{default}{empty} Observed: {snapshot.observed_at}."
                )
            page._render()
            return GLib.SOURCE_REMOVE

        def collect() -> None:
            try:
                snapshot = (
                    audio.observe(cancel_event=cancel_event)
                    if target is None
                    else audio.select_default(target, cancel_event=cancel_event)
                )
            except Exception as exc:
                GLib.idle_add(complete, None, str(exc))
            else:
                GLib.idle_add(complete, snapshot, None)

        try:
            threading.Thread(target=collect, daemon=False).start()
        except Exception as exc:
            GLib.idle_add(complete, None, str(exc))

    def close(self, *_args) -> None:
        # Cancellation is supervised by the backend; never join a worker on GTK.
        self._closed = True
        self._generation += 1
        self._operation = None
        self._cancel_event.set()
        self._refresh_button.set_sensitive(False)
        for button in self._buttons:
            button.set_sensitive(False)
