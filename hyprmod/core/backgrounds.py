"""Installed wallpaper API client. Call Apply only on an owned non-daemon worker.

Read children are disposable; mutation children are drained and waited without a
deadline. Arbitrary filesystem I/O can block Apply beyond the helper's IPC limits.
No operation here publishes files, repairs state, or starts desktop services.
"""

import base64
import hashlib
import json
import math
import os
import selectors
import signal
import stat
import struct
import subprocess
import sys
import threading
import time
import zlib
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Never

JSON_LIMIT = 1024 * 1024
STDERR_LIMIT = 64 * 1024
PNG_LIMIT = 3 * 1024 * 1024
IMAGE_LIMIT = 32 * 1024 * 1024
PROTOCOL = "hypr-workspace-wallpaper"
CAPABILITIES = {"snapshot", "desktop-key-apply", "local-lockscreen-apply"}
_PREVIEW_LIMIT = 4 * 1024 * 1024 + JSON_LIMIT + 4096


class BackgroundsError(Exception):
    """A refusal before mutator delegation; no configuration write was delegated."""

    def __init__(self, reason: str, message: str):
        super().__init__(message)
        self.reason = reason
        self.delegated = False


@dataclass(frozen=True)
class BackgroundImage:
    path: str
    label: str
    size: int
    mtime_ns: int
    ctime_ns: int
    raw: str


@dataclass(frozen=True)
class BackgroundTarget:
    key: str
    id: int | None
    name: str | None
    configured: bool
    saved_path: str | None
    effective_path: str | None
    visible_on: tuple[str, ...]
    writable: bool
    reason: str | None
    raw: str


@dataclass(frozen=True)
class BackgroundSnapshot:
    raw: str
    helper_path: str
    helper_identity: str
    environment_identity: str
    config_root: str
    cache_root: str
    capabilities: tuple[str, ...]
    config_status: str
    local_override_status: str
    cache_link_status: str
    desktop_default: str | None
    directories: tuple[str, ...]
    images: tuple[BackgroundImage, ...]
    workspaces: tuple[BackgroundTarget, ...]
    catalog_truncated: bool
    runtime: str
    lockscreen_local_value: str | None
    lockscreen_effective_path: str | None
    lockscreen_origin: str
    desktop_blockers: tuple[str, ...]
    lockscreen_blockers: tuple[str, ...]
    warnings: tuple[str, ...]


@dataclass(frozen=True)
class BackgroundPreview:
    image: BackgroundImage
    png: bytes
    width: int
    height: int
    source_width: int
    source_height: int


@dataclass(frozen=True)
class BackgroundMonitorStatus:
    name: str
    status: str


@dataclass(frozen=True)
class BackgroundApplyResult:
    protocol: str
    version: int
    kind: str
    action: str
    target_key: str | None
    outcome: str
    persistence: str
    runtime: str
    cache: str
    monitors: tuple[BackgroundMonitorStatus, ...]
    may_have_written: bool
    may_have_applied: bool
    error_code: str | None
    message: str


@dataclass(frozen=True)
class BackgroundBlurSnapshot:
    raw: str
    helper_path: str
    helper_identity: str
    environment_identity: str
    config_root: str
    cache_root: str
    preference_status: str
    saved: str | None
    next_lock: str | None
    origin: str
    integration_status: str
    blockers: tuple[str, ...]
    warnings: tuple[str, ...]


@dataclass(frozen=True)
class BackgroundBlurResult:
    protocol: str
    version: int
    kind: str
    action: str
    value: str
    outcome: str
    persistence: str
    runtime: str
    may_have_written: bool
    may_have_applied: bool
    error_code: str | None
    message: str


def _invalid() -> Never:
    raise BackgroundsError(
        "invalid-protocol", "Unsupported or malformed wallpaper helper API response."
    )


def _object(value: Any, fields: str) -> dict[str, Any]:
    if type(value) is not dict or set(value) != set(fields.split()):
        _invalid()
    return value


def _text(
    value: Any,
    *,
    nullable: bool = False,
    absolute: bool = False,
    empty: bool = False,
    limit: int = 4096,
    comma: bool = False,
) -> None:
    if nullable and value is None:
        return
    if (
        type(value) is not str
        or not (0 if empty else 1) <= len(value) <= limit
        or any(
            ord(c) < 32
            or 127 <= ord(c) <= 159
            or 0xD800 <= ord(c) <= 0xDFFF
            or (c == "," and not comma)
            for c in value
        )
        or (absolute and not os.path.isabs(value))
    ):
        _invalid()


def _integer(value: Any, minimum: int = 0, maximum: int = 2**64 - 1) -> None:
    if type(value) is not int or not minimum <= value <= maximum:
        _invalid()


def _boolean(value: Any) -> None:
    if type(value) is not bool:
        _invalid()


def _enum(value: Any, choices: set[str]) -> str:
    if type(value) is not str or value not in choices:
        _invalid()
    return value


def _strings(
    value: Any,
    limit: int,
    *,
    absolute: bool = False,
    unique: bool = False,
    comma: bool = False,
    text_limit: int = 4096,
) -> None:
    if type(value) is not list or len(value) > limit:
        _invalid()
    for item in value:
        _text(item, absolute=absolute, comma=comma, limit=text_limit)
    if unique and len(set(value)) != len(value):
        _invalid()


def _json(raw: bytes, limit: int = JSON_LIMIT) -> Any:
    def pairs(items: list[tuple[str, Any]]) -> dict[str, Any]:
        result = {}
        for key, value in items:
            if key in result:
                _invalid()
            result[key] = value
        return result

    def nonfinite(_: str) -> Any:
        _invalid()

    def depth(value: Any, level: int = 0) -> None:
        if level > 16 or (type(value) is float and not math.isfinite(value)):
            _invalid()
        if type(value) is dict:
            for item in value.values():
                depth(item, level + 1)
        elif type(value) is list:
            for item in value:
                depth(item, level + 1)

    if len(raw) > limit:
        _invalid()
    try:
        value = json.loads(raw.decode("utf-8"), object_pairs_hook=pairs, parse_constant=nonfinite)
        depth(value)
        return value
    except (ValueError, UnicodeError, RecursionError):
        _invalid()


def _canonical(value: Any) -> str:
    return json.dumps(
        value, ensure_ascii=True, allow_nan=False, sort_keys=True, separators=(",", ":")
    )


def _proof(value: Any) -> dict[str, Any]:
    proof = _object(value, "lexical resolved facts")
    for key in ("lexical", "resolved"):
        _text(proof[key], absolute=True)
    facts = proof["facts"]
    if type(facts) is not list or not 1 <= len(facts) <= 128:
        _invalid()
    for fact in facts:
        if type(fact) is not dict:
            _invalid()
        kind = _enum(fact.get("kind"), {"directory", "symlink", "regular", "absent"})
        fields = "path kind dev ino mode uid gid nlink link_target"
        if kind != "directory":
            fields += " size mtime_ns ctime_ns"
        _object(fact, fields)
        _text(fact["path"], absolute=True)
        for key in set(fields.split()) - {"path", "kind", "link_target"}:
            if kind == "absent":
                if fact[key] is not None:
                    _invalid()
            else:
                _integer(fact[key])
        if kind == "symlink":
            _text(fact["link_target"])
        elif fact["link_target"] is not None:
            _invalid()
        if kind != "absent":
            check = {"directory": stat.S_ISDIR, "regular": stat.S_ISREG, "symlink": stat.S_ISLNK}[
                kind
            ]
            if not check(fact["mode"]):
                _invalid()
    if facts[-1]["path"] != proof["resolved"]:
        _invalid()
    pending = list(Path(proof["lexical"]).parts[1:])
    current = Path("/")
    links = 0
    for index, fact in enumerate(facts):
        if fact["path"] != str(current):
            _invalid()
        last = index == len(facts) - 1
        if fact["kind"] == "symlink" and not last:
            links += 1
            if links > 40:
                _invalid()
            destination = Path(fact["link_target"])
            pending = (
                list(destination.parts[1:] if destination.is_absolute() else destination.parts)
                + pending
            )
            current = Path("/") if destination.is_absolute() else current.parent
        elif pending:
            if last or fact["kind"] not in {"directory", "absent"}:
                _invalid()
            component = pending.pop(0)
            current = current.parent if component == ".." else current / component
        elif not last:
            _invalid()
    return proof


def _state(value: Any) -> None:
    value = _object(value, "status proof sha256")
    _enum(value["status"], {"valid", "absent", "invalid", "unsafe", "unreadable"})
    digest = value["sha256"]
    if digest is not None and (
        type(digest) is not str
        or len(digest) != 64
        or any(c not in "0123456789abcdef" for c in digest)
    ):
        _invalid()
    if value["proof"] is not None:
        proof = _proof(value["proof"])
        if value["status"] == "absent" and proof["facts"][-1]["kind"] != "absent":
            _invalid()
    if value["status"] == "valid" and (digest is None or value["proof"] is None):
        _invalid()
    if value["status"] == "absent" and (digest is not None or value["proof"] is None):
        _invalid()


def validate_image_choice(value: Any) -> BackgroundImage:
    value = _object(value, "path label proof size mtime_ns ctime_ns")
    _text(value["path"], absolute=True)
    _text(value["label"])
    for key in ("size", "mtime_ns", "ctime_ns"):
        _integer(value[key])
    proof = _proof(value["proof"])
    leaf = proof["facts"][-1]
    if (
        leaf["kind"] != "regular"
        or value["path"] != proof["resolved"]
        or value["size"] > IMAGE_LIMIT
        or any(value[k] != leaf[k] for k in ("size", "mtime_ns", "ctime_ns"))
        or Path(value["path"]).suffix.lower()
        not in {".avif", ".bmp", ".gif", ".jpeg", ".jpg", ".png", ".webp"}
    ):
        _invalid()
    return BackgroundImage(
        path=value["path"],
        label=value["label"],
        size=value["size"],
        mtime_ns=value["mtime_ns"],
        ctime_ns=value["ctime_ns"],
        raw=_canonical(value),
    )


def decode_preview_request(raw: bytes) -> dict[str, Any]:
    """Validate the disposable worker's bounded image-only input envelope."""
    value = _object(_json(raw), "image")
    validate_image_choice(value["image"])
    return value["image"]


def _target(value: Any) -> BackgroundTarget:
    value = _object(
        value, "key id name configured saved_path effective_path visible_on writable reason"
    )
    _text(value["key"], limit=256)
    if value["id"] is not None:
        _integer(value["id"], 1, 2**31 - 1)
    _text(value["name"], nullable=True, limit=256)
    _text(value["effective_path"], nullable=True, absolute=True)
    for key in ("saved_path", "reason"):
        _text(value[key], nullable=True)
    _strings(value["visible_on"], 64, unique=True, text_limit=256)
    for key in ("configured", "writable"):
        _boolean(value[key])
    if value["writable"] != (value["reason"] is None):
        _invalid()
    if value["configured"] != (value["saved_path"] is not None):
        _invalid()
    return BackgroundTarget(
        key=value["key"],
        id=value["id"],
        name=value["name"],
        configured=value["configured"],
        saved_path=value["saved_path"],
        effective_path=value["effective_path"],
        visible_on=tuple(value["visible_on"]),
        writable=value["writable"],
        reason=value["reason"],
        raw=_canonical(value),
    )


def _context() -> tuple[str, str, str, str]:
    config = os.path.abspath(os.environ.get("XDG_CONFIG_HOME") or str(Path.home() / ".config"))
    cache = os.path.abspath(os.environ.get("XDG_CACHE_HOME") or str(Path.home() / ".cache"))
    helper = str(Path(config) / "hypr/scripts/hypr-workspace-wallpaper")
    # Config path expansion can reference any environment variable. Retain only a hash.
    environment = hashlib.sha256(_canonical(dict(os.environ)).encode()).hexdigest()
    return helper, config, cache, environment


def _helper_identity(path: str) -> str:
    try:
        resolved = Path(path).resolve(strict=True)
        info = resolved.stat()
        if not stat.S_ISREG(info.st_mode) or not os.access(path, os.X_OK):
            raise OSError()
        facts = []
        for item in (Path(path), *Path(path).parents, resolved, *resolved.parents):
            fact = item.lstat()
            facts.append(
                (
                    str(item),
                    fact.st_dev,
                    fact.st_ino,
                    fact.st_mode,
                    fact.st_uid,
                    fact.st_gid,
                    fact.st_nlink,
                    None
                    if stat.S_ISDIR(fact.st_mode)
                    else (fact.st_size, fact.st_mtime_ns, fact.st_ctime_ns),
                    os.readlink(item) if stat.S_ISLNK(fact.st_mode) else None,
                )
            )
        return _canonical(facts)
    except (OSError, RuntimeError):
        raise BackgroundsError(
            "helper-unavailable",
            "Install or update the configured wallpaper helper with API v1 support.",
        )


def _snapshot(
    raw: str, helper: str, identity: str, environment: str, config: str, cache: str
) -> BackgroundSnapshot:
    value = _object(
        _json(raw.encode()),
        "protocol version kind capabilities config_root cache_root config "
        "local_override "
        "cache_link desktop_default directories images catalog_truncated workspaces "
        "runtime lockscreen desktop_blockers lockscreen_blockers warnings",
    )
    if value["protocol"] != PROTOCOL or type(value["version"]) is not int or value["version"] != 1:
        _invalid()
    _enum(value["kind"], {"snapshot"})
    _strings(value["capabilities"], 16, unique=True)
    if "snapshot" not in value["capabilities"] or set(value["capabilities"]) - CAPABILITIES:
        _invalid()
    if value["config_root"] != config or value["cache_root"] != cache:
        raise BackgroundsError(
            "root-context-mismatch", "Wallpaper helper roots do not match this process."
        )
    for key in ("config", "local_override", "cache_link"):
        _state(value[key])
        proof = value[key]["proof"]
        expected = {
            "config": str(Path(config) / "hypr/workspace-wallpapers.json"),
            "local_override": str(Path(config) / "hypr/lockscreen-wallpaper.local"),
            "cache_link": str(Path(cache) / "hypr/lockscreen-wallpaper"),
        }[key]
        if proof is not None and proof["lexical"] != expected:
            _invalid()
        if value[key]["status"] == "valid" and proof is not None:
            expected_kind = "symlink" if key == "cache_link" else "regular"
            if proof["facts"][-1]["kind"] != expected_kind:
                _invalid()
    _text(value["desktop_default"], nullable=True)
    _strings(value["directories"], 16, absolute=True)
    _boolean(value["catalog_truncated"])
    for key, limit in (("images", 512), ("workspaces", 1088)):
        if type(value[key]) is not list or len(value[key]) > limit:
            _invalid()
    images = tuple(validate_image_choice(i) for i in value["images"])
    targets = tuple(_target(t) for t in value["workspaces"])
    if len({i.path for i in images}) != len(images) or len({t.key for t in targets}) != len(
        targets
    ):
        _invalid()
    _enum(value["runtime"], {"observed", "unavailable", "invalid"})
    lock = _object(value["lockscreen"], "local_value effective_path origin")
    _text(lock["local_value"], nullable=True)
    _text(lock["effective_path"], nullable=True, absolute=True)
    _enum(lock["origin"], {"missing", "unknown", "local", "host-map", "shared", "default"})
    if (lock["effective_path"] is None) != (lock["origin"] in {"missing", "unknown"}):
        _invalid()
    for key in ("desktop_blockers", "lockscreen_blockers", "warnings"):
        _strings(value[key], 32, comma=key == "warnings")
    if value["desktop_blockers"] and any(t.writable for t in targets):
        _invalid()
    if value["config"]["status"] != "valid" and not value["desktop_blockers"]:
        _invalid()
    if value["config"]["status"] != "valid" and (
        images or targets or value["directories"] or value["desktop_default"] is not None
    ):
        _invalid()
    return BackgroundSnapshot(
        raw,
        helper,
        identity,
        environment,
        config,
        cache,
        tuple(value["capabilities"]),
        value["config"]["status"],
        value["local_override"]["status"],
        value["cache_link"]["status"],
        value["desktop_default"],
        tuple(value["directories"]),
        images,
        targets,
        value["catalog_truncated"],
        value["runtime"],
        lock["local_value"],
        lock["effective_path"],
        lock["origin"],
        tuple(value["desktop_blockers"]),
        tuple(value["lockscreen_blockers"]),
        tuple(value["warnings"]),
    )


def _close_ancillary(resource: Any) -> bool:
    """Bound cleanup retries once there is no publisher left to supervise."""
    fault = False
    for _ in range(3):
        try:
            resource.close()
            break
        except BaseException:
            fault = True
    return fault


def _finish_mutator(child: subprocess.Popen[bytes], request: bytes, sent: int) -> tuple[int, bool]:
    """Retain ownership through faults without allocating another observer FD."""
    fault = False
    streams = (child.stdin, child.stdout, child.stderr)
    while True:
        for index, stream in enumerate(streams):
            if stream is None or stream.closed:
                continue
            try:
                os.set_blocking(stream.fileno(), False)
                if index == 0:
                    if sent < len(request):
                        sent += os.write(stream.fileno(), request[sent : sent + 65536])
                    if sent == len(request):
                        stream.close()
                else:
                    # Discard at most one bounded chunk per pipe per pass, so a
                    # busy stdout cannot starve stderr or unfinished stdin.
                    os.read(stream.fileno(), 65536)
            except BlockingIOError:
                pass
            except BrokenPipeError:
                fault = True
                sent = len(request)
            except BaseException:
                # A repeated transport failure must retain the publisher owner,
                # not turn into a result while a helper may still be publishing.
                fault = True
        try:
            if child.poll() is not None:
                status = child.wait()
                break
        except BaseException:
            fault = True
        try:
            time.sleep(0.01)
        except BaseException:
            fault = True
    # Reaping releases publisher ownership. Ancillary cleanup must not retain it
    # forever; one failed pipe must not skip attempts on the remaining resources.
    for stream in streams:
        if stream is not None and not stream.closed:
            fault |= _close_ancillary(stream)
    return status, fault


def _process(
    command: list[str],
    request: bytes = b"",
    *,
    timeout: float | None = None,
    cancel_event: threading.Event | None = None,
    output_limit: int = JSON_LIMIT,
) -> tuple[int, bytes, bool]:
    """Read mode kills/reaps; mutation mode never kills, including on overflow."""
    if len(request) > JSON_LIMIT:
        _invalid()
    if cancel_event is not None and cancel_event.is_set():
        raise BackgroundsError("cancelled", "Background observation cancelled.")
    try:
        buffers = [bytearray(), bytearray()]
        overflow = False
        sent = 0
        deadline = time.monotonic() + timeout if timeout is not None else None
        selector = selectors.DefaultSelector()
    except Exception:
        raise BackgroundsError(
            "supervisor-start-failed", "Could not prepare the background helper supervisor."
        )
    try:
        child = subprocess.Popen(
            command,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            start_new_session=timeout is not None,
        )
    except OSError:
        cleanup_fault = _close_ancillary(selector)
        raise BackgroundsError(
            "child-start-failed",
            "Could not start the background helper worker."
            + (" Supervisor cleanup reported an error." if cleanup_fault else ""),
        )
    try:
        if child.stdin is not None:
            if request:
                os.set_blocking(child.stdin.fileno(), False)
                selector.register(child.stdin, selectors.EVENT_WRITE, -1)
            else:
                child.stdin.close()
        for index, stream in enumerate((child.stdout, child.stderr)):
            if stream is not None:
                os.set_blocking(stream.fileno(), False)
                selector.register(stream, selectors.EVENT_READ, index)
        while selector.get_map() or child.poll() is None:
            if deadline is not None:
                if cancel_event is not None and cancel_event.is_set():
                    raise BackgroundsError("cancelled", "Background observation cancelled.")
                if time.monotonic() >= deadline:
                    raise BackgroundsError("timeout", "Background observation timed out.")
            for key, _ in selector.select(0.05):
                try:
                    if key.data == -1:
                        try:
                            sent += os.write(key.fd, request[sent : sent + 65536])
                        except BrokenPipeError:
                            overflow = True
                            sent = len(request)
                        if sent == len(request):
                            selector.unregister(key.fileobj)
                            if child.stdin is not None:
                                child.stdin.close()
                        continue
                    chunk = os.read(key.fd, 65536)
                except BlockingIOError:
                    continue
                if not chunk:
                    selector.unregister(key.fileobj)
                    continue
                buffer = buffers[key.data]
                limit = output_limit if key.data == 0 else STDERR_LIMIT
                overflow |= len(buffer) + len(chunk) > limit
                buffer.extend(chunk[: max(0, limit - len(buffer))])
                if overflow and deadline is not None:
                    raise BackgroundsError(
                        "output-limit", "Background response exceeded its limit."
                    )
    except BaseException:
        if timeout is not None:
            raise
        overflow = True
    finally:
        if timeout is None:
            status, fault = _finish_mutator(child, request, sent)
            overflow |= fault
            overflow |= _close_ancillary(selector)
        else:
            try:
                try:
                    os.killpg(child.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
            finally:
                try:
                    status = child.wait()
                finally:
                    try:
                        for stream in (child.stdin, child.stdout, child.stderr):
                            if stream is not None:
                                stream.close()
                    finally:
                        selector.close()
    return status, bytes(buffers[0]), overflow


def observe(*, cancel_event: threading.Event | None = None) -> BackgroundSnapshot:
    helper, config, cache, environment = _context()
    identity = _helper_identity(helper)
    try:
        status, raw, overflow = _process(
            [helper, "api-v1", "snapshot"], timeout=15, cancel_event=cancel_event
        )
        if status != 0 or overflow:
            raise BackgroundsError(
                "helper-unsupported",
                "Wallpaper helper API v1 is unavailable. Install or update the configured helper.",
            )
        result = _snapshot(raw.decode("utf-8"), helper, identity, environment, config, cache)
        if (
            _context() != (helper, config, cache, environment)
            or _helper_identity(helper) != identity
        ):
            raise BackgroundsError("stale-context", "Background helper context changed; refresh.")
        return result
    except (OSError, UnicodeError, ValueError):
        raise BackgroundsError("observation-failed", "Could not read the wallpaper helper API v1.")


def preview(
    image: BackgroundImage, *, cancel_event: threading.Event | None = None
) -> BackgroundPreview:
    if (
        type(image) is not BackgroundImage
        or validate_image_choice(_json(image.raw.encode())) != image
    ):
        _invalid()
    request = _canonical({"image": _json(image.raw.encode())}).encode()
    try:
        status, raw, overflow = _process(
            [sys.executable, "-B", "-m", "hyprmod.core.background_preview"],
            request,
            timeout=5,
            cancel_event=cancel_event,
            output_limit=_PREVIEW_LIMIT,
        )
        if status or overflow:
            raise BackgroundsError(
                "preview-unavailable", "Selected image cannot be previewed safely."
            )
        value = _object(
            _json(raw, _PREVIEW_LIMIT), "image png width height source_width source_height"
        )
        if validate_image_choice(value["image"]) != image:
            _invalid()
        for key, maximum in (
            ("width", 960),
            ("height", 540),
            ("source_width", 16384),
            ("source_height", 16384),
        ):
            _integer(value[key], 1, maximum)
        if value["source_width"] * value["source_height"] > 40_000_000:
            _invalid()
        if type(value["png"]) is not str:
            _invalid()
        png = base64.b64decode(value["png"], validate=True)
        if (
            len(png) > PNG_LIMIT
            or len(png) < 33
            or png[:16] != b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR"
            or struct.unpack(">II", png[16:24]) != (value["width"], value["height"])
        ):
            _invalid()
        offset = 8
        ended = False
        while offset + 12 <= len(png):
            length = struct.unpack(">I", png[offset : offset + 4])[0]
            end = offset + 12 + length
            if end > len(png):
                _invalid()
            chunk = png[offset + 4 : end - 4]
            if zlib.crc32(chunk) != struct.unpack(">I", png[end - 4 : end])[0]:
                _invalid()
            if chunk[:4] == b"IEND":
                ended = length == 0 and end == len(png)
                break
            offset = end
        if not ended:
            _invalid()
        return BackgroundPreview(
            image,
            png,
            value["width"],
            value["height"],
            value["source_width"],
            value["source_height"],
        )
    except (OSError, ValueError, UnicodeError):
        raise BackgroundsError("preview-unavailable", "Selected image cannot be previewed safely.")


def _uncertain(action: str, key: str | None) -> BackgroundApplyResult:
    return BackgroundApplyResult(
        PROTOCOL,
        1,
        "apply-result",
        action,
        key,
        "uncertain",
        "unknown",
        "unknown" if action == "desktop" else "not-attempted",
        "not-applicable" if action == "desktop" else "unknown",
        (),
        True,
        action == "desktop",
        "unverified-helper-result",
        "No verified helper result. Refresh before any further Apply.",
    )


def _result(raw: bytes, status: int, action: str, key: str | None) -> BackgroundApplyResult:
    value = _object(
        _json(raw),
        "protocol version kind action target_key outcome persistence "
        "runtime "
        "cache monitors may_have_written may_have_applied error_code message",
    )
    if (
        value["protocol"] != PROTOCOL
        or type(value["version"]) is not int
        or value["version"] != 1
        or value["kind"] != "apply-result"
        or value["action"] != action
        or value["target_key"] != key
    ):
        _invalid()
    _enum(value["outcome"], {"refused", "complete", "saved-only", "partial", "uncertain"})
    _enum(value["persistence"], {"unchanged", "saved", "unknown"})
    _enum(value["runtime"], {"not-attempted", "unknown", "not-visible", "failed", "acknowledged"})
    _enum(value["cache"], {"not-applicable", "unchanged", "updated", "unknown", "failed"})
    for field in ("may_have_written", "may_have_applied"):
        _boolean(value[field])
    _text(value["error_code"], nullable=True)
    _text(value["message"], empty=True, comma=True)
    if type(value["monitors"]) is not list or len(value["monitors"]) > 64:
        _invalid()
    monitors = []
    for monitor in value["monitors"]:
        _object(monitor, "name status")
        _text(monitor["name"], limit=256)
        _enum(monitor["status"], {"failed", "acknowledged", "unknown"})
        monitors.append(BackgroundMonitorStatus(monitor["name"], monitor["status"]))
    outcome = value["outcome"]
    persistence = value["persistence"]
    runtime = value["runtime"]
    cache = value["cache"]
    applied = value["may_have_applied"]
    success = outcome in {"complete", "saved-only"}
    if (
        type(status) is not int
        or status not in {0, 1}
        or (status == 0) != success
        or len({m.name for m in monitors}) != len(monitors)
        or success != (value["error_code"] is None)
        or value["may_have_written"] != (persistence != "unchanged")
    ):
        _invalid()
    if outcome == "refused":
        if (
            persistence != "unchanged"
            or applied
            or monitors
            or runtime != "not-attempted"
            or cache != ("not-applicable" if action == "desktop" else "unchanged")
        ):
            _invalid()
    elif outcome == "uncertain":
        if persistence not in {"saved", "unknown"}:
            _invalid()
    elif persistence != "saved":
        _invalid()

    if action == "lockscreen":
        # Cache evidence survives a later lock-release error. Partial/uncertain
        # results may retain updated as well as failed/unknown cache evidence.
        if (
            runtime != "not-attempted"
            or monitors
            or applied
            or cache == "not-applicable"
            or outcome == "saved-only"
            or (outcome == "complete" and cache != "updated")
        ):
            _invalid()
    else:
        if cache != "not-applicable":
            _invalid()
        # Unknown monitors do not prove IPC was sent: a visibility/image race may
        # be detected first. An outer exception can also interrupt the loop
        # before its final runtime summary, leaving not-attempted plus evidence.
        if any(m.status in {"acknowledged", "failed"} for m in monitors) and not applied:
            _invalid()
        if runtime == "acknowledged":
            if not applied or not monitors or any(m.status != "acknowledged" for m in monitors):
                _invalid()
        elif runtime == "failed":
            if (
                not applied
                or not any(m.status == "failed" for m in monitors)
                or any(m.status == "unknown" for m in monitors)
            ):
                _invalid()
        elif runtime == "not-visible" and (applied or monitors):
            _invalid()
        if outcome == "complete" and runtime != "acknowledged":
            _invalid()
        if outcome == "saved-only" and (
            runtime not in {"not-visible", "unknown"} or monitors or applied
        ):
            _invalid()
    return BackgroundApplyResult(
        protocol=value["protocol"],
        version=value["version"],
        kind=value["kind"],
        action=value["action"],
        target_key=value["target_key"],
        outcome=value["outcome"],
        persistence=value["persistence"],
        runtime=value["runtime"],
        cache=value["cache"],
        monitors=tuple(monitors),
        may_have_written=value["may_have_written"],
        may_have_applied=value["may_have_applied"],
        error_code=value["error_code"],
        message=value["message"],
    )


def _apply(
    snapshot: BackgroundSnapshot,
    target: BackgroundTarget | None,
    image: BackgroundImage,
    action: str,
) -> BackgroundApplyResult:
    if threading.current_thread().daemon:
        raise BackgroundsError("worker-lifetime", "Apply requires an owned non-daemon worker.")
    if type(snapshot) is not BackgroundSnapshot:
        _invalid()
    helper, config, cache, environment = _context()
    if (helper, config, cache, environment) != (
        snapshot.helper_path,
        snapshot.config_root,
        snapshot.cache_root,
        snapshot.environment_identity,
    ) or _helper_identity(helper) != snapshot.helper_identity:
        raise BackgroundsError(
            "stale-context", "Background helper or environment changed; refresh."
        )
    if (
        _snapshot(snapshot.raw, helper, snapshot.helper_identity, environment, config, cache)
        != snapshot
    ):
        _invalid()
    capability = "desktop-key-apply" if action == "desktop" else "local-lockscreen-apply"
    blockers = snapshot.desktop_blockers if action == "desktop" else snapshot.lockscreen_blockers
    if capability not in snapshot.capabilities or blockers:
        raise BackgroundsError(
            "apply-blocked", "This background operation is unavailable; refresh."
        )
    if type(image) is not BackgroundImage or image not in snapshot.images:
        raise BackgroundsError("image-not-selected", "Select an image from this observation.")
    if action == "desktop" and (
        type(target) is not BackgroundTarget
        or target not in snapshot.workspaces
        or not target.writable
    ):
        raise BackgroundsError(
            "target-not-selected", "Select a writable workspace from this observation."
        )
    # Decode again, against the original proof, not a mutable previous thumbnail.
    preview(image)
    if (
        _context() != (helper, config, cache, environment)
        or _helper_identity(helper) != snapshot.helper_identity
    ):
        raise BackgroundsError("stale-context", "Background helper context changed; refresh.")
    original = _json(snapshot.raw.encode())
    request = {
        "version": 1,
        "config_root": config,
        "cache_root": cache,
        "image": _json(image.raw.encode()),
    }
    key = target.key if target is not None else None
    if action == "desktop":
        request.update(
            expected_config=original["config"],
            target=_json(target.raw.encode()) if target is not None else None,
        )
    else:
        request.update(
            expected_local_override=original["local_override"],
            expected_cache_link=original["cache_link"],
        )
    payload = _canonical(request).encode()
    if len(payload) > JSON_LIMIT:
        raise BackgroundsError(
            "request-limit", "Selected background request exceeds the API limit."
        )
    try:
        status, raw, overflow = _process([helper, "api-v1", "apply-" + action], payload)
        return _uncertain(action, key) if overflow else _result(raw, status, action, key)
    except BackgroundsError as error:
        if error.reason in {"child-start-failed", "supervisor-start-failed"}:
            raise
        return _uncertain(action, key)
    except BaseException:
        return _uncertain(action, key)


def apply_desktop(
    snapshot: BackgroundSnapshot, target: BackgroundTarget, image: BackgroundImage
) -> BackgroundApplyResult:
    return _apply(snapshot, target, image, "desktop")


def apply_lockscreen(snapshot: BackgroundSnapshot, image: BackgroundImage) -> BackgroundApplyResult:
    return _apply(snapshot, None, image, "lockscreen")


def _blur_snapshot(
    raw: str, helper: str, identity: str, environment: str, config: str, cache: str
) -> BackgroundBlurSnapshot:
    if type(raw) is not str:
        _invalid()
    value = _object(
        _json(raw.encode()),
        "protocol version kind capabilities config_root cache_root preference saved next_lock "
        "origin integration blockers warnings",
    )
    if (
        value["protocol"] != PROTOCOL
        or type(value["version"]) is not int
        or value["version"] != 1
        or value["kind"] != "lockscreen-blur-snapshot"
        or value["capabilities"] != ["local-lockscreen-blur-v1"]
    ):
        _invalid()
    for root in ("config_root", "cache_root"):
        _text(value[root], absolute=True)
    if value["config_root"] != config or value["cache_root"] != cache:
        raise BackgroundsError(
            "root-context-mismatch", "Blur helper roots do not match this process."
        )
    integration = _object(value["integration"], "status wrapper config")
    _enum(integration["status"], {"ready", "missing", "unsupported", "unsafe", "unreadable"})
    for state, path in (
        (value["preference"], "hypr/lockscreen-blur.local"),
        (integration["wrapper"], "hypr/scripts/hypr-lock"),
        (integration["config"], "hypr/hyprlock.conf"),
    ):
        _state(state)
        proof = state["proof"]
        if proof is not None and proof["lexical"] != str(Path(config) / path):
            _invalid()
        if (
            state["status"] == "valid"
            and proof is not None
            and proof["facts"][-1]["kind"] != "regular"
        ):
            _invalid()
    if integration["status"] == "ready" and any(
        integration[key]["status"] != "valid" for key in ("wrapper", "config")
    ):
        _invalid()
    for key in ("saved", "next_lock"):
        if value[key] is not None:
            _enum(value[key], {"off", "on"})
    _enum(value["origin"], {"default", "local", "unknown"})
    for key in ("blockers", "warnings"):
        _strings(value[key], 32, comma=key == "warnings")
    preference = value["preference"]
    valid = preference["status"] == "valid"
    absent = preference["status"] == "absent"
    ready = integration["status"] == "ready"
    if valid:
        if (
            value["saved"] is None
            or preference["sha256"] != hashlib.sha256((value["saved"] + "\n").encode()).hexdigest()
        ):
            _invalid()
    elif value["saved"] is not None:
        _invalid()
    if value["origin"] != ("local" if valid else "default" if absent else "unknown"):
        _invalid()
    if not value["blockers"]:
        if (
            not ready
            or not (valid or absent)
            or value["next_lock"] != (value["saved"] if valid else "off")
        ):
            _invalid()
    elif value["next_lock"] is not None:
        _invalid()
    return BackgroundBlurSnapshot(
        _canonical(value),
        helper,
        identity,
        environment,
        config,
        cache,
        preference["status"],
        value["saved"],
        value["next_lock"],
        value["origin"],
        integration["status"],
        tuple(value["blockers"]),
        tuple(value["warnings"]),
    )


def observe_blur(*, cancel_event: threading.Event | None = None) -> BackgroundBlurSnapshot | None:
    helper, config, cache, environment = _context()
    identity = _helper_identity(helper)
    try:
        status, raw, overflow = _process(
            [helper, "api-v1", "snapshot-lockscreen-blur"], timeout=15, cancel_event=cancel_event
        )
        if type(status) is not int or overflow:
            _invalid()
        if status == 2:
            # Only this exact frozen old-command refusal establishes optional non-support.
            old = _result(raw, 1, "desktop", None)
            if old != BackgroundApplyResult(
                PROTOCOL,
                1,
                "apply-result",
                "desktop",
                None,
                "refused",
                "unchanged",
                "not-attempted",
                "not-applicable",
                (),
                False,
                False,
                "malformed-input",
                "Invalid API command or JSON request.",
            ):
                _invalid()
            result = None
        elif type(status) is int and status == 0:
            result = _blur_snapshot(
                raw.decode("utf-8"), helper, identity, environment, config, cache
            )
        else:
            raise BackgroundsError("blur-observation-failed", "Could not observe lockscreen blur.")
        if (
            _context() != (helper, config, cache, environment)
            or _helper_identity(helper) != identity
        ):
            raise BackgroundsError("stale-context", "Blur helper context changed; refresh.")
        return result
    except (OSError, UnicodeError, ValueError):
        raise BackgroundsError("blur-observation-failed", "Could not observe lockscreen blur.")


def _blur_result(raw: bytes, status: int, selected: str) -> BackgroundBlurResult:
    value = _object(
        _json(raw),
        "protocol version kind action value outcome persistence runtime "
        "may_have_written may_have_applied error_code message",
    )
    if (
        value["protocol"] != PROTOCOL
        or type(value["version"]) is not int
        or value["version"] != 1
        or value["kind"] != "lockscreen-blur-result"
        or value["action"] != "lockscreen-blur"
        or value["value"] != selected
        or selected not in {"off", "on"}
        or value["runtime"] != "not-attempted"
    ):
        _invalid()
    outcome = _enum(value["outcome"], {"saved-only", "refused", "uncertain"})
    for key in ("may_have_written", "may_have_applied"):
        _boolean(value[key])
    _text(value["error_code"], nullable=True)
    _text(value["message"], empty=True, comma=True)
    if (
        type(status) is not int
        or status not in {0, 1}
        or (status == 0) != (outcome == "saved-only")
        or value["persistence"]
        != {"saved-only": "saved", "refused": "unchanged", "uncertain": "unknown"}[outcome]
        or (outcome == "refused" and value["may_have_written"])
        or (outcome == "uncertain" and not value["may_have_written"])
        or value["may_have_applied"]
        or (value["error_code"] is None) != (outcome == "saved-only")
    ):
        _invalid()
    return BackgroundBlurResult(**value)


def apply_blur(snapshot: BackgroundBlurSnapshot, value: str) -> BackgroundBlurResult:
    if threading.current_thread().daemon:
        raise BackgroundsError("worker-lifetime", "Apply requires an owned non-daemon worker.")
    if type(snapshot) is not BackgroundBlurSnapshot:
        _invalid()
    _enum(value, {"off", "on"})
    helper, config, cache, environment = _context()
    if (helper, config, cache, environment) != (
        snapshot.helper_path,
        snapshot.config_root,
        snapshot.cache_root,
        snapshot.environment_identity,
    ) or _helper_identity(helper) != snapshot.helper_identity:
        raise BackgroundsError("stale-context", "Blur helper or environment changed; refresh.")
    if (
        _blur_snapshot(snapshot.raw, helper, snapshot.helper_identity, environment, config, cache)
        != snapshot
    ):
        _invalid()
    if snapshot.blockers or snapshot.integration_status != "ready" or snapshot.next_lock is None:
        raise BackgroundsError("apply-blocked", "Lockscreen blur is unavailable; refresh.")
    original = _json(snapshot.raw.encode())
    request = _canonical(
        {
            "version": 1,
            "config_root": config,
            "cache_root": cache,
            "value": value,
            "expected_preference": original["preference"],
            "expected_integration": original["integration"],
        }
    ).encode()
    if len(request) > JSON_LIMIT:
        _invalid()
    try:
        status, raw, overflow = _process([helper, "api-v1", "apply-lockscreen-blur"], request)
        if not overflow:
            result = _blur_result(raw, status, value)
            if (
                result.outcome == "saved-only"
                and not result.may_have_written
                and (snapshot.preference_status != "valid" or snapshot.saved != value)
            ):
                _invalid()
            return result
    except BackgroundsError as error:
        if error.reason in {"child-start-failed", "supervisor-start-failed"}:
            raise
    except BaseException:
        pass
    return BackgroundBlurResult(
        PROTOCOL,
        1,
        "lockscreen-blur-result",
        "lockscreen-blur",
        value,
        "uncertain",
        "unknown",
        "not-attempted",
        True,
        False,
        "unverified-helper-result",
        "No verified blur helper result. Refresh before any further Apply.",
    )
