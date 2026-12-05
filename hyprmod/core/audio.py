"""Transient pactl observations and explicit default-output selection. No saved state."""

import json
import os
import re
import selectors
import subprocess
import threading
import time
from dataclasses import dataclass
from datetime import UTC, datetime

_MAX_OUTPUT = 1024 * 1024
_MAX_STDERR = 64 * 1024
_READ_SECONDS = 5.0
_WRITE_SECONDS = 3.0
_CLEANUP_SECONDS = 0.5
_NAME = re.compile(r"[A-Za-z0-9_.-]+")


@dataclass(frozen=True)
class AudioSink:
    index: int
    name: str
    description: str
    available: bool


@dataclass(frozen=True)
class AudioSnapshot:
    sinks: tuple[AudioSink, ...]
    default_name: str | None
    observed_at: str


class AudioError(Exception):
    """An audio observation failed, or a selection could not be verified."""


def _check_cancel(cancel_event: threading.Event | None) -> None:
    if cancel_event is not None and cancel_event.is_set():
        raise AudioError("Audio operation cancelled.")


def _run(argv: list[str], cancel_event: threading.Event | None, deadline: float) -> bytes:
    _check_cancel(cancel_event)
    if time.monotonic() >= deadline:
        raise AudioError("Audio operation timed out.")
    env = {**os.environ, "LC_ALL": "C"}
    server = env.get("PULSE_SERVER")
    if not server:
        runtime = env.get("XDG_RUNTIME_DIR")
        if not runtime or not os.path.isabs(runtime):
            raise AudioError(
                "Audio requires a nonempty PULSE_SERVER or an absolute XDG_RUNTIME_DIR. "
                "No audio server was contacted or started."
            )
        server = "unix:" + os.path.join(runtime, "pulse", "native")
    if not server.strip() or "\x00" in server:
        raise AudioError("Invalid audio server endpoint. No audio server was contacted or started.")
    # v17.0 pulse/context.c: pa_context_connect disables autospawn for an explicit server.
    # Deliberately bypass client.conf default-server and implicit home/runtime discovery.
    command = [argv[0], "--server=" + server, *argv[1:]]
    try:
        process = subprocess.Popen(
            command,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env=env,
            shell=False,
        )
    except OSError as exc:
        raise AudioError(
            "Could not start pactl. Check that PulseAudio's pactl is installed."
        ) from exc

    stdout = bytearray()
    stderr = bytearray()
    try:
        with selectors.DefaultSelector() as selector:
            for stream, buffer, limit in (
                (process.stdout, stdout, _MAX_OUTPUT),
                (process.stderr, stderr, _MAX_STDERR),
            ):
                if stream is not None:
                    os.set_blocking(stream.fileno(), False)
                    selector.register(stream, selectors.EVENT_READ, (buffer, limit))
            while True:
                _check_cancel(cancel_event)
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise AudioError("Audio operation timed out.")
                if not selector.get_map() and process.poll() is not None:
                    break
                for key, _ in selector.select(min(0.05, remaining)):
                    buffer, limit = key.data
                    try:
                        chunk = os.read(key.fd, min(65536, limit - len(buffer) + 1))
                    except BlockingIOError:
                        continue
                    if not chunk:
                        selector.unregister(key.fileobj)
                    elif len(buffer) + len(chunk) > limit:
                        raise AudioError("pactl response exceeds the audio output limit.")
                    else:
                        buffer.extend(chunk)
        if process.returncode != 0:
            raise AudioError("pactl failed. The audio server may be unavailable.")
        return bytes(stdout)
    except (OSError, ValueError) as exc:
        raise AudioError("Could not read the pactl response.") from exc
    finally:
        try:
            if process.poll() is None:
                process.kill()
            process.wait(timeout=_CLEANUP_SECONDS)
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise AudioError(
                "Could not confirm pactl child cleanup; audio outcome is unknown."
            ) from exc
        finally:
            for stream in (process.stdout, process.stderr):
                if stream is not None:
                    stream.close()


def _unique_object(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise AudioError("pactl returned duplicate JSON fields.")
        result[key] = value
    return result


def _query(args: list[str], cancel_event: threading.Event | None, deadline: float) -> object:
    raw = _run(["pactl", "--format=json", "--", *args], cancel_event, deadline)
    try:
        return json.loads(raw.decode("utf-8"), object_pairs_hook=_unique_object)
    except (ValueError, UnicodeError, RecursionError) as exc:
        raise AudioError("pactl returned malformed audio JSON.") from exc


def _name(value: object) -> str:
    # v17.0 pulsecore/namereg.c: pa_namereg_is_valid_name, not @DEFAULT_SINK@ aliases.
    if not isinstance(value, str) or not _NAME.fullmatch(value):
        raise AudioError("pactl returned an invalid symbolic sink name.")
    return value


def _default(info: object) -> str | None:
    if not isinstance(info, dict) or "default_sink_name" not in info:
        raise AudioError("pactl returned invalid server information.")
    value = info["default_sink_name"]
    # v17.0 json.c: pa_json_encoder_add_member_string encodes a NULL pointer as "".
    return None if value == "" else _name(value)


def _observe(cancel_event: threading.Event | None, deadline: float) -> AudioSnapshot:
    # Schema: PulseAudio v17.0 src/utils/pactl.c, get_server_info_callback,
    # get_sink_info_callback, pa_sink_ports_to_json_array and get_available_str.
    before = _default(_query(["info"], cancel_event, deadline))
    records = _query(["list", "sinks"], cancel_event, deadline)
    if not isinstance(records, list):
        raise AudioError("pactl returned an invalid sink list.")
    sinks: list[AudioSink] = []
    indices: set[int] = set()
    names: set[str] = set()
    for record in records:
        if not isinstance(record, dict):
            raise AudioError("pactl returned an invalid sink record.")
        index = record.get("index")
        name = _name(record.get("name"))
        description = record.get("description")
        if type(index) is not int or not 0 <= index < 0xFFFFFFFF:
            raise AudioError("pactl returned an invalid sink index.")
        if not isinstance(description, str):
            raise AudioError("pactl returned an invalid sink description.")
        if index in indices or name in names:
            raise AudioError("pactl returned duplicate sink identities.")
        indices.add(index)
        names.add(name)
        ports = record.get("ports")
        if not isinstance(ports, list) or "active_port" not in record:
            raise AudioError("pactl returned invalid sink ports.")
        availability: dict[str, str] = {}
        for port in ports:
            if not isinstance(port, dict):
                raise AudioError("pactl returned an invalid sink port.")
            port_name = port.get("name")
            status = port.get("availability")
            if (
                not isinstance(port_name, str)
                or not port_name
                or port_name in availability
                or not isinstance(status, str)
                or status not in ("available", "not available", "availability unknown")
            ):
                raise AudioError("pactl returned invalid port availability.")
            availability[port_name] = status
        active = record["active_port"]
        if active is not None and (not isinstance(active, str) or active not in availability):
            raise AudioError("pactl returned an unknown active sink port.")
        available = (
            availability[active] != "not available"
            if active is not None
            else not availability or any(v != "not available" for v in availability.values())
        )
        sinks.append(AudioSink(index, name, description, available))
    after = _default(_query(["info"], cancel_event, deadline))
    _check_cancel(cancel_event)
    if time.monotonic() >= deadline:
        raise AudioError("Audio observation timed out.")
    if before != after:
        raise AudioError(
            "The default audio output changed during observation. Refresh and try again."
        )
    return AudioSnapshot(tuple(sinks), after, datetime.now(UTC).isoformat())


def observe(*, cancel_event: threading.Event | None = None) -> AudioSnapshot:
    """Read outputs without changing defaults, ports, profiles or streams."""
    return _observe(cancel_event, time.monotonic() + _READ_SECONDS)


def select_default(
    target: AudioSink, *, cancel_event: threading.Event | None = None
) -> AudioSnapshot:
    """Revalidate identity, set only the symbolic default, and verify fresh evidence."""
    _check_cancel(cancel_event)
    if (
        type(target) is not AudioSink
        or type(target.index) is not int
        or not 0 <= target.index < 0xFFFFFFFF
        or type(target.available) is not bool
    ):
        raise AudioError("Invalid audio output selection.")
    _name(target.name)
    before = observe(cancel_event=cancel_event)
    current = next(
        (sink for sink in before.sinks if (sink.index, sink.name) == (target.index, target.name)),
        None,
    )
    if current is None:
        raise AudioError(
            "The selected audio output disappeared or changed identity. Refresh first."
        )
    if not current.available:
        raise AudioError("The selected audio output is unavailable. Refresh first.")
    _check_cancel(cancel_event)
    if before.default_name == current.name:
        return before
    try:
        # -- prevents even a leading '-' in a valid symbolic name becoming an option.
        _run(
            ["pactl", "--", "set-default-sink", current.name],
            cancel_event,
            time.monotonic() + _WRITE_SECONDS,
        )
        after = observe(cancel_event=cancel_event)
        if after.default_name != current.name or not any(
            (sink.index, sink.name) == (current.index, current.name) and sink.available
            for sink in after.sinks
        ):
            raise AudioError("Fresh audio evidence does not match the selected output.")
        return after
    except Exception as exc:
        # A failed/killed client does not prove the server rejected the mutation.
        raise AudioError(
            "Audio selection outcome is unknown and may have applied. "
            "Refresh before another selection. " + str(exc)
        ) from exc
