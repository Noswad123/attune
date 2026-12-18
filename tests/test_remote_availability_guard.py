"""Offline source tests. Real GI marshalling is bus-free; never run the privileged CLI."""

import copy
import hashlib
import importlib.machinery
import importlib.util
import json
import os
import stat
import tempfile
import threading
import unittest
import xml.etree.ElementTree as ET
from collections.abc import Callable
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

SOURCE = Path(__file__).resolve().parents[1] / "integrations/linux/remote-availability"
loader = importlib.machinery.SourceFileLoader(
    "attune_guard", str(SOURCE / "attune-remote-availability")
)
spec = importlib.util.spec_from_loader(loader.name, loader)
if spec is None:
    raise RuntimeError("missing source loader")
guard = importlib.util.module_from_spec(spec)
loader.exec_module(guard)
DIGEST = "a" * 64
BOOT = "12345678-1234-1234-1234-123456789abc"


def arm():
    return {
        "v": 1,
        "op": "arm",
        "request_id": "b" * 32,
        "expected_build_id": guard.BUILD_ID,
        "expected_source_sha256": DIGEST,
    }


class Clock:
    def __init__(self):
        self.now = 1_000_000_000

    def __call__(self):
        return self.now


class FakeRuntime:
    def __init__(self, events):
        self.events = events
        self.values = []

    def open(self):
        self.events.append("lock")

    def write(self, value):
        self.values.append(copy.deepcopy(value))
        self.events.append(value["state"])

    def close(self):
        self.events.append("unlock")


class FakeChannel:
    def __init__(self, clock):
        self.clock = clock
        self.frames = [[arm()]]
        self.values = []
        self.callback: Callable[[], None] | None = None

    def send(self, value):
        self.values.append(copy.deepcopy(value))

    def receive(self, timeout):
        self.clock.now += int(timeout * 1_000_000_000)
        if self.callback:
            self.callback()
        if self.frames:
            frame = self.frames.pop(0)
            if isinstance(frame, Exception):
                raise frame
            return frame
        return []


class FakePlatform:
    def __init__(self, events, clock):
        self.events, self.clock = events, clock
        self.epoch = None
        self.rows = []
        self.closed = True
        self.before_observe: Callable[[], None] | None = None
        self.after_acquire: Callable[[], None] | None = None

    def observe(self, privileged):
        if self.before_observe:
            self.before_observe()
        rows = list(self.rows)
        if self.epoch and "close" not in self.events:
            rows.append(guard.own_row(self.epoch, os.getpid()))
        return {
            "owners": (":1.2", ":1.3"),
            "baseline": dict.fromkeys(guard.BASELINE, "suspend"),
            "lid_closed": self.closed,
            "rows": rows,
            "sample": self.clock(),
        }

    def acquire(self, epoch):
        self.events.append("acquire")
        self.epoch = epoch
        if self.after_acquire:
            self.after_acquire()
        return 91

    def suspend(self):
        if "close" not in self.events:
            raise AssertionError("suspend before release")
        self.events.append("suspend")


class TestGuard(unittest.TestCase):
    def setUp(self):
        self.clock = Clock()
        self.events = []
        self.channel = FakeChannel(self.clock)
        self.runtime = FakeRuntime(self.events)
        self.platform = FakePlatform(self.events, self.clock)
        self.addCleanup(patch.stopall)
        patch.object(guard, "boottime", self.clock).start()
        patch.object(guard, "read_small", return_value=BOOT.encode()).start()
        patch.object(guard, "start_ticks", return_value=42).start()
        self.reader = patch.object(guard, "batteries", return_value={"BAT0": 31}).start()
        self.close = patch.object(
            guard.os, "close", side_effect=lambda _: self.events.append("close")
        ).start()
        self.instance = guard.Guard(self.platform, self.channel, self.runtime, DIGEST)

    def stop_on(self):
        def callback():
            if self.runtime.values and self.runtime.values[-1]["state"] == "on":
                self.channel.frames.append(
                    [{"v": 1, "op": "off", "epoch": self.instance.value["epoch"]}]
                )

        self.channel.callback = callback

    def test_hello_on_owned_off_and_cleanup_order(self):
        self.stop_on()
        self.instance.run()
        self.assertEqual(
            set(self.channel.values[0]), {"v", "kind", "build_id", "source_sha256", "pid"}
        )
        self.assertEqual(self.channel.values[0]["kind"], "hello")
        self.assertEqual(
            self.events, ["lock", "pending", "acquire", "on", "close", "off", "unlock"]
        )
        self.assertEqual(self.runtime.values[-1]["reason"], "owner-off")
        self.assertIsNone(self.runtime.values[-1]["guard"])

    def test_no_auto_arm_and_15_second_timeout(self):
        self.channel.frames = []
        self.instance.run()
        self.assertNotIn("acquire", self.events)
        self.assertNotIn("lock", self.events)
        self.assertGreaterEqual(self.clock(), 16_000_000_000)

    def test_eof_before_arm_does_not_create_runtime(self):
        self.channel.frames = [guard.Revoked("control-eof")]
        self.instance.run()
        self.assertEqual(self.events, ["unlock"])

    def test_wrong_source_and_second_arm_refused(self):
        for frames in ([dict(arm(), expected_source_sha256="c" * 64)], [arm(), arm()]):
            with self.subTest(frames=frames):
                instance = guard.Guard(self.platform, self.channel, self.runtime, DIGEST)
                self.channel.frames = [frames]
                instance.run()
                self.assertNotIn("acquire", self.events)

    def test_lease_expiry_releases_without_suspend(self):
        self.instance.run()
        self.assertIn("close", self.events)
        self.assertNotIn("suspend", self.events)
        self.assertEqual(self.runtime.values[-1]["reason"], "lease-expired")

    def test_keepalive_every_five_seconds_extends_but_never_rearms(self):
        self.instance.armed = True
        self.instance.value["epoch"] = "c" * 32
        for _ in range(6):
            self.clock.now += guard.POLL_NS
            self.channel.frames = [[{"v": 1, "op": "keepalive", "epoch": "c" * 32}]]
            self.instance.pump()
        self.assertEqual(self.instance.deadline, self.clock() + guard.LEASE_NS)
        self.assertNotIn("acquire", self.events)

    def test_late_keepalive_does_not_resurrect_expired_lease(self):
        self.instance.armed = True
        self.instance.value["epoch"] = "c" * 32
        self.clock.now = self.instance.deadline
        self.channel.frames = [[{"v": 1, "op": "keepalive", "epoch": "c" * 32}]]
        with self.assertRaises(guard.Revoked):
            self.instance.pump()

    def test_foreign_prototype_inhibitor_refuses_without_acquisition(self):
        self.platform.rows = [
            ("handle-lid-switch", "Arcana remote availability", "old", "block", 0, 9)
        ]
        self.instance.run()
        self.assertNotIn("acquire", self.events)

    def test_acquisition_cancel_never_advertises_on(self):
        self.platform.after_acquire = lambda: self.channel.frames.append(
            guard.Revoked("control-eof")
        )
        self.instance.run()
        self.assertNotIn("on", self.events)
        self.assertEqual(self.events[-3:], ["close", "off", "unlock"])
        self.assertNotIn("suspend", self.events)

    def test_server_accepted_acquisition_timeout_remains_unknown(self):
        self.platform.after_acquire = Mock(side_effect=TimeoutError("lost Inhibit reply"))
        self.instance.run()
        self.assertEqual(self.events, ["lock", "pending", "acquire", "unknown", "unlock"])
        self.assertIsNone(self.instance.fd)
        self.close.assert_not_called()
        final = self.runtime.values[-1]
        self.assertEqual(final["reason"], "acquisition-unknown")
        self.assertIsNone(final["inhibitor_held"])
        self.assertIsNotNone(final["guard"])
        self.assertGreater(final["revision"], self.runtime.values[-2]["revision"])
        self.assertEqual(self.channel.values[-1], final)
        self.assertEqual(
            self.platform.observe(True)["rows"], [guard.own_row(final["epoch"], os.getpid())]
        )

    def test_31_to_30_postacquire_releases_then_requests_once(self):
        self.reader.side_effect = [{"BAT0": 31}, {"BAT0": 31}, {"BAT0": 30}]
        self.instance.run()
        self.assertEqual(
            self.events, ["lock", "pending", "acquire", "close", "suspend", "off", "unlock"]
        )
        self.assertEqual(self.runtime.values[-1]["suspend_result"], "accepted")

    def test_30_and_29_before_acquisition_do_not_suspend(self):
        for percent in (30, 29):
            with self.subTest(percent=percent):
                self.reader.return_value = {"BAT0": percent}
                self.channel.frames = [[arm()]]
                guard.Guard(self.platform, self.channel, self.runtime, DIGEST).run()
                self.assertNotIn("acquire", self.events)
                self.assertNotIn("suspend", self.events)

    def test_multiple_batteries_all_must_be_safe(self):
        self.reader.return_value = {"BAT0": 90, "BAT1": 30}
        self.instance.run()
        self.assertNotIn("acquire", self.events)

    def test_invalid_runtime_battery_is_cutoff(self):
        self.reader.side_effect = [
            {"BAT0": 31},
            {"BAT0": 31},
            guard.BatteryError("battery-data-invalid"),
        ]
        self.instance.run()
        self.assertIn("suspend", self.events)
        self.assertEqual(self.runtime.values[-1]["reason"], "battery-data-invalid")

    def test_sleep_strong_and_weak_block_suspend(self):
        for mode in ("block", "block-weak"):
            with self.subTest(mode=mode):
                self.events.clear()
                self.platform.epoch = None
                self.platform.rows = [("sleep:idle", "other", "why", mode, 1000, 2)]
                self.reader.side_effect = [{"BAT0": 31}, {"BAT0": 31}, {"BAT0": 30}]
                self.channel.frames = [[arm()]]
                guard.Guard(self.platform, self.channel, self.runtime, DIGEST).run()
                self.assertNotIn("suspend", self.events)
                self.assertEqual(self.runtime.values[-1]["suspend_result"], "blocked")

    def test_open_lid_at_cutoff_does_not_suspend(self):
        self.platform.closed = False
        self.reader.side_effect = [{"BAT0": 31}, {"BAT0": 31}, {"BAT0": 30}]
        self.instance.run()
        self.assertNotIn("suspend", self.events)

    def test_revocation_after_cutoff_query_prevents_suspend(self):
        self.reader.side_effect = [{"BAT0": 31}, {"BAT0": 31}, {"BAT0": 30}]

        def revoke():
            if "close" in self.events:
                self.channel.frames.append(guard.Revoked("control-eof"))

        self.platform.before_observe = revoke
        self.instance.run()
        self.assertNotIn("suspend", self.events)

    def test_owner_replacement_and_inhibitor_loss_do_not_suspend(self):
        def replace():
            if self.platform.epoch:
                raise guard.Refusal("bus-owner-changed")

        self.platform.before_observe = replace
        self.instance.run()
        self.assertNotIn("suspend", self.events)
        self.assertNotIn("on", self.events)

    def test_fd_close_failure_is_unknown_not_off(self):
        self.stop_on()
        self.close.side_effect = OSError("mock close failure")
        self.instance.run()
        self.assertEqual(self.runtime.values[-1]["state"], "unknown")
        self.assertIsNone(self.runtime.values[-1]["inhibitor_held"])
        self.assertNotIn("off", self.events)
        self.assertNotIn("suspend", self.events)
        self.assertGreater(self.runtime.values[-1]["revision"], self.runtime.values[-2]["revision"])

    def test_inhibitor_loss_never_reacquires(self):
        def lose():
            if self.platform.epoch:
                self.platform.epoch = None

        self.platform.before_observe = lose
        self.instance.run()
        self.assertEqual(self.events.count("acquire"), 1)
        self.assertNotIn("on", self.events)
        self.assertNotIn("suspend", self.events)

    def test_revocation_immediately_before_suspend(self):
        self.instance.fd = 91
        self.channel.frames = []
        count = 0

        def pump(timeout=0):
            nonlocal count
            count += 1
            if count == 4:
                raise guard.Revoked("owner-off")

        with patch.object(self.instance, "pump", side_effect=pump):
            with self.assertRaises(guard.Revoked):
                self.instance.cutoff()
        self.assertIn("close", self.events)
        self.assertNotIn("suspend", self.events)

    def test_control_processed_while_readonly_sample_pending(self):
        entered, finish = threading.Event(), threading.Event()

        def blocking():
            entered.set()
            if not finish.wait(2):
                raise AssertionError("mock worker not released")

        self.platform.before_observe = blocking
        self.instance.armed = True
        self.instance.fd = 91

        def cancel():
            if entered.is_set():
                self.channel.frames = [guard.Revoked("control-eof")]
                finish.set()

        self.channel.callback = cancel
        with self.assertRaises(guard.Revoked):
            self.instance.observe()
        self.assertIn("close", self.events)
        self.assertTrue(finish.is_set())


class TestProtocol(unittest.TestCase):
    def test_cli_has_no_path_override_and_run_requires_root(self):
        with (
            patch.object(guard.sys, "argv", ["guard", "api-v1", "run", "/caller/path"]),
            patch.object(guard, "Platform") as platform,
        ):
            self.assertEqual(guard.main(), 2)
            platform.assert_not_called()
        with (
            patch.object(guard.sys, "argv", ["guard", "api-v1", "run"]),
            patch.object(guard.os, "geteuid", return_value=1000),
            patch.object(guard.os, "set_blocking"),
            patch.object(guard.os, "write"),
            patch.object(guard, "installation") as installation,
        ):
            self.assertEqual(guard.main(), 1)
            installation.assert_not_called()

    def test_bad_json(self):
        for raw in (
            b'{"v":1,"v":1}',
            b'{"v":1.0}',
            b'{"v":NaN}',
            b"[]",
            b"\xff",
            b"{" * 5000,
            '{"v":1}'.encode("utf-16"),
        ):
            with self.subTest(raw=raw[:50]), self.assertRaises(guard.Refusal):
                guard.decode(raw, 4096)

    def test_exact_control_fields_and_integer_not_boolean(self):
        for frame in (
            dict(arm(), v=True),
            dict(arm(), v=1.0),
            dict(arm(), extra=1),
            dict(arm(), op="suspend"),
            dict(arm(), request_id="B" * 32),
        ):
            with self.subTest(frame=frame), self.assertRaises(guard.Refusal):
                guard.control(frame)

    def test_output_bounds(self):
        with self.assertRaises(guard.Refusal):
            guard.encode({"reason": "x" * guard.LIMIT})
        channel = object.__new__(guard.Channel)
        channel.output = b"x" * guard.LIMIT
        with self.assertRaises(guard.Revoked):
            channel.send({"v": 1})

    def test_nonblocking_output_and_eof(self):
        channel = object.__new__(guard.Channel)
        channel.buffer, channel.output, channel.stopped = b"", b"hello", False
        with patch.object(guard.os, "write", side_effect=BlockingIOError):
            channel.flush()
        self.assertEqual(channel.output, b"hello")
        channel.output = b""
        with (
            patch.object(guard.select, "select", return_value=([0], [], [])),
            patch.object(guard.os, "read", return_value=b""),
        ):
            with self.assertRaises(guard.Revoked):
                channel.receive(0)


class TestDisk(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="remote-guard-")
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.addCleanup(patch.stopall)
        patch.object(guard, "POWER_SUPPLY", self.root).start()

    def battery(self, name="BAT0", **fields):
        path = self.root / name
        path.mkdir(exist_ok=True)
        for key, value in ({"type": "Battery", "capacity": "31"} | fields).items():
            (path / key).write_text(value)
        return path

    def test_missing_present_and_scope_are_admitted(self):
        self.battery()
        self.assertEqual(guard.batteries(), {"BAT0": 31})

    def test_disappearance_and_device_reclassification_fail(self):
        self.battery()
        self.battery("BAT1", scope="Device")
        self.assertEqual(guard.batteries(), {"BAT0": 31})
        with self.assertRaises(guard.BatteryError):
            guard.batteries({"BAT1"})
        with self.assertRaises(guard.BatteryError):
            guard.batteries({"BAT2"})

    def test_bad_capacities_and_presence(self):
        for capacity in ("30.0", "nan", "-1", "101", "true", "", "1e2"):
            with self.subTest(capacity=capacity):
                self.battery(capacity=capacity)
                with self.assertRaises(guard.BatteryError):
                    guard.batteries()
        self.battery(present="bad")
        with self.assertRaises(guard.BatteryError):
            guard.batteries()

    def test_entry_overflow(self):
        self.battery()
        for index in range(64):
            path = self.root / str(index)
            path.mkdir()
            (path / "type").write_text("Mains")
        with self.assertRaises(guard.BatteryError):
            guard.batteries()

    def test_safe_route_rejects_user_ownership_writable_mode_and_alias(self):
        path = self.battery() / "capacity"
        for uid, mode, links in ((1000, 0o100644, 1), (0, 0o100666, 1), (0, 0o100644, 2)):
            info = SimpleNamespace(st_uid=uid, st_mode=mode, st_nlink=links)
            with (
                patch.object(Path, "lstat", return_value=info),
                patch.object(Path, "stat", return_value=info),
                patch.object(Path, "resolve", return_value=path),
            ):
                with self.assertRaises(guard.Refusal):
                    guard.trusted_path(path, 0o644)
        info = SimpleNamespace(st_uid=0, st_mode=stat.S_IFLNK | 0o777, st_nlink=1)
        with (
            patch.object(Path, "lstat", return_value=info),
            patch.object(Path, "resolve", return_value=path),
        ):
            with self.assertRaises(guard.Refusal):
                guard.trusted_path(path)

    def test_atomic_state_and_singleton_lock_never_replaced(self):
        runtime_path = self.root / "run"
        patch.object(guard, "RUNTIME", runtime_path).start()
        patch.object(guard, "trusted_path", side_effect=lambda p, *a, **kw: p.stat()).start()
        runtime = guard.Runtime()
        self.addCleanup(runtime.close)
        runtime.open()
        inode = (runtime_path / "lock").stat().st_ino
        other = guard.Runtime()
        with self.assertRaises(BlockingIOError):
            other.open()
        runtime.write({"v": 1})
        runtime.write({"v": 2})
        self.assertEqual((runtime_path / "lock").stat().st_ino, inode)
        self.assertEqual(stat.S_IMODE((runtime_path / "state.json").stat().st_mode), 0o644)
        self.assertEqual(stat.S_IMODE((runtime_path / "lock").stat().st_mode), 0o600)
        self.assertEqual(json.loads((runtime_path / "state.json").read_bytes()), {"v": 2})
        self.assertEqual(sorted(p.name for p in runtime_path.iterdir()), ["lock", "state.json"])

    def test_state_invalid_fields_and_bool_integer_rejected(self):
        self.root.chmod(0o755)
        patch.object(guard, "RUNTIME", self.root).start()
        patch.object(guard, "trusted_path", side_effect=lambda p, *a: p.stat()).start()
        patch.object(guard, "BOOT_ID", self.root / "boot").start()
        (self.root / "boot").write_text(BOOT)
        (self.root / "lock").touch(mode=0o600)
        valid = guard.state_object(DIGEST)
        (self.root / "state.json").write_bytes(guard.encode(valid))
        self.assertEqual(guard.read_state(), valid)
        for key, value in (
            ("revision", True),
            ("extra", 1),
            ("cutoff_percent", 29),
            ("reason", "Not valid"),
            ("source_sha256", "bad"),
        ):
            (self.root / "state.json").write_bytes(guard.encode(dict(valid, **{key: value})))
            with self.subTest(key=key), self.assertRaises(guard.Refusal):
                guard.read_state()


class TestSnapshot(unittest.TestCase):
    def setUp(self):
        self.addCleanup(patch.stopall)
        patch.object(guard, "read_small", return_value=BOOT.encode()).start()
        patch.object(guard, "boottime", return_value=2_000_000_000).start()
        patch.object(guard, "batteries", return_value={"BAT0": 31}).start()
        patch.object(guard, "start_ticks", return_value=42).start()
        self.reader = patch.object(guard, "read_state", return_value=None).start()
        self.platform = FakePlatform([], lambda: 2_000_000_000)

    def on_state(self):
        value = guard.state_object(DIGEST)
        value.update(
            epoch="c" * 32,
            request_id="b" * 32,
            revision=4,
            state="on",
            inhibitor_held=True,
            guard={
                "pid": 9,
                "uid": 0,
                "starttime_ticks": 42,
                "logind_owner": ":1.2",
                "upower_owner": ":1.3",
                "sample_boottime_ns": 1_000_000_000,
            },
        )
        return value

    def test_successful_logind_absence_no_marker_confirms_off(self):
        value = guard.snapshot(self.platform, DIGEST)
        self.assertEqual(value["state"], "off")
        self.assertTrue(value["activation_allowed"])

    def test_missing_state_is_not_off_when_logind_unavailable(self):
        self.platform.before_observe = Mock(side_effect=guard.Refusal("logind-unavailable"))
        self.assertEqual(guard.snapshot(self.platform, DIGEST)["state"], "unknown")

    def test_positive_on_requires_exact_epoch_pid_and_reason(self):
        value = self.on_state()
        self.reader.return_value = value
        self.platform.rows = [guard.own_row(value["epoch"], 9)]
        self.assertEqual(guard.snapshot(self.platform, DIGEST)["state"], "on")
        self.platform.rows = [guard.own_row("d" * 32, 9)]
        self.assertEqual(guard.snapshot(self.platform, DIGEST)["state"], "unknown")

    def test_stale_owner_boot_and_pid_evidence_not_on(self):
        for field, replacement in (
            ("sample_boottime_ns", 20_000_000_000),
            ("logind_owner", ":1.99"),
            ("starttime_ticks", 99),
        ):
            value = self.on_state()
            value["guard"][field] = replacement
            self.reader.return_value = value
            self.platform.rows = [guard.own_row(value["epoch"], 9)]
            with self.subTest(field=field):
                self.assertEqual(guard.snapshot(self.platform, DIGEST)["state"], "unknown")
        value = self.on_state()
        value["boot_id"] = "00000000-0000-0000-0000-000000000000"
        self.reader.return_value = value
        self.assertEqual(guard.snapshot(self.platform, DIGEST)["state"], "unknown")

    def test_live_pending_marker_without_inhibitor_is_unknown(self):
        value = self.on_state()
        value["state"] = "pending"
        self.reader.return_value = value
        self.assertEqual(guard.snapshot(self.platform, DIGEST)["state"], "unknown")

    def test_revision_change_during_observation_is_unknown(self):
        value = self.on_state()
        self.reader.side_effect = [value, dict(value, revision=5)]
        self.assertEqual(guard.snapshot(self.platform, DIGEST)["state"], "unknown")

    def test_final_reason_retained_after_release(self):
        value = guard.state_object(DIGEST)
        value.update(state="off", inhibitor_held=False, reason="battery-cutoff")
        self.reader.return_value = value
        self.assertEqual(guard.snapshot(self.platform, DIGEST)["reason"], "battery-cutoff")

    def test_delayed_row_disappearance_after_release_is_not_off(self):
        value = self.on_state()
        value.update(state="off", inhibitor_held=False, guard=None, reason="owner-off")
        self.reader.return_value = value
        self.platform.rows = [guard.own_row(value["epoch"], 9)]
        pending = guard.snapshot(self.platform, DIGEST)
        self.assertEqual(pending["state"], "unknown")
        self.assertIsNone(pending["inhibitor_held"])
        self.platform.rows = []
        final = guard.snapshot(self.platform, DIGEST)
        self.assertEqual(final["state"], "off")
        self.assertEqual(final["reason"], "owner-off")

    def test_acquisition_unknown_requires_teardown_and_observed_absence(self):
        value = self.on_state()
        value.update(state="unknown", inhibitor_held=None, reason="acquisition-unknown")
        self.reader.return_value = value
        self.assertEqual(guard.snapshot(self.platform, DIGEST)["state"], "unknown")
        self.platform.rows = [guard.own_row(value["epoch"], 9)]
        with patch.object(guard, "start_ticks", side_effect=FileNotFoundError):
            self.assertEqual(guard.snapshot(self.platform, DIGEST)["state"], "unknown")
            self.platform.rows = []
            self.assertEqual(guard.snapshot(self.platform, DIGEST)["state"], "off")


class TestTrustedRoutes(unittest.TestCase):
    def setUp(self):
        directory = SimpleNamespace(st_uid=0, st_mode=stat.S_IFDIR | 0o755, st_nlink=1)
        self.metadata = {
            Path(p): directory for p in ("/", "/usr", "/usr/bin", "/home", "/home/user")
        }
        self.metadata[Path("/usr/bin/python3.14")] = SimpleNamespace(
            st_uid=0, st_mode=stat.S_IFREG | 0o755, st_nlink=1
        )
        self.links = {}
        self.enterContext(
            patch.object(Path, "lstat", autospec=True, side_effect=lambda path: self.metadata[path])
        )
        self.readlink = self.enterContext(
            patch.object(
                Path, "readlink", autospec=True, side_effect=lambda path: Path(self.links[path])
            )
        )
        self.enterContext(
            patch.object(Path, "resolve", side_effect=AssertionError("whole resolution"))
        )

    def link(self, path, target, uid=0):
        self.metadata[Path(path)] = SimpleNamespace(
            st_uid=uid, st_mode=stat.S_IFLNK | 0o777, st_nlink=1
        )
        self.links[Path(path)] = target

    def test_user_owned_intermediate_link_to_trusted_executable_refused(self):
        self.link("/usr/bin/python3", "/home/user/python-link")
        self.link("/home/user/python-link", "/usr/bin/python3.14", uid=1000)
        with self.assertRaisesRegex(guard.Refusal, "unsafe-root-route"):
            guard.trusted_path(Path("/usr/bin/python3"), aliases=True)
        self.assertEqual(self.readlink.call_count, 1)

    def test_writable_intermediate_ancestry_to_trusted_executable_refused(self):
        self.link("/usr/bin/python3", "/home/user/python-link")
        self.link("/home/user/python-link", "/usr/bin/python3.14")
        self.metadata[Path("/home/user")] = SimpleNamespace(
            st_uid=0, st_mode=stat.S_IFDIR | 0o777, st_nlink=1
        )
        with self.assertRaisesRegex(guard.Refusal, "unsafe-root-route"):
            guard.trusted_path(Path("/usr/bin/python3"), aliases=True)
        self.assertEqual(self.readlink.call_count, 1)

    def test_root_relative_absolute_and_directory_aliases_allowed(self):
        self.link("/bin", "usr/bin")
        self.link("/usr/bin/python3", "python-current")
        self.link("/usr/bin/python-current", "/usr/bin/python3.14")
        info = guard.trusted_path(Path("/bin/python3"), aliases=True)
        self.assertEqual(info, self.metadata[Path("/usr/bin/python3.14")])
        self.assertEqual(self.readlink.call_count, 3)

    def test_parent_components_do_not_hide_unsafe_ancestry(self):
        self.link("/usr/bin/python3", "/home/user/../../usr/bin/python3.14")
        self.metadata[Path("/home/user")] = SimpleNamespace(
            st_uid=1000, st_mode=stat.S_IFDIR | 0o755, st_nlink=1
        )
        with self.assertRaisesRegex(guard.Refusal, "unsafe-root-route"):
            guard.trusted_path(Path("/usr/bin/python3"), aliases=True)

    def test_cycle_and_fixed_asset_aliases_refused(self):
        self.link("/usr/bin/python3", "python-current")
        self.link("/usr/bin/python-current", "python3")
        with self.assertRaisesRegex(guard.Refusal, "root-route-loop"):
            guard.trusted_path(Path("/usr/bin/python3"), aliases=True)
        with self.assertRaisesRegex(guard.Refusal, "aliased-root-route"):
            guard.trusted_path(Path("/usr/bin/python3"), 0o755)

    def test_fixed_asset_modes_and_hardlink_rejection_preserved(self):
        path = Path("/usr/bin/python3.14")
        self.assertEqual(guard.trusted_path(path, 0o755), self.metadata[path])
        with self.assertRaisesRegex(guard.Refusal, "unsafe-file-mode"):
            guard.trusted_path(path, 0o644)
        self.metadata[path].st_nlink = 2
        with self.assertRaisesRegex(guard.Refusal, "aliased-root-file"):
            guard.trusted_path(path, 0o755)


class TestGioMarshalling(unittest.TestCase):
    def setUp(self):
        try:
            gi = importlib.import_module("gi")
            gi.require_version("Gio", "2.0")
            self.Gio = importlib.import_module("gi.repository.Gio")
            self.GLib = importlib.import_module("gi.repository.GLib")
        except (ImportError, ValueError) as exc:
            self.skipTest("distro GI unavailable: " + str(exc))
        self.enterContext(
            patch.object(self.Gio, "bus_get_sync", side_effect=AssertionError("host bus forbidden"))
        )
        self.enterContext(
            patch.object(
                self.Gio.DBusConnection,
                "new_for_address_sync",
                side_effect=AssertionError("host bus forbidden"),
            )
        )

    def test_real_fdlist_get_duplicate_and_stolen_originals_closed(self):
        descriptors = self.Gio.UnixFDList.new()

        def cleanup_originals():
            for fd in descriptors.steal_fds():
                os.close(fd)

        self.addCleanup(cleanup_originals)
        read_fd, write_fd = os.pipe()
        self.addCleanup(os.close, read_fd)
        self.addCleanup(os.close, write_fd)
        index = descriptors.append(read_fd)
        originals = descriptors.peek_fds()
        self.assertEqual(len(originals), 1)
        platform = object.__new__(guard.Platform)
        platform.owners = (":1.2", ":1.3")
        platform.Gio, platform.GLib = self.Gio, self.GLib
        platform.bus = Mock()
        platform.bus.call_with_unix_fd_list_sync.return_value = (
            self.GLib.Variant("(h)", (index,)),
            descriptors,
        )
        duplicate = platform.acquire("c" * 32)
        with os.fdopen(duplicate, "rb"):
            self.assertNotIn(duplicate, originals)
            self.assertEqual(descriptors.get_length(), 0)
            os.fstat(duplicate)
            for original in originals:
                with self.assertRaises(OSError):
                    os.fstat(original)
        with self.assertRaises(OSError):
            os.fstat(duplicate)
        parameters = platform.bus.call_with_unix_fd_list_sync.call_args.args[4]
        self.assertEqual(parameters.get_type_string(), "(ssss)")
        self.assertEqual(parameters.unpack(), guard.own_row("c" * 32, os.getpid())[:4])

    def test_real_uint64_suspend_and_getall_variants_without_bus(self):
        platform = object.__new__(guard.Platform)
        platform.owners = (":1.2", ":1.3")
        platform.Gio, platform.GLib = self.Gio, self.GLib
        platform.bus = Mock()
        platform.bus.call_sync.return_value = self.GLib.Variant("()", ())
        platform.suspend()
        parameters = platform.bus.call_sync.call_args.args[4]
        self.assertEqual(parameters.get_type_string(), "(t)")
        self.assertEqual(parameters.get_child_value(0).get_uint64(), 1)
        values = self.GLib.Variant(
            "(a{sv})",
            (
                {
                    "LidIsPresent": self.GLib.Variant("b", True),
                    "HandleLidSwitchExternalPower": self.GLib.Variant("s", ""),
                },
            ),
        )
        self.assertEqual(
            values.unpack(), ({"LidIsPresent": True, "HandleLidSwitchExternalPower": ""},)
        )


class TestBusAdapter(unittest.TestCase):
    def test_installation_hashes_actual_fixed_source_bytes(self):
        policy = (SOURCE / "io.github.jdawson.Attune.RemoteAvailability.policy").read_bytes()
        source = b"standalone trusted source bytes"
        info = SimpleNamespace(st_mode=stat.S_IFREG | 0o755)
        with (
            patch.object(guard, "__file__", str(guard.EXECUTABLE)),
            patch.object(guard, "trusted_path", return_value=info),
            patch.object(
                Path,
                "read_bytes",
                autospec=True,
                side_effect=lambda path: policy if path == guard.POLICY else source,
            ),
        ):
            self.assertEqual(guard.installation(), hashlib.sha256(source).hexdigest())

    def test_bus_calls_no_auto_start_and_two_second_timeout(self):
        platform = object.__new__(guard.Platform)
        platform.GLib = SimpleNamespace(Variant=Mock(), VariantType=SimpleNamespace(new=Mock()))
        platform.Gio = SimpleNamespace(DBusCallFlags=SimpleNamespace(NO_AUTO_START=19))
        platform.bus = Mock()
        reply = platform.bus.call_sync.return_value
        reply.get_size.return_value = 1
        reply.unpack.return_value = ("yes",)
        with patch.object(guard, "boottime", return_value=1_000_000_000):
            platform.deadline = 11_000_000_000
            platform.call(":1.2", "/fixed", guard.LOGIN, "CanSuspend", None, (), "(s)")
            args = platform.bus.call_sync.call_args.args
            self.assertEqual(args[6:8], (19, 2000))
            platform.deadline = 1_000_000_000
            with self.assertRaises(guard.Refusal):
                platform.call(":1.2", "/fixed", guard.LOGIN, "CanSuspend", None, (), "(s)")

    def platform(self, login_changes=None, upower_changes=None, can="yes"):
        platform = object.__new__(guard.Platform)
        platform.owners = None
        platform.deadline = 0
        login = (
            dict.fromkeys(guard.BASELINE, "suspend")
            | {"LidClosed": True, "PreparingForSleep": False, "PreparingForShutdown": False}
            | (login_changes or {})
        )
        upower = {"LidIsPresent": True, "LidIsClosed": True} | (upower_changes or {})

        def call(owner, path, interface, method, signature, args, reply):
            if method == "GetNameOwner":
                return (":1.2" if args[0] == "org.freedesktop.login1" else ":1.3",)
            if method == "Introspect":
                node = ET.Element("node")
                target = LOGIN_FIXTURE if path.endswith("login1") else UPOWER_FIXTURE
                node.append(ET.fromstring(target))
                return (ET.tostring(node, encoding="unicode"),)
            if method == "GetAll":
                return (login if args[0] == guard.LOGIN else upower,)
            if method == "CanSuspend":
                return (can,)
            if method == "ListInhibitors":
                return ([],)
            raise AssertionError("unexpected bus operation " + method)

        platform.call = Mock(side_effect=call)
        return platform

    def test_safe_baseline_empty_external_inherits(self):
        platform = self.platform({"HandleLidSwitchExternalPower": ""})
        value = platform.observe(True)
        self.assertEqual(value["baseline"]["HandleLidSwitchExternalPower"], "")
        self.assertTrue(value["lid_closed"])

    def test_unsafe_baseline_and_preparing_refuse(self):
        for changes in (
            {"HandleLidSwitch": "lock"},
            {"HandleLidSwitchDocked": "poweroff"},
            {"HandleLidSwitchExternalPower": "unknown"},
            {"PreparingForSleep": True},
            {"PreparingForShutdown": True},
            {"LidClosed": "false"},
        ):
            with self.subTest(changes=changes), self.assertRaises(guard.Refusal):
                self.platform(changes).observe(True)

    def test_positive_upower_lid_and_agreement_required(self):
        for changes in ({"LidIsPresent": False}, {"LidIsClosed": False}, {"LidIsPresent": 1}):
            with self.subTest(changes=changes), self.assertRaises(guard.Refusal):
                self.platform(upower_changes=changes).observe(True)

    def test_challenge_only_allowed_for_unprivileged_snapshot(self):
        self.platform(can="challenge").observe(False)
        with self.assertRaises(guard.Refusal):
            self.platform(can="challenge").observe(True)

    def test_fdlist_original_and_duplicate_both_closed(self):
        platform = object.__new__(guard.Platform)
        platform.owners = (":1.2", ":1.3")
        platform.GLib = SimpleNamespace(
            Variant=Mock(return_value="variant"),
            VariantType=SimpleNamespace(new=Mock(return_value="type")),
        )
        platform.Gio = SimpleNamespace(DBusCallFlags=SimpleNamespace(NO_AUTO_START=1))
        descriptors = Mock()
        descriptors.get.return_value = 91
        descriptors.steal_fds.return_value = [81, 82]
        result = Mock()
        result.unpack.return_value = (0,)
        platform.bus = Mock()
        platform.bus.call_with_unix_fd_list_sync.return_value = (result, descriptors)
        with patch.object(guard.os, "close") as close:
            fd = platform.acquire("c" * 32)
            self.assertEqual(fd, 91)
            self.assertEqual([call.args[0] for call in close.call_args_list], [81, 82])
            guard.os.close(fd)
            self.assertEqual(close.call_args_list[-1].args, (91,))
        self.assertEqual(platform.GLib.Variant.call_args.args[0], "(ssss)")
        self.assertEqual(
            platform.GLib.Variant.call_args.args[1], guard.own_row("c" * 32, os.getpid())[:4]
        )

    def test_suspend_only_uint64_one(self):
        platform = object.__new__(guard.Platform)
        platform.owners = (":1.2", ":1.3")
        platform.call = Mock()
        platform.suspend()
        self.assertEqual(platform.call.call_args.args[3:], ("SuspendWithFlags", "(t)", (1,), "()"))

    def test_fdlist_close_failure_attempts_every_original_and_duplicate(self):
        platform = object.__new__(guard.Platform)
        platform.owners = (":1.2", ":1.3")
        platform.GLib = SimpleNamespace(Variant=Mock(), VariantType=SimpleNamespace(new=Mock()))
        platform.Gio = SimpleNamespace(DBusCallFlags=SimpleNamespace(NO_AUTO_START=1))
        result, descriptors = Mock(), Mock()
        result.unpack.return_value = (0,)
        descriptors.get.return_value = 91
        descriptors.steal_fds.return_value = [81, 82]
        platform.bus = Mock()
        platform.bus.call_with_unix_fd_list_sync.return_value = (result, descriptors)
        with patch.object(guard.os, "close", side_effect=[OSError("mock"), None, None]) as close:
            with self.assertRaises(guard.FDCloseError):
                platform.acquire("c" * 32)
            self.assertEqual([call.args[0] for call in close.call_args_list], [81, 82, 91])

    def test_wrong_introspection_signature_refuses(self):
        xml = (
            '<node><interface name="test"><method name="SuspendWithFlags">'
            '<arg type="b"/></method></interface></node>'
        )
        with self.assertRaises(guard.Refusal):
            guard.validate_introspection(xml, "test", {"SuspendWithFlags": ("t", "")}, {})

    def test_policy_exact_authorization_and_no_gui(self):
        policy = ET.parse(SOURCE / "io.github.jdawson.Attune.RemoteAvailability.policy").getroot()
        action = policy.find("action")
        if action is None:
            self.fail("missing policy action")
        defaults = action.find("defaults")
        if defaults is None:
            self.fail("missing policy defaults")
        self.assertEqual(
            {e.tag: e.text for e in defaults},
            {
                "allow_any": "auth_admin",
                "allow_inactive": "auth_admin",
                "allow_active": "auth_admin",
            },
        )
        annotations = action.findall("annotate")
        self.assertEqual(len(annotations), 1)
        self.assertEqual(annotations[0].text, str(guard.EXECUTABLE))


LOGIN_FIXTURE = """<interface name="org.freedesktop.login1.Manager">
<method name="Inhibit"><arg type="s"/><arg type="s"/><arg type="s"/><arg type="s"/>
<arg type="h" direction="out"/></method>
<method name="ListInhibitors"><arg type="a(ssssuu)" direction="out"/></method>
<method name="CanSuspend"><arg type="s" direction="out"/></method>
<method name="SuspendWithFlags"><arg type="t"/></method>
<property name="HandleLidSwitch" type="s" access="read"/>
<property name="HandleLidSwitchExternalPower" type="s" access="read"/>
<property name="HandleLidSwitchDocked" type="s" access="read"/>
<property name="LidClosed" type="b" access="read"/>
<property name="PreparingForSleep" type="b" access="read"/>
<property name="PreparingForShutdown" type="b" access="read"/>
</interface>"""
UPOWER_FIXTURE = """<interface name="org.freedesktop.UPower">
<property name="LidIsPresent" type="b" access="read"/>
<property name="LidIsClosed" type="b" access="read"/>
</interface>"""


if __name__ == "__main__":
    unittest.main()
