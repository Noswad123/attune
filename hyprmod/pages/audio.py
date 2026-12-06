"""Live audio controls, independent of saved compositor configuration."""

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
        self._level_controls: list[Gtk.Widget] = []
        self._rows: list[Adw.ActionRow] = []

    def build(self, header: Adw.HeaderBar) -> Adw.ToolbarView:
        self._generation += 1
        if hasattr(self, "_refresh_button"):
            self._refresh_button.set_sensitive(False)
        for button in [*self._buttons, *self._level_controls]:
            button.set_sensitive(False)
        self._rows = []
        toolbar, _, content, _ = make_page_layout(header=header)
        self._refresh_button = Gtk.Button(label="Refresh")
        self._refresh_button.connect(
            "clicked",
            lambda button: self.refresh() if button is self._refresh_button else None,
        )
        header.pack_end(self._refresh_button)
        content.append(
            Gtk.Label(
                label="Live audio outputs. Use as default output requests the system default "
                "immediately. Existing playback follows application/session policy; Attune does "
                "not move streams. Selecting a default does not set volume or mute. Apply volume "
                "and Mute are explicit live actions on the current default only. Volume does not "
                "unmute; mute does not change volume. These actions are not part of "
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
        self._levels = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        content.append(self._levels)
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
        self._generation += 1
        # PreferencesGroup owns rows through an internal list, not direct box children.
        for button in [*self._buttons, *self._level_controls]:
            button.set_sensitive(False)
        self._buttons = []
        self._level_controls = []
        while (child := self._levels.get_first_child()) is not None:
            self._levels.remove(child)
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
        current = (
            next((sink for sink in snapshot.sinks if sink.name == snapshot.default_name), None)
            if snapshot is not None
            else None
        )
        self._level_status = Gtk.Label(use_markup=False, xalign=0, wrap=True, selectable=True)
        self._levels.append(self._level_status)
        if current is None:
            self._level_status.set_label(
                "Current-default output levels unknown: no observation yet."
                if snapshot is None
                else "Current-default output levels unknown: default not reported or absent "
                "from output inventory."
            )
        elif not current.available:
            self._level_status.set_label(
                f"Current-default output levels unavailable: {current.name} is unavailable."
            )
        else:
            volume_supported = len(current.channels) <= audio.MAX_VOLUME_CHANNELS
            percent = max(current.volume) * 100 / audio.VOLUME_NORMAL
            observed = f"{percent:.16f}".rstrip("0").rstrip(".")
            boost = (
                f" Boosted {observed}% remains unchanged until Apply volume sets 0..100%."
                if percent > 100
                else " No volume change until Apply volume."
            )
            if not volume_supported:
                boost = (
                    f" Volume adjustment unsupported by this client for {len(current.channels)} "
                    f"channels (maximum {audio.MAX_VOLUME_CHANNELS}). Observed levels remain "
                    "unchanged. Mute and output selection remain available."
                )
            stale = " Stale observation; Refresh before another action." if self._stale else ""
            self._level_status.set_label(
                f"Current-default output: {current.description or current.name} ({current.name}). "
                f"Observed maximum channel volume: {observed}%. "
                f"{'Muted' if current.muted else 'Not muted'}.{boost}{stale}"
            )
            self._volume_scale = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, 0, 100, 1)
            self._volume_scale.set_digits(0)
            self._volume_scale.set_value(min(100, round(percent)))
            self._volume_scale.set_tooltip_text(
                "Stage an integer percentage, 0..100. Only Apply volume writes it live."
            )
            self._volume_staged = Gtk.Label(use_markup=False, xalign=0)
            staged_label = self._volume_staged

            def staged(scale: Gtk.Scale) -> None:
                staged_label.set_label(f"Staged volume: {round(scale.get_value())}% (not applied)")

            staged(self._volume_scale)
            self._volume_scale.connect("value-changed", staged)
            self._volume_apply = Gtk.Button(label="Apply volume")
            self._volume_apply.set_tooltip_text(
                "Live action: set the current default's maximum channel volume to the staged "
                "0..100%, preserving channel balance and mute."
            )
            self._mute_button = Gtk.ToggleButton(label="Mute", active=current.muted)
            self._mute_button.set_tooltip_text(
                "Live action: set mute on the current default without changing volume"
            )
            generation = self._generation
            scale = self._volume_scale
            self._volume_apply.connect(
                "clicked",
                lambda _button: self._select(
                    current, snapshot, generation, "volume", round(scale.get_value())
                ),
            )
            self._mute_button.connect(
                "clicked",
                lambda button: self._select(
                    current, snapshot, generation, "mute", button.get_active()
                ),
            )
            self._level_controls = [scale, self._volume_apply, self._mute_button]
            self._levels.append(self._volume_staged)
            for control in self._level_controls:
                control.set_sensitive(not self._closed and not self._loading and not self._stale)
                self._levels.append(control)
            if not volume_supported:
                self._volume_scale.set_sensitive(False)
                self._volume_apply.set_sensitive(False)
        self._refresh_button.set_sensitive(not self._closed and not self._loading)

    def refresh(self) -> None:
        self._start(None)

    def _select(
        self,
        sink: audio.AudioSink,
        snapshot: audio.AudioSnapshot | None,
        generation: int,
        action: str = "selection",
        value: int | bool = 0,
    ) -> None:
        if (
            self._closed
            or self._loading
            or self._stale
            or self._snapshot is not snapshot
            or self._generation != generation
            or not sink.available
            or (action == "volume" and len(sink.channels) > audio.MAX_VOLUME_CHANNELS)
            or (action != "selection" and (snapshot is None or snapshot.default_name != sink.name))
        ):
            return
        self._start(sink, action, value)

    def _start(
        self, target: audio.AudioSink | None, action: str = "refresh", value: int | bool = 0
    ) -> None:
        if self._closed or self._loading:
            return
        self._loading = True
        self._generation += 1
        operation = object()
        self._operation = operation
        self._refresh_button.set_sensitive(False)
        for button in [*self._buttons, *self._level_controls]:
            button.set_sensitive(False)
        self._status.set_label(
            "Reading live audio outputs... Previous results are stale."
            if target is None
            else f"Requesting live {action} and verifying... Previous results are stale."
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
                label = "Refresh" if target is None else f"Live {action}"
                page._status.set_label(f"{label} failed: {error}.{previous} Refresh to retry.")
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
                prefix = f"Live {action} verified. " if target is not None else ""
                page._status.set_label(
                    f"{prefix}{default}{empty} Observed: {snapshot.observed_at}."
                )
            page._render()
            return GLib.SOURCE_REMOVE

        def collect() -> None:
            try:
                if target is None:
                    snapshot = audio.observe(cancel_event=cancel_event)
                elif action == "volume":
                    snapshot = audio.set_volume(target, int(value), cancel_event=cancel_event)
                elif action == "mute":
                    snapshot = audio.set_mute(target, bool(value), cancel_event=cancel_event)
                else:
                    snapshot = audio.select_default(target, cancel_event=cancel_event)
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
        for button in [*self._buttons, *self._level_controls]:
            button.set_sensitive(False)
