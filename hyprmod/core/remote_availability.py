"""Trusted, temporary laptop availability sessions. No GTK or persistence."""

import hashlib
import json
import os
import re
import selectors
import stat
import subprocess
import threading
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

BACKEND = Path("/usr/local/libexec/attune-remote-availability")
POLICY = Path("/usr/share/polkit-1/actions/io.github.jdawson.Attune.RemoteAvailability.policy")
PKEXEC = Path("/usr/bin/pkexec")
INTERPRETER = Path("/usr/bin/python3")
BUILD_ID = "attune-remote-availability-v1"
# The reviewed standalone assets' final digests are supplied by the integration owner.
SOURCE_SHA256 = "7221ada6743dea450a0deaf0bcc0042699d27641cf8efb0e889dacc10bff4820"
POLICY_SHA256 = "c6e11d952a91c7ee8a13bceca90c36dd94c813a687a9ccef78ef33febf55f58b"
LIMIT = 65536
LEASE_NS = 15_000_000_000


class AvailabilityError(ValueError):
    pass


@dataclass(frozen=True)
class GuardIdentity:
    pid: int
    uid: int
    starttime_ticks: int
    logind_owner: str
    upower_owner: str
    sample_boottime_ns: int


@dataclass(frozen=True)
class Battery:
    name: str
    percent: int


@dataclass(frozen=True)
class Snapshot:
    kind: str
    epoch: str | None
    request_id: str | None
    revision: int
    state: str
    inhibitor_held: bool | None
    capability: str
    activation_allowed: bool
    reason: str
    boot_id: str
    observed_boottime_ns: int
    guard: GuardIdentity | None
    batteries: tuple[Battery, ...]
    minimum_percent: int | None
    lid_closed: bool | None
    baseline: tuple[str, str, str] | None
    suspend_result: str


@dataclass(frozen=True)
class View:
    generation: int = 0
    snapshot: Snapshot | None = None
    state: str = "unknown"
    reason: str = "Not observed yet."
    busy: bool = False
    owned: bool = False


def _fields(value: Any, names: str) -> dict[str, Any]:
    if type(value) is not dict or set(value) != set(names.split()):
        raise AvailabilityError("Unexpected protocol fields")
    return value


def _integer(value: Any, minimum: int = 0, maximum: int = 2**63 - 1) -> int:
    if type(value) is not int or not minimum <= value <= maximum:
        raise AvailabilityError("Invalid protocol integer")
    return value


def _text(value: Any, pattern: str) -> str:
    if type(value) is not str or re.fullmatch(pattern, value) is None:
        raise AvailabilityError("Invalid protocol string")
    return value


def _boolean(value: Any, nullable: bool = False) -> bool | None:
    if type(value) is bool or (nullable and value is None):
        return value
    raise AvailabilityError("Invalid protocol boolean")


def _choice(value: Any, choices: str) -> str:
    if type(value) is not str or value not in choices.split():
        raise AvailabilityError("Unknown protocol value")
    return value


def decode(data: bytes) -> dict[str, Any]:
    def pairs(items):
        result = {}
        for key, value in items:
            if key in result:
                raise AvailabilityError("Duplicate JSON field")
            result[key] = value
        return result

    def refuse(_value):
        raise AvailabilityError("Noninteger JSON number")

    if len(data) > LIMIT:
        raise AvailabilityError("Protocol output exceeds 64 KiB")
    try:
        value = json.loads(
            data.decode("utf-8"), object_pairs_hook=pairs, parse_float=refuse, parse_constant=refuse
        )
    except (UnicodeError, ValueError, RecursionError) as exc:
        raise AvailabilityError("Invalid backend JSON") from exc
    if type(value) is not dict:
        raise AvailabilityError("Expected JSON object")
    return value


def _version(obj: dict[str, Any]) -> None:
    if _integer(obj["v"]) != 1 or obj["build_id"] != BUILD_ID:
        raise AvailabilityError("Backend version mismatch")
    if _text(obj["source_sha256"], r"[0-9a-f]{64}") != SOURCE_SHA256:
        raise AvailabilityError("Backend source digest mismatch")


def parse_hello(data: bytes) -> int:
    obj = _fields(decode(data), "v kind build_id source_sha256 pid")
    _version(obj)
    if obj["kind"] != "hello":
        raise AvailabilityError("Expected backend hello")
    return _integer(obj["pid"], 1)


def parse_snapshot(data: bytes, *, boot_id: str, now_ns: int) -> Snapshot:
    obj = _fields(
        decode(data),
        "v kind build_id source_sha256 epoch request_id revision state "
        "inhibitor_held capability activation_allowed reason boot_id observed_boottime_ns "
        "guard batteries minimum_percent cutoff_percent lid_closed baseline suspend_result",
    )
    _version(obj)
    kind = _choice(obj["kind"], "snapshot state")
    epoch = None if obj["epoch"] is None else _text(obj["epoch"], r"[0-9a-f]{32}")
    request = None if obj["request_id"] is None else _text(obj["request_id"], r"[0-9a-f]{32}")
    revision = _integer(obj["revision"])
    state = _choice(obj["state"], "off pending on unknown")
    held = _boolean(obj["inhibitor_held"], True)
    capability = _choice(obj["capability"], "supported unsupported unavailable")
    allowed = _boolean(obj["activation_allowed"])
    reason = _text(obj["reason"], r"[a-z][a-z0-9]*(?:-[a-z0-9]+)*")
    if len(reason) > 128:
        raise AvailabilityError("Backend reason too long")
    boot = _text(obj["boot_id"], r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}")
    observed = _integer(obj["observed_boottime_ns"])
    if boot != boot_id or not 0 <= now_ns - observed < LEASE_NS:
        raise AvailabilityError("Stale or different-boot observation")
    guard = None
    if obj["guard"] is not None:
        raw = _fields(
            obj["guard"], "pid uid starttime_ticks logind_owner upower_owner sample_boottime_ns"
        )
        guard = GuardIdentity(
            _integer(raw["pid"], 1),
            _integer(raw["uid"], 0, 0),
            _integer(raw["starttime_ticks"]),
            _text(raw["logind_owner"], r":[0-9]+\.[0-9]+"),
            _text(raw["upower_owner"], r":[0-9]+\.[0-9]+"),
            _integer(raw["sample_boottime_ns"]),
        )
        if (
            not 0 <= now_ns - guard.sample_boottime_ns < LEASE_NS
            or guard.sample_boottime_ns > observed
        ):
            raise AvailabilityError("Stale guard sample")
    if type(obj["batteries"]) is not list or len(obj["batteries"]) > 64:
        raise AvailabilityError("Invalid battery inventory")
    batteries = []
    for raw in obj["batteries"]:
        raw = _fields(raw, "name percent")
        batteries.append(
            Battery(_text(raw["name"], r"[A-Za-z0-9_.:-]{1,255}"), _integer(raw["percent"], 0, 100))
        )
    if len({b.name for b in batteries}) != len(batteries):
        raise AvailabilityError("Duplicate battery")
    minimum = None if obj["minimum_percent"] is None else _integer(obj["minimum_percent"], 0, 100)
    if minimum != min((b.percent for b in batteries), default=None):
        raise AvailabilityError("Inconsistent battery minimum")
    if _integer(obj["cutoff_percent"]) != 30:
        raise AvailabilityError("Unexpected cutoff")
    lid = _boolean(obj["lid_closed"], True)
    baseline = None
    if obj["baseline"] is not None:
        raw = _fields(
            obj["baseline"], "HandleLidSwitch HandleLidSwitchExternalPower HandleLidSwitchDocked"
        )
        if any(type(v) is not str or len(v) > 128 for v in raw.values()):
            raise AvailabilityError("Invalid baseline")
        baseline = (
            raw["HandleLidSwitch"],
            raw["HandleLidSwitchExternalPower"],
            raw["HandleLidSwitchDocked"],
        )
    suspend = _choice(
        obj["suspend_result"], "not-requested pending accepted blocked failed unknown"
    )
    if state == "on" and (held is not True or guard is None or epoch is None or request is None):
        raise AvailabilityError("Inconsistent On evidence")
    if state == "off" and (held is not False or guard is not None):
        raise AvailabilityError("Off without confirmed inhibitor release")
    if state == "pending" and (epoch is None or request is None or guard is None or held is True):
        raise AvailabilityError("Inconsistent Pending evidence")
    if (allowed or state == "on") and (
        capability != "supported"
        or minimum is None
        or minimum <= 30
        or baseline is None
        or baseline[0] not in ("suspend", "ignore")
        or baseline[1] not in ("", "suspend", "ignore")
        or baseline[2] not in ("suspend", "ignore")
        or lid is None
    ):
        raise AvailabilityError("Inconsistent activation capability")
    if allowed and state != "off":
        raise AvailabilityError("Activation allowed outside Off")
    if (epoch is None) != (request is None) or (epoch is None) != (revision == 0):
        raise AvailabilityError("Inconsistent epoch identity")
    return Snapshot(
        kind,
        epoch,
        request,
        revision,
        state,
        held,
        capability,
        bool(allowed),
        reason,
        boot,
        observed,
        guard,
        tuple(batteries),
        minimum,
        lid,
        baseline,
        suspend,
    )


def _safe_route(path: Path, *, executable: bool = False, links: bool = False) -> None:
    if not path.is_absolute():
        raise AvailabilityError("Installed route must be absolute")
    pending = list(path.parts[1:])
    entry = Path("/")
    hops = 0
    while True:
        info = entry.lstat()
        is_link = stat.S_ISLNK(info.st_mode)
        if info.st_uid != 0 or (not is_link and info.st_mode & 0o022):
            raise AvailabilityError(f"Unsafe installed ownership or permissions: {entry}")
        if is_link:
            if not links:
                raise AvailabilityError(f"Installed symlink refused: {entry}")
            hops += 1
            if hops > 40:
                raise AvailabilityError("Installed symlink cycle or excessive link hops")
            target = entry.readlink()
            # Resolve only this hop. Fully resolving here would skip untrusted links/parents.
            pending = list(target.parts[1:] if target.is_absolute() else target.parts) + pending
            entry = Path("/") if target.is_absolute() else entry.parent
            continue
        if pending:
            if not stat.S_ISDIR(info.st_mode):
                raise AvailabilityError(f"Unsafe installed ancestor: {entry}")
            part = pending.pop(0)
            entry = entry.parent if part == ".." else entry / part
            continue
        if not stat.S_ISREG(info.st_mode) or (executable and not info.st_mode & 0o111):
            raise AvailabilityError(f"Installed file unavailable: {entry}")
        return


def verify_installation() -> None:
    try:
        for path, digest in ((BACKEND, SOURCE_SHA256), (POLICY, POLICY_SHA256)):
            _safe_route(path, executable=path == BACKEND)
            with path.open("rb") as source:
                data = source.read(1024 * 1024 + 1)
            if len(data) > 1024 * 1024 or hashlib.sha256(data).hexdigest() != digest:
                raise AvailabilityError(f"Installed asset digest mismatch: {path}")
            if path == BACKEND and not data.startswith(b"#!/usr/bin/python3 -I\n"):
                raise AvailabilityError("Backend must use the isolated distro interpreter")
        _safe_route(INTERPRETER, executable=True, links=True)
        _safe_route(PKEXEC, executable=True, links=True)
    except (OSError, AvailabilityError) as exc:
        raise AvailabilityError(
            f"{exc}. Trusted backend unavailable. Ask an administrator to review "
            "and install the exact Attune backend and feature policy."
        ) from exc


def _clock() -> int:
    return time.clock_gettime_ns(time.CLOCK_BOOTTIME)


def on_remaining_ns(view: View) -> int:
    guard = view.snapshot.guard if view.snapshot is not None else None
    if view.state != "on" or guard is None:
        return 0
    age = _clock() - guard.sample_boottime_ns
    return max(0, LEASE_NS - age) if age >= 0 else 0


def fresh_view(view: View) -> View:
    if view.state == "on" and on_remaining_ns(view) == 0:
        return replace(view, state="unknown", reason="On observation expired. Refresh to observe.")
    return view


def _parse_current(data: bytes) -> Snapshot:
    boot = Path("/proc/sys/kernel/random/boot_id").read_text().strip()
    snapshot = parse_snapshot(data, boot_id=boot, now_ns=_clock())
    guard = snapshot.guard
    if guard is not None and snapshot.state in ("on", "pending"):
        process = Path(f"/proc/{guard.pid}")
        fields = (process / "stat").read_text().rsplit(")", 1)[1].split()
        if process.stat().st_uid != 0 or int(fields[19]) != guard.starttime_ticks:
            raise AvailabilityError("Guard process identity changed")
    return snapshot


def observe() -> Snapshot:
    deadline = time.monotonic() + 10
    verify_installation()
    if time.monotonic() >= deadline:
        raise AvailabilityError("Read-only snapshot installation verification timed out")
    process = subprocess.Popen(
        [str(BACKEND), "api-v1", "snapshot"],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    output = bytearray()
    errors = 0
    try:
        with selectors.DefaultSelector() as poll:
            for stream in (process.stdout, process.stderr):
                if stream is not None:
                    os.set_blocking(stream.fileno(), False)
                    poll.register(stream, selectors.EVENT_READ)
            while poll.get_map():
                if time.monotonic() >= deadline:
                    raise AvailabilityError("Read-only snapshot timed out")
                for key, _ in poll.select(min(0.1, max(0, deadline - time.monotonic()))):
                    chunk = os.read(key.fd, 8192)
                    if not chunk:
                        poll.unregister(key.fileobj)
                    elif key.fileobj is process.stdout:
                        output.extend(chunk)
                    else:
                        errors += len(chunk)
                    if len(output) > LIMIT or errors > LIMIT:
                        raise AvailabilityError("Backend snapshot output overflow")
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise AvailabilityError("Read-only snapshot timed out")
            if process.wait(timeout=remaining) != 0:
                raise AvailabilityError("Backend snapshot failed")
        sample = _parse_current(bytes(output))
        if sample.kind != "snapshot":
            raise AvailabilityError("Expected read-only snapshot")
        if time.monotonic() >= deadline:
            raise AvailabilityError("Read-only snapshot timed out")
        return sample
    finally:
        # Only this read-only child is cancellable by termination.
        if process.poll() is None:
            process.kill()
        process.wait()
        for stream in (process.stdout, process.stderr):
            if stream is not None:
                stream.close()


class Controller:
    def __init__(self, *, enabled: bool = True):
        self.view = View()
        self._enabled = enabled
        self._lock = threading.RLock()
        self._listeners: list[Callable[[View], None]] = []
        self._closed = False
        self._reading = False
        self._worker: threading.Thread | None = None
        self._revoke = threading.Event()
        self._expiry: threading.Timer | None = None

    def subscribe(self, callback: Callable[[View], None]) -> Callable[[], None]:
        with self._lock:
            self._listeners.append(callback)

        def unsubscribe():
            with self._lock:
                if callback in self._listeners:
                    self._listeners.remove(callback)

        return unsubscribe

    def _publish(self, **changes) -> None:
        with self._lock:
            self.view = fresh_view(
                replace(self.view, generation=self.view.generation + 1, **changes)
            )
            self._schedule_expiry()
            for callback in tuple(self._listeners):
                try:
                    callback(self.view)
                except Exception:
                    # A detached UI subscriber cannot abandon an owned privileged child.
                    continue

    def _schedule_expiry(self) -> None:
        if self._expiry is not None:
            self._expiry.cancel()
            self._expiry = None
        if not self._closed and self.view.state == "on":
            # Short waits notice CLOCK_BOOTTIME jumps after resume, without observing the system.
            self._expiry = threading.Timer(
                min(1, max(0.001, on_remaining_ns(self.view) / 1e9)), self._expire
            )
            self._expiry.start()

    def _expire(self) -> None:
        with self._lock:
            if self._closed:
                return
            current = fresh_view(self.view)
            if current.state != self.view.state:
                self._publish(state=current.state, reason=current.reason)
            else:
                self._schedule_expiry()

    def refresh(self) -> None:
        with self._lock:
            if self._closed or self._reading or not self._enabled:
                return
            self._reading = True
            self._publish(busy=True)

        def read():
            try:
                snapshot = observe()
                with self._lock:
                    if not self._closed and self._worker is None:
                        self._publish(
                            snapshot=snapshot, state=snapshot.state, reason=snapshot.reason
                        )
            except Exception as exc:
                with self._lock:
                    if not self._closed:
                        self._publish(snapshot=None, state="unknown", reason=str(exc))
            finally:
                with self._lock:
                    self._reading = False
                    self._publish(busy=self._worker is not None)

        try:
            threading.Thread(target=read, daemon=False).start()
        except Exception as exc:
            with self._lock:
                self._reading = False
                self._publish(state="unknown", reason=str(exc), busy=False)

    def turn_on(self, generation: int) -> None:
        with self._lock:
            snapshot = self.view.snapshot
            if (
                not self._enabled
                or self._closed
                or self._reading
                or self._worker is not None
                or generation != self.view.generation
                or snapshot is None
                or not snapshot.activation_allowed
                or self.view.state != "off"
            ):
                return
            self._revoke = threading.Event()
            try:
                self._worker = threading.Thread(target=self._session, daemon=False)
                self._publish(
                    state="pending", reason="Authorization pending", busy=True, owned=True
                )
                self._worker.start()
            except Exception as exc:
                self._worker = None
                self._publish(state="unknown", reason=str(exc), busy=False, owned=False)

    def turn_off(self) -> None:
        with self._lock:
            if self._worker is not None:
                self._revoke.set()
                self._publish(state="unknown", reason="Release requested; awaiting confirmation")

    def close(self) -> None:
        with self._lock:
            self._closed = True
            if self._expiry is not None:
                self._expiry.cancel()
                self._expiry = None
            self._revoke.set()
            self._listeners.clear()
            if self._worker is not None:
                self._publish(state="unknown", reason="Attune closing; release requested")

    def _session(self) -> None:
        process = None
        control = None
        epoch = None
        armed = False
        request = uuid.uuid4().hex
        revision = -1
        identity = None
        terminal = False
        previous_state: str | None = None
        terminal_sample = None
        candidate: Snapshot | None = None
        verified: Snapshot | None = None
        verified_matched = False
        checked: list[tuple[Snapshot, Snapshot | None, str | None]] = []
        check_worker: threading.Thread | None = None
        check_revision = -1
        confirmed_revision = -1
        failure = "Guard ended without confirmed release"

        def postcheck(initiator: Snapshot) -> None:
            try:
                checked.append((initiator, observe(), None))
            except Exception as exc:
                checked.append((initiator, None, str(exc)))

        try:
            fresh = observe()
            if not fresh.activation_allowed or fresh.state != "off":
                raise AvailabilityError("Fresh preflight refused activation")
            verify_installation()
            with self._lock:
                if self._closed or self._revoke.is_set():
                    self._publish(state="unknown", reason="Activation cancelled before launch")
                    return
                process = subprocess.Popen(
                    [str(PKEXEC), "--disable-internal-agent", str(BACKEND), "api-v1", "run"],
                    stdin=subprocess.PIPE,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                )
            control = process.stdin
            pending = bytearray()
            incoming = bytearray()
            stderr_size = 0
            hello = False
            pid: int | None = None
            next_keepalive = _clock() + 5_000_000_000
            deadline = _clock() + LEASE_NS
            with selectors.DefaultSelector() as poll:
                for stream in (process.stdout, process.stderr, control):
                    if stream is not None:
                        os.set_blocking(stream.fileno(), False)
                for stream in (process.stdout, process.stderr):
                    if stream is not None:
                        poll.register(stream, selectors.EVENT_READ)
                while poll.get_map() or process.poll() is None:
                    revoked = self._revoke.is_set() or self._closed
                    if checked:
                        initiator, post, error = checked.pop(0)
                        if not revoked and not terminal:
                            if (
                                error is not None
                                or post is None
                                or post.state != "on"
                                or post.inhibitor_held is not True
                                or post.epoch != initiator.epoch
                                or post.request_id != request
                                or post.boot_id != initiator.boot_id
                                or post.revision < initiator.revision
                                or post.guard is None
                                or initiator.guard is None
                                or replace(post.guard, sample_boottime_ns=0)
                                != replace(initiator.guard, sample_boottime_ns=0)
                                or post.guard.sample_boottime_ns
                                < initiator.guard.sample_boottime_ns
                                or (
                                    post.revision == initiator.revision
                                    and replace(
                                        post,
                                        kind=initiator.kind,
                                        observed_boottime_ns=initiator.observed_boottime_ns,
                                    )
                                    != initiator
                                )
                                or (
                                    candidate is not None
                                    and post.revision == candidate.revision
                                    and replace(
                                        post,
                                        kind=candidate.kind,
                                        observed_boottime_ns=candidate.observed_boottime_ns,
                                    )
                                    != candidate
                                )
                            ):
                                raise AvailabilityError(error or "On postcheck did not match guard")
                            if verified is None or post.revision > verified.revision:
                                verified = post
                                verified_matched = post.revision == initiator.revision or (
                                    candidate is not None and post.revision == candidate.revision
                                )
                    if not revoked and not terminal and candidate is not None:
                        # A newer snapshot waits for a matching frame; an older completed check
                        # remains evidence for its own revision, not a contradiction of the next On.
                        if (
                            verified is not None
                            and verified_matched
                            and verified.revision <= candidate.revision
                            and verified.revision > confirmed_revision
                        ):
                            with self._lock:
                                if not self._closed and not self._revoke.is_set():
                                    self._publish(
                                        snapshot=verified, state="on", reason=verified.reason
                                    )
                                    confirmed_revision = verified.revision
                        if candidate.revision > check_revision and (
                            check_worker is None or not check_worker.is_alive()
                        ):
                            check_revision = candidate.revision
                            check_worker = threading.Thread(
                                target=postcheck, args=(candidate,), daemon=False
                            )
                            check_worker.start()
                    now = _clock()
                    if revoked or now >= deadline:
                        if not revoked:
                            failure = "Guard response timed out; lease revoked, release unconfirmed"
                            self._publish(snapshot=None, state="unknown", reason=failure)
                        self._revoke.set()
                        if control is not None:
                            if epoch is not None and not pending:
                                frame = json.dumps({"v": 1, "op": "off", "epoch": epoch}) + "\n"
                                try:
                                    os.write(control.fileno(), frame.encode())
                                except (BlockingIOError, BrokenPipeError):
                                    pass
                            control.close()
                            control = None
                            if not armed and process.poll() is None:
                                # No arm was queued, and every late child now receives control EOF.
                                process.terminate()
                        pending.clear()
                    elif epoch is not None and now >= next_keepalive and not pending:
                        pending.extend(
                            (
                                json.dumps({"v": 1, "op": "keepalive", "epoch": epoch}) + "\n"
                            ).encode()
                        )
                        next_keepalive = now + 5_000_000_000
                    if control is not None and pending:
                        try:
                            with self._lock:
                                if not self._closed and not self._revoke.is_set():
                                    sent = os.write(control.fileno(), pending)
                                    del pending[:sent]
                        except BlockingIOError:
                            pass
                        except BrokenPipeError:
                            self._revoke.set()
                    for key, _ in poll.select(0.05):
                        chunk = bytearray()
                        ended = False
                        while len(chunk) <= LIMIT:
                            try:
                                part = os.read(key.fd, 8192)
                            except BlockingIOError:
                                break
                            if not part:
                                ended = True
                                break
                            chunk.extend(part)
                        if ended:
                            poll.unregister(key.fileobj)
                            if key.fileobj is process.stdout:
                                self._revoke.set()
                                if not terminal:
                                    self._publish(snapshot=None, state="unknown", reason=failure)
                        if not chunk:
                            continue
                        if key.fileobj is process.stderr:
                            stderr_size += len(chunk)
                            if stderr_size > LIMIT:
                                failure = "Guard stderr overflow; release unconfirmed"
                                self._revoke.set()
                                self._publish(snapshot=None, state="unknown", reason=failure)
                            continue
                        if self._revoke.is_set() and not hello:
                            # Still drain, but never let a late hello authorize an arm.
                            continue
                        incoming.extend(chunk)
                        if len(incoming) > LIMIT:
                            raise AvailabilityError("Guard output overflow")
                        while b"\n" in incoming:
                            frame, _, rest = incoming.partition(b"\n")
                            incoming = bytearray(rest)
                            if not hello:
                                pid = parse_hello(bytes(frame))
                                verify_installation()
                                with self._lock:
                                    if self._closed or self._revoke.is_set():
                                        continue
                                    pending.extend(
                                        (
                                            json.dumps(
                                                {
                                                    "v": 1,
                                                    "op": "arm",
                                                    "request_id": request,
                                                    "expected_build_id": BUILD_ID,
                                                    "expected_source_sha256": SOURCE_SHA256,
                                                }
                                            )
                                            + "\n"
                                        ).encode()
                                    )
                                    armed = True
                                hello = True
                                deadline = _clock() + LEASE_NS
                                continue
                            sample = _parse_current(bytes(frame))
                            if (
                                sample.kind != "state"
                                or sample.request_id != request
                                or sample.epoch is None
                                or sample.revision <= revision
                                or (epoch is not None and sample.epoch != epoch)
                                or (sample.guard is not None and sample.guard.pid != pid)
                            ):
                                raise AvailabilityError("Unmatched or stale guard state")
                            if identity is not None and sample.guard is not None:
                                current = replace(sample.guard, sample_boottime_ns=0)
                                if current != identity:
                                    raise AvailabilityError("Guard identity changed")
                            if sample.guard is not None:
                                identity = replace(sample.guard, sample_boottime_ns=0)
                            if (
                                terminal
                                or (previous_state == "on" and sample.state == "pending")
                                or (previous_state is None and sample.state == "on")
                            ):
                                raise AvailabilityError("Invalid guard state transition")
                            if verified is not None and sample.revision == verified.revision:
                                if (
                                    replace(
                                        verified,
                                        kind=sample.kind,
                                        observed_boottime_ns=sample.observed_boottime_ns,
                                    )
                                    != sample
                                ):
                                    raise AvailabilityError(
                                        "Guard state contradicted its postcheck"
                                    )
                                verified_matched = True
                            if self._revoke.is_set() and sample.state != "off":
                                continue
                            epoch, revision = sample.epoch, sample.revision
                            previous_state = sample.state
                            deadline = _clock() + LEASE_NS
                            terminal = sample.state in ("off", "unknown")
                            with self._lock:
                                if sample.state == "off":
                                    terminal_sample = sample
                                    self._publish(state="unknown", reason="Verifying release")
                                elif sample.state == "on":
                                    candidate = sample
                                else:
                                    self._publish(
                                        snapshot=sample, state=sample.state, reason=sample.reason
                                    )
                            if terminal:
                                self._revoke.set()
                code = process.wait()
                if not armed:
                    # pkexec(1): 126 is dismissed authentication; 127 is denial or an error.
                    # Once arm may have been sent, neither status proves inhibitor release.
                    failure = {
                        126: "Authorization cancelled",
                        127: "Authorization denied or failed",
                    }.get(code, "Authorization ended before arm")
                if not terminal:
                    self._publish(snapshot=None, state="unknown", reason=failure)
                elif terminal_sample is not None:
                    post = observe()
                    if (
                        post.state != "off"
                        or post.epoch != terminal_sample.epoch
                        or post.request_id != request
                        or post.revision != terminal_sample.revision
                    ):
                        raise AvailabilityError("Release postcheck did not match the owned session")
                    self._publish(snapshot=post, state="off", reason=post.reason)
        except Exception as exc:
            self._publish(snapshot=None, state="unknown", reason=str(exc))
        finally:
            self._revoke.set()
            if control is not None:
                control.close()
            if process is not None:
                # A possibly armed guard is never killed, even after timeout or malformed output.
                # Closing control revokes its lease; retain ownership through drain and reap.
                try:
                    with selectors.DefaultSelector() as drain:
                        for stream in (process.stdout, process.stderr):
                            if stream is not None and not stream.closed:
                                os.set_blocking(stream.fileno(), False)
                                drain.register(stream, selectors.EVENT_READ)
                        while drain.get_map():
                            for key, _ in drain.select(0.1):
                                try:
                                    chunk = os.read(key.fd, 8192)
                                except BlockingIOError:
                                    continue
                                if not chunk:
                                    drain.unregister(key.fileobj)
                except OSError as exc:
                    self._publish(snapshot=None, state="unknown", reason=f"Drain failed: {exc}")
                finally:
                    for stream in (process.stdout, process.stderr):
                        if stream is not None:
                            stream.close()
                    process.wait()
            if check_worker is not None:
                check_worker.join()
            with self._lock:
                self._worker = None
                self._publish(busy=self._reading, owned=False)
