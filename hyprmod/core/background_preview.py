"""Disposable, read-only single-image decoder. Never imported by the application UI."""

import base64
import json
import os
import resource
import stat
import sys
from typing import Any

from hyprmod.core.backgrounds import (
    IMAGE_LIMIT,
    JSON_LIMIT,
    PNG_LIMIT,
    decode_preview_request,
    validate_image_choice,
)

# Load the optional namespace only in the disposable process, after its memory cap.
GdkPixbuf: Any = None
if __name__ == "__main__":
    _, hard = resource.getrlimit(resource.RLIMIT_AS)
    cap = min(1024**3, hard) if hard != resource.RLIM_INFINITY else 1024**3
    resource.setrlimit(resource.RLIMIT_AS, (cap, hard))
    try:
        import gi

        gi.require_version("GdkPixbuf", "2.0")
        from gi.repository import GdkPixbuf
    except (ImportError, ValueError):
        GdkPixbuf = None


def _identity(info: os.stat_result) -> tuple[int, ...]:
    return (
        info.st_dev,
        info.st_ino,
        info.st_mode,
        info.st_size,
        info.st_mtime_ns,
        info.st_ctime_ns,
    )


def _check_route(choice: dict[str, Any]) -> None:
    for fact in choice["proof"]["facts"]:
        info = os.lstat(fact["path"])
        for key, actual in (
            ("dev", info.st_dev),
            ("ino", info.st_ino),
            ("mode", info.st_mode),
            ("uid", info.st_uid),
            ("gid", info.st_gid),
            ("nlink", info.st_nlink),
        ):
            if actual != fact[key]:
                raise ValueError("image-route-changed")
        if fact["kind"] != "directory" and _identity(info) != tuple(
            fact[k] for k in ("dev", "ino", "mode", "size", "mtime_ns", "ctime_ns")
        ):
            raise ValueError("image-route-changed")
        if fact["kind"] == "symlink" and os.readlink(fact["path"]) != fact["link_target"]:
            raise ValueError("image-route-changed")


def _read_image(choice: dict[str, Any]) -> bytes:
    image = validate_image_choice(choice)
    _check_route(choice)
    fact = choice["proof"]["facts"][-1]
    expected = tuple(fact[k] for k in ("dev", "ino", "mode", "size", "mtime_ns", "ctime_ns"))
    fd = os.open(image.path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    try:
        before = os.fstat(fd)
        if (
            not stat.S_ISREG(before.st_mode)
            or before.st_size > IMAGE_LIMIT
            or _identity(before) != expected
        ):
            raise ValueError("image-changed")
        data = bytearray()
        while len(data) <= IMAGE_LIMIT:
            chunk = os.read(fd, min(65536, IMAGE_LIMIT + 1 - len(data)))
            if not chunk:
                break
            data.extend(chunk)
        if (
            len(data) != before.st_size
            or len(data) > IMAGE_LIMIT
            or _identity(os.fstat(fd)) != expected
            or _identity(os.stat(image.path, follow_symlinks=False)) != expected
        ):
            raise ValueError("image-changed")
        _check_route(choice)
        return bytes(data)
    finally:
        os.close(fd)


def _decode(choice: dict[str, Any]) -> dict[str, Any]:
    if GdkPixbuf is None:
        raise ValueError("decoder-unavailable")
    data = _read_image(choice)
    loader = GdkPixbuf.PixbufLoader.new()
    dimensions = []
    rejected = False

    def prepared(active: Any, width: int, height: int) -> None:
        nonlocal rejected
        if (
            rejected
            or dimensions
            or not 1 <= width <= 16384
            or not 1 <= height <= 16384
            or width * height > 40_000_000
        ):
            rejected = True
            # GI swallows callback exceptions. Keep rejection sticky and request
            # a minimal size even if the backend emits another callback.
            active.set_size(1, 1)
            return
        dimensions.extend((width, height))
        scale = min(1.0, 960 / width, 540 / height)
        active.set_size(max(1, int(width * scale)), max(1, int(height * scale)))

    loader.connect("size-prepared", prepared)
    closed = False
    try:
        # Bound GI call overhead when size-prepared is deferred. Rejection stops
        # further writes; the current write and backend buffering can include raster.
        offset = 0
        while offset < len(data):
            count = 4096 if dimensions else 1024
            loader.write(data[offset : offset + count])
            offset += count
            if rejected:
                raise ValueError("image-dimensions")
        loader.close()
        closed = True
        if rejected or len(dimensions) != 2:
            raise ValueError("image-dimensions")
        animation = loader.get_animation()
        pixbuf = animation.get_static_image() if animation is not None else loader.get_pixbuf()
        if pixbuf is None:
            raise ValueError("image-corrupt")
        oriented = pixbuf.apply_embedded_orientation()
        if oriented is not None:
            pixbuf = oriented
        width, height = pixbuf.get_width(), pixbuf.get_height()
        if width > 960 or height > 540:
            scale = min(960 / width, 540 / height)
            pixbuf = pixbuf.scale_simple(
                max(1, int(width * scale)),
                max(1, int(height * scale)),
                GdkPixbuf.InterpType.BILINEAR,
            )
        if (
            pixbuf is None
            or not 1 <= pixbuf.get_width() <= 960
            or not 1 <= pixbuf.get_height() <= 540
        ):
            raise ValueError("thumbnail-dimensions")
        success, png = pixbuf.save_to_bufferv("png", [], [])
        if not success or len(png) > PNG_LIMIT:
            raise ValueError("thumbnail-limit")
        # Do not accept a file replaced or modified while the decoder was busy.
        fact = choice["proof"]["facts"][-1]
        expected = tuple(fact[k] for k in ("dev", "ino", "mode", "size", "mtime_ns", "ctime_ns"))
        if _identity(os.stat(choice["path"], follow_symlinks=False)) != expected:
            raise ValueError("image-changed")
        _check_route(choice)
        return {
            "image": choice,
            "png": base64.b64encode(png).decode("ascii"),
            "width": pixbuf.get_width(),
            "height": pixbuf.get_height(),
            "source_width": dimensions[0],
            "source_height": dimensions[1],
        }
    finally:
        if not closed:
            try:
                loader.close()
            except Exception:
                pass


def main() -> int:
    try:
        image = decode_preview_request(sys.stdin.buffer.read(JSON_LIMIT + 1))
        result = _decode(image)
        encoded = json.dumps(result, ensure_ascii=True, allow_nan=False, separators=(",", ":"))
        sys.stdout.buffer.write(encoded.encode("ascii"))
        return 0
    except Exception:
        # Never return decoder diagnostics containing private image paths.
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
