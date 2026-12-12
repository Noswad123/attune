"""API v1 fixtures mirror the installed helper, without importing or invoking it."""

import dataclasses
import hashlib
import json
import os
import stat
import subprocess
import sys
import threading
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from hyprmod.core import backgrounds as b


def route(path: str, kind: str = "regular") -> dict:
    facts = []
    parts = [Path("/"), *reversed(Path(path).parents[:-1]), Path(path)]
    for index, part in enumerate(parts):
        leaf = index == len(parts) - 1
        selected_kind = kind if leaf else "directory"
        fact = {
            "path": str(part),
            "kind": selected_kind,
            "dev": 1,
            "ino": index + 1,
            "mode": (stat.S_IFREG | 0o600) if leaf else (stat.S_IFDIR | 0o700),
            "uid": 1000,
            "gid": 1000,
            "nlink": 1,
            "link_target": None,
        }
        if selected_kind != "directory":
            fact.update(size=12, mtime_ns=123, ctime_ns=456)
        if selected_kind == "absent":
            for key in set(fact) - {"path", "kind"}:
                fact[key] = None
        facts.append(fact)
    return {"lexical": path, "resolved": path, "facts": facts}


@pytest.fixture
def contract(tmp_path, monkeypatch):
    config, cache = tmp_path / "config", tmp_path / "cache"
    monkeypatch.setenv("XDG_CONFIG_HOME", str(config))
    monkeypatch.setenv("XDG_CACHE_HOME", str(cache))
    helper = config / "hypr/scripts/hypr-workspace-wallpaper"
    helper.parent.mkdir(parents=True)
    helper.write_text("#!/bin/sh\nexit 99\n")
    helper.chmod(0o700)
    image_path = str(tmp_path / "selected.png")
    image = {
        "path": image_path,
        "label": "selected.png",
        "proof": route(image_path),
        "size": 12,
        "mtime_ns": 123,
        "ctime_ns": 456,
    }
    target = {
        "key": "coding",
        "id": 1,
        "name": "coding",
        "configured": True,
        "saved_path": "~/old.png",
        "effective_path": str(tmp_path / "old.png"),
        "visible_on": ["DP-1"],
        "writable": True,
        "reason": None,
    }
    payload = {
        "protocol": b.PROTOCOL,
        "version": 1,
        "kind": "snapshot",
        "capabilities": ["snapshot", "desktop-key-apply", "local-lockscreen-apply"],
        "config_root": str(config),
        "cache_root": str(cache),
        "config": {
            "status": "valid",
            "sha256": "a" * 64,
            "proof": route(str(config / "hypr/workspace-wallpapers.json")),
        },
        "local_override": {
            "status": "absent",
            "sha256": None,
            "proof": route(str(config / "hypr/lockscreen-wallpaper.local"), "absent"),
        },
        "cache_link": {
            "status": "absent",
            "sha256": None,
            "proof": route(str(cache / "hypr/lockscreen-wallpaper"), "absent"),
        },
        "desktop_default": "~/old.png",
        "directories": [str(tmp_path)],
        "images": [image],
        "catalog_truncated": False,
        "workspaces": [target],
        "runtime": "observed",
        "lockscreen": {"local_value": None, "effective_path": None, "origin": "missing"},
        "desktop_blockers": [],
        "lockscreen_blockers": [],
        "warnings": ["Acknowledgement is not pixel verification."],
    }
    process = Mock(return_value=(0, json.dumps(payload).encode(), False))
    monkeypatch.setattr(b, "_process", process)
    return payload, process, helper


def result(action="desktop", **updates):
    value = {
        "protocol": b.PROTOCOL,
        "version": 1,
        "kind": "apply-result",
        "action": action,
        "target_key": "coding" if action == "desktop" else None,
        "outcome": "complete",
        "persistence": "saved",
        "runtime": "acknowledged" if action == "desktop" else "not-attempted",
        "cache": "not-applicable" if action == "desktop" else "updated",
        "monitors": ([{"name": "DP-1", "status": "acknowledged"}] if action == "desktop" else []),
        "may_have_written": True,
        "may_have_applied": action == "desktop",
        "error_code": None,
        "message": "Saved; acknowledgement is not pixels.",
    }
    value.update(updates)
    return value


@pytest.fixture
def blur_contract(contract):
    image_payload, process, helper = contract
    config = Path(image_payload["config_root"])
    payload = {
        "protocol": b.PROTOCOL,
        "version": 1,
        "kind": "lockscreen-blur-snapshot",
        "capabilities": ["local-lockscreen-blur-v1"],
        "config_root": str(config),
        "cache_root": image_payload["cache_root"],
        "preference": {
            "status": "absent",
            "sha256": None,
            "proof": route(str(config / "hypr/lockscreen-blur.local"), "absent"),
        },
        "saved": None,
        "next_lock": "off",
        "origin": "default",
        "integration": {
            "status": "ready",
            "wrapper": {
                "status": "valid",
                "sha256": "b" * 64,
                "proof": route(str(config / "hypr/scripts/hypr-lock")),
            },
            "config": {
                "status": "valid",
                "sha256": "c" * 64,
                "proof": route(str(config / "hypr/hyprlock.conf")),
            },
        },
        "blockers": [],
        "warnings": [],
    }
    process.return_value = (0, json.dumps(payload).encode(), False)
    return payload, process, helper


def blur_result(**updates):
    payload = {
        "protocol": b.PROTOCOL,
        "version": 1,
        "kind": "lockscreen-blur-result",
        "action": "lockscreen-blur",
        "value": "on",
        "outcome": "saved-only",
        "persistence": "saved",
        "runtime": "not-attempted",
        "may_have_written": True,
        "may_have_applied": False,
        "error_code": None,
        "message": "Saved for next normal lock.",
    }
    payload.update(updates)
    return payload


class TestBlur:
    def test_optional_read_is_canonical_immutable_and_independent(self, blur_contract, monkeypatch):
        payload, process, helper = blur_contract
        decoder = Mock(side_effect=AssertionError("Blur must not decode images"))
        monkeypatch.setattr(b, "preview", decoder)
        cancel = threading.Event()
        snapshot = b.observe_blur(cancel_event=cancel)
        assert snapshot is not None
        assert snapshot.raw == b._canonical(payload)
        assert snapshot.saved is None and snapshot.next_lock == "off"
        process.assert_called_once_with(
            [str(helper), "api-v1", "snapshot-lockscreen-blur"], timeout=15, cancel_event=cancel
        )
        with pytest.raises(dataclasses.FrozenInstanceError):
            setattr(snapshot, "saved", "on")
        decoder.assert_not_called()

    @pytest.mark.parametrize("saved", ["off", "on"])
    def test_saved_choice_requires_canonical_bytes_hash(self, blur_contract, saved):
        payload, process, _ = blur_contract
        payload.update(saved=saved, next_lock=saved, origin="local")
        payload["preference"].update(
            status="valid",
            sha256=hashlib.sha256((saved + "\n").encode()).hexdigest(),
            proof=route(str(Path(payload["config_root"]) / "hypr/lockscreen-blur.local")),
        )
        process.return_value = (0, json.dumps(payload).encode(), False)
        snapshot = b.observe_blur()
        assert snapshot is not None and snapshot.saved == saved
        payload["preference"]["sha256"] = hashlib.sha256(saved.encode()).hexdigest()
        process.return_value = (0, json.dumps(payload).encode(), False)
        with pytest.raises(b.BackgroundsError):
            b.observe_blur()

    @pytest.mark.parametrize(
        "field,value",
        [
            ("version", True),
            ("version", 2),
            ("kind", "snapshot"),
            ("capabilities", ["snapshot", "local-lockscreen-blur-v1"]),
            ("config_root", "relative"),
            ("cache_root", "/other"),
            ("saved", False),
            ("saved", "on"),
            ("next_lock", "on"),
            ("next_lock", None),
            ("origin", "local"),
            ("blockers", [1]),
            ("warnings", [True]),
            ("extra", "not allowed"),
        ],
    )
    def test_closed_snapshot_schema(self, blur_contract, field, value):
        payload, process, _ = blur_contract
        payload[field] = value
        process.return_value = (0, json.dumps(payload).encode(), False)
        with pytest.raises(b.BackgroundsError):
            b.observe_blur()

    @pytest.mark.parametrize(
        "change",
        [
            "wrong-path",
            "bool-fact",
            "bad-proof",
            "wrong-leaf",
            "missing-proof",
            "ready-invalid",
            "unknown-integration",
            "integration-extra",
            "invalid-preference",
        ],
    )
    def test_nested_state_proof_and_consistency(self, blur_contract, change):
        payload, process, _ = blur_contract
        wrapper = payload["integration"]["wrapper"]
        if change == "wrong-path":
            wrapper["proof"]["lexical"] = "/elsewhere"
        elif change == "bool-fact":
            wrapper["proof"]["facts"][-1]["ino"] = True
        elif change == "bad-proof":
            wrapper["proof"]["facts"][-1]["path"] = "/elsewhere"
        elif change == "wrong-leaf":
            wrapper["proof"] = route(wrapper["proof"]["lexical"], "absent")
        elif change == "missing-proof":
            wrapper["proof"] = None
        elif change == "ready-invalid":
            wrapper["status"] = "invalid"
        elif change == "unknown-integration":
            payload["integration"]["status"] = "acknowledged"
        elif change == "integration-extra":
            payload["integration"]["marker"] = True
        else:
            payload["preference"]["status"] = "invalid"
        process.return_value = (0, json.dumps(payload).encode(), False)
        with pytest.raises(b.BackgroundsError):
            b.observe_blur()

    @pytest.mark.parametrize("status", ["missing", "unsupported", "unsafe", "unreadable"])
    def test_unverified_integration_is_unknown_and_blocked(self, blur_contract, status):
        payload, process, _ = blur_contract
        payload["integration"]["status"] = status
        payload.update(next_lock=None, blockers=["integration-" + status])
        process.return_value = (0, json.dumps(payload).encode(), False)
        snapshot = b.observe_blur()
        assert snapshot is not None and snapshot.next_lock is None
        process.reset_mock()
        with pytest.raises(b.BackgroundsError):
            b.apply_blur(snapshot, "on")
        process.assert_not_called()

    def test_invalid_preference_is_observable_not_off_or_write_authority(self, blur_contract):
        payload, process, _ = blur_contract
        payload["preference"]["status"] = "invalid"
        payload.update(next_lock=None, origin="unknown", blockers=["preference-invalid"])
        process.return_value = (0, json.dumps(payload).encode(), False)
        snapshot = b.observe_blur()
        assert snapshot is not None
        assert snapshot.saved is None and snapshot.next_lock is None
        assert snapshot.preference_status == "invalid"
        process.reset_mock()
        with pytest.raises(b.BackgroundsError):
            b.apply_blur(snapshot, "off")
        process.assert_not_called()

    @pytest.mark.parametrize("changed", ["environment", "helper"])
    def test_context_change_during_observation_is_not_adopted(
        self, blur_contract, monkeypatch, changed
    ):
        payload, process, helper = blur_contract

        def observe(*args, **kwargs):
            if changed == "environment":
                monkeypatch.setenv("ATTUNE_BLUR_TEST", "changed")
            else:
                helper.write_text("changed helper")
            return 0, json.dumps(payload).encode(), False

        process.side_effect = observe
        with pytest.raises(b.BackgroundsError) as caught:
            b.observe_blur()
        assert caught.value.reason == "stale-context"

    def test_only_exact_old_helper_command_refusal_is_unsupported(self, blur_contract):
        _, process, _ = blur_contract
        old = result(
            target_key=None,
            outcome="refused",
            persistence="unchanged",
            runtime="not-attempted",
            monitors=[],
            may_have_written=False,
            may_have_applied=False,
            error_code="malformed-input",
            message="Invalid API command or JSON request.",
        )
        process.return_value = (2, json.dumps(old).encode(), False)
        assert b.observe_blur() is None
        for status in (2.0, True, 0, 1):
            process.return_value = (status, json.dumps(old).encode(), False)
            with pytest.raises(b.BackgroundsError):
                b.observe_blur()
        for change in ({"message": "Other error"}, {"version": True}, {"action": "lockscreen"}):
            process.return_value = (2, json.dumps({**old, **change}).encode(), False)
            with pytest.raises(b.BackgroundsError):
                b.observe_blur()

    @pytest.mark.parametrize(
        "response",
        [
            (2, b"usage", False),
            (0, b"{}", False),
            (1, b"{}", False),
            (0, b"{}", True),
            (True, b"{}", False),
            (-9, b"", False),
        ],
    )
    def test_malformed_or_transport_failure_is_not_unsupported(self, blur_contract, response):
        _, process, _ = blur_contract
        process.return_value = response
        with pytest.raises(b.BackgroundsError):
            b.observe_blur()

    def test_exact_cas_request_without_image_or_mutator_kwargs(self, blur_contract, monkeypatch):
        payload, process, helper = blur_contract
        snapshot = b.observe_blur()
        decoder = Mock(side_effect=AssertionError("No image dependency"))
        monkeypatch.setattr(b, "preview", decoder)
        process.reset_mock()
        process.return_value = (0, json.dumps(blur_result()).encode(), False)
        assert snapshot is not None
        result = b.apply_blur(snapshot, "on")
        assert result.outcome == "saved-only" and not result.may_have_applied
        args, kwargs = process.call_args
        assert args[0] == [str(helper), "api-v1", "apply-lockscreen-blur"]
        assert kwargs == {}
        assert json.loads(args[1]) == {
            "version": 1,
            "config_root": snapshot.config_root,
            "cache_root": snapshot.cache_root,
            "value": "on",
            "expected_preference": payload["preference"],
            "expected_integration": payload["integration"],
        }
        decoder.assert_not_called()

    @pytest.mark.parametrize(
        "change", ["snapshot", "raw", "environment", "helper", "value", "daemon"]
    )
    def test_forged_or_stale_authority_never_delegates(self, blur_contract, monkeypatch, change):
        _, process, helper = blur_contract
        snapshot = b.observe_blur()
        assert snapshot is not None
        process.reset_mock()
        value = "on"
        if change == "snapshot":
            snapshot = dataclasses.replace(snapshot, saved="on")
        elif change == "raw":
            snapshot = dataclasses.replace(snapshot, raw="{}")
        elif change == "environment":
            monkeypatch.setenv("ATTUNE_BLUR_TEST", "changed")
        elif change == "helper":
            helper.write_text("changed")
        elif change == "value":
            value = "true"
        else:
            monkeypatch.setattr(b.threading, "current_thread", Mock(return_value=Mock(daemon=True)))
        with pytest.raises(b.BackgroundsError):
            b.apply_blur(snapshot, value)
        process.assert_not_called()

    @pytest.mark.parametrize(
        "updates,status",
        [
            (
                {
                    "outcome": "refused",
                    "persistence": "unchanged",
                    "may_have_written": False,
                    "error_code": "stale-preference",
                },
                1,
            ),
            (
                {
                    "outcome": "uncertain",
                    "persistence": "unknown",
                    "error_code": "publication-uncertain",
                },
                1,
            ),
        ],
    )
    def test_strict_refusal_and_uncertainty(self, blur_contract, updates, status):
        _, process, _ = blur_contract
        snapshot = b.observe_blur()
        assert snapshot is not None
        response = blur_result(**updates)
        process.return_value = (status, json.dumps(response).encode(), False)
        assert dataclasses.asdict(b.apply_blur(snapshot, "on")) == response

    @pytest.mark.parametrize("saved", [None, "off", "on"])
    @pytest.mark.parametrize("value", ["off", "on"])
    def test_no_write_success_requires_original_valid_same_value(self, blur_contract, saved, value):
        payload, process, _ = blur_contract
        if saved is not None:
            payload.update(saved=saved, next_lock=saved, origin="local")
            payload["preference"].update(
                status="valid",
                sha256=hashlib.sha256((saved + "\n").encode()).hexdigest(),
                proof=route(str(Path(payload["config_root"]) / "hypr/lockscreen-blur.local")),
            )
        process.return_value = (0, json.dumps(payload).encode(), False)
        snapshot = b.observe_blur()
        assert snapshot is not None
        response = blur_result(value=value, may_have_written=False)
        process.reset_mock()
        process.return_value = (0, json.dumps(response).encode(), False)
        returned = b.apply_blur(snapshot, value)
        process.assert_called_once()
        if saved == value:
            assert dataclasses.asdict(returned) == response
        else:
            assert returned.outcome == "uncertain"
            assert returned.persistence == "unknown" and returned.may_have_written
            assert not returned.may_have_applied
            assert returned.error_code == "unverified-helper-result"

    @pytest.mark.parametrize(
        "updates,status",
        [
            ({"version": True}, 0),
            ({"version": 2}, 0),
            ({"kind": "apply-result"}, 0),
            ({"action": "lockscreen"}, 0),
            ({"value": "off"}, 0),
            ({"extra": 0}, 0),
            ({"may_have_written": 1}, 0),
            ({"may_have_applied": 0}, 0),
            ({"may_have_applied": True}, 0),
            ({"runtime": "acknowledged"}, 0),
            ({"outcome": "complete"}, 0),
            ({"outcome": "partial"}, 1),
            ({"persistence": "unknown"}, 0),
            ({"error_code": "error"}, 0),
            ({}, True),
            ({}, 1),
            ({}, 2),
            ({"outcome": "uncertain", "persistence": "saved", "error_code": "error"}, 1),
            (
                {
                    "outcome": "uncertain",
                    "persistence": "unknown",
                    "may_have_written": False,
                    "error_code": "error",
                },
                1,
            ),
        ],
    )
    def test_unexpected_delegated_result_is_uncertain(self, blur_contract, updates, status):
        _, process, _ = blur_contract
        snapshot = b.observe_blur()
        assert snapshot is not None
        process.return_value = (status, json.dumps(blur_result(**updates)).encode(), False)
        returned = b.apply_blur(snapshot, "on")
        assert returned.outcome == "uncertain" and returned.may_have_written
        assert not returned.may_have_applied and returned.persistence == "unknown"
        assert returned.error_code == "unverified-helper-result"

    @pytest.mark.parametrize(
        "reason", ["child-start-failed", "supervisor-start-failed", "invalid-protocol"]
    )
    def test_delegation_failure_semantics(self, blur_contract, reason):
        _, process, _ = blur_contract
        snapshot = b.observe_blur()
        assert snapshot is not None
        process.side_effect = b.BackgroundsError(reason, "synthetic")
        if reason == "invalid-protocol":
            assert b.apply_blur(snapshot, "on").outcome == "uncertain"
        else:
            with pytest.raises(b.BackgroundsError):
                b.apply_blur(snapshot, "on")

    @pytest.mark.parametrize("failure", ["overflow", "malformed", "transport", "unexpected-tuple"])
    def test_delegated_transport_faults_are_uncertain(self, blur_contract, failure):
        _, process, _ = blur_contract
        snapshot = b.observe_blur()
        assert snapshot is not None
        if failure == "overflow":
            process.return_value = (0, json.dumps(blur_result()).encode(), True)
        elif failure == "malformed":
            process.return_value = (0, b"{", False)
        elif failure == "transport":
            process.side_effect = RuntimeError("synthetic private transport")
        else:
            process.return_value = None
        result = b.apply_blur(snapshot, "on")
        assert result.outcome == "uncertain" and result.may_have_written
        assert not result.may_have_applied
        assert "private" not in result.message


class TestSnapshot:
    def test_readonly_installed_path_and_immutable_dtos(self, contract):
        payload, process, helper = contract
        snapshot = b.observe()
        process.assert_called_once_with(
            [str(helper), "api-v1", "snapshot"], timeout=15, cancel_event=None
        )
        assert snapshot.raw == json.dumps(payload)
        assert snapshot.images[0].path == payload["images"][0]["path"]
        assert snapshot.workspaces[0].saved_path == "~/old.png"
        assert snapshot.lockscreen_origin == "missing"
        assert not (Path(snapshot.cache_root) / "hypr").exists()
        with pytest.raises(dataclasses.FrozenInstanceError):
            setattr(snapshot, "runtime", "invented")

    def test_directory_facts_omit_timestamps(self, contract):
        payload, _, _ = contract
        fact = payload["images"][0]["proof"]["facts"][0]
        assert fact["kind"] == "directory"
        assert "size" not in fact and "mtime_ns" not in fact and "ctime_ns" not in fact
        b.observe()

    @pytest.mark.parametrize(
        "field,value",
        [
            ("version", True),
            ("version", 2),
            ("kind", "apply-result"),
            ("capabilities", ["snapshot", "unknown"]),
            ("capabilities", ["snapshot", "local-lockscreen-blur-v1"]),
            ("capabilities", ["snapshot", "snapshot"]),
            ("runtime", "connected"),
            ("catalog_truncated", 1),
            ("config_root", "/wrong"),
            ("images", [{}]),
            ("workspaces", [{}]),
            ("desktop_blockers", [False]),
        ],
    )
    def test_bad_snapshot_fails_closed(self, contract, field, value):
        payload, process, _ = contract
        payload[field] = value
        process.return_value = (0, json.dumps(payload).encode(), False)
        with pytest.raises(b.BackgroundsError):
            b.observe()

    @pytest.mark.parametrize(
        "change",
        [
            "duplicate-image",
            "duplicate-target",
            "wrong-leaf",
            "wrong-route",
            "bad-mode",
            "bool-stat",
            "wrong-state",
            "directory-size",
            "wrong-image-size",
            "wrong-origin",
        ],
    )
    def test_nested_schema(self, contract, change):
        p, process, _ = contract
        if change == "duplicate-image":
            p["images"] *= 2
        elif change == "duplicate-target":
            p["workspaces"] *= 2
        elif change == "wrong-leaf":
            p["images"][0]["proof"]["resolved"] = "/wrong.png"
        elif change == "wrong-route":
            p["images"][0]["proof"]["facts"][1]["path"] = "/wrong"
        elif change == "bad-mode":
            p["images"][0]["proof"]["facts"][-1]["mode"] = stat.S_IFIFO | 0o600
        elif change == "bool-stat":
            p["images"][0]["proof"]["facts"][0]["ino"] = True
        elif change == "wrong-state":
            p["config"]["proof"]["lexical"] = "/arbitrary-output"
        elif change == "directory-size":
            p["images"][0]["proof"]["facts"][0]["size"] = 0
        elif change == "wrong-image-size":
            p["images"][0]["size"] += 1
        else:
            p["lockscreen"]["origin"] = "random-fallback"
        process.return_value = (0, json.dumps(p).encode(), False)
        with pytest.raises(b.BackgroundsError):
            b.observe()

    @pytest.mark.parametrize(
        "raw",
        [
            b'{"version":1,"version":1}',
            b"NaN",
            b"1e999",
            b"[" * 30 + b"0" + b"]" * 30,
            b"\xff",
            b"{}trailing",
            b"x" * (b.JSON_LIMIT + 1),
        ],
    )
    def test_strict_json(self, contract, raw):
        _, process, _ = contract
        process.return_value = (0, raw, False)
        with pytest.raises(b.BackgroundsError):
            b.observe()

    def test_missing_helper_never_searches_path(self, contract):
        _, process, helper = contract
        helper.unlink()
        with pytest.raises(b.BackgroundsError, match="Install or update"):
            b.observe()
        process.assert_not_called()

    def test_old_helper_has_page_error(self, contract):
        _, process, _ = contract
        process.return_value = (2, b"usage: old helper", False)
        with pytest.raises(b.BackgroundsError, match="API v1"):
            b.observe()

    def test_invalid_config_is_observed_not_repaired(self, contract):
        p, process, _ = contract
        p.update(
            images=[],
            workspaces=[],
            directories=[],
            desktop_default=None,
            desktop_blockers=["config-invalid"],
            lockscreen_blockers=["catalog-unavailable"],
        )
        p["config"]["status"] = "invalid"
        process.return_value = (0, json.dumps(p).encode(), False)
        snapshot = b.observe()
        assert snapshot.config_status == "invalid" and not snapshot.images


class TestApply:
    @pytest.fixture
    def selected(self, contract, monkeypatch):
        def select():
            # PYTEST_CURRENT_TEST changes between fixture setup and the call
            # phase. Observe in the call phase, without weakening environment CAS.
            snapshot = b.observe()
            _, process, _ = contract
            process.reset_mock()
            admission = Mock(return_value=None)
            monkeypatch.setattr(b, "preview", admission)
            return snapshot, process, admission

        return select

    @pytest.mark.parametrize("action", ["desktop", "lockscreen"])
    def test_exact_original_request_fields(self, selected, action):
        snapshot, process, admission = selected()
        process.return_value = (0, json.dumps(result(action)).encode(), False)
        image = snapshot.images[0]
        returned = (
            b.apply_desktop(snapshot, snapshot.workspaces[0], image)
            if action == "desktop"
            else b.apply_lockscreen(snapshot, image)
        )
        assert returned.outcome == "complete"
        admission.assert_called_once_with(image)
        args, kwargs = process.call_args
        assert args[0] == [snapshot.helper_path, "api-v1", "apply-" + action]
        assert not kwargs  # In particular, no timeout or cancellation on the mutator.
        request = json.loads(args[1])
        original = json.loads(snapshot.raw)
        assert request["image"] == original["images"][0]
        if action == "desktop":
            assert set(request) == {
                "version",
                "config_root",
                "cache_root",
                "image",
                "expected_config",
                "target",
            }
            assert request["target"] == original["workspaces"][0]
            assert request["expected_config"] == original["config"]
        else:
            assert set(request) == {
                "version",
                "config_root",
                "cache_root",
                "image",
                "expected_local_override",
                "expected_cache_link",
            }
            assert request["expected_local_override"] == original["local_override"]
            assert request["expected_cache_link"] == original["cache_link"]

    @pytest.mark.parametrize(
        "action,updates",
        [
            (
                "desktop",
                {
                    "outcome": "partial",
                    "runtime": "failed",
                    "error_code": "ipc-failed",
                    "monitors": [{"name": "DP-1", "status": "failed"}],
                },
            ),
            (
                "lockscreen",
                {"outcome": "partial", "cache": "failed", "error_code": "cache-update-failed"},
            ),
            (
                "desktop",
                {
                    "outcome": "refused",
                    "persistence": "unchanged",
                    "runtime": "not-attempted",
                    "monitors": [],
                    "may_have_written": False,
                    "may_have_applied": False,
                    "error_code": "stale-config",
                },
            ),
        ],
    )
    def test_exit_one_preserves_partial_and_refused(self, selected, action, updates):
        snapshot, process, _ = selected()
        process.return_value = (1, json.dumps(result(action, **updates)).encode(), False)
        returned = (
            b.apply_desktop(snapshot, snapshot.workspaces[0], snapshot.images[0])
            if action == "desktop"
            else b.apply_lockscreen(snapshot, snapshot.images[0])
        )
        assert returned.outcome == updates["outcome"]
        assert returned.error_code == updates["error_code"]
        assert returned.persistence == updates.get("persistence", "saved")

    @pytest.mark.parametrize(
        "action,updates",
        [
            (
                "desktop",
                {
                    "outcome": "partial",
                    "runtime": "failed",
                    "error_code": "ipc-failed",
                    "monitors": [{"name": "DP-1", "status": "failed"}],
                    "may_have_applied": False,
                },
            ),
            (
                "lockscreen",
                {
                    "outcome": "refused",
                    "persistence": "unchanged",
                    "cache": "updated",
                    "may_have_written": False,
                    "error_code": "stale-cache-link",
                },
            ),
            (
                "lockscreen",
                {
                    "outcome": "refused",
                    "persistence": "unchanged",
                    "cache": "failed",
                    "may_have_written": False,
                    "error_code": "stale-cache-link",
                },
            ),
            (
                "lockscreen",
                {
                    "outcome": "refused",
                    "persistence": "unchanged",
                    "cache": "unknown",
                    "may_have_written": False,
                    "error_code": "stale-cache-link",
                },
            ),
            (
                "desktop",
                {
                    "outcome": "uncertain",
                    "runtime": "unknown",
                    "monitors": [{"name": "DP-1", "status": "failed"}],
                    "may_have_applied": False,
                    "error_code": "workspace-race-or-ipc-unknown",
                },
            ),
            (
                "desktop",
                {"outcome": "partial", "persistence": "unknown", "error_code": "operation-failed"},
            ),
            (
                "desktop",
                {
                    "outcome": "uncertain",
                    "persistence": "unchanged",
                    "may_have_written": False,
                    "error_code": "unexpected-operation-failure",
                },
            ),
            (
                "desktop",
                {"outcome": "partial", "runtime": "failed", "error_code": "ipc-failed"},
            ),  # No failed monitor.
            (
                "desktop",
                {"outcome": "partial", "runtime": "not-visible", "error_code": "operation-failed"},
            ),  # Contradicts IPC evidence.
            ("desktop", {"outcome": "partial", "runtime": "unknown", "error_code": None}),
            (
                "lockscreen",
                {
                    "outcome": "partial",
                    "cache": "failed",
                    "may_have_written": False,
                    "error_code": "cache-update-failed",
                },
            ),
            ("lockscreen", {"outcome": "saved-only", "cache": "unchanged"}),
        ],
    )
    def test_contradictory_failure_components_are_uncertain(self, selected, action, updates):
        snapshot, process, _ = selected()
        process.return_value = (1, json.dumps(result(action, **updates)).encode(), False)
        returned = (
            b.apply_desktop(snapshot, snapshot.workspaces[0], snapshot.images[0])
            if action == "desktop"
            else b.apply_lockscreen(snapshot, snapshot.images[0])
        )
        assert returned.outcome == "uncertain"
        assert returned.persistence == "unknown" and returned.may_have_written
        assert returned.may_have_applied == (action == "desktop")
        assert returned.error_code == "unverified-helper-result"

    @pytest.mark.parametrize(
        "action,updates",
        [
            (
                "desktop",
                {
                    "outcome": "saved-only",
                    "runtime": "unknown",
                    "monitors": [],
                    "may_have_applied": False,
                },
            ),
            (
                "desktop",
                {
                    "outcome": "saved-only",
                    "runtime": "not-visible",
                    "monitors": [],
                    "may_have_applied": False,
                },
            ),
            (
                "desktop",
                {
                    "outcome": "uncertain",
                    "runtime": "unknown",
                    "monitors": [],
                    "may_have_applied": False,
                    "error_code": "workspace-race",
                },
            ),
            (
                "desktop",
                {
                    "outcome": "uncertain",
                    "runtime": "unknown",
                    "monitors": [{"name": "DP-1", "status": "unknown"}],
                    "may_have_applied": False,
                    "error_code": "workspace-race-or-ipc-unknown",
                },
            ),
            (
                "desktop",
                {
                    "outcome": "uncertain",
                    "runtime": "unknown",
                    "monitors": [{"name": "DP-1", "status": "unknown"}],
                    "error_code": "workspace-race-or-ipc-unknown",
                },
            ),
            (
                "desktop",
                {
                    "outcome": "uncertain",
                    "runtime": "unknown",
                    "error_code": "workspace-race-or-ipc-unknown",
                },
            ),
            (
                "desktop",
                {
                    "outcome": "partial",
                    "runtime": "failed",
                    "error_code": "ipc-failed",
                    "monitors": [
                        {"name": "DP-1", "status": "failed"},
                        {"name": "DP-2", "status": "acknowledged"},
                    ],
                },
            ),
            ("desktop", {"outcome": "partial", "error_code": "operation-failed"}),
            (
                "desktop",
                {
                    "outcome": "partial",
                    "runtime": "unknown",
                    "monitors": [{"name": "DP-1", "status": "unknown"}],
                    "may_have_applied": False,
                    "error_code": "operation-failed",
                },
            ),
            (
                "desktop",
                {
                    "outcome": "partial",
                    "runtime": "unknown",
                    "monitors": [],
                    "may_have_applied": False,
                    "error_code": "operation-failed",
                },
            ),
            (
                "desktop",
                {
                    "outcome": "partial",
                    "runtime": "not-attempted",
                    "monitors": [],
                    "may_have_applied": False,
                    "error_code": "operation-failed",
                },
            ),
            (
                "desktop",
                {
                    "outcome": "uncertain",
                    "persistence": "unknown",
                    "runtime": "not-attempted",
                    "error_code": "unexpected-operation-failure",
                },
            ),
            (
                "desktop",
                {
                    "outcome": "uncertain",
                    "persistence": "unknown",
                    "runtime": "not-attempted",
                    "monitors": [],
                    "may_have_applied": False,
                    "error_code": "publication-uncertain",
                },
            ),
            (
                "desktop",
                {
                    "outcome": "uncertain",
                    "persistence": "unknown",
                    "runtime": "failed",
                    "monitors": [{"name": "DP-1", "status": "failed"}],
                    "error_code": "unexpected-operation-failure",
                },
            ),
            (
                "desktop",
                {
                    "outcome": "uncertain",
                    "persistence": "unknown",
                    "runtime": "not-visible",
                    "monitors": [],
                    "may_have_applied": False,
                    "error_code": "unexpected-operation-failure",
                },
            ),
            (
                "lockscreen",
                {
                    "outcome": "refused",
                    "persistence": "unchanged",
                    "cache": "unchanged",
                    "may_have_written": False,
                    "error_code": "stale-local-override",
                },
            ),
            (
                "lockscreen",
                {
                    "outcome": "uncertain",
                    "cache": "unknown",
                    "error_code": "cache-publication-uncertain",
                },
            ),
            (
                "lockscreen",
                {
                    "outcome": "uncertain",
                    "persistence": "unknown",
                    "cache": "unchanged",
                    "error_code": "publication-uncertain",
                },
            ),
            (
                "lockscreen",
                {"outcome": "partial", "cache": "updated", "error_code": "operation-failed"},
            ),
            (
                "lockscreen",
                {"outcome": "partial", "cache": "unknown", "error_code": "operation-failed"},
            ),
            (
                "lockscreen",
                {"outcome": "partial", "cache": "unchanged", "error_code": "operation-failed"},
            ),
            (
                "lockscreen",
                {
                    "outcome": "uncertain",
                    "persistence": "unknown",
                    "cache": "updated",
                    "error_code": "unexpected-operation-failure",
                },
            ),
            (
                "lockscreen",
                {
                    "outcome": "uncertain",
                    "persistence": "unknown",
                    "cache": "failed",
                    "error_code": "unexpected-operation-failure",
                },
            ),
        ],
    )
    def test_helper_runtime_races_and_outer_cleanup_branches(self, selected, action, updates):
        snapshot, process, _ = selected()
        envelope = result(action, **updates)
        status = 0 if envelope["outcome"] in {"complete", "saved-only"} else 1
        process.return_value = (status, json.dumps(envelope).encode(), False)
        returned = (
            b.apply_desktop(snapshot, snapshot.workspaces[0], snapshot.images[0])
            if action == "desktop"
            else b.apply_lockscreen(snapshot, snapshot.images[0])
        )
        assert dataclasses.asdict(returned) == {**envelope, "monitors": tuple(envelope["monitors"])}

    @pytest.mark.parametrize(
        "status,outcome", [(1, "complete"), (0, "partial"), (2, "refused"), (-9, "uncertain")]
    )
    def test_exit_status_must_match_outcome(self, selected, status, outcome):
        snapshot, process, _ = selected()
        envelope = result(outcome=outcome)
        if outcome not in {"complete", "saved-only"}:
            envelope["error_code"] = "operation-failed"
        if outcome == "refused":
            envelope.update(
                persistence="unchanged",
                runtime="not-attempted",
                monitors=[],
                may_have_written=False,
                may_have_applied=False,
            )
        process.return_value = (status, json.dumps(envelope).encode(), False)
        returned = b.apply_desktop(snapshot, snapshot.workspaces[0], snapshot.images[0])
        assert returned.error_code == "unverified-helper-result"
        assert returned.may_have_written and returned.may_have_applied

    @pytest.mark.parametrize(
        "update",
        [
            {"action": "lockscreen"},
            {"target_key": "other"},
            {"may_have_written": 1},
            {"outcome": "success"},
            {"monitors": [{}]},
            {"version": 2},
            {"persistence": "unchanged"},
            {"runtime": "unknown"},
        ],
    )
    def test_bad_delegated_response_is_uncertain(self, selected, update):
        snapshot, process, _ = selected()
        process.return_value = (0, json.dumps(result(**update)).encode(), False)
        returned = b.apply_desktop(snapshot, snapshot.workspaces[0], snapshot.images[0])
        assert returned.outcome == "uncertain"
        assert returned.may_have_written and returned.may_have_applied

    @pytest.mark.parametrize(
        "response", [(0, b"{", False), (-9, b"", False), (0, b"{}", True), (1, b"{}", False)]
    )
    def test_truncation_signal_overflow(self, selected, response):
        snapshot, process, _ = selected()
        process.return_value = response
        assert b.apply_lockscreen(snapshot, snapshot.images[0]).outcome == "uncertain"

    @pytest.mark.parametrize("action", ["desktop", "lockscreen"])
    def test_cleanup_fault_invalidates_even_a_complete_response(self, selected, action):
        snapshot, process, _ = selected()
        process.return_value = (0, json.dumps(result(action)).encode(), True)
        returned = (
            b.apply_desktop(snapshot, snapshot.workspaces[0], snapshot.images[0])
            if action == "desktop"
            else b.apply_lockscreen(snapshot, snapshot.images[0])
        )
        assert returned.outcome == "uncertain" and returned.persistence == "unknown"
        assert returned.may_have_written and returned.may_have_applied == (action == "desktop")
        assert returned.error_code == "unverified-helper-result"

    def test_before_start_vs_after_delegation(self, selected):
        snapshot, process, _ = selected()
        process.side_effect = b.BackgroundsError("child-start-failed", "Could not start worker.")
        with pytest.raises(b.BackgroundsError) as caught:
            b.apply_lockscreen(snapshot, snapshot.images[0])
        assert not caught.value.delegated
        process.side_effect = RuntimeError("synthetic private path must not escape")
        returned = b.apply_lockscreen(snapshot, snapshot.images[0])
        assert returned.outcome == "uncertain" and returned.may_have_written
        assert "private path" not in returned.message

    def test_pre_spawn_supervisor_failure_is_known_no_delegation(self, selected):
        snapshot, process, _ = selected()
        process.side_effect = b.BackgroundsError("supervisor-start-failed", "No supervisor.")
        with pytest.raises(b.BackgroundsError) as caught:
            b.apply_lockscreen(snapshot, snapshot.images[0])
        assert not caught.value.delegated

    def test_helper_changed_during_readmission_never_delegates(self, selected):
        snapshot, process, admission = selected()
        admission.side_effect = lambda _: Path(snapshot.helper_path).write_text("changed helper")
        with pytest.raises(b.BackgroundsError):
            b.apply_lockscreen(snapshot, snapshot.images[0])
        process.assert_not_called()

    def test_daemon_worker_cannot_delegate(self, selected, monkeypatch):
        snapshot, process, admission = selected()
        monkeypatch.setattr(b.threading, "current_thread", Mock(return_value=Mock(daemon=True)))
        with pytest.raises(b.BackgroundsError) as caught:
            b.apply_lockscreen(snapshot, snapshot.images[0])
        assert caught.value.reason == "worker-lifetime"
        process.assert_not_called()
        admission.assert_not_called()

    @pytest.mark.parametrize("change", ["env", "helper", "image", "target", "snapshot", "decode"])
    def test_stale_or_forged_selection_never_delegates(self, selected, monkeypatch, change):
        snapshot, process, admission = selected()
        image, target = snapshot.images[0], snapshot.workspaces[0]
        if change == "env":
            monkeypatch.setenv("XDG_CACHE_HOME", snapshot.cache_root + "-changed")
        elif change == "helper":
            Path(snapshot.helper_path).write_text("changed helper")
        elif change == "image":
            image = dataclasses.replace(image, size=image.size + 1)
        elif change == "target":
            target = dataclasses.replace(target, key="other")
        elif change == "snapshot":
            snapshot = dataclasses.replace(snapshot, desktop_blockers=("forged",))
        else:
            admission.side_effect = b.BackgroundsError("preview-unavailable", "Image changed.")
        with pytest.raises(b.BackgroundsError):
            b.apply_desktop(snapshot, target, image)
        process.assert_not_called()

    def test_selection_keeps_real_context_and_helper_identity(self, selected):
        snapshot, process, admission = selected()
        assert os.environ["PYTEST_CURRENT_TEST"].endswith(" (call)")
        assert b._context() == (
            snapshot.helper_path,
            snapshot.config_root,
            snapshot.cache_root,
            snapshot.environment_identity,
        )
        assert b._helper_identity(snapshot.helper_path) == snapshot.helper_identity
        process.assert_not_called()
        admission.assert_not_called()

    @pytest.mark.parametrize(
        "variable", ["PYTEST_CURRENT_TEST", "ATTUNE_BACKGROUND_PATH_COMPONENT"]
    )
    def test_changed_expansion_environment_never_delegates(self, selected, monkeypatch, variable):
        snapshot, process, admission = selected()
        monkeypatch.setenv(variable, os.environ.get(variable, "") + "-changed")
        assert b._context()[3] != snapshot.environment_identity
        with pytest.raises(b.BackgroundsError) as caught:
            b.apply_desktop(snapshot, snapshot.workspaces[0], snapshot.images[0])
        assert caught.value.reason == "stale-context" and not caught.value.delegated
        process.assert_not_called()
        admission.assert_not_called()

    @pytest.mark.parametrize("mode", ["capability", "desktop-blocker", "lockscreen-blocker"])
    def test_unavailable_operations(self, contract, monkeypatch, mode):
        p, process, _ = contract
        if mode == "capability":
            p["capabilities"] = ["snapshot"]
        elif mode == "desktop-blocker":
            p["desktop_blockers"] = ["writer-context-unavailable-or-unsafe"]
            p["workspaces"][0].update(writable=False, reason=p["desktop_blockers"][0])
        else:
            p["lockscreen_blockers"] = ["cache-link-unsafe"]
        process.return_value = (0, json.dumps(p).encode(), False)
        snapshot = b.observe()
        process.reset_mock()
        monkeypatch.setattr(b, "preview", Mock(side_effect=AssertionError("No admission needed")))
        with pytest.raises(b.BackgroundsError):
            if mode == "lockscreen-blocker":
                b.apply_lockscreen(snapshot, snapshot.images[0])
            else:
                b.apply_desktop(snapshot, snapshot.workspaces[0], snapshot.images[0])
        process.assert_not_called()


class TestProcessLifetime:
    @pytest.mark.parametrize("stream,limit", [("stdout", b.JSON_LIMIT), ("stderr", b.STDERR_LIMIT)])
    def test_mutator_overflow_is_drained_not_killed_and_reaped(self, monkeypatch, stream, limit):
        popen = subprocess.Popen
        children = []

        def spawn(*args, **kwargs):
            child = popen(*args, **kwargs)
            child.kill = Mock(side_effect=AssertionError("Never kill a mutator"))
            children.append(child)
            return child

        monkeypatch.setattr(b.subprocess, "Popen", spawn)
        code = (
            "import sys; data=sys.stdin.buffer.read(); "
            f"sys.{stream}.buffer.write(b'x'*{limit + 131072}); "
            "sys.stdout.buffer.write(b'END')"
        )
        status, output, overflow = b._process([sys.executable, "-c", code], b"{}")
        assert status == 0 and overflow
        assert len(output) <= b.JSON_LIMIT
        assert children[0].returncode == 0
        children[0].kill.assert_not_called()
        assert children[0].stdout.closed and children[0].stderr.closed

    @pytest.mark.parametrize("mode", ["timeout", "cancel", "stdout", "stderr"])
    def test_read_failure_kills_and_reaps(self, monkeypatch, mode):
        children = []
        popen = subprocess.Popen
        event = threading.Event()

        def spawn(*args, **kwargs):
            child = popen(*args, **kwargs)
            children.append(child)
            if mode == "cancel":
                event.set()
            return child

        monkeypatch.setattr(b.subprocess, "Popen", spawn)
        code = "import time; time.sleep(60)"
        if mode in {"stdout", "stderr"}:
            limit = b.JSON_LIMIT if mode == "stdout" else b.STDERR_LIMIT
            code = f"import sys; sys.{mode}.buffer.write(b'x'*{limit + 1}); sys.{mode}.flush()"
        with pytest.raises(b.BackgroundsError):
            b._process(
                [sys.executable, "-c", code],
                timeout=0.2 if mode == "timeout" else 5,
                cancel_event=event,
            )
        assert children[0].poll() is not None
        assert children[0].stdout.closed and children[0].stderr.closed

    def test_pre_cancel_does_not_spawn(self, monkeypatch):
        child = Mock(side_effect=AssertionError("Do not start"))
        monkeypatch.setattr(b.subprocess, "Popen", child)
        event = threading.Event()
        event.set()
        with pytest.raises(b.BackgroundsError):
            b._process(["synthetic"], timeout=5, cancel_event=event)
        child.assert_not_called()

    def test_start_error_is_known_no_delegation(self, monkeypatch):
        monkeypatch.setattr(b.subprocess, "Popen", Mock(side_effect=FileNotFoundError()))
        with pytest.raises(b.BackgroundsError) as caught:
            b._process(["synthetic"])
        assert caught.value.reason == "child-start-failed" and not caught.value.delegated

    def test_start_error_with_persistent_selector_close_failure_is_bounded(self, monkeypatch):
        selector = Mock()
        selector.close.side_effect = OSError("Synthetic persistent observer close failure")
        spawn = Mock(side_effect=FileNotFoundError())
        monkeypatch.setattr(b.selectors, "DefaultSelector", Mock(return_value=selector))
        monkeypatch.setattr(b.subprocess, "Popen", spawn)
        with pytest.raises(b.BackgroundsError) as caught:
            b._process(["synthetic-no-executable"])
        assert caught.value.reason == "child-start-failed" and not caught.value.delegated
        assert "cleanup" in str(caught.value)
        assert selector.close.call_count == 3
        spawn.assert_called_once()

    @pytest.mark.parametrize("failure", ["selector", "stdout", "stderr", "both"])
    def test_persistent_close_faults_are_bounded_only_after_reaping(self, monkeypatch, failure):
        child = Mock()
        selector = Mock()
        live_polls = 4
        reaped = False
        violations = []
        failed_pipes = {"stdout", "stderr"} if failure == "both" else {failure}

        def close_pipe(name):
            if name != "stdin" and not reaped:
                violations.append("Output closed before reap")
            if name in failed_pipes:
                raise OSError("Synthetic persistent pipe close failure")
            getattr(child, name).closed = True

        for fd, name in enumerate(("stdin", "stdout", "stderr"), 100):
            stream = getattr(child, name)
            stream.closed = False
            stream.fileno.return_value = fd
            stream.close.side_effect = lambda name=name: close_pipe(name)

        def poll():
            nonlocal live_polls
            if live_polls:
                live_polls -= 1
                return None
            return 0

        def wait():
            nonlocal reaped
            if live_polls:
                violations.append("Wait called while publisher could still block")
            reaped = True
            return 0

        def close_selector():
            if not reaped:
                violations.append("Observer released before reap")
            if failure in {"selector", "both"}:
                raise OSError("Synthetic persistent observer close failure")

        child.poll.side_effect = poll
        child.wait.side_effect = wait
        selector.get_map.return_value = {}
        selector.select.return_value = []
        selector.close.side_effect = close_selector
        monkeypatch.setattr(b.selectors, "DefaultSelector", Mock(return_value=selector))
        monkeypatch.setattr(b.subprocess, "Popen", Mock(return_value=child))
        monkeypatch.setattr(b.os, "set_blocking", Mock())
        monkeypatch.setattr(b.os, "read", Mock(return_value=b""))
        status, output, fault = b._process(["synthetic-no-executable"])
        assert status == 0 and output == b"" and fault
        assert reaped and live_polls == 0 and not violations
        assert selector.select.call_count == 4
        child.wait.assert_called_once_with()
        child.kill.assert_not_called()
        child.terminate.assert_not_called()
        assert child.stdin.closed
        for name in ("stdout", "stderr"):
            stream = getattr(child, name)
            assert stream.close.call_count == (3 if name in failed_pipes else 1)
            assert stream.closed == (name not in failed_pipes)
        assert selector.close.call_count == (3 if failure in {"selector", "both"} else 1)

    def test_supervisor_allocation_failure_precedes_spawn(self, monkeypatch):
        constructor = Mock(side_effect=OSError("Synthetic FD exhaustion"))
        spawn = Mock(side_effect=AssertionError("No publisher without a supervisor"))
        monkeypatch.setattr(b.selectors, "DefaultSelector", constructor)
        monkeypatch.setattr(b.subprocess, "Popen", spawn)
        with pytest.raises(b.BackgroundsError) as caught:
            b._process(["synthetic"], b"{}")
        assert caught.value.reason == "supervisor-start-failed"
        assert not caught.value.delegated
        constructor.assert_called_once()
        spawn.assert_not_called()

    @pytest.mark.parametrize("failure", ["register", "select"])
    def test_consecutive_supervision_and_cleanup_failures_retain_publisher(
        self, monkeypatch, failure
    ):
        request = b"fixture-request:" + b"r" * 150000
        received = bytearray()
        remaining = {101: b.JSON_LIMIT + 65536, 102: b.STDERR_LIMIT + 65536}
        failures = {"blocking": 2, "read": 2, "write": 2, "wait": 2}
        close_failures = {100: 2, 101: 2, 102: 2}
        violations = []
        transport_failed = False
        reaped = False
        exited = False
        created = False

        class Pipe:
            def __init__(self, fd):
                self.fd = fd
                self.closed = False

            def fileno(self):
                return self.fd

            def close(self):
                if self.fd == 100:
                    if received != request:
                        violations.append("Stdin closed before delivering the full request")
                elif not reaped:
                    violations.append("Output pipe closed before successful wait")
                if close_failures[self.fd]:
                    close_failures[self.fd] -= 1
                    raise OSError("Synthetic repeated pipe-close failure")
                self.closed = True

        child = Mock()
        child.stdin, child.stdout, child.stderr = Pipe(100), Pipe(101), Pipe(102)
        child.returncode = None
        child.kill.side_effect = AssertionError("Never kill a publisher")

        def poll():
            nonlocal exited
            exited = child.stdin.closed and not any(remaining.values())
            return 1 if exited else None

        def wait():
            nonlocal reaped
            if not exited:
                violations.append("Waiting on full pipes could deadlock the publisher")
                return 99
            if failures["wait"]:
                failures["wait"] -= 1
                raise InterruptedError("Synthetic repeated wait failure")
            reaped = True
            child.returncode = 1
            return 1

        child.poll.side_effect = poll
        child.wait.side_effect = wait
        selector = Mock()

        def register(*args):
            nonlocal transport_failed
            if failure == "register":
                transport_failed = True
                raise OSError("Synthetic registration failure")

        def select(_):
            nonlocal transport_failed
            if not received:
                return [(SimpleNamespace(fd=100, data=-1, fileobj=child.stdin), 1)]
            transport_failed = True
            raise OSError("Synthetic observation failure")

        def close_selector():
            if not (reaped and child.stdout.closed and child.stderr.closed):
                violations.append("Observer released before reaping and pipe cleanup")
            if selector.close.call_count <= 2:
                raise OSError("Synthetic consecutive observer cleanup failure")

        selector.register.side_effect = register
        selector.get_map.return_value = {100: True}
        selector.select.side_effect = select
        selector.close.side_effect = close_selector

        def allocate():
            nonlocal created
            assert not created, "No second observer allocation after delegation"
            created = True
            return selector

        def spawn(*args, **kwargs):
            assert created, "Allocate the supervisor before delegating"
            return child

        def set_blocking(fd, blocking):
            assert not blocking
            if transport_failed and failures["blocking"]:
                failures["blocking"] -= 1
                raise OSError("Synthetic repeated nonblocking setup failure")

        def write(fd, data):
            assert fd == 100 and len(data) <= 65536
            if transport_failed and failures["write"]:
                failures["write"] -= 1
                raise OSError("Synthetic repeated stdin failure")
            count = min(len(data), 32768 if transport_failed else 7)
            received.extend(data[:count])
            return count

        def read(fd, count):
            assert fd in remaining and count <= 65536
            if failures["read"]:
                failures["read"] -= 1
                raise OSError("Synthetic repeated drain failure")
            size = min(count, remaining[fd])
            remaining[fd] -= size
            return b"x" * size

        constructor = Mock(side_effect=allocate)
        monkeypatch.setattr(b.selectors, "DefaultSelector", constructor)
        monkeypatch.setattr(b.subprocess, "Popen", spawn)
        monkeypatch.setattr(b.os, "set_blocking", set_blocking)
        monkeypatch.setattr(b.os, "write", write)
        monkeypatch.setattr(b.os, "read", read)
        monkeypatch.setattr(b.time, "sleep", Mock())
        status, output, fault = b._process(["synthetic-no-executable"], request)
        assert status == 1 and fault and len(output) <= b.JSON_LIMIT
        assert received == request and not any(remaining.values())
        assert reaped and child.returncode == 1
        assert child.stdin.closed and child.stdout.closed and child.stderr.closed
        assert not any(failures.values()) and not any(close_failures.values())
        assert selector.close.call_count == 3
        assert not violations
        constructor.assert_called_once()
        child.kill.assert_not_called()
