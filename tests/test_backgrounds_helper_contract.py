"""Opt-in helper/client contract using only installed-in-fixture paths and guarded IPC."""

import json
import os
import struct
import zlib
from pathlib import Path

import pytest

from hyprmod.core import backgrounds

pytestmark = pytest.mark.skipif(
    not os.environ.get("ATTUNE_WALLPAPER_HELPER_SOURCE"),
    reason="explicit wallpaper helper source required for the isolated cross-repository contract",
)


def png(red: int) -> bytes:
    def chunk(kind: bytes, data: bytes) -> bytes:
        return (
            struct.pack(">I", len(data))
            + kind
            + data
            + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)
        )

    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 6, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(bytes((0, red, 0, 0, 255))))
        + chunk(b"IEND", b"")
    )


class TestInstalledHelperContract:
    def test_real_protocol_preserves_stow_and_separates_local_lockscreen(
        self, tmp_path, monkeypatch
    ):
        source = Path(os.environ["ATTUNE_WALLPAPER_HELPER_SOURCE"])
        config_root = Path(os.environ["XDG_CONFIG_HOME"])
        cache_root = tmp_path / "cache"
        cache_root.mkdir(mode=0o700)
        monkeypatch.setenv("XDG_CACHE_HOME", str(cache_root))
        monkeypatch.setenv("PYTHONDONTWRITEBYTECODE", "1")
        helper = config_root / "hypr" / "scripts" / "hypr-workspace-wallpaper"
        helper.parent.mkdir(parents=True)
        helper.write_bytes(source.read_bytes())
        helper.chmod(0o700)
        wrapper = helper.parent / "hypr-lock"
        consumer_config = helper.parent.parent / "hyprlock.conf"
        wrapper.write_bytes((source.parent / "hypr-lock").read_bytes())
        wrapper.chmod(0o755)
        consumer_config.write_bytes((source.parent.parent / "hyprlock.conf").read_bytes())
        consumer_bytes = (wrapper.read_bytes(), consumer_config.read_bytes())

        guard = tmp_path / "commands"
        guard.mkdir()
        forbidden = tmp_path / "forbidden-commands"
        monkeypatch.setenv("BACKGROUND_CONTRACT_FORBIDDEN", str(forbidden))
        for name in ("hyprctl", "systemctl", "hyprpaper", "hyprlock", "notify-send", "pgrep"):
            command = guard / name
            command.write_text(
                "#!/bin/sh\n"
                'case "$0:$*" in\n'
                "  *hyprctl*:-j\\ workspaces|*hyprctl*:-j\\ monitors) exit 1 ;;\n"
                "esac\n"
                'printf \'%s\\n\' "$0" >> "$BACKGROUND_CONTRACT_FORBIDDEN"\n'
                "exit 97\n"
            )
            command.chmod(0o700)
        monkeypatch.setenv("PATH", str(guard) + os.pathsep + os.environ["PATH"])

        library = Path(os.environ["HOME"]) / "Pictures" / "Wallpapers"
        library.mkdir(parents=True)
        first, second = library / "first.png", library / "A & B.png"
        first.write_bytes(png(32))
        second.write_bytes(png(192))
        image_bytes = (first.read_bytes(), second.read_bytes())
        tracked = tmp_path / "tracked"
        tracked.mkdir()
        target_config = tracked / "workspace-wallpapers.json"
        original = {
            "default": "~/Pictures/Wallpapers/first.png",
            "lockscreen": "~/Pictures/Wallpapers/first.png",
            "lockscreen_hosts": {"other-computer": "~/Pictures/Wallpapers/first.png"},
            "wallpaper_dirs": ["~/Pictures/Wallpapers"],
            "workspaces": {"1": "~/Pictures/Wallpapers/first.png"},
        }
        target_config.write_text(json.dumps(original))
        lexical_config = config_root / "hypr" / "workspace-wallpapers.json"
        lexical_config.symlink_to(target_config)

        blur = backgrounds.observe_blur()
        assert blur is not None, "Selected helper does not yet implement the frozen blur contract"
        assert blur.integration_status == "ready"
        assert blur.saved is None and blur.next_lock == "off"
        blur_path = config_root / "hypr/lockscreen-blur.local"
        local = config_root / "hypr/lockscreen-wallpaper.local"
        cache_link = cache_root / "hypr/lockscreen-wallpaper"
        assert not blur_path.exists() and not local.exists() and not cache_link.exists()
        original_config = target_config.read_bytes()
        result_blur = backgrounds.apply_blur(blur, "on")
        assert result_blur.outcome == "saved-only" and not result_blur.may_have_applied
        assert blur_path.read_bytes() == b"on\n"
        assert target_config.read_bytes() == original_config
        assert not local.exists() and not cache_link.exists()
        blur_info = blur_path.stat()

        snapshot = backgrounds.observe()
        assert snapshot.config_status == "valid"
        assert len(snapshot.images) == 2
        selected = next(image for image in snapshot.images if image.path == str(second))
        workspace = next(item for item in snapshot.workspaces if item.key == "1")
        preview = backgrounds.preview(selected)
        assert preview.width == preview.height == 1
        result = backgrounds.apply_desktop(snapshot, workspace, selected)
        assert result.outcome == "saved-only"
        assert result.persistence == "saved"
        assert not result.may_have_applied
        assert lexical_config.is_symlink()
        changed = json.loads(target_config.read_text())
        assert changed == {**original, "workspaces": {"1": str(second)}}

        stale = backgrounds.apply_desktop(snapshot, workspace, selected)
        assert stale.outcome == "refused"
        assert not stale.may_have_written
        after_desktop = target_config.read_bytes()

        refreshed = backgrounds.observe()
        selected = next(image for image in refreshed.images if image.path == str(second))
        result = backgrounds.apply_lockscreen(refreshed, selected)
        assert result.outcome == "complete"
        assert result.persistence == "saved"
        assert result.cache == "updated"
        assert not result.may_have_applied
        assert local.read_text().strip() == str(second)
        assert (cache_root / "hypr" / "lockscreen-wallpaper").resolve() == second
        assert target_config.read_bytes() == after_desktop
        assert lexical_config.is_symlink()
        assert (first.read_bytes(), second.read_bytes()) == image_bytes
        assert blur_path.read_bytes() == b"on\n" and blur_path.stat() == blur_info
        assert (wrapper.read_bytes(), consumer_config.read_bytes()) == consumer_bytes
        image_local_bytes, cache_target = local.read_bytes(), os.readlink(cache_link)
        blur = backgrounds.observe_blur()
        assert blur is not None and blur.saved == blur.next_lock == "on"
        assert backgrounds.apply_blur(blur, "off").outcome == "saved-only"
        assert blur_path.read_bytes() == b"off\n"
        blur = backgrounds.observe_blur()
        assert blur is not None and blur.saved == blur.next_lock == "off"
        unchanged = blur_path.stat()
        assert backgrounds.apply_blur(blur, "off").outcome == "saved-only"
        assert blur_path.stat() == unchanged
        assert target_config.read_bytes() == after_desktop
        assert local.read_bytes() == image_local_bytes and os.readlink(cache_link) == cache_target
        assert (first.read_bytes(), second.read_bytes()) == image_bytes
        assert (wrapper.read_bytes(), consumer_config.read_bytes()) == consumer_bytes
        assert not forbidden.exists()
