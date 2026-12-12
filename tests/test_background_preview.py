"""Only controlled local fixture images; never user images or desktop services."""

import base64
import dataclasses
import json
import os
import random
import stat
import struct
import zlib
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from hyprmod.core import background_preview as worker
from hyprmod.core import backgrounds as b

try:
    import gi

    gi.require_version("GdkPixbuf", "2.0")
    from gi.repository import GdkPixbuf
except (ImportError, ValueError):
    GdkPixbuf = None


def png(width=2, height=2, *, header_only=False, pixels=None):
    def chunk(kind, data):
        return (
            struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
        )

    header = b"\x89PNG\r\n\x1a\n" + chunk(
        b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    )
    if header_only:
        return header
    raster = (b"\0" + b"\x11\x22\x33" * width) * height if pixels is None else pixels
    return header + chunk(b"IDAT", zlib.compress(raster)) + chunk(b"IEND", b"")


def choice(path):
    facts = []
    for item in (*reversed(path.parents), path):
        info = item.lstat()
        kind = "directory" if stat.S_ISDIR(info.st_mode) else "regular"
        fact = {
            "path": str(item),
            "kind": kind,
            "dev": info.st_dev,
            "ino": info.st_ino,
            "mode": info.st_mode,
            "uid": info.st_uid,
            "gid": info.st_gid,
            "nlink": info.st_nlink,
            "link_target": None,
        }
        if kind != "directory":
            fact.update(size=info.st_size, mtime_ns=info.st_mtime_ns, ctime_ns=info.st_ctime_ns)
        facts.append(fact)
    leaf = facts[-1]
    return {
        "path": str(path),
        "label": path.name,
        "proof": {"lexical": str(path), "resolved": str(path), "facts": facts},
        **{k: leaf[k] for k in ("size", "mtime_ns", "ctime_ns")},
    }


@pytest.fixture
def image(tmp_path):
    path = tmp_path / "fixture.png"
    path.write_bytes(png())
    return choice(path)


class TestParentPreview:
    def test_bounded_worker_command_and_identity(self, image, monkeypatch):
        selected = b.validate_image_choice(image)
        small = png()
        response = {
            "image": image,
            "png": base64.b64encode(small).decode(),
            "width": 2,
            "height": 2,
            "source_width": 2,
            "source_height": 2,
        }
        process = Mock(return_value=(0, json.dumps(response).encode(), False))
        monkeypatch.setattr(b, "_process", process)
        returned = b.preview(selected)
        assert returned.image == selected and returned.png == small
        assert returned.width == 2 and returned.source_height == 2
        args, kwargs = process.call_args
        assert args[0][-2:] == ["-m", "hyprmod.core.background_preview"]
        assert json.loads(args[1]) == {"image": image}
        assert kwargs["timeout"] == 5 and kwargs["output_limit"] > 4 * 1024 * 1024
        with pytest.raises(dataclasses.FrozenInstanceError):
            setattr(returned, "width", 100)

    @pytest.mark.parametrize(
        "mode",
        [
            "mismatch",
            "oversize",
            "dimensions",
            "base64",
            "truncated",
            "worker-failed",
            "nonfinite",
            "unknown-field",
        ],
    )
    def test_bad_preview_never_falls_back(self, image, monkeypatch, mode):
        selected = b.validate_image_choice(image)
        response = {
            "image": image,
            "png": base64.b64encode(png()).decode(),
            "width": 2,
            "height": 2,
            "source_width": 2,
            "source_height": 2,
        }
        if mode == "mismatch":
            response["image"] = {**image, "label": "different.png"}
        elif mode == "oversize":
            response["source_width"] = 16385
        elif mode == "dimensions":
            response["width"] = 3
        elif mode == "base64":
            response["png"] = "!bad!"
        elif mode == "nonfinite":
            response["source_height"] = float("inf")
        elif mode == "unknown-field":
            response["fallback"] = True
        raw = b"{" if mode == "truncated" else json.dumps(response).encode()
        process = Mock(return_value=(1 if mode == "worker-failed" else 0, raw, False))
        monkeypatch.setattr(b, "_process", process)
        with pytest.raises(b.BackgroundsError):
            b.preview(selected)
        process.assert_called_once()

    def test_forged_image_does_not_spawn(self, image, monkeypatch):
        process = Mock(side_effect=AssertionError("Do not spawn"))
        monkeypatch.setattr(b, "_process", process)
        with pytest.raises(b.BackgroundsError):
            b.preview(dataclasses.replace(b.validate_image_choice(image), size=0))
        process.assert_not_called()

    def test_three_mib_png_limit_not_one_mib(self, image, monkeypatch):
        selected = b.validate_image_choice(image)
        generator = random.Random(0)
        raster = png(
            960, 540, pixels=b"".join(b"\0" + generator.randbytes(960 * 3) for _ in range(540))
        )
        response = {
            "image": image,
            "png": base64.b64encode(raster).decode(),
            "width": 960,
            "height": 540,
            "source_width": 960,
            "source_height": 540,
        }
        monkeypatch.setattr(
            b, "_process", Mock(return_value=(0, json.dumps(response).encode(), False))
        )
        assert len(b.preview(selected).png) > b.JSON_LIMIT


class TestWorkerRead:
    def test_read_is_bounded_readonly_and_fd_closed(self, image, monkeypatch):
        opened = []
        real_open = os.open

        def track(path, flags):
            assert flags & os.O_NOFOLLOW and flags & os.O_NONBLOCK
            assert not flags & (os.O_CREAT | os.O_WRONLY | os.O_RDWR)
            fd = real_open(path, flags)
            opened.append(fd)
            return fd

        monkeypatch.setattr(worker.os, "open", track)
        assert worker._read_image(image) == png()
        with pytest.raises(OSError):
            os.fstat(opened[0])

    @pytest.mark.parametrize("change", ["bytes", "replace", "symlink", "fifo", "mode"])
    def test_changed_image_is_refused(self, image, tmp_path, change):
        path = tmp_path / "fixture.png"
        if change == "bytes":
            path.write_bytes(b"changed")
        elif change == "replace":
            replacement = tmp_path / "replacement.png"
            replacement.write_bytes(png())
            replacement.replace(path)
        elif change == "symlink":
            other = tmp_path / "other.png"
            other.write_bytes(png())
            path.unlink()
            path.symlink_to(other)
        elif change == "fifo":
            path.unlink()
            os.mkfifo(path)
        else:
            path.chmod(0o400)
        with pytest.raises((ValueError, OSError, b.BackgroundsError)):
            worker._read_image(image)

    def test_change_during_read_is_rejected_and_fd_closed(self, image, monkeypatch):
        real_read = os.read
        changed = False

        def read(fd, count):
            nonlocal changed
            data = real_read(fd, count)
            if not changed:
                changed = True
                os.utime(image["path"], ns=(1, 1))
            return data

        monkeypatch.setattr(worker.os, "read", read)
        with pytest.raises(ValueError):
            worker._read_image(image)

    def test_oversize_proof_refuses_before_open(self, image, monkeypatch):
        image["size"] = b.IMAGE_LIMIT + 1
        image["proof"]["facts"][-1]["size"] = b.IMAGE_LIMIT + 1
        opened = Mock(side_effect=AssertionError("No open"))
        monkeypatch.setattr(worker.os, "open", opened)
        with pytest.raises(b.BackgroundsError):
            worker._read_image(image)
        opened.assert_not_called()


class TestLoaderFeeding:
    @pytest.fixture
    def fake_loader(self, monkeypatch):
        data = b"".join(index.to_bytes(4, "big") for index in range(32768))
        loader = Mock()
        loader.get_animation.side_effect = ValueError("thumbnail-boundary")
        monkeypatch.setattr(worker, "_read_image", Mock(return_value=data))
        monkeypatch.setattr(
            worker,
            "GdkPixbuf",
            SimpleNamespace(PixbufLoader=SimpleNamespace(new=Mock(return_value=loader))),
        )

        def emit(width, height):
            loader.connect.call_args.args[1](loader, width, height)

        return data, loader, emit

    def test_delayed_size_callback_uses_bounded_batches_in_exact_order(self, fake_loader):
        data, loader, emit = fake_loader
        writes = []

        def write(chunk):
            writes.append(chunk)
            if len(writes) == 64:
                emit(1536, 1024)

        loader.write.side_effect = write
        with pytest.raises(ValueError, match="^thumbnail-boundary$"):
            worker._decode({})
        assert len(data) == 128 * 1024
        assert len(writes) == loader.write.call_count == 80
        assert all(0 < len(chunk) <= 1024 for chunk in writes[:64])
        assert sum(map(len, writes[:64])) == 64 * 1024
        assert all(0 < len(chunk) <= 4096 for chunk in writes[64:])
        assert b"".join(writes) == data
        loader.set_size.assert_called_once_with(810, 540)
        loader.close.assert_called_once_with()
        loader.get_animation.assert_called_once_with()

    def test_missing_size_callback_finishes_128_writes_then_refuses(self, fake_loader):
        data, loader, _ = fake_loader
        with pytest.raises(ValueError, match="^image-dimensions$"):
            worker._decode({})
        writes = [call.args[0] for call in loader.write.call_args_list]
        assert len(writes) == 128 and all(len(chunk) == 1024 for chunk in writes)
        assert b"".join(writes) == data
        loader.close.assert_called_once_with()
        loader.set_size.assert_not_called()
        loader.get_animation.assert_not_called()
        loader.get_pixbuf.assert_not_called()

    @pytest.mark.parametrize(
        "width,height", [(16385, 1), (1, 16385), (10000, 5000), (0, 1), (1, 0), (-1, 1), (1, -1)]
    )
    def test_invalid_size_stops_after_the_rejecting_write(self, fake_loader, width, height):
        data, loader, emit = fake_loader
        loader.write.side_effect = lambda _: emit(width, height)
        with pytest.raises(ValueError, match="^image-dimensions$"):
            worker._decode({})
        loader.write.assert_called_once_with(data[:1024])
        loader.set_size.assert_called_once_with(1, 1)
        loader.close.assert_called_once_with()
        loader.get_animation.assert_not_called()

    @pytest.mark.parametrize(
        "sizes",
        [
            [(1536, 1024), (1536, 1024)],
            [(1536, 1024), (16385, 1)],
            [(16385, 1), (1536, 1024)],
        ],
    )
    def test_repeated_callbacks_in_one_write_keep_rejection_sticky(self, fake_loader, sizes):
        data, loader, emit = fake_loader

        def write(_):
            for width, height in sizes:
                emit(width, height)

        loader.write.side_effect = write
        with pytest.raises(ValueError, match="^image-dimensions$"):
            worker._decode({})
        loader.write.assert_called_once_with(data[:1024])
        requests = [call.args for call in loader.set_size.call_args_list]
        expected = [(810, 540), (1, 1)] if sizes[0] == (1536, 1024) else [(1, 1), (1, 1)]
        assert requests == expected
        loader.close.assert_called_once_with()
        loader.get_animation.assert_not_called()

    @pytest.mark.parametrize("second_size", [(1536, 1024), (16385, 1)])
    def test_repeated_callback_in_next_write_stops_further_feeds(self, fake_loader, second_size):
        data, loader, emit = fake_loader

        def write(_):
            size = (1536, 1024) if loader.write.call_count == 1 else second_size
            emit(*size)

        loader.write.side_effect = write
        with pytest.raises(ValueError, match="^image-dimensions$"):
            worker._decode({})
        assert [call.args[0] for call in loader.write.call_args_list] == [
            data[:1024],
            data[1024:5120],
        ]
        assert [call.args for call in loader.set_size.call_args_list] == [(810, 540), (1, 1)]
        loader.close.assert_called_once_with()
        loader.get_animation.assert_not_called()

    def test_valid_callback_during_cleanup_cannot_reverse_rejection(self, fake_loader):
        data, loader, emit = fake_loader
        loader.write.side_effect = lambda _: emit(16385, 1)
        loader.close.side_effect = lambda: emit(1536, 1024)
        with pytest.raises(ValueError, match="^image-dimensions$"):
            worker._decode({})
        loader.write.assert_called_once_with(data[:1024])
        assert [call.args for call in loader.set_size.call_args_list] == [(1, 1), (1, 1)]
        loader.close.assert_called_once_with()
        loader.get_animation.assert_not_called()

    @pytest.mark.parametrize("closing_size", [(1536, 1024), (16385, 1)])
    def test_close_time_callback_rejection_prevents_thumbnail(self, fake_loader, closing_size):
        data, loader, emit = fake_loader

        def write(_):
            if loader.write.call_count == 1:
                emit(1536, 1024)

        loader.write.side_effect = write
        loader.close.side_effect = lambda: emit(*closing_size)
        with pytest.raises(ValueError, match="^image-dimensions$"):
            worker._decode({})
        assert b"".join(call.args[0] for call in loader.write.call_args_list) == data
        assert [call.args for call in loader.set_size.call_args_list] == [(810, 540), (1, 1)]
        loader.close.assert_called_once_with()
        loader.get_animation.assert_not_called()


class TestLocalDecoder:
    @pytest.fixture(autouse=True)
    def decoder(self, monkeypatch):
        if GdkPixbuf is None:
            pytest.skip("Optional GdkPixbuf namespace is unavailable")
        monkeypatch.setattr(worker, "GdkPixbuf", GdkPixbuf)

    def test_tiny_png_no_image_or_config_writes(self, image, tmp_path):
        def inventory():
            entries = {}
            for path in tmp_path.rglob("*"):
                info = path.lstat()
                contents = (
                    path.read_bytes()
                    if stat.S_ISREG(info.st_mode)
                    else os.readlink(path)
                    if stat.S_ISLNK(info.st_mode)
                    else None
                )
                entries[path.relative_to(tmp_path)] = (
                    info.st_dev,
                    info.st_ino,
                    info.st_mode,
                    info.st_size,
                    info.st_mtime_ns,
                    info.st_ctime_ns,
                    contents,
                )
            return entries

        before = inventory()
        output = worker._decode(image)
        assert output["width"] == 2 and output["height"] == 2
        assert output["image"] == image
        assert base64.b64decode(output["png"]).startswith(b"\x89PNG")
        assert inventory() == before

    def test_first_static_gif_frame(self, tmp_path):
        path = tmp_path / "one.gif"
        path.write_bytes(base64.b64decode("R0lGODlhAQABAIAAAAAAAP///ywAAAAAAQABAAACAUwAOw=="))
        output = worker._decode(choice(path))
        assert output["source_width"] == 1 and output["width"] == 1

    @pytest.mark.parametrize("width,height", [(16385, 1), (1, 16385), (10000, 5000)])
    def test_oversized_header_only_png_has_no_preview(self, tmp_path, width, height):
        path = tmp_path / "large.png"
        path.write_bytes(png(width, height, header_only=True))
        # This truncated PNG may fail before size-prepared; it does not establish
        # decoder allocation behavior. Fake-loader tests check callback rejection.
        with pytest.raises(Exception):
            worker._decode(choice(path))

    def test_corrupt_image_has_no_fallback(self, tmp_path):
        path = tmp_path / "corrupt.png"
        path.write_bytes(b"not an image")
        with pytest.raises(Exception):
            worker._decode(choice(path))

    def test_thumbnail_downscale(self, tmp_path):
        path = tmp_path / "wide.png"
        path.write_bytes(png(1920, 1080))
        output = worker._decode(choice(path))
        assert output["source_width"] == 1920 and output["source_height"] == 1080
        assert output["width"] == 960 and output["height"] == 540


class TestOptionalDecoder:
    def test_namespace_absent_is_placeholder_error(self, image, monkeypatch):
        monkeypatch.setattr(worker, "GdkPixbuf", None)
        with pytest.raises(ValueError, match="decoder-unavailable"):
            worker._decode(image)
