"""Offline protocol, trust and foreground-session supervision. Never execute a backend."""

import hashlib
import json
import os
import stat
import threading
import time
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from hyprmod.core import remote_availability as r

BOOT = "12345678-1234-1234-1234-123456789abc"
NOW = 100_000_000_000
EPOCH = "a" * 32
REQUEST = "b" * 32


def state(**changes):
    value = dict(
        v=1,
        kind="snapshot",
        build_id=r.BUILD_ID,
        source_sha256=r.SOURCE_SHA256,
        epoch=None,
        request_id=None,
        revision=0,
        state="off",
        inhibitor_held=False,
        capability="supported",
        activation_allowed=True,
        reason="off",
        boot_id=BOOT,
        observed_boottime_ns=NOW,
        guard=None,
        batteries=[dict(name="BAT0", percent=80)],
        minimum_percent=80,
        cutoff_percent=30,
        lid_closed=False,
        baseline=dict(
            HandleLidSwitch="suspend",
            HandleLidSwitchExternalPower="",
            HandleLidSwitchDocked="ignore",
        ),
        suspend_result="not-requested",
    )
    value.update(changes)
    return value


def guard(**changes):
    value = dict(
        pid=1234,
        uid=0,
        starttime_ticks=42,
        logind_owner=":1.1",
        upower_owner=":1.2",
        sample_boottime_ns=NOW,
    )
    value.update(changes)
    return value


def encode(value):
    return json.dumps(value).encode()


def parse(value):
    return r.parse_snapshot(encode(value), boot_id=BOOT, now_ns=NOW)


def on_snapshot(revision=2, **changes):
    value = state(
        state="on",
        inhibitor_held=True,
        epoch=EPOCH,
        request_id=REQUEST,
        revision=revision,
        guard=guard(),
        activation_allowed=False,
    )
    value.update(changes)
    return parse(value)


def wait_for(predicate):
    deadline = time.monotonic() + 3
    while not predicate() and time.monotonic() < deadline:
        time.sleep(0.005)
    assert predicate(), "Simulated worker did not settle"


class TestProtocol:
    @pytest.mark.parametrize("percent", [31, 30, 29])
    def test_every_battery_must_be_above_cutoff_to_allow_activation(self, percent):
        value = state(
            batteries=[dict(name="BAT0", percent=80), dict(name="BAT1", percent=percent)],
            minimum_percent=percent,
            activation_allowed=percent > 30,
        )
        assert parse(value).activation_allowed is (percent > 30)
        if percent <= 30:
            with pytest.raises(r.AvailabilityError):
                parse(dict(value, activation_allowed=True))

    def test_valid_off_and_immutable_nested_values(self):
        sample = parse(state())
        assert sample.state == "off" and sample.activation_allowed
        assert sample.batteries == (r.Battery("BAT0", 80),)
        assert sample.baseline == ("suspend", "", "ignore")
        with pytest.raises(AttributeError):
            setattr(sample, "state", "on")

    def test_on_is_not_service_activity_or_version(self):
        value = state(
            state="on",
            inhibitor_held=True,
            epoch=EPOCH,
            request_id=REQUEST,
            revision=1,
            guard=guard(),
            activation_allowed=False,
        )
        assert parse(value).state == "on"
        for field, invalid in (
            ("guard", None),
            ("inhibitor_held", False),
            ("epoch", None),
            ("request_id", None),
            ("revision", 0),
            ("minimum_percent", 30),
        ):
            with pytest.raises(r.AvailabilityError):
                parse(dict(value, **{field: invalid}))

    @pytest.mark.parametrize(
        "field,value",
        [
            ("v", True),
            ("v", 2),
            ("revision", True),
            ("revision", -1),
            ("revision", 1.5),
            ("revision", 2**63),
            ("state", "active"),
            ("inhibitor_held", None),
            ("inhibitor_held", 0),
            ("capability", "maybe"),
            ("activation_allowed", 1),
            ("reason", "Bad code"),
            ("reason", "a" * 129),
            ("cutoff_percent", 31),
            ("minimum_percent", 79),
            ("lid_closed", 0),
            ("boot_id", "invalid"),
            ("boot_id", "22345678-1234-1234-1234-123456789abc"),
            ("observed_boottime_ns", NOW + 1),
            ("observed_boottime_ns", NOW - r.LEASE_NS),
            ("source_sha256", "f" * 64),
            ("build_id", "different"),
            ("suspend_result", "slept"),
            ("epoch", EPOCH),
            ("guard", guard()),
            ("batteries", [dict(name="BAT0", percent=True)]),
            ("batteries", [dict(name="BAT0", percent=80)] * 2),
            (
                "baseline",
                dict(
                    HandleLidSwitch="poweroff",
                    HandleLidSwitchExternalPower="",
                    HandleLidSwitchDocked="ignore",
                ),
            ),
        ],
    )
    def test_invalid_schema_never_becomes_off(self, field, value):
        with pytest.raises(r.AvailabilityError):
            parse(state(**{field: value}))

    @pytest.mark.parametrize(
        "data",
        [
            b'{"v":1,"v":1}',
            b'{"x":1.0}',
            b'{"x":NaN}',
            b'{"x":Infinity}',
            b"[]",
            b"\xff",
            b"{}" * 40000,
            b'{"x":{"a":1,"a":2}}',
        ],
    )
    def test_json_boundary(self, data):
        with pytest.raises(r.AvailabilityError):
            r.parse_snapshot(data, boot_id=BOOT, now_ns=NOW)

    def test_unknown_and_missing_fields(self):
        value = state(extra=1)
        with pytest.raises(r.AvailabilityError):
            parse(value)
        del value["extra"]
        del value["guard"]
        with pytest.raises(r.AvailabilityError):
            parse(value)

    @pytest.mark.parametrize(
        "changes",
        [
            dict(uid=True),
            dict(uid=1),
            dict(pid=0),
            dict(starttime_ticks=-1),
            dict(logind_owner="org.freedesktop.login1"),
            dict(sample_boottime_ns=NOW + 1),
            dict(sample_boottime_ns=NOW - r.LEASE_NS),
        ],
    )
    def test_guard_identity(self, changes):
        with pytest.raises(r.AvailabilityError):
            parse(
                state(
                    state="on",
                    inhibitor_held=True,
                    epoch=EPOCH,
                    request_id=REQUEST,
                    revision=1,
                    guard=guard(**changes),
                    activation_allowed=False,
                )
            )

    def test_hello_exact(self):
        hello = dict(
            v=1, kind="hello", build_id=r.BUILD_ID, source_sha256=r.SOURCE_SHA256, pid=1234
        )
        assert r.parse_hello(encode(hello)) == 1234
        for change in (
            dict(pid=True),
            dict(pid=0),
            dict(extra=True),
            dict(kind="state"),
            dict(source_sha256="f" * 64),
        ):
            with pytest.raises(r.AvailabilityError):
                r.parse_hello(encode(dict(hello, **change)))


@pytest.fixture
def installation(tmp_path, monkeypatch):
    backend = tmp_path / "backend"
    policy = tmp_path / "policy"
    backend.write_bytes(b"#!/usr/bin/python3 -I\npass\n")
    backend.chmod(0o755)
    policy.write_bytes(b"reviewed policy")
    monkeypatch.setattr(r, "BACKEND", backend)
    monkeypatch.setattr(r, "POLICY", policy)
    monkeypatch.setattr(r, "SOURCE_SHA256", hashlib.sha256(backend.read_bytes()).hexdigest())
    monkeypatch.setattr(r, "POLICY_SHA256", hashlib.sha256(policy.read_bytes()).hexdigest())
    original = Path.lstat

    def root_owned(path):
        values = list(original(path))
        values[4] = 0
        return os.stat_result(values)

    monkeypatch.setattr(Path, "lstat", root_owned)
    return backend, policy, root_owned


class TestInstallation:
    @pytest.mark.parametrize("unsafe", ["link-owner", "directory-owner", "directory-mode"])
    def test_intermediate_link_route_cannot_hide_behind_a_safe_final_executable(
        self, installation, monkeypatch, unsafe
    ):
        backend, _, root_owned = installation
        directory = backend.parent / "intermediate"
        directory.mkdir()
        middle = directory / "python-link"
        middle.symlink_to(backend)
        interpreter = backend.with_name("python3")
        interpreter.symlink_to(middle)
        target = middle if unsafe == "link-owner" else directory

        def changed(path):
            values = list(root_owned(path))
            if path == target:
                if unsafe.endswith("owner"):
                    values[4] = 1000
                else:
                    values[0] |= stat.S_IWGRP
            return os.stat_result(values)

        monkeypatch.setattr(Path, "lstat", changed)
        monkeypatch.setattr(r, "INTERPRETER", interpreter)
        monkeypatch.setattr(r, "PKEXEC", backend)
        with pytest.raises(r.AvailabilityError, match="Unsafe"):
            r.verify_installation()

    def test_safe_relative_intermediate_links_and_bounded_cycles(self, installation):
        backend = installation[0]
        directory = backend.parent / "intermediate"
        directory.mkdir()
        middle = directory / "python-link"
        middle.symlink_to("../backend")
        interpreter = backend.with_name("python3")
        interpreter.symlink_to("intermediate/python-link")
        r._safe_route(interpreter, executable=True, links=True)
        middle.unlink()
        middle.symlink_to("../python3")
        with pytest.raises(r.AvailabilityError, match="cycle"):
            r._safe_route(interpreter, executable=True, links=True)

    def test_exact_assets_and_interpreter(self, installation, monkeypatch):
        monkeypatch.setattr(r, "INTERPRETER", installation[0])
        monkeypatch.setattr(r, "PKEXEC", installation[0])
        r.verify_installation()

    def test_root_owned_distro_interpreter_symlink_is_checked_through_target(
        self, installation, monkeypatch
    ):
        backend = installation[0]
        interpreter = backend.with_name("python3")
        interpreter.symlink_to(backend)
        monkeypatch.setattr(r, "INTERPRETER", interpreter)
        monkeypatch.setattr(r, "PKEXEC", backend)
        r.verify_installation()
        backend.chmod(0o777)
        with pytest.raises(r.AvailabilityError, match="Unsafe"):
            r.verify_installation()

    @pytest.mark.parametrize("which", [0, 1])
    def test_digest_mismatch(self, installation, which):
        installation[which].write_bytes(b"replaced")
        with pytest.raises(r.AvailabilityError, match="digest"):
            r.verify_installation()

    @pytest.mark.parametrize("which", [0, 1])
    def test_symlink_leaf(self, installation, which):
        path = installation[which]
        target = path.with_suffix(".target")
        path.rename(target)
        path.symlink_to(target)
        with pytest.raises(r.AvailabilityError, match="symlink"):
            r.verify_installation()

    @pytest.mark.parametrize("leaf", [False, True])
    @pytest.mark.parametrize("unsafe", ["owner", "writable"])
    @pytest.mark.parametrize("which", [0, 1])
    def test_unsafe_ancestry_and_leaves(self, installation, monkeypatch, leaf, unsafe, which):
        backend, policy, root_owned = installation
        selected = (backend, policy)[which]
        target = selected if leaf else selected.parent

        def changed(path):
            values = list(root_owned(path))
            if path == target:
                if unsafe == "owner":
                    values[4] = 1000
                else:
                    values[0] |= stat.S_IWGRP
            return os.stat_result(values)

        monkeypatch.setattr(Path, "lstat", changed)
        with pytest.raises(r.AvailabilityError, match="Unsafe"):
            r.verify_installation()

    def test_missing_has_install_guidance(self, monkeypatch, installation):
        installation[0].unlink()
        with pytest.raises(r.AvailabilityError, match="administrator"):
            r.verify_installation()


class Child:
    """Pipe-only stand-in, with no executable, bus, battery or privilege interaction."""

    def __init__(
        self,
        *,
        code=0,
        mutate=None,
        hello_gate=None,
        exit_gate=None,
        hello_eof=False,
        drop_after_on=None,
    ):
        read_control, write_control = os.pipe()
        read_out, write_out = os.pipe()
        read_err, write_err = os.pipe()
        self.stdin = os.fdopen(write_control, "wb", buffering=0)
        self.stdout = os.fdopen(read_out, "rb", buffering=0)
        self.stderr = os.fdopen(read_err, "rb", buffering=0)
        self.frames = []
        self.done = threading.Event()
        self.waited = False
        self.kill = Mock(side_effect=AssertionError("Must not kill guard"))
        self.terminate = Mock()
        self.code = code
        self._write_out = write_out
        self.request_id = None
        self.revision = 0

        def run():
            try:
                with os.fdopen(read_control, "rb", buffering=0) as control:
                    if hello_gate is not None:
                        hello_gate.wait(3)
                    if code:
                        return
                    os.write(
                        write_out,
                        encode(
                            dict(
                                v=1,
                                kind="hello",
                                build_id=r.BUILD_ID,
                                source_sha256=r.SOURCE_SHA256,
                                pid=1234,
                            )
                        )
                        + b"\n",
                    )
                    if hello_eof:
                        return
                    request = None
                    for line in control:
                        frame = json.loads(line)
                        self.frames.append(frame)
                        if frame["op"] == "arm":
                            request = frame["request_id"]
                            self.request_id = request
                            for status in ("pending", "on"):
                                self.revision += 1
                                value = state(
                                    kind="state",
                                    epoch=EPOCH,
                                    request_id=request,
                                    revision=self.revision,
                                    state=status,
                                    inhibitor_held=status == "on",
                                    guard=guard(),
                                    activation_allowed=False,
                                )
                                if mutate is not None:
                                    value = mutate(value)
                                os.write(write_out, encode(value) + b"\n")
                            if drop_after_on is not None:
                                self.code = drop_after_on
                                return
                        elif frame["op"] == "off":
                            break
                    if request is not None:
                        self.revision += 1
                        os.write(
                            write_out,
                            encode(
                                state(
                                    kind="state",
                                    epoch=EPOCH,
                                    request_id=request,
                                    revision=self.revision,
                                    activation_allowed=False,
                                )
                            )
                            + b"\n",
                        )
                    if exit_gate is not None:
                        exit_gate.wait(3)
            except BrokenPipeError:
                pass
            finally:
                os.close(write_out)
                os.close(write_err)
                self.done.set()

        self.thread = threading.Thread(target=run, daemon=False)
        self.thread.start()

    def send_state(self, revision, **changes):
        value = state(
            kind="state",
            epoch=EPOCH,
            request_id=self.request_id,
            revision=revision,
            state="on",
            inhibitor_held=True,
            guard=guard(),
            activation_allowed=False,
        )
        value.update(changes)
        self.revision = max(self.revision, revision)
        os.write(self._write_out, encode(value) + b"\n")
        return parse(dict(value, kind="snapshot"))

    def poll(self):
        return self.code if self.done.is_set() else None

    def wait(self, timeout=None):
        if not self.done.wait(timeout):
            raise TimeoutError("Simulated child still alive")
        self.thread.join()
        self.waited = True
        return self.code


@pytest.fixture
def expiry_timers(monkeypatch):
    timers = []

    def timer(interval, callback):
        instance = Mock(callback=callback, interval=interval)
        timers.append(instance)
        return instance

    monkeypatch.setattr(r.threading, "Timer", timer)
    return timers


@pytest.fixture
def controller(monkeypatch, expiry_timers):
    children = []
    snapshots = []
    observer = Mock(side_effect=lambda: snapshots[-1] if snapshots else parse(state()))
    monkeypatch.setattr(r, "observe", observer)
    monkeypatch.setattr(r, "verify_installation", Mock())
    monkeypatch.setattr(r, "_clock", lambda: NOW)
    monkeypatch.setattr(
        r, "_parse_current", lambda data: r.parse_snapshot(data, boot_id=BOOT, now_ns=NOW)
    )
    factory = Mock(side_effect=AssertionError("Every child must be explicitly simulated"))
    monkeypatch.setattr(r.subprocess, "Popen", factory)
    instance = r.Controller()
    instance.view = r.View(generation=1, snapshot=parse(state()), state="off")
    yield instance, observer, factory, children, snapshots
    instance.close()
    wait_for(lambda: instance._worker is None and not instance._reading)
    for child in children:
        if not child.stdin.closed:
            child.stdin.close()
        child.done.wait(3)
        child.thread.join(timeout=3)
        for stream in (child.stdout, child.stderr):
            if not stream.closed:
                stream.close()


def launch(fixture, **kwargs):
    instance, _, factory, children, snapshots = fixture
    mutate = kwargs.pop("mutate", None)

    def observed(value):
        if mutate is not None:
            value = mutate(value)
        if value["state"] == "on":
            try:
                snapshots.append(parse(dict(value, kind="snapshot")))
            except r.AvailabilityError:
                pass
        return value

    kwargs["mutate"] = observed
    child = Child(**kwargs)
    children.append(child)
    factory.side_effect = None
    factory.return_value = child
    instance.turn_on(instance.view.generation)
    return child


class TestController:
    def test_expiry_timer_uses_remaining_sample_lifetime(
        self, controller, monkeypatch, expiry_timers
    ):
        instance, observer, factory, _, snapshots = controller
        snapshots.append(on_snapshot())
        monkeypatch.setattr(r, "_clock", lambda: NOW + r.LEASE_NS - 250_000_000)
        instance.refresh()
        wait_for(lambda: not instance._reading)
        assert instance.view.state == "on"
        assert expiry_timers[-1].interval == 0.25
        observer.assert_called_once()
        factory.assert_not_called()

    @pytest.mark.parametrize("age", [r.LEASE_NS - 1, r.LEASE_NS, r.LEASE_NS * 100])
    def test_unowned_on_expires_without_polling_or_power_writes(
        self, controller, monkeypatch, expiry_timers, age
    ):
        instance, observer, factory, _, snapshots = controller
        clock = [NOW]
        monkeypatch.setattr(r, "_clock", lambda: clock[0])
        snapshots.append(on_snapshot())
        instance.refresh()
        wait_for(lambda: not instance._reading)
        assert instance.view.state == "on" and not instance.view.owned
        clock[0] += age
        expiry_timers[-1].callback()
        assert instance.view.state == ("on" if age < r.LEASE_NS else "unknown")
        observer.assert_called_once()
        factory.assert_not_called()
        assert not instance._revoke.is_set()
        instance.close()
        count = len(expiry_timers)
        expiry_timers[-1].callback()
        assert len(expiry_timers) == count
        assert instance._expiry is None

    def test_construction_refresh_and_navigation_do_not_arm(self, controller):
        instance, observer, factory, _, _ = controller
        observer.assert_not_called()
        instance.refresh()
        wait_for(lambda: not instance._reading)
        observer.assert_called_once()
        factory.assert_not_called()
        unsubscribe = instance.subscribe(Mock())
        unsubscribe()
        assert not instance._closed

    def test_stale_confirmation_is_inert(self, controller):
        instance, observer, factory, _, _ = controller
        instance.turn_on(0)
        observer.assert_not_called()
        factory.assert_not_called()

    def test_explicit_arm_and_owned_off_wait_for_reap(self, controller):
        instance, _, factory, _, snapshots = controller
        exit_gate = threading.Event()
        child = launch(controller, exit_gate=exit_gate)
        try:
            wait_for(lambda: instance.view.state == "on")
            assert instance.view.owned
            factory.assert_called_once_with(
                [str(r.PKEXEC), "--disable-internal-agent", str(r.BACKEND), "api-v1", "run"],
                stdin=r.subprocess.PIPE,
                stdout=r.subprocess.PIPE,
                stderr=r.subprocess.PIPE,
            )
            arm = child.frames[0]
            assert arm == dict(
                v=1,
                op="arm",
                request_id=arm["request_id"],
                expected_build_id=r.BUILD_ID,
                expected_source_sha256=r.SOURCE_SHA256,
            )
            assert len(arm["request_id"]) == 32
            snapshots.append(parse(state(epoch=EPOCH, request_id=arm["request_id"], revision=3)))
            instance.turn_off()
            wait_for(lambda: instance.view.reason == "Verifying release")
            assert instance.view.owned and instance.view.state == "unknown"
            assert not child.waited
        finally:
            exit_gate.set()
        wait_for(lambda: not instance.view.owned)
        assert child.waited and instance.view.state == "off"
        child.kill.assert_not_called()

    @pytest.mark.parametrize(
        "code,reason", [(126, "cancelled"), (127, "denied"), (1, "before arm")]
    )
    def test_authorization_outcome_is_not_off_or_retry(self, controller, code, reason):
        instance, _, factory, _, _ = controller
        child = launch(controller, code=code)
        wait_for(lambda: instance._worker is None)
        assert reason in instance.view.reason
        assert instance.view.state == "unknown" and not child.frames
        assert child.waited and factory.call_count == 1

    @pytest.mark.parametrize("cancel", ["close", "turn_off"])
    def test_cancel_before_late_hello_sends_no_arm(self, controller, cancel):
        instance, _, _, _, _ = controller
        gate = threading.Event()
        child = launch(controller, hello_gate=gate)
        wait_for(lambda: controller[2].called)
        getattr(instance, cancel)()
        gate.set()
        wait_for(lambda: instance._worker is None)
        assert not child.frames and child.waited

    def test_hello_followed_by_eof_before_arm_is_not_an_arm_permit(self, controller):
        child = launch(controller, hello_eof=True)
        wait_for(lambda: controller[0]._worker is None)
        assert not child.frames and child.waited
        assert controller[0].view.state == "unknown"

    @pytest.mark.parametrize(
        "change",
        [
            dict(request_id="f" * 32),
            dict(epoch=None),
            dict(epoch="f" * 32),
            dict(revision=0),
            dict(revision=1),
            dict(guard=guard(pid=55)),
            dict(guard=guard(starttime_ticks=99)),
            dict(guard=guard(logind_owner=":1.99")),
            dict(state="off", inhibitor_held=True),
            dict(state="unfamiliar"),
        ],
    )
    def test_invalid_run_evidence_revokes_without_retry_or_kill(self, controller, change):
        instance, _, factory, _, _ = controller

        def mutate(value):
            return dict(value, **change) if value["state"] == "on" else value

        child = launch(controller, mutate=mutate)
        wait_for(lambda: instance._worker is None)
        assert instance.view.state == "unknown" and child.waited
        assert factory.call_count == 1
        child.kill.assert_not_called()

    @pytest.mark.parametrize("code", [126, 127])
    def test_exit_status_after_arm_is_not_release_proof(self, controller, code):
        child = launch(controller, drop_after_on=code)
        wait_for(lambda: controller[0]._worker is None)
        assert child.waited and controller[0].view.state == "unknown"
        assert "cancelled" not in controller[0].view.reason
        assert "denied" not in controller[0].view.reason

    def test_owned_off_survives_observation_failure(self, controller):
        instance, observer, _, _, _ = controller
        child = launch(controller)
        wait_for(lambda: instance.view.state == "on")
        observer.side_effect = r.AvailabilityError("read unavailable")
        instance.refresh()
        wait_for(lambda: not instance._reading)
        assert instance.view.owned and instance.view.state == "unknown"
        instance.turn_off()
        wait_for(lambda: instance._worker is None)
        assert child.waited and instance.view.state == "unknown"

    def test_untrusted_fresh_preflight_never_launches(self, controller):
        instance, observer, factory, _, _ = controller
        observer.side_effect = r.AvailabilityError("installation changed")
        instance.turn_on(instance.view.generation)
        wait_for(lambda: instance._worker is None)
        factory.assert_not_called()
        assert instance.view.state == "unknown"

    def test_foreign_on_cannot_be_stopped_or_adopted(self, controller):
        instance = controller[0]
        sample = parse(
            state(
                state="on",
                inhibitor_held=True,
                epoch=EPOCH,
                request_id=REQUEST,
                revision=1,
                guard=guard(),
                activation_allowed=False,
            )
        )
        instance.view = replace(instance.view, snapshot=sample, state="on")
        instance.turn_off()
        instance.turn_on(instance.view.generation)
        controller[2].assert_not_called()
        assert not instance.view.owned

    def test_bad_subscriber_does_not_abandon_child(self, controller):
        instance = controller[0]
        instance.subscribe(Mock(side_effect=RuntimeError("detached UI")))
        child = launch(controller)
        wait_for(lambda: instance.view.state == "on")
        instance.close()
        wait_for(lambda: instance._worker is None)
        assert child.waited


class TestSnapshotAdapter:
    @pytest.fixture
    def adapter(self, monkeypatch):
        processes = []
        trust = Mock()
        monkeypatch.setattr(r, "verify_installation", trust)
        monkeypatch.setattr(
            r, "_parse_current", lambda data: r.parse_snapshot(data, boot_id=BOOT, now_ns=NOW)
        )

        def process(output, stderr=b"", code=0):
            streams = []
            for data in (output, stderr):
                read_fd, write_fd = os.pipe()
                os.write(write_fd, data)
                os.close(write_fd)
                streams.append(os.fdopen(read_fd, "rb", buffering=0))
            child = Mock(stdout=streams[0], stderr=streams[1])
            child.poll.return_value = code
            child.wait.return_value = code
            processes.append(child)
            factory.return_value = child
            return child

        factory = Mock()
        monkeypatch.setattr(r.subprocess, "Popen", factory)
        yield process, factory, trust
        for child in processes:
            child.stdout.close()
            child.stderr.close()

    def test_fixed_read_only_command_and_reap(self, adapter):
        process, factory, trust = adapter
        child = process(encode(state()) + b"\n")
        assert r.observe().state == "off"
        trust.assert_called_once_with()
        factory.assert_called_once_with(
            [str(r.BACKEND), "api-v1", "snapshot"],
            stdin=r.subprocess.DEVNULL,
            stdout=r.subprocess.PIPE,
            stderr=r.subprocess.PIPE,
        )
        child.wait.assert_called()
        child.kill.assert_not_called()
        assert child.stdout.closed and child.stderr.closed

    @pytest.mark.parametrize("failure", ["stdout", "stderr", "exit", "kind", "timeout"])
    def test_failure_is_bounded_and_never_becomes_off(self, adapter, monkeypatch, failure):
        process = adapter[0]
        monkeypatch.setattr(r, "LIMIT", 2000)
        output = (
            b"x" * 2001
            if failure == "stdout"
            else encode(state(kind="state" if failure == "kind" else "snapshot"))
        )
        child = process(
            output, b"x" * 2001 if failure == "stderr" else b"", 1 if failure == "exit" else 0
        )
        if failure == "timeout":
            monkeypatch.setattr(r.time, "monotonic", Mock(side_effect=[0, 0, 11]))
        with pytest.raises(r.AvailabilityError):
            r.observe()
        child.wait.assert_called()
        assert child.stdout.closed and child.stderr.closed

    def test_untrusted_installation_never_executes_or_observes(self, adapter):
        _, factory, trust = adapter
        trust.side_effect = r.AvailabilityError("installation missing")
        with pytest.raises(r.AvailabilityError):
            r.observe()
        factory.assert_not_called()

    @pytest.mark.parametrize("uid,ticks", [(0, 42), (1000, 42), (0, 43)])
    def test_local_pid_reuse_and_root_identity(self, monkeypatch, uid, ticks):
        value = state(
            state="on",
            inhibitor_held=True,
            epoch=EPOCH,
            request_id=REQUEST,
            revision=1,
            guard=guard(),
            activation_allowed=False,
        )
        reads = {
            "/proc/sys/kernel/random/boot_id": BOOT,
            "/proc/1234/stat": "1234 (guard) " + " ".join(["S"] + ["0"] * 18 + [str(ticks)]),
        }
        monkeypatch.setattr(Path, "read_text", lambda path: reads[str(path)])
        monkeypatch.setattr(Path, "stat", lambda path: SimpleNamespace(st_uid=uid))
        monkeypatch.setattr(r, "_clock", lambda: NOW)
        if uid == 0 and ticks == 42:
            assert r._parse_current(encode(value)).state == "on"
        else:
            with pytest.raises(r.AvailabilityError, match="identity"):
                r._parse_current(encode(value))


class TestControllerPostchecks:
    def test_keepalive_and_timeout_revoke_without_killing_or_rearming(
        self, controller, monkeypatch
    ):
        instance = controller[0]
        clock = [NOW]
        monkeypatch.setattr(r, "_clock", lambda: clock[0])
        child = launch(controller)
        wait_for(lambda: instance.view.state == "on")
        clock[0] += 5_000_000_000
        wait_for(lambda: any(frame["op"] == "keepalive" for frame in child.frames))
        clock[0] += r.LEASE_NS
        wait_for(lambda: instance._worker is None)
        assert child.waited and instance.view.state == "unknown"
        assert len([frame for frame in child.frames if frame["op"] == "arm"]) == 1
        child.kill.assert_not_called()

    def test_on_requires_matching_independent_postcheck(self, controller):
        instance, observer, _, _, _ = controller
        preflight = parse(state())
        observer.side_effect = [preflight, preflight]
        child = launch(controller)
        wait_for(lambda: instance._worker is None)
        assert instance.view.state == "unknown" and "postcheck" in instance.view.reason
        assert child.waited


@pytest.fixture
def postcheck_race(controller, monkeypatch):
    entered = [threading.Event(), threading.Event()]
    release = [threading.Event(), threading.Event()]
    joined = threading.Event()
    reconciled = threading.Event()
    stream_advanced = threading.Event()
    payloads = [None, None]
    checks = []
    history = []
    calls = [0]
    turns = [0]
    thread_type = threading.Thread
    selector_type = r.selectors.DefaultSelector
    parse_current = r._parse_current

    def observe():
        calls[0] += 1
        if calls[0] == 1:
            return parse(state())
        index = min(calls[0] - 2, 1)
        entered[index].set()
        if not release[index].wait(3):
            raise RuntimeError("Postcheck test barrier timed out")
        return payloads[index]

    def thread(*args, **kwargs):
        worker = thread_type(*args, **kwargs)
        if getattr(kwargs.get("target"), "__name__", "") == "postcheck":
            checks.append(worker)
        return worker

    def selector():
        poll = selector_type()
        select = poll.select

        def wait(timeout=None):
            if joined.is_set():
                turns[0] += 1
                if turns[0] >= 2:
                    reconciled.set()
            return select(timeout)

        monkeypatch.setattr(poll, "select", wait)
        return poll

    def parsed(data):
        sample = parse_current(data)
        if sample.revision == 3:
            stream_advanced.set()
        return sample

    controller[1].side_effect = observe
    monkeypatch.setattr(r.threading, "Thread", thread)
    monkeypatch.setattr(r.selectors, "DefaultSelector", selector)
    monkeypatch.setattr(r, "_parse_current", parsed)
    controller[0].subscribe(history.append)
    yield SimpleNamespace(
        entered=entered,
        release=release,
        joined=joined,
        reconciled=reconciled,
        stream_advanced=stream_advanced,
        payloads=payloads,
        checks=checks,
        history=history,
    )
    for event in release:
        event.set()
    controller[0].close()
    wait_for(lambda: controller[0]._worker is None)


class TestPostcheckOrdering:
    @pytest.mark.parametrize("batch", [False, True])
    def test_future_snapshot_requires_full_content_match_before_any_on_publication(
        self, controller, postcheck_race, batch
    ):
        instance = controller[0]
        race = postcheck_race
        child = launch(controller)
        assert race.entered[0].wait(3)
        next_revision = 4 if batch else 3
        race.payloads[0] = on_snapshot(3, request_id=child.request_id)
        race.payloads[1] = on_snapshot(next_revision, request_id=child.request_id)
        race.release[0].set()
        race.checks[0].join(timeout=3)
        assert not race.checks[0].is_alive()
        race.joined.set()
        assert race.reconciled.wait(3)
        assert instance.view.state == "pending" and not instance._revoke.is_set()
        # Keep the next read behind its barrier, so it cannot mask an incorrect On publication.
        conflict_index = len(race.history)
        frames = [
            state(
                revision=3,
                kind="state",
                epoch=EPOCH,
                request_id=child.request_id,
                state="on",
                inhibitor_held=True,
                guard=guard(),
                activation_allowed=False,
                batteries=[dict(name="BAT0", percent=31)],
                minimum_percent=31,
            )
        ]
        if batch:
            frames.append(
                dict(
                    frames[0],
                    revision=4,
                    batteries=[dict(name="BAT0", percent=80)],
                    minimum_percent=80,
                )
            )
        assert all(parse(frame).state == "on" for frame in frames)
        child.revision = next_revision
        os.write(child._write_out, b"".join(encode(frame) + b"\n" for frame in frames))
        wait_for(lambda: instance._worker is None)
        assert instance.view.state == "unknown" and child.waited
        assert "contradicted" in instance.view.reason
        assert not any(view.state == "on" for view in race.history[conflict_index:])
        assert controller[2].call_count == 1
        assert len([frame for frame in child.frames if frame["op"] == "arm"]) == 1
        child.kill.assert_not_called()
        child.terminate.assert_not_called()

    @pytest.mark.parametrize("order", ["stream-first", "snapshot-first"])
    def test_healthy_monotonic_advancement_in_either_order(self, controller, postcheck_race, order):
        instance = controller[0]
        race = postcheck_race
        child = launch(controller)
        assert race.entered[0].wait(3)
        race.payloads[0] = on_snapshot(
            2 if order == "stream-first" else 3, request_id=child.request_id
        )
        race.payloads[1] = on_snapshot(3, request_id=child.request_id)
        if order == "stream-first":
            child.send_state(3)
            assert race.stream_advanced.wait(3)
        race.release[0].set()
        race.checks[0].join(timeout=3)
        assert not race.checks[0].is_alive()
        race.joined.set()
        assert race.reconciled.wait(3)
        assert instance.view.owned and not instance._revoke.is_set()
        if order == "stream-first":
            assert instance.view.state == "on"
            assert instance.view.snapshot.revision == 2
        else:
            assert instance.view.state == "pending"
            child.send_state(3)
        race.release[1].set()
        wait_for(lambda: instance.view.state == "on" and instance.view.snapshot.revision == 3)
        assert not any(view.state == "unknown" for view in race.history)
        assert instance.view.owned and not instance._revoke.is_set()
        child.kill.assert_not_called()

    @pytest.mark.parametrize(
        "changes",
        [
            dict(epoch="f" * 32),
            dict(request_id="f" * 32),
            dict(guard=guard(pid=4321)),
            dict(guard=guard(starttime_ticks=99)),
            dict(guard=guard(logind_owner=":1.99")),
            dict(guard=guard(upower_owner=":1.99")),
            dict(state="off", guard=None, inhibitor_held=False),
            dict(revision=1),
        ],
    )
    def test_actual_postcheck_contradictions_revoke(self, controller, postcheck_race, changes):
        race = postcheck_race
        child = launch(controller)
        assert race.entered[0].wait(3)
        values = dict(changes)
        values.setdefault("request_id", child.request_id)
        race.payloads[0] = on_snapshot(**values)
        race.release[0].set()
        wait_for(lambda: controller[0]._worker is None)
        assert controller[0].view.state == "unknown" and child.waited
        child.kill.assert_not_called()

    @pytest.mark.parametrize(
        "changes",
        [
            dict(epoch="f" * 32),
            dict(guard=guard(pid=4321)),
            dict(guard=guard(logind_owner=":1.99")),
        ],
    )
    def test_future_snapshot_cannot_mask_changed_stream_identity(
        self, controller, postcheck_race, changes
    ):
        race = postcheck_race
        child = launch(controller)
        assert race.entered[0].wait(3)
        race.payloads[0] = on_snapshot(3, request_id=child.request_id)
        race.release[0].set()
        race.checks[0].join(timeout=3)
        race.joined.set()
        assert race.reconciled.wait(3)
        child.send_state(3, **changes)
        wait_for(lambda: controller[0]._worker is None)
        assert controller[0].view.state == "unknown" and child.waited

    def test_late_on_check_never_overwrites_newer_terminal_revision(
        self, controller, postcheck_race
    ):
        race = postcheck_race
        exit_gate = threading.Event()
        child = launch(controller, exit_gate=exit_gate)
        try:
            assert race.entered[0].wait(3)
            race.payloads[0] = on_snapshot(2, request_id=child.request_id)
            child.send_state(3, state="off", guard=None, inhibitor_held=False)
            wait_for(lambda: controller[0].view.state == "unknown")
            terminal_index = len(race.history)
            race.release[0].set()
            race.checks[0].join(timeout=3)
            race.joined.set()
            assert race.reconciled.wait(3)
            assert not any(view.state == "on" for view in race.history[terminal_index:])
        finally:
            exit_gate.set()
