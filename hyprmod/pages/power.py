"""Laptop-only live utility, independent of compositor drafts and page lifetime."""

from collections.abc import Callable
from typing import Protocol

from gi.repository import Adw, GLib, Gtk

from hyprmod.core.remote_availability import View, fresh_view, on_remaining_ns
from hyprmod.ui import make_page_layout

WARNING = (
    "Never carry a running closed laptop in a bag. Remote availability temporarily blocks only "
    "lid-switch handling while Attune remains open. Closing Attune ends this mode. At 30% or "
    "below on any system battery, the guard releases protection and may request Suspend if the "
    "lid is closed. Battery or backend errors also end the mode. There is no automatic re-arm. "
    "Manual Suspend, locking and display behavior are unchanged. Off restores baseline policy, "
    "which may still sleep. This does not guarantee SSH or network reachability. Desktop controls "
    "are not provided. The five-second checks and 15-second lease are not hard real-time "
    "guarantees."
)


class PowerController(Protocol):
    view: View

    def subscribe(self, callback: Callable[[View], None]) -> Callable[[], None]: ...
    def refresh(self) -> None: ...
    def turn_on(self, generation: int) -> None: ...
    def turn_off(self) -> None: ...


class PowerPage:
    def __init__(self, controller: PowerController, *, toast: Callable[[str], None]):
        self._controller = controller
        self._toast = toast
        self._view = controller.view
        self._closed = False
        self._generation = 0
        self._unsubscribe: Callable[[], None] | None = None
        self._expiry_source: int | None = None

    def build(self, header: Adw.HeaderBar) -> Adw.ToolbarView:
        self._generation += 1
        if self._expiry_source is not None:
            GLib.source_remove(self._expiry_source)
            self._expiry_source = None
        if self._unsubscribe is not None:
            self._unsubscribe()
        toolbar, _, content, _ = make_page_layout(header=header)
        title = Gtk.Label(label="Remote Availability", xalign=0)
        title.add_css_class("title-2")
        content.append(title)
        self._status = Gtk.Label(xalign=0, wrap=True, selectable=True, use_markup=False)
        content.append(Gtk.Label(label=WARNING, xalign=0, wrap=True, use_markup=False))
        content.append(self._status)
        self._batteries = Gtk.Label(xalign=0, wrap=True, use_markup=False)
        content.append(self._batteries)
        self._on = Gtk.Button(label="Turn On")
        self._off = Gtk.Button(label="Turn Off")
        self._refresh = Gtk.Button(label="Refresh")
        generation = self._generation
        self._on.connect("clicked", lambda *_: self._confirm(generation))
        self._off.connect(
            "clicked",
            lambda *_: (
                self._controller.turn_off()
                if not self._closed
                and generation == self._generation
                and self._controller.view.owned
                else None
            ),
        )
        self._refresh.connect(
            "clicked", lambda *_: self.ensure_loaded() if generation == self._generation else None
        )
        for button in (self._on, self._off, self._refresh):
            content.append(button)

        def changed(view: View) -> None:
            GLib.idle_add(self._updated, view, generation)

        self._unsubscribe = self._controller.subscribe(changed)
        self._updated(self._controller.view, generation)
        return toolbar

    def ensure_loaded(self) -> None:
        if not self._closed:
            self._controller.refresh()

    def close(self, *_args) -> None:
        self._closed = True
        if self._expiry_source is not None:
            GLib.source_remove(self._expiry_source)
            self._expiry_source = None
        self._generation += 1
        if self._unsubscribe is not None:
            self._unsubscribe()
            self._unsubscribe = None
        # The application alone revokes its session, never a page or navigation.

    def _updated(self, view: View, generation: int) -> bool:
        if (
            self._closed
            or generation != self._generation
            or view.generation < self._view.generation
            or view.generation < self._controller.view.generation
        ):
            return GLib.SOURCE_REMOVE
        previous = self._view
        if self._expiry_source is not None:
            GLib.source_remove(self._expiry_source)
            self._expiry_source = None
        view = fresh_view(view)
        self._view = view
        self._status.set_label(f"{view.state.title()}: {view.reason}")
        snapshot = view.snapshot
        details = "Battery data unavailable. Cutoff: 30% on every system battery."
        if snapshot is not None:
            rows = ", ".join(
                f"{battery.name}: {battery.percent}%" for battery in snapshot.batteries
            )
            details = (
                f"{rows or 'No system batteries reported'}. Cutoff: 30%. "
                f"Capability: {snapshot.capability}. Suspend result: {snapshot.suspend_result}."
            )
        self._batteries.set_label(details)
        self._on.set_sensitive(
            not view.busy
            and view.state == "off"
            and snapshot is not None
            and snapshot.activation_allowed
        )
        self._off.set_sensitive(view.owned)
        self._refresh.set_sensitive(not view.busy)
        if view.state == "on":
            delay = min(1000, max(1, (on_remaining_ns(view) + 999_999) // 1_000_000))
            self._expiry_source = GLib.timeout_add(delay, self._expire, generation)
        if previous.owned and view.state == "unknown" and view.reason != previous.reason:
            self._toast(f"Remote availability Unknown: {view.reason}")
        return GLib.SOURCE_REMOVE

    def _expire(self, generation: int) -> bool:
        if self._closed or generation != self._generation:
            return GLib.SOURCE_REMOVE
        self._expiry_source = None
        return self._updated(self._view, generation)

    def _confirm(self, generation: int) -> None:
        view = self._view
        if (
            self._closed
            or generation != self._generation
            or view.busy
            or view.state != "off"
            or view.snapshot is None
            or not view.snapshot.activation_allowed
        ):
            return
        dialog = Adw.AlertDialog(heading="Turn On Remote Availability?", body=WARNING)
        dialog.add_response("cancel", "Cancel")
        dialog.add_response("on", "Turn On")
        dialog.set_default_response("cancel")
        dialog.set_close_response("cancel")
        dialog.set_response_appearance("on", Adw.ResponseAppearance.DESTRUCTIVE)

        def response(_dialog, choice):
            if (
                choice == "on"
                and not self._closed
                and generation == self._generation
                and self._view is view
                and self._controller.view.generation == view.generation
            ):
                self._controller.turn_on(view.generation)

        dialog.connect("response", response)
        parent = self._on.get_root()
        dialog.present(parent if isinstance(parent, Gtk.Widget) else None)
