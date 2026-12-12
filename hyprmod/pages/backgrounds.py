"""Installed-helper backgrounds utility, independent of editor drafts and Undo."""

import logging
import threading
import weakref
from collections.abc import Callable
from dataclasses import asdict

from gi.repository import Adw, Gdk, GLib, Gtk

from hyprmod.core import backgrounds
from hyprmod.ui import make_page_layout

logger = logging.getLogger(__name__)


class BackgroundsPage:
    def __init__(
        self,
        *,
        begin_apply: Callable[[], bool],
        finish_apply: Callable[[], None],
    ) -> None:
        self._begin_apply = begin_apply
        self._finish_apply = finish_apply
        self._snapshot: backgrounds.BackgroundSnapshot | None = None
        self._blur_snapshot: backgrounds.BackgroundBlurSnapshot | None = None
        self._blur_note = "Blur not observed. Expected at next normal lock: unknown."
        self._image: backgrounds.BackgroundImage | None = None
        self._target: backgrounds.BackgroundTarget | None = None
        self._preview_image: backgrounds.BackgroundImage | None = None
        self._closed = False
        self._stale = True
        self._generation = 0
        self._read: object | None = None
        self._pending: tuple[str, backgrounds.BackgroundImage | None] | None = None
        self._cancel_event = threading.Event()
        self._apply_operation: object | None = None
        self._rows: list[Adw.ActionRow] = []

    def _callback(self, method: str, *values):
        reference = weakref.ref(self)

        def callback(*_args):
            page = reference()
            if page is not None and not page._closed:
                getattr(page, method)(*values)

        return callback

    def build(self, header: Adw.HeaderBar) -> Adw.ToolbarView:
        toolbar, _, content, _ = make_page_layout(header=header)
        self._refresh_button = Gtk.Button(label="Refresh")
        self._refresh_button.connect("clicked", self._callback("refresh"))
        header.pack_end(self._refresh_button)
        content.append(
            Gtk.Label(
                label="Choose an existing library image, preview it, then explicitly Apply to "
                "the selected workspace or this computer's lockscreen. Selection and Refresh "
                "are read-only. These actions are separate from editor Save, Pending and Undo. "
                "Runtime acknowledgment is not proof of displayed pixels. "
                "No lockscreen is launched.",
                use_markup=False,
                wrap=True,
                xalign=0,
            )
        )
        self._observation = Gtk.Label(
            label="No current background observation.",
            use_markup=False,
            wrap=True,
            xalign=0,
            selectable=True,
        )
        content.append(self._observation)
        self._status = Gtk.Label(
            label="Not observed yet. Enter this page or Refresh to read the installed helper.",
            use_markup=False,
            wrap=True,
            xalign=0,
            selectable=True,
        )
        content.append(self._status)
        self._library = Adw.PreferencesGroup(title="Existing Image Library")
        content.append(self._library)
        preview_group = Adw.PreferencesGroup(title="Selected Image Preview")
        self._staged = Gtk.Label(use_markup=False, wrap=True, xalign=0, selectable=True)
        preview_group.add(self._staged)
        self._picture = Gtk.Picture()
        self._picture.set_can_shrink(True)
        self._picture.set_content_fit(Gtk.ContentFit.CONTAIN)
        self._picture.set_size_request(-1, 240)
        preview_group.add(self._picture)
        content.append(preview_group)
        desktop = Adw.PreferencesGroup(title="Selected Workspace")
        self._workspace = Gtk.DropDown(model=Gtk.StringList.new(["Select a workspace..."]))
        self._workspace.connect("notify::selected", self._callback("_select_target"))
        desktop.add(self._workspace)
        self._desktop_state = Gtk.Label(use_markup=False, wrap=True, xalign=0, selectable=True)
        desktop.add(self._desktop_state)
        self._desktop_apply = Gtk.Button(label="Apply to selected workspace")
        self._desktop_apply.connect("clicked", self._callback("_apply", "desktop"))
        desktop.add(self._desktop_apply)
        content.append(desktop)
        lockscreen = Adw.PreferencesGroup(title="Lockscreen: This Computer")
        self._lockscreen_state = Gtk.Label(use_markup=False, wrap=True, xalign=0, selectable=True)
        lockscreen.add(self._lockscreen_state)
        self._lockscreen_apply = Gtk.Button(label="Apply lockscreen for this computer")
        self._lockscreen_apply.connect("clicked", self._callback("_apply", "lockscreen"))
        lockscreen.add(self._lockscreen_apply)
        self._blur_switch = Adw.SwitchRow(title="Blur lockscreen background", use_markup=False)
        self._blur_switch.connect("notify::active", self._callback("_update_controls"))
        lockscreen.add(self._blur_switch)
        self._blur_state = Gtk.Label(use_markup=False, wrap=True, xalign=0, selectable=True)
        lockscreen.add(self._blur_state)
        lockscreen.add(
            Gtk.Label(
                label="Off: zero passes. On: two passes, size seven, with coupled noise, "
                "brightness, "
                "contrast and vibrancy effects. Saves for the next normal wrapper-based lock only; "
                "does not alter a running lockscreen or verify rendered pixels.",
                use_markup=False,
                wrap=True,
                xalign=0,
            )
        )
        self._blur_apply = Gtk.Button(label="Apply blur for this computer")
        self._blur_apply.connect("clicked", self._callback("_apply", "blur"))
        lockscreen.add(self._blur_apply)
        content.append(lockscreen)
        self._update_controls()
        return toolbar

    def bind_lifecycle(self, window: Gtk.Window) -> None:
        window.connect("unrealize", self._callback("close"))
        window.connect("destroy", self._callback("close"))
        application = window.get_application()
        if application is not None:
            reference = weakref.ref(self)
            window_reference = weakref.ref(window)

            def removed(app, removed_window):
                if removed_window is window_reference():
                    page = reference()
                    if page is not None:
                        page.close()
                    app.disconnect(handler)

            handler = application.connect("window-removed", removed)

    def ensure_loaded(self) -> None:
        self.refresh()

    def refresh(self) -> None:
        if self._closed or self._apply_operation is not None:
            return
        self._snapshot = None
        self._blur_snapshot = None
        self._blur_note = "Reading blur preference. Expected at next normal lock: unknown."
        self._target = None
        self._image = None
        self._stale = True
        self._observation.set_label("No current background observation. Refresh in progress.")
        self._clear_preview()
        self._render_catalog()
        self._status.set_label("Reading installed wallpaper helper...")
        self._queue_read("observe", None)

    def _clear_preview(self) -> None:
        self._preview_image = None
        self._picture.set_paintable(None)

    def _render_catalog(self) -> None:
        for row in self._rows:
            self._library.remove(row)
        self._rows = []
        snapshot = self._snapshot
        # DropDown keeps a valid selection. A real placeholder never names a helper target.
        choices = ["Select a workspace..."]
        if snapshot is not None:
            choices.extend(
                f"{target.key} | {target.name or target.id or 'configured workspace'}"
                for target in snapshot.workspaces
            )
        self._workspace.set_model(Gtk.StringList.new(choices))
        self._workspace.set_selected(0)
        if snapshot is not None:
            for image in snapshot.images:
                # Adw defaults to markup: disable it before assigning any helper text.
                row = Adw.ActionRow(use_markup=False)
                row.set_title(image.label)
                row.set_subtitle(image.path)
                row.set_subtitle_lines(0)
                row.add_prefix(Gtk.Image.new_from_icon_name("image-x-generic-symbolic"))
                row.set_activatable(True)
                row.connect("activated", self._callback("_select_image", snapshot, image))
                self._library.add(row)
                self._rows.append(row)
        self._update_controls()

    def _select_target(self) -> None:
        snapshot = self._snapshot
        index = self._workspace.get_selected()
        self._target = (
            snapshot.workspaces[index - 1]
            if snapshot is not None and 0 < index <= len(snapshot.workspaces)
            else None
        )
        self._update_controls()

    def _select_image(self, snapshot, image) -> None:
        if (
            self._closed
            or self._apply_operation is not None
            or self._snapshot is not snapshot
            or image not in snapshot.images
        ):
            return
        self._image = image
        self._clear_preview()
        self._status.set_label("Preparing bounded preview...")
        self._queue_read("preview", image)

    def _queue_read(self, kind, image) -> None:
        self._generation += 1
        self._pending = (kind, image)
        self._cancel_event.set()
        self._start_read()
        self._update_controls()

    def _start_read(self) -> None:
        if self._closed or self._read is not None or self._pending is None:
            return
        kind, image = self._pending
        self._pending = None
        token = object()
        self._read = token
        generation = self._generation
        cancel = threading.Event()
        self._cancel_event = cancel
        reference = weakref.ref(self)

        def complete(result, error):
            page = reference()
            if page is None or page._read is not token:
                return False
            page._read = None
            if page._closed:
                return False
            try:
                if generation == page._generation:
                    if kind == "observe" and error is not None:
                        page._blur_note = (
                            f"Blur read error: {error}. Expected at next normal lock: unknown."
                        )
                    if kind == "observe" and error is None:
                        result, error, blur, blur_error = result
                        if blur_error is not None:
                            page._blur_note = (
                                f"Blur read error: {blur_error}. "
                                "Expected at next normal lock: unknown."
                            )
                        elif blur is None:
                            page._blur_note = (
                                "Blur unavailable: update the installed helper. "
                                "Expected at next normal lock: unknown."
                            )
                        elif type(blur) is backgrounds.BackgroundBlurSnapshot:
                            page._blur_snapshot = blur
                            page._stale = False
                            page._blur_switch.set_active(blur.saved == "on")
                        else:
                            page._blur_note = (
                                "Invalid blur observation. Expected at next normal lock: unknown."
                            )
                    if error is not None:
                        page._status.set_label(
                            f"Backgrounds read error: {error}. Refresh to retry."
                        )
                    elif kind == "observe" and type(result) is backgrounds.BackgroundSnapshot:
                        page._snapshot = result
                        page._stale = False
                        page._render_catalog()
                        notes = [
                            "Last read only, not live state. Refresh after Apply.",
                            f"Config: {result.config_status}; local override: "
                            f"{result.local_override_status}; cache: {result.cache_link_status}.",
                            f"Runtime: {result.runtime} (unknown unless observed).",
                            f"Saved desktop default: {result.desktop_default or 'none reported'}.",
                            "Library roots: " + (", ".join(result.directories) or "none reported"),
                            "Library truncated." if result.catalog_truncated else "",
                            "No library images reported." if not result.images else "",
                            *result.desktop_blockers,
                            *result.lockscreen_blockers,
                            *result.warnings,
                        ]
                        page._observation.set_label("\n".join(note for note in notes if note))
                        page._status.set_label("Read complete. Select an image and workspace.")
                    elif kind == "preview" and result is not None:
                        preview, texture = result
                        if preview.image != page._image or preview.image != image:
                            raise ValueError("Preview image identity changed")
                        page._picture.set_paintable(texture)
                        page._preview_image = image
                        page._status.set_label("Preview ready. Staged image is not applied.")
                    else:
                        raise ValueError("Unexpected background observation")
            except Exception as failure:
                page._clear_preview()
                page._status.set_label(f"Backgrounds read error: {failure}. Refresh to retry.")
            finally:
                page._start_read()
                page._update_controls()
            return False

        def work():
            result = None
            error = None
            try:
                if kind == "observe":
                    observation = blur = None
                    image_error = blur_error = None
                    try:
                        observation = backgrounds.observe(cancel_event=cancel)
                        if type(observation) is not backgrounds.BackgroundSnapshot:
                            raise ValueError("Unexpected background observation")
                    except Exception as failure:
                        image_error = str(failure)
                    try:
                        blur = backgrounds.observe_blur(cancel_event=cancel)
                        if (
                            blur is not None
                            and type(blur) is not backgrounds.BackgroundBlurSnapshot
                        ):
                            raise ValueError("Unexpected blur observation")
                    except Exception as failure:
                        blur_error = str(failure)
                    result = (observation, image_error, blur, blur_error)
                elif image is not None:
                    preview = backgrounds.preview(image, cancel_event=cancel)
                    if (
                        type(preview) is not backgrounds.BackgroundPreview
                        or preview.image != image
                        or not 0 < preview.width <= 960
                        or not 0 < preview.height <= 540
                        or len(preview.png) > backgrounds.PNG_LIMIT
                    ):
                        raise ValueError("Invalid bounded preview")
                    texture = Gdk.Texture.new_from_bytes(GLib.Bytes.new(preview.png))
                    if (texture.get_width(), texture.get_height()) != (
                        preview.width,
                        preview.height,
                    ):
                        raise ValueError("Preview dimensions changed")
                    result = (preview, texture)
            except Exception as failure:
                error = str(failure)
            GLib.idle_add(complete, result, error)

        try:
            threading.Thread(target=work, daemon=False).start()
        except Exception as failure:
            complete(None, str(failure))

    def _allowed(self, action: str) -> bool:
        if action == "blur":
            blur = self._blur_snapshot
            return (
                not self._closed
                and not self._stale
                and self._read is None
                and self._pending is None
                and self._apply_operation is None
                and blur is not None
                and not blur.blockers
                and blur.integration_status == "ready"
                and blur.next_lock is not None
            )
        snapshot = self._snapshot
        ready = (
            not self._closed
            and not self._stale
            and self._read is None
            and self._pending is None
            and self._apply_operation is None
            and snapshot is not None
            and self._image is not None
            and self._preview_image == self._image
        )
        if not ready or snapshot is None or self._image not in snapshot.images:
            return False
        if action == "desktop":
            return (
                "desktop-key-apply" in snapshot.capabilities
                and not snapshot.desktop_blockers
                and self._target is not None
                and any(target is self._target for target in snapshot.workspaces)
                and self._target.writable
            )
        return (
            "local-lockscreen-apply" in snapshot.capabilities and not snapshot.lockscreen_blockers
        )

    def _update_controls(self) -> None:
        busy = self._closed or self._apply_operation is not None
        self._refresh_button.set_sensitive(not busy)
        self._workspace.set_sensitive(not busy and self._snapshot is not None)
        for row in self._rows:
            row.set_sensitive(not busy)
        self._desktop_apply.set_sensitive(self._allowed("desktop"))
        self._lockscreen_apply.set_sensitive(self._allowed("lockscreen"))
        self._blur_apply.set_sensitive(self._allowed("blur"))
        self._blur_switch.set_sensitive(not busy and self._blur_snapshot is not None)
        blur = self._blur_snapshot
        saved_blur = "unknown"
        if blur is not None:
            saved_blur = blur.saved or (
                "none (default Off)" if blur.preference_status == "absent" else "unknown"
            )
        self._blur_state.set_label(
            (
                f"Saved: {saved_blur}\n"
                f"Expected at next normal lock: {blur.next_lock or 'unknown'}\n"
                f"Integration: {blur.integration_status}.\n"
                + "\n".join((*blur.blockers, *blur.warnings))
                if blur
                else self._blur_note
            )
            + f"\nStaged (not saved): {'On' if self._blur_switch.get_active() else 'Off'}."
            + ("\nObservation consumed. Refresh required." if self._stale else "")
        )
        self._staged.set_label(
            f"Staged (not applied): {self._image.path}" if self._image else "No image staged."
        )
        target = self._target
        self._desktop_state.set_label(
            f"Helper key: {target.key}\nSaved: {target.saved_path or 'not configured'}\n"
            f"Effective: {target.effective_path or 'unknown'}\n"
            f"Visible on: {', '.join(target.visible_on) or 'not observed'}\n"
            f"{target.reason or 'Writable workspace'}"
            if target
            else "Select a workspace explicitly. No workspace is selected by default."
        )
        snapshot = self._snapshot
        self._lockscreen_state.set_label(
            f"This computer's saved local choice: {snapshot.lockscreen_local_value or 'none'}\n"
            f"Effective: {snapshot.lockscreen_effective_path or 'unknown'}\n"
            f"Origin: {snapshot.lockscreen_origin}. Apply changes only this computer's override, "
            "not the shared default or host map."
            if snapshot
            else "This computer: saved and effective lockscreen unknown."
        )

    def _apply(self, action: str) -> None:
        if not self._allowed(action):
            return
        snapshot, image, target = self._snapshot, self._image, self._target
        blur_snapshot = self._blur_snapshot
        blur_value = "on" if self._blur_switch.get_active() else "off"
        if action != "blur" and (snapshot is None or image is None):
            return
        try:
            admitted = self._begin_apply()
        except Exception as failure:
            self._status.set_label(f"Apply did not begin; no change delegated: {failure}")
            return
        if not admitted:
            self._status.set_label("Apply refused: another writer or monitor preview is active.")
            return
        token = object()
        self._apply_operation = token
        self._stale = True
        reference = weakref.ref(self)
        finish = self._finish_apply
        terminal = False

        def complete(result, error):
            nonlocal terminal
            if terminal:
                return False
            # Retire before authority or widget callbacks, including reentrant callbacks.
            terminal = True
            page = reference()
            if page is not None and page._apply_operation is not token:
                return False
            if page is not None and page._apply_operation is token:
                page._apply_operation = None
            try:
                finish()
            except Exception:
                logger.exception("Could not restore editor sensitivity after background Apply")
            if page is not None and not page._closed:
                try:
                    if error is not None:
                        message = error
                    elif action == "blur" and type(result) is backgrounds.BackgroundBlurResult:
                        verified = backgrounds._blur_result(
                            backgrounds._canonical(asdict(result)).encode(),
                            0 if result.outcome == "saved-only" else 1,
                            blur_value,
                        )
                        message = (
                            f"{verified.outcome}: {verified.message}\n"
                            f"Persistence: {verified.persistence}; runtime: {verified.runtime}.\n"
                            f"May have written: {verified.may_have_written}; "
                            "may have applied: False. Saved preference is for the next normal "
                            "wrapper-based lock, not a currently rendered lockscreen."
                        )
                    elif (
                        type(result) is backgrounds.BackgroundApplyResult
                        and result.protocol == backgrounds.PROTOCOL
                        and result.version == 1
                        and result.kind == "apply-result"
                        and result.action == action
                        and result.target_key
                        == (target.key if target is not None and action == "desktop" else None)
                    ):
                        monitors = ", ".join(f"{m.name}: {m.status}" for m in result.monitors)
                        message = (
                            f"{result.outcome}: {result.message}\n"
                            f"Persistence: {result.persistence}; runtime: {result.runtime}; "
                            f"cache: {result.cache}.\nMonitors: {monitors or 'none reported'}.\n"
                            f"May have written: {result.may_have_written}; "
                            f"may have applied: {result.may_have_applied}. "
                            "Acknowledgment is not displayed-pixel verification."
                        )
                    else:
                        message = "Unknown Apply outcome. Changes may have occurred."
                    page._status.set_label(message + "\nRefresh before another Apply.")
                except Exception:
                    logger.exception("Could not display background Apply outcome")
                    try:
                        page._status.set_label(
                            "Unknown Apply outcome. Changes may have occurred.\n"
                            "Refresh before another Apply."
                        )
                    except Exception:
                        logger.exception("Could not display unknown background Apply outcome")
                try:
                    page._update_controls()
                except Exception:
                    logger.exception("Could not update background controls after Apply")
            return False

        def work():
            result = None
            error = None
            try:
                if action == "blur" and blur_snapshot is not None:
                    result = backgrounds.apply_blur(blur_snapshot, blur_value)
                elif snapshot is None or image is None:
                    raise ValueError("Missing image observation")
                elif action == "desktop" and target is not None:
                    result = backgrounds.apply_desktop(snapshot, target, image)
                else:
                    result = backgrounds.apply_lockscreen(snapshot, image)
            except backgrounds.BackgroundsError as failure:
                error = f"Apply refused before delegation: {failure}"
            except BaseException as failure:
                error = f"Unknown Apply outcome; changes may have occurred: {failure}"
            GLib.idle_add(complete, result, error)

        try:
            self._update_controls()
            self._status.set_label("Applying through the installed helper. Wait for its outcome.")
            threading.Thread(target=work, daemon=False).start()
        except Exception as failure:
            complete(None, f"Apply did not start; no change delegated: {failure}")

    def close(self, *_args) -> None:
        self._closed = True
        self._generation += 1
        self._pending = None
        self._cancel_event.set()
        # The uncancellable Apply worker retains only the root's finish authority.
        self._update_controls()
