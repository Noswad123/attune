"""Opt-in Broadway widgets. No helper, original images or mutators are invoked."""

import gc
import os
import struct
import weakref
import zlib
from dataclasses import replace
from typing import cast
from unittest.mock import Mock
from uuid import uuid4

import pytest
from gi.repository import Adw, Gdk, Gio, GLib, Gtk

from hyprmod.core import backgrounds as b
from hyprmod.pages.backgrounds import BackgroundsPage

pytestmark = pytest.mark.skipif(
    os.environ.get("ATTUNE_GUI_SMOKE") != "1" or os.environ.get("GDK_BACKEND") != "broadway",
    reason="opt-in isolated Broadway widgets",
)

IMAGE = b.BackgroundImage("/library/<b>same</b>.png", "<b>same</b>.png & text", 12, 1, 2, "one")
SECOND = replace(IMAGE, path="/other/same.png", raw="two")
THIRD = replace(IMAGE, path="/third/same.png", raw="three")
TARGET = b.BackgroundTarget(
    "coding",
    1,
    "<b>Code</b> & text",
    True,
    "~/old.png",
    "/library/old.png",
    ("DP-1",),
    True,
    None,
    "target",
)
SNAPSHOT = b.BackgroundSnapshot(
    raw="snapshot",
    helper_path="/configured/helper",
    helper_identity="helper",
    environment_identity="env",
    config_root="/config",
    cache_root="/cache",
    capabilities=("snapshot", "desktop-key-apply", "local-lockscreen-apply"),
    config_status="valid",
    local_override_status="absent",
    cache_link_status="absent",
    desktop_default="~/default.png",
    directories=("/library", "/other"),
    images=(IMAGE, SECOND, THIRD),
    workspaces=(TARGET,),
    catalog_truncated=False,
    runtime="observed",
    lockscreen_local_value=None,
    lockscreen_effective_path="/library/shared.png",
    lockscreen_origin="host-map",
    desktop_blockers=(),
    lockscreen_blockers=(),
    warnings=("R&D <literal>",),
)
BLUR = b.BackgroundBlurSnapshot(
    "blur",
    "/configured/helper",
    "helper",
    "env",
    "/config",
    "/cache",
    "absent",
    None,
    "off",
    "default",
    "ready",
    (),
    (),
)
BLUR_RESULT = b.BackgroundBlurResult(
    b.PROTOCOL,
    1,
    "lockscreen-blur-result",
    "lockscreen-blur",
    "on",
    "saved-only",
    "saved",
    "not-attempted",
    True,
    False,
    None,
    "Saved for the next normal lock.",
)


def png_chunk(kind, payload):
    data = kind + payload
    return struct.pack(">I", len(payload)) + data + struct.pack(">I", zlib.crc32(data))


PNG = (
    b"\x89PNG\r\n\x1a\n"
    + png_chunk(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 6, 0, 0, 0))
    + png_chunk(b"IDAT", zlib.compress(b"\x00\xff\x00\x00\xff"))
    + png_chunk(b"IEND", b"")
)
RESULT = b.BackgroundApplyResult(
    b.PROTOCOL,
    1,
    "apply-result",
    "desktop",
    TARGET.key,
    "complete",
    "saved",
    "acknowledged",
    "not-applicable",
    (b.BackgroundMonitorStatus("DP-1", "acknowledged"),),
    True,
    True,
    None,
    "Helper acknowledged, not pixel verification.",
)


@pytest.fixture
def built(monkeypatch):
    Adw.init()
    observe = Mock(return_value=SNAPSHOT)
    monkeypatch.setattr(b, "observe_blur", Mock(return_value=BLUR))
    monkeypatch.setattr(b, "apply_blur", Mock(return_value=BLUR_RESULT))
    preview = Mock(side_effect=lambda image, **_: b.BackgroundPreview(image, PNG, 1, 1, 20, 20))
    desktop = Mock(return_value=RESULT)
    lockscreen = Mock(
        return_value=replace(
            RESULT,
            action="lockscreen",
            target_key=None,
            runtime="not-attempted",
            cache="updated",
            monitors=(),
            may_have_applied=False,
        )
    )
    for name, operation in (
        ("observe", observe),
        ("preview", preview),
        ("apply_desktop", desktop),
        ("apply_lockscreen", lockscreen),
    ):
        monkeypatch.setattr(b, name, operation)
    workers, completions = [], []

    def thread(*, target, daemon):
        assert daemon is False
        return Mock(start=lambda: workers.append(target))

    def idle(callback, *args):
        completions.append(lambda: callback(*args))
        return len(completions)

    monkeypatch.setattr("hyprmod.pages.backgrounds.threading.Thread", thread)
    monkeypatch.setattr(GLib, "idle_add", idle)
    begin, finish = Mock(return_value=True), Mock()
    page = BackgroundsPage(begin_apply=begin, finish_apply=finish)
    view = page.build(Adw.HeaderBar())
    yield page, view, observe, preview, desktop, lockscreen, workers, completions, begin, finish
    page.close()


def finish_read(built):
    built[6].pop(0)()
    built[7].pop(0)()


def load(built):
    built[0].ensure_loaded()
    finish_read(built)


def admit(built):
    load(built)
    page = built[0]
    page._workspace.set_selected(1)
    page._rows[0].emit("activated")
    finish_read(built)


def widgets(widget):
    yield widget
    child = widget.get_first_child()
    while child is not None:
        yield from widgets(child)
        child = child.get_next_sibling()


class TestBackgroundsPage:
    def test_blur_build_refresh_programmatic_and_stage_never_write(self, built):
        page = built[0]
        assert not page._blur_switch.get_active()
        cast(Mock, b.observe_blur).assert_not_called()
        page._blur_switch.set_active(True)
        page._blur_switch.set_active(False)
        load(built)
        assert page._blur_snapshot is BLUR
        assert not page._blur_switch.get_active()
        assert "Saved: none (default Off)" in page._blur_state.get_text()
        assert "Expected at next normal lock: off" in page._blur_state.get_text()
        page._blur_switch.set_active(True)
        assert "Staged (not saved): On" in page._blur_state.get_text()
        assert not built[6]
        cast(Mock, b.apply_blur).assert_not_called()
        built[4].assert_not_called()
        built[5].assert_not_called()
        built[8].assert_not_called()

    def test_refresh_adopts_saved_on_without_writing(self, built):
        cast(Mock, b.observe_blur).return_value = replace(
            BLUR, saved="on", next_lock="on", origin="local"
        )
        load(built)
        assert built[0]._blur_switch.get_active()
        assert "Saved: on" in built[0]._blur_state.get_text()
        cast(Mock, b.apply_blur).assert_not_called()

    @pytest.mark.parametrize("blur_error", [False, True])
    def test_blur_unavailable_or_error_preserves_working_images(self, built, blur_error):
        if blur_error:
            cast(Mock, b.observe_blur).side_effect = b.BackgroundsError(
                "invalid-protocol", "Malformed blur"
            )
        else:
            cast(Mock, b.observe_blur).return_value = None
        admit(built)
        page = built[0]
        assert page._desktop_apply.get_sensitive()
        assert not page._blur_apply.get_sensitive()
        assert "Expected at next normal lock: unknown" in page._blur_state.get_text()
        assert ("Malformed blur" if blur_error else "update") in page._blur_state.get_text()

    def test_image_error_does_not_block_blur_and_no_image_apply(self, built):
        built[2].side_effect = b.BackgroundsError("invalid-protocol", "Images unavailable")
        load(built)
        page = built[0]
        assert page._snapshot is None and page._image is None
        assert page._blur_apply.get_sensitive()
        page._blur_switch.set_active(True)
        page._blur_apply.emit("clicked")
        finish_read(built)
        cast(Mock, b.apply_blur).assert_called_once_with(BLUR, "on")
        built[4].assert_not_called()
        built[5].assert_not_called()
        built[9].assert_called_once_with()
        assert "next normal wrapper-based lock" in page._status.get_text()
        assert not page._blur_apply.get_sensitive()

    @pytest.mark.parametrize("state", ["missing", "unsupported", "unsafe", "unreadable"])
    def test_integration_status_is_visible_and_does_not_block_images(self, built, state):
        cast(Mock, b.observe_blur).return_value = replace(
            BLUR, integration_status=state, next_lock=None, blockers=("integration-" + state,)
        )
        admit(built)
        page = built[0]
        assert f"Integration: {state}" in page._blur_state.get_text()
        assert "Expected at next normal lock: unknown" in page._blur_state.get_text()
        assert not page._blur_apply.get_sensitive()
        assert page._desktop_apply.get_sensitive()

    def test_invalid_preference_label_does_not_claim_saved_default_off(self, built):
        cast(Mock, b.observe_blur).return_value = replace(
            BLUR,
            preference_status="invalid",
            next_lock=None,
            origin="unknown",
            blockers=("preference-invalid",),
        )
        load(built)
        assert "Saved: unknown" in built[0]._blur_state.get_text()
        assert "Expected at next normal lock: unknown" in built[0]._blur_state.get_text()
        assert not built[0]._blur_apply.get_sensitive()

    def test_image_selection_and_apply_do_not_consume_blur_staging(self, built):
        load(built)
        page = built[0]
        page._blur_switch.set_active(True)
        page._rows[0].emit("activated")
        finish_read(built)
        assert page._blur_switch.get_active()
        assert page._blur_apply.get_sensitive()
        page._lockscreen_apply.emit("clicked")
        finish_read(built)
        assert page._blur_switch.get_active()
        assert not page._blur_apply.get_sensitive()
        cast(Mock, b.apply_blur).assert_not_called()

    @pytest.mark.parametrize("close", [False, True])
    def test_blur_apply_captures_staged_value_and_holds_one_operation(self, built, close):
        admit(built)
        page = built[0]
        page._blur_switch.set_active(True)
        page._blur_apply.emit("clicked")
        cancel = page._cancel_event
        page._blur_switch.set_active(False)
        page._blur_snapshot = replace(BLUR, saved="off")
        page._blur_apply.emit("clicked")
        page._desktop_apply.emit("clicked")
        page.refresh()
        assert not cancel.is_set()
        assert len(built[6]) == 1
        assert not page._blur_apply.get_sensitive()
        if close:
            page.close()
        finish_read(built)
        cast(Mock, b.apply_blur).assert_called_once_with(BLUR, "on")
        built[4].assert_not_called()
        built[9].assert_called_once_with()
        assert page._apply_operation is None
        assert not page._blur_apply.get_sensitive()

    @pytest.mark.parametrize(
        "change",
        [
            {"version": True},
            {"value": "off"},
            {"may_have_written": 1},
            {"may_have_applied": True},
            {"persistence": "unknown"},
            {"outcome": "complete"},
        ],
    )
    def test_blur_completion_validates_full_result(self, built, change):
        load(built)
        page = built[0]
        cast(Mock, b.apply_blur).return_value = replace(BLUR_RESULT, **change)
        page._blur_switch.set_active(True)
        page._blur_apply.emit("clicked")
        finish_read(built)
        assert "Unknown Apply outcome" in page._status.get_text()
        assert not page._blur_apply.get_sensitive()
        built[9].assert_called_once_with()

    @pytest.mark.parametrize("fault", ["widget", "finish", "exception"])
    def test_blur_completion_fault_and_duplicate_retire_once(self, built, monkeypatch, fault):
        load(built)
        page = built[0]
        page._blur_switch.set_active(True)
        if fault == "exception":
            cast(Mock, b.apply_blur).side_effect = RuntimeError("lost result")
        elif fault == "finish":
            built[9].side_effect = RuntimeError("finish notification")
        page._blur_apply.emit("clicked")
        built[6].pop()()
        completion = built[7].pop()
        with monkeypatch.context() as scoped:
            if fault == "widget":
                scoped.setattr(page._status, "set_label", Mock(side_effect=RuntimeError("widget")))
            completion()
            new_owner = object()
            page._apply_operation = new_owner
            completion()
            assert page._apply_operation is new_owner
        page._apply_operation = None
        built[9].assert_called_once_with()

    def test_build_refresh_and_selection_are_read_only(self, built):
        page, view, observe, preview, desktop, lockscreen, workers, _, begin, _ = built
        assert isinstance(view, Adw.ToolbarView)
        observe.assert_not_called()
        assert not workers
        load(built)
        assert page._target is None
        assert page._workspace.get_selected() == 0
        assert page._snapshot is SNAPSHOT
        assert "R&D <literal>" in page._observation.get_text()
        assert "host-map" in page._lockscreen_state.get_text()
        page._workspace.set_selected(1)
        assert page._target is TARGET
        assert "~/old.png" in page._desktop_state.get_text()
        page._rows[0].emit("activated")
        assert not page._desktop_apply.get_sensitive()
        finish_read(built)
        texture = page._picture.get_paintable()
        if not isinstance(texture, Gdk.Texture):
            raise AssertionError("Bounded PNG did not produce a texture")
        assert texture.get_width() == 1
        assert page._preview_image is IMAGE
        preview.assert_called_once_with(IMAGE, cancel_event=page._cancel_event)
        desktop.assert_not_called()
        lockscreen.assert_not_called()
        begin.assert_not_called()
        assert len([w for w in widgets(view) if isinstance(w, Gtk.Picture)]) == 1
        assert (
            len(
                [
                    w
                    for w in widgets(view)
                    if isinstance(w, Gtk.Button) and (w.get_label() or "").startswith("Apply")
                ]
            )
            == 3
        )

    def test_workspace_placeholder_blocks_apply_and_refresh_resets_selection(self, built):
        load(built)
        page = built[0]
        page._rows[0].emit("activated")
        finish_read(built)
        assert page._target is None
        assert not page._desktop_apply.get_sensitive()
        assert page._lockscreen_apply.get_sensitive()
        page._workspace.set_selected(1)
        assert page._target is TARGET
        assert page._desktop_apply.get_sensitive()
        page._workspace.set_selected(0)
        assert page._target is None
        assert not page._desktop_apply.get_sensitive()
        page._workspace.set_selected(1)
        load(built)
        assert page._workspace.get_selected() == 0
        assert page._target is None
        built[4].assert_not_called()
        built[5].assert_not_called()

    def test_untrusted_text_is_literal_in_actual_labels(self, built):
        load(built)
        page = built[0]
        row = page._rows[0]
        assert not row.get_use_markup()
        assert row.get_title() == IMAGE.label
        assert row.get_subtitle() == IMAGE.path
        labels = [w for w in widgets(row) if isinstance(w, Gtk.Label)]
        assert any(w.get_text() == IMAGE.label for w in labels)
        assert any(w.get_text() == IMAGE.path for w in labels)

    @pytest.mark.parametrize("reason", ["helper-unavailable", "helper-unsupported", "timeout"])
    def test_read_error_page_local_and_refresh_recovers(self, built, reason):
        page, _, observe, *_ = built
        observe.side_effect = b.BackgroundsError(reason, "R&D <missing>")
        load(built)
        assert "R&D <missing>" in page._status.get_text()
        assert page._snapshot is None
        assert not page._desktop_apply.get_sensitive()
        observe.side_effect = None
        load(built)
        assert page._snapshot is SNAPSHOT

    def test_truncated_invalid_missing_and_unknown_states(self, built):
        built[2].return_value = replace(
            SNAPSHOT,
            config_status="invalid",
            local_override_status="unreadable",
            cache_link_status="unsafe",
            catalog_truncated=True,
            runtime="unavailable",
            images=(),
            workspaces=(),
            directories=(),
            desktop_blockers=("invalid config",),
            lockscreen_blockers=("unsafe cache",),
        )
        load(built)
        text = built[0]._observation.get_text()
        for expected in (
            "invalid",
            "unreadable",
            "unsafe",
            "truncated",
            "unavailable",
            "none reported",
            "No library images",
            "invalid config",
            "unsafe cache",
        ):
            assert expected in text
        assert not built[0]._lockscreen_apply.get_sensitive()

    def test_rapid_selection_cancels_and_waits_then_only_latest_preview(self, built):
        load(built)
        page = built[0]
        page._rows[0].emit("activated")
        old_cancel = page._cancel_event
        page._rows[1].emit("activated")
        page._rows[2].emit("activated")
        assert old_cancel.is_set()
        assert len(built[6]) == 1
        built[3].side_effect = ValueError("stale preview error")
        finish_read(built)
        assert "stale preview error" not in page._status.get_text()
        assert len(built[6]) == 1
        built[3].side_effect = lambda image, **_: b.BackgroundPreview(image, PNG, 1, 1, 20, 20)
        finish_read(built)
        assert page._preview_image is THIRD
        assert [call.args[0] for call in built[3].call_args_list] == [IMAGE, THIRD]

    def test_stale_success_is_ignored_and_refresh_serialized(self, built):
        load(built)
        page = built[0]
        page._rows[0].emit("activated")
        page.refresh()
        assert len(built[6]) == 1
        finish_read(built)
        assert page._preview_image is None
        assert page._picture.get_paintable() is None
        assert len(built[6]) == 1
        finish_read(built)
        assert page._snapshot is SNAPSHOT

    def test_duplicate_read_completion_does_not_retire_next_worker(self, built):
        load(built)
        page = built[0]
        page._rows[0].emit("activated")
        page._rows[1].emit("activated")
        built[6].pop()()
        completion = built[7].pop()
        completion()
        token = page._read
        assert token is not None
        completion()
        assert page._read is token
        finish_read(built)
        assert page._preview_image is SECOND

    @pytest.mark.parametrize("failure", ["wrong-image", "bad-png", "oversize", "dimensions"])
    def test_preview_failure_never_admits_apply(self, built, failure):
        load(built)
        preview = b.BackgroundPreview(IMAGE, PNG, 1, 1, 20, 20)
        changes = {
            "wrong-image": {"image": SECOND},
            "bad-png": {"png": b"not png"},
            "oversize": {"width": 961},
            "dimensions": {"width": 2},
        }
        built[3].side_effect = None
        built[3].return_value = replace(preview, **changes[failure])
        page = built[0]
        page._workspace.set_selected(1)
        page._rows[0].emit("activated")
        finish_read(built)
        assert page._picture.get_paintable() is None
        assert not page._desktop_apply.get_sensitive()
        assert not page._lockscreen_apply.get_sensitive()

    @pytest.mark.parametrize("action", ["desktop", "lockscreen"])
    def test_only_explicit_apply_with_exact_snapshot_image_and_target(self, built, action):
        admit(built)
        page = built[0]
        getattr(page, f"_{action}_apply").emit("clicked")
        built[8].assert_called_once_with()
        assert not page._desktop_apply.get_sensitive()
        assert not page._lockscreen_apply.get_sensitive()
        page.refresh()
        page._rows[1].emit("activated")
        assert len(built[6]) == 1
        finish_read(built)
        if action == "desktop":
            built[4].assert_called_once_with(SNAPSHOT, TARGET, IMAGE)
            built[5].assert_not_called()
        else:
            built[5].assert_called_once_with(SNAPSHOT, IMAGE)
            built[4].assert_not_called()
        built[9].assert_called_once_with()
        assert "Refresh before another Apply" in page._status.get_text()
        assert not page._desktop_apply.get_sensitive()

    @pytest.mark.parametrize("action", ["desktop", "lockscreen"])
    @pytest.mark.parametrize("blocked", ["capability", "blocker"])
    def test_capabilities_and_blockers_are_action_specific(self, built, action, blocked):
        capability = "desktop-key-apply" if action == "desktop" else "local-lockscreen-apply"
        changes = (
            {"capabilities": tuple(c for c in SNAPSHOT.capabilities if c != capability)}
            if blocked == "capability"
            else {f"{action}_blockers": ("blocked",)}
        )
        built[2].return_value = replace(SNAPSHOT, **changes)
        admit(built)
        page = built[0]
        getattr(page, f"_{action}_apply").emit("clicked")
        assert not built[6]
        built[8].assert_not_called()

    @pytest.mark.parametrize("wrong", ["absent", "foreign", "unwritable"])
    def test_invalid_target_never_delegates(self, built, wrong):
        admit(built)
        page = built[0]
        page._target = {
            "absent": None,
            "foreign": replace(TARGET),
            "unwritable": replace(TARGET, writable=False, reason="reserved"),
        }[wrong]
        page._desktop_apply.emit("clicked")
        built[8].assert_not_called()
        assert not built[6]

    @pytest.mark.parametrize(
        "action,outcome,persistence,runtime,cache",
        [
            ("desktop", "complete", "saved", "acknowledged", "not-applicable"),
            ("desktop", "saved-only", "saved", "not-visible", "not-applicable"),
            ("desktop", "partial", "saved", "failed", "not-applicable"),
            ("lockscreen", "partial", "saved", "not-attempted", "failed"),
            ("desktop", "refused", "unchanged", "not-attempted", "not-applicable"),
            ("lockscreen", "uncertain", "unknown", "not-attempted", "unknown"),
        ],
    )
    def test_result_components_are_honest_and_require_refresh(
        self, built, action, outcome, persistence, runtime, cache
    ):
        admit(built)
        writer = built[4] if action == "desktop" else built[5]
        writer.return_value = replace(
            writer.return_value,
            outcome=outcome,
            persistence=persistence,
            runtime=runtime,
            cache=cache,
        )
        page = built[0]
        getattr(page, f"_{action}_apply").emit("clicked")
        finish_read(built)
        text = page._status.get_text()
        for value in (
            outcome,
            f"Persistence: {persistence}",
            f"runtime: {runtime}",
            f"cache: {cache}",
        ):
            assert value in text
        assert "displayed-pixel" in text
        assert not page._desktop_apply.get_sensitive()
        admit(built)
        assert page._desktop_apply.get_sensitive()

    def test_begin_refusal_has_no_finish_authority(self, built):
        admit(built)
        built[8].return_value = False
        built[0]._desktop_apply.emit("clicked")
        assert not built[6]
        built[9].assert_not_called()
        assert not built[0]._stale

    def test_begin_setup_exception_has_no_page_finish_authority(self, built):
        admit(built)
        built[8].side_effect = RuntimeError("editor sensitivity setup failed")
        built[0]._desktop_apply.emit("clicked")
        assert not built[6]
        built[4].assert_not_called()
        built[9].assert_not_called()
        assert built[0]._apply_operation is None
        assert not built[0]._stale
        assert "no change delegated" in built[0]._status.get_text()

    def test_read_worker_start_failure_is_local_and_refresh_recovers(self, built, monkeypatch):
        with monkeypatch.context() as scoped:
            scoped.setattr(
                "hyprmod.pages.backgrounds.threading.Thread",
                Mock(side_effect=RuntimeError("cannot start read")),
            )
            built[0].ensure_loaded()
        assert built[0]._read is None
        assert "cannot start read" in built[0]._status.get_text()
        built[8].assert_not_called()
        built[9].assert_not_called()
        load(built)
        assert built[0]._snapshot is SNAPSHOT

    def test_worker_start_failure_releases_once_without_uncertainty(self, built, monkeypatch):
        admit(built)
        monkeypatch.setattr(
            "hyprmod.pages.backgrounds.threading.Thread",
            Mock(side_effect=RuntimeError("cannot start")),
        )
        built[0]._desktop_apply.emit("clicked")
        built[9].assert_called_once_with()
        built[4].assert_not_called()
        assert "no change delegated" in built[0]._status.get_text()
        assert built[0]._apply_operation is None

    def test_ui_exception_and_duplicate_completion_cannot_release_new_owner(
        self, built, monkeypatch, caplog
    ):
        admit(built)
        page = built[0]
        page._desktop_apply.emit("clicked")
        built[6].pop()()
        completion = built[7].pop()
        monkeypatch.setattr(page._status, "set_label", Mock(side_effect=RuntimeError("widget")))
        completion()
        assert "Could not display background Apply outcome" in caplog.text
        built[9].assert_called_once_with()
        assert page._apply_operation is None
        completion()
        built[9].assert_called_once_with()

    def test_setup_widget_failure_finishes_before_delegation(self, built, monkeypatch, caplog):
        admit(built)
        page = built[0]
        with monkeypatch.context() as scoped:
            scoped.setattr(page, "_update_controls", Mock(side_effect=RuntimeError("setup")))
            page._apply("desktop")
        built[9].assert_called_once_with()
        built[4].assert_not_called()
        assert page._apply_operation is None
        assert page._stale
        assert "Could not update background controls after Apply" in caplog.text
        assert "no change delegated" in page._status.get_text()

    @pytest.mark.parametrize("known_refusal", [False, True])
    def test_apply_exceptions_release_owner_and_require_refresh(self, built, known_refusal):
        admit(built)
        built[4].side_effect = (
            b.BackgroundsError("stale-context", "helper changed")
            if known_refusal
            else RuntimeError("lost result")
        )
        page = built[0]
        page._desktop_apply.emit("clicked")
        finish_read(built)
        assert ("before delegation" if known_refusal else "changes may have occurred") in (
            page._status.get_text()
        )
        built[9].assert_called_once_with()
        assert not page._desktop_apply.get_sensitive()

    def test_wrong_result_context_is_unknown_not_success(self, built):
        admit(built)
        built[4].return_value = replace(RESULT, target_key="another-workspace")
        page = built[0]
        page._desktop_apply.emit("clicked")
        finish_read(built)
        assert "Unknown Apply outcome" in page._status.get_text()
        built[9].assert_called_once_with()

    def test_finish_callback_exception_still_retires_token(self, built, caplog):
        admit(built)
        page = built[0]
        built[9].side_effect = RuntimeError("finish notification")
        page._desktop_apply.emit("clicked")
        built[6].pop()()
        completion = built[7].pop()
        completion()
        assert "Could not restore editor sensitivity after background Apply" in caplog.text
        assert page._apply_operation is None
        completion()
        built[9].assert_called_once_with()

    def test_close_cancels_reads_and_ignores_late_completion(self, built):
        built[0].ensure_loaded()
        cancel = built[0]._cancel_event
        built[0].close()
        assert cancel.is_set()
        finish_read(built)
        assert built[0]._snapshot is None
        assert not built[6]

    def test_close_during_apply_does_not_cancel_mutator_and_still_finishes(self, built):
        admit(built)
        page = built[0]
        page._desktop_apply.emit("clicked")
        page.close()
        finish_read(built)
        built[4].assert_called_once_with(SNAPSHOT, TARGET, IMAGE)
        built[9].assert_called_once_with()
        assert page._apply_operation is None

    def test_native_callbacks_and_apply_worker_do_not_retain_closed_page(self, built):
        # The fixture retains its page, so exercise a second independently owned page.
        finish = Mock()
        page = BackgroundsPage(begin_apply=Mock(return_value=True), finish_apply=finish)
        view = page.build(Adw.HeaderBar())
        page._snapshot, page._image, page._preview_image = SNAPSHOT, IMAGE, IMAGE
        page._target, page._stale = TARGET, False
        page._desktop_apply.emit("clicked")
        reference = weakref.ref(page)
        page.close()
        del page
        gc.collect()
        assert reference() is None
        assert view is not None
        finish_read(built)
        finish.assert_called_once_with()

    def test_real_application_removal_closes_page_without_manual_native_signals(self, built):
        application = Adw.Application(
            application_id=f"io.github.jdawson.Attune.Backgrounds{uuid4().hex}",
            flags=Gio.ApplicationFlags.NON_UNIQUE,
        )
        application.register(None)
        window = Adw.ApplicationWindow(application=application)
        page = built[0]
        window.set_content(built[1])
        page.bind_lifecycle(window)
        try:
            page.ensure_loaded()
            application.remove_window(window)
            assert page._closed
            assert page._cancel_event.is_set()
            finish_read(built)
        finally:
            window.destroy()
            application.quit()
