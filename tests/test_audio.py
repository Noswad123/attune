"""All pactl interactions are mocked; no host audio access is permitted."""

import json
import subprocess
import threading
from dataclasses import FrozenInstanceError, replace
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from hyprmod.core import audio


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    def forbidden(*args, **kwargs):
        pytest.fail("Unmocked audio subprocess")

    monkeypatch.setattr(audio.subprocess, "Popen", forbidden)
    monkeypatch.delenv("PULSE_SERVER", raising=False)
    monkeypatch.setenv("XDG_RUNTIME_DIR", "/run/user/attune-test")


@pytest.fixture
def sink_record():
    # pactl v17.0 get_sink_info_callback and pa_sink_ports_to_json_array.
    return {
        "index": 7,
        "name": "alsa_output.test",
        "description": "Speakers",
        "state": "SUSPENDED",
        "channel_map": "front-left,front-right",
        "volume": {"front-left": {"value": 65536}, "front-right": {"value": 32768}},
        "mute": False,
        "active_port": "analog-output",
        "ports": [{"name": "analog-output", "availability": "availability unknown"}],
    }


@pytest.fixture
def target():
    return audio.AudioSink(
        7,
        "alsa_output.test",
        "Old label",
        True,
        ("front-left", "front-right"),
        (65536, 32768),
        False,
    )


@pytest.fixture
def scripted(monkeypatch):
    responses = []
    calls = []

    def run(argv, cancel_event, deadline):
        audio._check_cancel(cancel_event)
        assert deadline > audio.time.monotonic()
        calls.append(argv)
        assert responses, f"Unexpected pactl command: {argv}"
        response = responses.pop(0)
        if isinstance(response, Exception):
            raise response
        if callable(response):
            response = response()
        return response if isinstance(response, bytes) else json.dumps(response).encode()

    monkeypatch.setattr(audio, "_run", run)
    return responses, calls


def observation(responses, records, default="alsa_output.test", after=None):
    responses.extend(
        [
            {"default_sink_name": default},
            records,
            {"default_sink_name": default if after is None else after},
        ]
    )


class TestObservation:
    def test_schema_identity_unknown_availability_and_stable_argv(self, scripted, sink_record):
        responses, calls = scripted
        observation(responses, [sink_record])
        snapshot = audio.observe()
        assert snapshot.sinks == (
            audio.AudioSink(
                7,
                "alsa_output.test",
                "Speakers",
                True,
                ("front-left", "front-right"),
                (65536, 32768),
                False,
            ),
        )
        assert snapshot.default_name == "alsa_output.test"
        assert datetime.fromisoformat(snapshot.observed_at).tzinfo == UTC
        assert calls == [
            ["pactl", "--format=json", "--", "info"],
            ["pactl", "--format=json", "--", "list", "sinks"],
            ["pactl", "--format=json", "--", "info"],
        ]
        with pytest.raises(FrozenInstanceError):
            setattr(snapshot, "default_name", None)
        with pytest.raises(FrozenInstanceError):
            setattr(snapshot.sinks[0], "name", "changed")

    @pytest.mark.parametrize("default", ["", "not_in_inventory"])
    def test_empty_inventory_and_absent_or_unknown_default(self, scripted, default):
        observation(scripted[0], [], default)
        snapshot = audio.observe()
        assert snapshot.sinks == ()
        assert snapshot.default_name == (default or None)

    def test_duplicate_labels_are_allowed(self, scripted, sink_record):
        second = {**sink_record, "index": 8, "name": "other"}
        observation(scripted[0], [sink_record, second])
        assert len(audio.observe().sinks) == 2

    @pytest.mark.parametrize(
        ("ports", "active", "expected"),
        [
            ([], None, True),
            ([{"name": "p", "availability": "not available"}], "p", False),
            ([{"name": "p", "availability": "not available"}], None, False),
            ([{"name": "p", "availability": "available"}], "p", True),
            ([{"name": "p", "availability": "availability unknown"}], None, True),
            (
                [
                    {"name": "p", "availability": "not available"},
                    {"name": "q", "availability": "available"},
                ],
                "p",
                False,
            ),
        ],
    )
    def test_port_availability(self, scripted, sink_record, ports, active, expected):
        observation(scripted[0], [{**sink_record, "ports": ports, "active_port": active}])
        assert audio.observe().sinks[0].available is expected

    @pytest.mark.parametrize(
        ("field", "value"),
        [
            ("index", True),
            ("index", -1),
            ("index", 0xFFFFFFFF),
            ("index", "7"),
            ("name", ""),
            ("name", "@DEFAULT_SINK@"),
            ("name", "output\x00bad"),
            ("description", None),
            ("ports", {}),
            ("ports", [None]),
            ("ports", [{"name": "p", "availability": "unknown"}]),
            ("active_port", "missing"),
            ("active_port", []),
        ],
    )
    def test_malformed_records(self, scripted, sink_record, field, value):
        observation(scripted[0], [{**sink_record, field: value}])
        with pytest.raises(audio.AudioError):
            audio.observe()

    @pytest.mark.parametrize("field", ["index", "name"])
    def test_duplicate_identity_rejected(self, scripted, sink_record, field):
        second = {**sink_record, "index": 8, "name": "other"}
        second[field] = sink_record[field]
        observation(scripted[0], [sink_record, second])
        with pytest.raises(audio.AudioError, match="duplicate"):
            audio.observe()

    @pytest.mark.parametrize(
        "field",
        ["index", "name", "description", "ports", "active_port", "channel_map", "volume", "mute"],
    )
    def test_missing_sink_fields(self, scripted, sink_record, field):
        del sink_record[field]
        observation(scripted[0], [sink_record])
        with pytest.raises(audio.AudioError):
            audio.observe()

    def test_duplicate_ports(self, scripted, sink_record):
        sink_record["ports"] *= 2
        observation(scripted[0], [sink_record])
        with pytest.raises(audio.AudioError, match="port availability"):
            audio.observe()

    @pytest.mark.parametrize("records", [{}, [None], [7]])
    def test_invalid_list(self, scripted, records):
        observation(scripted[0], records)
        with pytest.raises(audio.AudioError):
            audio.observe()

    @pytest.mark.parametrize("info", [{}, [], {"default_sink_name": None}])
    def test_invalid_info(self, scripted, info):
        scripted[0].append(info)
        with pytest.raises(audio.AudioError):
            audio.observe()

    @pytest.mark.parametrize(
        "raw", [b"not json", b"\xff", b'{"default_sink_name":"a","default_sink_name":"b"}']
    )
    def test_malformed_json(self, scripted, raw):
        scripted[0].append(raw)
        with pytest.raises(audio.AudioError):
            audio.observe()

    def test_default_read_race_refuses_without_retry(self, scripted, sink_record):
        observation(scripted[0], [sink_record], after="another")
        with pytest.raises(audio.AudioError, match="changed during observation"):
            audio.observe()
        assert len(scripted[1]) == 3

    def test_cancel_before_read(self, scripted):
        event = threading.Event()
        event.set()
        with pytest.raises(audio.AudioError, match="cancelled"):
            audio.observe(cancel_event=event)
        assert scripted[1] == []


class TestSelection:
    def test_verified_selection_ignores_description_changes(self, scripted, sink_record, target):
        responses, calls = scripted
        observation(responses, [sink_record], "other")
        responses.append(b"")
        observation(responses, [sink_record])
        snapshot = audio.select_default(target)
        assert snapshot.default_name == target.name
        assert snapshot.sinks[0].description == "Speakers"
        assert calls[3] == ["pactl", "--", "set-default-sink", target.name]
        assert len(calls) == 7
        assert not responses

    def test_noop_reobserves_without_write(self, scripted, sink_record, target):
        observation(scripted[0], [sink_record])
        assert audio.select_default(target).default_name == target.name
        assert len(scripted[1]) == 3

    def test_failed_preflight_never_mutates(self, scripted, target):
        scripted[0].append(audio.AudioError("pactl failed"))
        with pytest.raises(audio.AudioError, match="pactl failed"):
            audio.select_default(target)
        assert scripted[1] == [["pactl", "--format=json", "--", "info"]]

    def test_cancel_before_selection_never_reads_or_writes(self, scripted, target):
        event = threading.Event()
        event.set()
        with pytest.raises(audio.AudioError, match="cancelled"):
            audio.select_default(target, cancel_event=event)
        assert scripted[1] == []

    def test_fresh_availability_is_authoritative(self, scripted, sink_record, target):
        observation(scripted[0], [sink_record])
        assert audio.select_default(replace(target, available=False)).default_name == target.name
        assert len(scripted[1]) == 3

    @pytest.mark.parametrize("change", ["gone", "index", "name", "unavailable"])
    def test_stale_identity_or_unavailable_refuses(self, scripted, sink_record, target, change):
        if change == "index":
            sink_record["index"] = 8
        elif change == "name":
            sink_record["name"] = "reused_index"
        elif change == "unavailable":
            sink_record["ports"][0]["availability"] = "not available"
        observation(scripted[0], [] if change == "gone" else [sink_record])
        with pytest.raises(audio.AudioError, match="Refresh first"):
            audio.select_default(target)
        assert len(scripted[1]) == 3

    @pytest.mark.parametrize("name", ["@DEFAULT_SINK@", "a;touch bad", "a\n", "a\x00", ""])
    def test_untrusted_argument_rejected_before_read(self, scripted, target, name):
        with pytest.raises(audio.AudioError):
            audio.select_default(replace(target, name=name))
        assert scripted[1] == []

    def test_leading_dash_is_protected_from_option_parsing(self, scripted, sink_record, target):
        sink_record["name"] = "--help"
        target = replace(target, name="--help")
        observation(scripted[0], [sink_record], "other")
        scripted[0].append(b"")
        observation(scripted[0], [sink_record], "--help")
        audio.select_default(target)
        assert scripted[1][3] == ["pactl", "--", "set-default-sink", "--help"]

    @pytest.mark.parametrize("change", ["default", "gone", "index", "name", "unavailable"])
    def test_post_mismatch_is_uncertain(self, scripted, sink_record, target, change):
        observation(scripted[0], [dict(sink_record)], "other")
        scripted[0].append(b"")
        post = {**sink_record, "ports": [dict(sink_record["ports"][0])]}
        if change == "index":
            post["index"] = 8
        elif change == "name":
            post["name"] = "reused_index"
        elif change == "unavailable":
            post["ports"][0]["availability"] = "not available"
        observation(
            scripted[0],
            [] if change == "gone" else [post],
            "other" if change == "default" else target.name,
        )
        with pytest.raises(audio.AudioError, match="unknown and may have applied"):
            audio.select_default(target)
        assert len(scripted[1]) == 7

    @pytest.mark.parametrize("stage", ["write", "post-read"])
    @pytest.mark.parametrize("reason", ["failed", "timed out", "cancelled", "closed"])
    def test_failed_write_or_post_read_is_uncertain(
        self, scripted, sink_record, target, stage, reason
    ):
        observation(scripted[0], [sink_record], "other")
        if stage == "post-read":
            scripted[0].append(b"")
        scripted[0].append(audio.AudioError(reason))
        with pytest.raises(audio.AudioError, match="unknown and may have applied"):
            audio.select_default(target)
        assert len(scripted[1]) == (4 if stage == "write" else 5)

    def test_cancel_after_preflight_does_not_write(self, scripted, sink_record, target):
        event = threading.Event()
        observation(scripted[0], [sink_record], "other")

        def cancelled_info():
            event.set()
            return {"default_sink_name": "other"}

        scripted[0][-1] = cancelled_info
        with pytest.raises(audio.AudioError, match="cancelled"):
            audio.select_default(target, cancel_event=event)
        assert len(scripted[1]) == 3

    def test_cancel_during_write_is_uncertain(self, scripted, sink_record, target):
        event = threading.Event()
        observation(scripted[0], [sink_record], "other")

        def cancelled_write():
            event.set()
            return b""

        scripted[0].append(cancelled_write)
        with pytest.raises(audio.AudioError, match="unknown and may have applied"):
            audio.select_default(target, cancel_event=event)
        assert len(scripted[1]) == 4


def with_levels(record, volume, muted=False):
    return {
        **record,
        "volume": {
            channel: {"value": value}
            for channel, value in zip(record["channel_map"].split(","), volume, strict=True)
        },
        "mute": muted,
    }


class TestLevelSchema:
    @pytest.mark.parametrize(
        ("field", "value"),
        [
            ("channel_map", None),
            ("channel_map", []),
            ("channel_map", ""),
            ("channel_map", "front-left,front-left"),
            ("channel_map", "front-left, front-right"),
            ("channel_map", "stereo"),
            ("channel_map", "unknown"),
            ("channel_map", "aux32"),
            ("volume", []),
            ("volume", {}),
            ("volume", {"error": "invalid"}),
            ("volume", {"front-left": {"value": 1}}),
            ("volume", {"front-left": {"value": 1}, "front-right": None}),
            ("volume", {"front-left": {}, "front-right": {"value": 1}}),
            ("mute", 0),
            ("mute", 1),
            ("mute", "false"),
            ("mute", None),
        ],
    )
    def test_rejects_unsupported_schema(self, scripted, sink_record, field, value):
        observation(scripted[0], [{**sink_record, field: value}])
        with pytest.raises(audio.AudioError):
            audio.observe()
        assert all("--format=json" in call for call in scripted[1])

    @pytest.mark.parametrize("value", [True, False, -1, 0x80000000, 0xFFFFFFFF, 1.5, "65536", None])
    def test_invalid_raw_volume(self, scripted, sink_record, value):
        observation(scripted[0], [with_levels(sink_record, (value, 32768))])
        with pytest.raises(audio.AudioError):
            audio.observe()

    @pytest.mark.parametrize("channel_map", ["", "unknown", "aux32", "front-left,front-left"])
    def test_invalid_positions_even_with_matching_volume_keys(
        self, scripted, sink_record, channel_map
    ):
        record = {**sink_record, "channel_map": channel_map}
        observation(scripted[0], [with_levels(record, (1,) * len(channel_map.split(",")))])
        with pytest.raises(audio.AudioError, match="unsupported audio channel map"):
            audio.observe()

    @pytest.mark.parametrize("count", [1, 32, 33])
    def test_channel_limits(self, scripted, sink_record, count):
        channels = [f"aux{i}" for i in range(min(count, 32))]
        if count == 33:
            channels.append("mono")
        record = {**sink_record, "channel_map": ",".join(channels)}
        observation(scripted[0], [with_levels(record, (12345,) * count)])
        if count == 33:
            with pytest.raises(audio.AudioError):
                audio.observe()
        else:
            sink = audio.observe().sinks[0]
            assert sink.channels == tuple(channels)
            assert sink.volume == (12345,) * count
            assert sink.muted is False

    def test_volume_keys_need_not_follow_map_order(self, scripted, sink_record):
        sink_record["volume"] = {
            "front-right": {"value": 32768, "value_percent": "wrong", "db": None},
            "front-left": {"value": 65536, "value_percent": "wrong", "db": None},
        }
        observation(scripted[0], [sink_record])
        assert audio.observe().sinks[0].volume == (65536, 32768)

    def test_duplicate_volume_json_key_rejected(self, scripted, sink_record):
        observation(scripted[0], [sink_record])
        scripted[0][1] = (
            json.dumps([sink_record])
            .replace(
                '"front-left": {"value": 65536}',
                '"front-left": {"value": 65536}, "front-left": {"value": 1}',
            )
            .encode()
        )
        with pytest.raises(audio.AudioError, match="duplicate"):
            audio.observe()

    @pytest.mark.parametrize("value", [98304, 0x7FFFFFFF])
    def test_observation_preserves_boost_exactly(self, scripted, sink_record, value):
        observation(scripted[0], [with_levels(sink_record, (value, 12345), True)])
        sink = audio.observe().sinks[0]
        assert sink.volume == (value, 12345)
        assert sink.muted is True
        assert len(scripted[1]) == 3


class TestOutputControls:
    @pytest.mark.parametrize("muted", [False, True])
    @pytest.mark.parametrize(
        ("fresh", "percent", "expected"),
        [
            ((65536, 32768), 50, (32768, 16384)),
            ((98304, 24576), 100, (65536, 16384)),
            ((0, 65536), 25, (0, 16384)),
            ((0, 0), 50, (32768, 32768)),
            ((65536, 32768), 0, (0, 0)),
            ((3, 2), 1, (655, 436)),
            ((100, 100), 33, (21627, 21627)),
        ],
    )
    def test_volume_uses_fresh_ratios_absolute_raw_argv_and_preserves_mute(
        self, scripted, sink_record, target, muted, fresh, percent, expected
    ):
        responses, calls = scripted
        observation(responses, [with_levels(sink_record, fresh, muted)])
        responses.append(b"")
        observation(responses, [with_levels(sink_record, expected, muted)])
        result = audio.set_volume(target, percent)
        assert result.sinks[0].volume == expected
        assert result.sinks[0].muted is muted
        assert calls[3] == [
            "pactl",
            "--",
            "set-sink-volume",
            target.name,
            *(str(v) for v in expected),
        ]
        assert len(calls) == 7
        assert all("--format=json" in call for call in calls[:3] + calls[4:])
        assert not responses

    @pytest.mark.parametrize("muted", [False, True])
    def test_absolute_mute_preserves_fresh_boost_and_balance(
        self, scripted, sink_record, target, muted
    ):
        responses, calls = scripted
        fresh = (98304, 12345)
        observation(responses, [with_levels(sink_record, fresh, not muted)])
        responses.append(b"")
        observation(responses, [with_levels(sink_record, fresh, muted)])
        result = audio.set_mute(target, muted)
        assert result.sinks[0].volume == fresh
        assert result.sinks[0].muted is muted
        assert calls[3] == ["pactl", "--", "set-sink-mute", target.name, "1" if muted else "0"]
        assert len(calls) == 7
        assert all("--format=json" in call for call in calls[:3] + calls[4:])
        assert not responses

    @pytest.mark.parametrize("count", [1, 4, 31])
    def test_volume_scales_every_channel_in_map_order(self, scripted, sink_record, target, count):
        channels = tuple(f"aux{i}" for i in range(count))
        record = {**sink_record, "channel_map": ",".join(channels)}
        fresh = tuple(65536 * (i + 1) for i in range(count))
        expected = tuple(v * 32768 // max(fresh) for v in fresh)
        target = replace(target, channels=channels, volume=fresh)
        observation(scripted[0], [with_levels(record, fresh)])
        scripted[0].append(b"")
        observation(scripted[0], [with_levels(record, expected)])
        assert audio.set_volume(target, 50).sinks[0].volume == expected
        assert scripted[1][3] == [
            "pactl",
            "--",
            "set-sink-volume",
            target.name,
            *(str(v) for v in expected),
        ]
        assert len(scripted[1]) == 7

    @pytest.fixture
    def wide_output(self, sink_record, target):
        channels = tuple(f"aux{i}" for i in range(32))
        volume = tuple(65536 - i * 1024 for i in range(32))
        record = with_levels({**sink_record, "channel_map": ",".join(channels)}, volume)
        return record, replace(target, channels=channels, volume=volume)

    @pytest.mark.parametrize("percent", [0, 50])
    def test_32_channel_volume_change_refuses_before_dispatch(self, scripted, wide_output, percent):
        record, target = wide_output
        observation(scripted[0], [record])
        assert audio.MAX_VOLUME_CHANNELS == 31
        with pytest.raises(audio.AudioError, match="at most 31 channels") as error:
            audio.set_volume(target, percent)
        assert "unknown" not in str(error.value)
        assert "may have applied" not in str(error.value)
        assert scripted[1] == [
            ["pactl", "--format=json", "--", "info"],
            ["pactl", "--format=json", "--", "list", "sinks"],
            ["pactl", "--format=json", "--", "info"],
        ]
        assert not scripted[0]

    def test_32_channel_volume_noop_returns_fresh_readonly_state(self, scripted, wide_output):
        record, target = wide_output
        observation(scripted[0], [record])
        stale = replace(target, volume=(0,) * 32)
        assert audio.set_volume(stale, 100).sinks[0].volume == target.volume
        assert len(scripted[1]) == 3
        assert all("--format=json" in call for call in scripted[1])
        assert not scripted[0]

    @pytest.mark.parametrize("muted", [False, True])
    def test_32_channel_mute_remains_supported(self, scripted, wide_output, muted):
        record, target = wide_output
        observation(scripted[0], [{**record, "mute": not muted}])
        scripted[0].append(b"")
        observation(scripted[0], [{**record, "mute": muted}])
        sink = audio.set_mute(target, muted).sinks[0]
        assert sink.channels == target.channels
        assert sink.volume == target.volume
        assert sink.muted is muted
        assert scripted[1][3] == [
            "pactl",
            "--",
            "set-sink-mute",
            target.name,
            "1" if muted else "0",
        ]
        assert len(scripted[1]) == 7
        assert not scripted[0]

    def test_32_channel_default_selection_remains_supported(self, scripted, wide_output):
        record, target = wide_output
        observation(scripted[0], [record], "other")
        scripted[0].append(b"")
        observation(scripted[0], [record])
        result = audio.select_default(target)
        assert result.default_name == target.name
        assert result.sinks[0].channels == target.channels
        assert result.sinks[0].volume == target.volume
        assert result.sinks[0].muted is False
        assert scripted[1][3] == ["pactl", "--", "set-default-sink", target.name]
        assert len(scripted[1]) == 7
        assert not scripted[0]

    @pytest.mark.parametrize("action,value", [(audio.set_volume, 50), (audio.set_mute, True)])
    def test_leading_dash_name_is_not_an_option(self, scripted, sink_record, target, action, value):
        target = replace(target, name="--help")
        record = {**sink_record, "name": target.name}
        observation(scripted[0], [record], target.name)
        scripted[0].append(b"")
        post = with_levels(
            record,
            (32768, 16384) if action is audio.set_volume else target.volume,
            action is audio.set_mute,
        )
        observation(scripted[0], [post], target.name)
        action(target, value)
        assert scripted[1][3][:4] == [
            "pactl",
            "--",
            "set-sink-volume" if action is audio.set_volume else "set-sink-mute",
            "--help",
        ]
        assert len(scripted[1]) == 7

    @pytest.mark.parametrize(
        ("action", "value", "fresh", "muted"),
        [
            (audio.set_volume, 50, (32768, 12345), False),
            (audio.set_volume, 0, (0, 0), True),
            (audio.set_mute, True, (98304, 12345), True),
            (audio.set_mute, False, (98304, 12345), False),
        ],
    )
    def test_noop_requires_fresh_requested_state(
        self, scripted, sink_record, target, action, value, fresh, muted
    ):
        observation(scripted[0], [with_levels(sink_record, fresh, muted)])
        result = action(target, value)
        assert result.sinks[0].volume == fresh
        assert result.sinks[0].muted is muted
        assert len(scripted[1]) == 3
        assert not scripted[0]

    @pytest.mark.parametrize("value", [True, False, -1, 101, 1.0, "50", None])
    def test_invalid_percent_never_reads(self, scripted, target, value):
        with pytest.raises(audio.AudioError, match="integer from 0 to 100"):
            audio.set_volume(target, value)
        assert scripted[1] == []

    @pytest.mark.parametrize("value", [0, 1, "toggle", "true", None])
    def test_invalid_mute_never_reads(self, scripted, target, value):
        with pytest.raises(audio.AudioError, match="boolean"):
            audio.set_mute(target, value)
        assert scripted[1] == []

    @pytest.mark.parametrize("action,value", [(audio.set_volume, 50), (audio.set_mute, True)])
    @pytest.mark.parametrize(
        "change", ["gone", "index", "name", "unavailable", "default", "no-default", "map"]
    )
    def test_preflight_refuses_stale_or_nondefault_without_write(
        self, scripted, sink_record, target, action, value, change
    ):
        record = {**sink_record}
        if change == "index":
            record["index"] = 8
        elif change == "name":
            record["name"] = "new_identity"
        elif change == "unavailable":
            record["ports"] = [{"name": "analog-output", "availability": "not available"}]
        elif change == "map":
            record["channel_map"] = "front-right,front-left"
        default = "other" if change == "default" else "" if change == "no-default" else target.name
        observation(scripted[0], [] if change == "gone" else [record], default)
        with pytest.raises(audio.AudioError, match="Refresh first"):
            action(target, value)
        assert len(scripted[1]) == 3
        assert not scripted[0]

    @pytest.mark.parametrize("action,value", [(audio.set_volume, 50), (audio.set_mute, True)])
    @pytest.mark.parametrize(
        "changes",
        [
            {"name": "@DEFAULT_SINK@"},
            {"index": True},
            {"available": 1},
            {"channels": ("front-left", "front-left")},
            {"channels": []},
            {"volume": (True, 32768)},
            {"volume": (65536,)},
            {"muted": 0},
        ],
    )
    def test_invalid_target_never_reads(self, scripted, target, action, value, changes):
        with pytest.raises(audio.AudioError):
            action(replace(target, **changes), value)
        assert scripted[1] == []

    @pytest.mark.parametrize("action,value", [(audio.set_volume, 50), (audio.set_mute, True)])
    @pytest.mark.parametrize(
        "change", ["default", "gone", "index", "name", "unavailable", "map", "volume", "mute"]
    )
    def test_post_mismatch_is_uncertain_without_repair(
        self, scripted, sink_record, target, action, value, change
    ):
        observation(scripted[0], [sink_record])
        scripted[0].append(b"")
        post = with_levels(
            sink_record,
            (32768, 16384) if action is audio.set_volume else (65536, 32768),
            action is audio.set_mute,
        )
        if change == "index":
            post["index"] = 8
        elif change == "name":
            post["name"] = "reused_index"
        elif change == "unavailable":
            post["ports"] = [{"name": "analog-output", "availability": "not available"}]
        elif change == "map":
            post["channel_map"] = "front-right,front-left"
        elif change == "volume":
            post["volume"]["front-right"]["value"] += 2
        elif change == "mute":
            post["mute"] = not post["mute"]
        observation(
            scripted[0],
            [] if change == "gone" else [post],
            "other" if change == "default" else target.name,
        )
        with pytest.raises(audio.AudioError, match="unknown and may have applied"):
            action(target, value)
        assert len(scripted[1]) == 7
        assert not scripted[0]

    @pytest.mark.parametrize("action,value", [(audio.set_volume, 50), (audio.set_mute, True)])
    @pytest.mark.parametrize("stage", ["preflight", "write", "post-read"])
    @pytest.mark.parametrize("reason", ["failed", "timed out", "cancelled", "cleanup unknown"])
    def test_failure_is_uncertain_only_after_dispatch(
        self, scripted, sink_record, target, action, value, stage, reason
    ):
        if stage != "preflight":
            observation(scripted[0], [sink_record])
        if stage == "post-read":
            scripted[0].append(b"")
        scripted[0].append(audio.AudioError(reason))
        with pytest.raises(audio.AudioError) as error:
            action(target, value)
        assert ("may have applied" in str(error.value)) is (stage != "preflight")
        assert len(scripted[1]) == {"preflight": 1, "write": 4, "post-read": 5}[stage]
        assert not scripted[0]

    @pytest.mark.parametrize("action,value", [(audio.set_volume, 50), (audio.set_mute, True)])
    @pytest.mark.parametrize("stage", ["before", "preflight", "write"])
    def test_cancellation_does_not_retry(self, scripted, sink_record, target, action, value, stage):
        event = threading.Event()

        def cancelled_info():
            event.set()
            return {"default_sink_name": target.name}

        def cancelled_write():
            event.set()
            return b""

        if stage == "before":
            event.set()
        else:
            observation(scripted[0], [sink_record])
            if stage == "preflight":
                scripted[0][-1] = cancelled_info
            else:
                scripted[0].append(cancelled_write)
        with pytest.raises(audio.AudioError) as error:
            action(target, value, cancel_event=event)
        assert ("may have applied" in str(error.value)) is (stage == "write")
        assert len(scripted[1]) == {"before": 0, "preflight": 3, "write": 4}[stage]
        assert not scripted[0]

    def test_selection_does_not_copy_or_normalize_boost(self, scripted, sink_record, target):
        fresh = with_levels(sink_record, (98304, 12345), True)
        observation(scripted[0], [fresh], "other")
        scripted[0].append(b"")
        observation(scripted[0], [fresh])
        sink = audio.select_default(target).sinks[0]
        assert sink.volume == (98304, 12345)
        assert sink.muted is True
        assert scripted[1][3] == ["pactl", "--", "set-default-sink", target.name]
        assert len(scripted[1]) == 7


@pytest.fixture
def child(monkeypatch):
    process = MagicMock()
    process.returncode = 0
    process.poll.side_effect = lambda: process.returncode
    process.stdout.fileno.return_value = 11
    process.stderr.fileno.return_value = 12
    popen = MagicMock(return_value=process)
    monkeypatch.setattr(audio.subprocess, "Popen", popen)
    monkeypatch.setattr(audio.os, "set_blocking", MagicMock())
    chunks = {11: [b"{}", b""], 12: [b""]}
    keys = {}

    def register(stream, events, data):
        keys[stream] = SimpleNamespace(fd=stream.fileno(), fileobj=stream, data=data)

    selector = MagicMock()
    selector.__enter__.return_value = selector
    selector.register.side_effect = register
    selector.unregister.side_effect = keys.pop
    selector.get_map.side_effect = lambda: keys
    selector.select.side_effect = lambda timeout: [(key, 1) for key in list(keys.values())]
    monkeypatch.setattr(audio.selectors, "DefaultSelector", lambda: selector)
    monkeypatch.setattr(audio.os, "read", lambda fd, size: chunks[fd].pop(0))
    return process, popen, chunks, selector


class TestBoundedChild:
    def test_capture_fixed_options_and_cleanup(self, child):
        process, popen, _, _ = child
        argv = ["pactl", "--format=json", "--", "info"]
        assert audio._run(argv, None, audio.time.monotonic() + 1) == b"{}"
        args, kwargs = popen.call_args
        assert args == (["pactl", "--server=unix:/run/user/attune-test/pulse/native", *argv[1:]],)
        assert argv == ["pactl", "--format=json", "--", "info"]
        assert kwargs["shell"] is False
        assert kwargs["stdin"] == subprocess.DEVNULL
        assert kwargs["stdout"] == kwargs["stderr"] == subprocess.PIPE
        assert kwargs["env"]["LC_ALL"] == "C"
        process.kill.assert_not_called()
        process.wait.assert_called_once_with(timeout=audio._CLEANUP_SECONDS)
        process.stdout.close.assert_called_once()
        process.stderr.close.assert_called_once()

    @pytest.mark.parametrize(
        "argv",
        [
            ["pactl", "--format=json", "--", "info"],
            ["pactl", "--format=json", "--", "list", "sinks"],
            ["pactl", "--", "set-default-sink", "--help"],
            ["pactl", "--", "set-sink-volume", "--help", "65536", "32768"],
            ["pactl", "--", "set-sink-mute", "--help", "1"],
        ],
    )
    @pytest.mark.parametrize(
        "server",
        [None, "", "unix:/operator/native", "tcp:audio:4713", "--help", "unix:/path;not-a-shell"],
    )
    def test_server_injection_for_all_commands(self, child, monkeypatch, argv, server):
        if server is not None:
            monkeypatch.setenv("PULSE_SERVER", server)
        if server:
            # An explicit operator endpoint needs no runtime directory.
            monkeypatch.delenv("XDG_RUNTIME_DIR", raising=False)
        audio._run(argv, None, audio.time.monotonic() + 1)
        expected = server or "unix:/run/user/attune-test/pulse/native"
        command = child[1].call_args.args[0]
        assert command == ["pactl", "--server=" + expected, *argv[1:]]
        assert command.index("--server=" + expected) < command.index("--")

    @pytest.mark.parametrize("server", [None, ""])
    @pytest.mark.parametrize("runtime", [None, "", "relative/runtime"])
    def test_missing_or_relative_runtime_without_server_never_spawns(
        self, child, monkeypatch, server, runtime
    ):
        if server is not None:
            monkeypatch.setenv("PULSE_SERVER", server)
        if runtime is None:
            monkeypatch.delenv("XDG_RUNTIME_DIR", raising=False)
        else:
            monkeypatch.setenv("XDG_RUNTIME_DIR", runtime)
        monkeypatch.setenv("PULSE_RUNTIME_PATH", "/ignored/pulse-runtime")
        with pytest.raises(audio.AudioError, match="absolute XDG_RUNTIME_DIR"):
            audio.observe()
        child[1].assert_not_called()

    def test_whitespace_server_is_invalid_without_fallback(self, child, monkeypatch):
        monkeypatch.setenv("PULSE_SERVER", " \t ")
        with pytest.raises(audio.AudioError, match="Invalid audio server endpoint"):
            audio.observe()
        child[1].assert_not_called()

    def test_runtime_root_and_ignored_pulse_runtime_override(self, child, monkeypatch):
        monkeypatch.setenv("XDG_RUNTIME_DIR", "/")
        monkeypatch.setenv("PULSE_RUNTIME_PATH", "/ignored/pulse-runtime")
        audio._run(["pactl", "--", "info"], None, audio.time.monotonic() + 1)
        assert child[1].call_args.args[0] == [
            "pactl",
            "--server=unix:/pulse/native",
            "--",
            "info",
        ]

    @pytest.mark.parametrize("already_default", [False, True])
    def test_public_selection_injects_server_in_preflight_write_and_postread(
        self, child, monkeypatch, sink_record, already_default
    ):
        responses = []
        observation(responses, [sink_record], sink_record["name"] if already_default else "other")
        if not already_default:
            responses.append(b"")
            observation(responses, [sink_record])
        process, popen, chunks, _ = child
        monkeypatch.setenv("PULSE_SERVER", "unix:/operator/native")

        def spawn(*args, **kwargs):
            response = responses.pop(0)
            chunks[11] = [
                response if isinstance(response, bytes) else json.dumps(response).encode(),
                b"",
            ]
            chunks[12] = [b""]
            return process

        popen.side_effect = spawn
        target = audio.AudioSink(
            7,
            sink_record["name"],
            "Old label",
            True,
            ("front-left", "front-right"),
            (65536, 32768),
            False,
        )
        assert audio.select_default(target).default_name == target.name
        assert not responses
        commands = [call.args[0] for call in popen.call_args_list]
        assert len(commands) == (3 if already_default else 7)
        assert all(command[1] == "--server=unix:/operator/native" for command in commands)
        if not already_default:
            assert commands[3] == [
                "pactl",
                "--server=unix:/operator/native",
                "--",
                "set-default-sink",
                target.name,
            ]

    @pytest.mark.parametrize("action,value", [(audio.set_volume, 50), (audio.set_mute, True)])
    def test_public_controls_inject_server_in_every_command(
        self, child, monkeypatch, sink_record, target, action, value
    ):
        responses = []
        observation(responses, [sink_record])
        responses.append(b"")
        post = with_levels(
            sink_record,
            (32768, 16384) if action is audio.set_volume else target.volume,
            action is audio.set_mute,
        )
        observation(responses, [post])
        process, popen, chunks, _ = child
        monkeypatch.setenv("PULSE_SERVER", "unix:/operator/native")

        def spawn(*args, **kwargs):
            response = responses.pop(0)
            chunks[11] = [
                response if isinstance(response, bytes) else json.dumps(response).encode(),
                b"",
            ]
            chunks[12] = [b""]
            return process

        popen.side_effect = spawn
        action(target, value)
        commands = [call.args[0] for call in popen.call_args_list]
        assert len(commands) == 7
        assert all(command[1] == "--server=unix:/operator/native" for command in commands)
        assert commands[3][2] == "--"
        assert commands[3][4] == target.name
        assert not responses

    @pytest.mark.parametrize("stream", [11, 12])
    def test_oversize_output_kills_and_reaps(self, child, monkeypatch, stream):
        process, _, chunks, _ = child
        monkeypatch.setattr(audio, "_MAX_OUTPUT", 4)
        monkeypatch.setattr(audio, "_MAX_STDERR", 4)
        chunks[stream] = [b"12345"]
        process.returncode = None
        with pytest.raises(audio.AudioError, match="output limit"):
            audio._run(["pactl"], None, audio.time.monotonic() + 1)
        process.kill.assert_called_once()
        process.wait.assert_called_once_with(timeout=audio._CLEANUP_SECONDS)
        process.stdout.close.assert_called_once()
        process.stderr.close.assert_called_once()

    def test_nonzero(self, child):
        child[0].returncode = 1
        with pytest.raises(audio.AudioError, match="pactl failed"):
            audio._run(["pactl"], None, audio.time.monotonic() + 1)

    def test_output_limit_is_cumulative_and_read_size_bounded(self, child, monkeypatch):
        process, _, chunks, _ = child
        monkeypatch.setattr(audio, "_MAX_OUTPUT", 4)
        chunks[11] = [b"12", b"34", b"5"]
        reads = []

        def read(fd, size):
            reads.append((fd, size))
            return chunks[fd].pop(0)

        monkeypatch.setattr(audio.os, "read", read)
        process.returncode = None
        with pytest.raises(audio.AudioError, match="output limit"):
            audio._run(["pactl"], None, audio.time.monotonic() + 1)
        assert [size for fd, size in reads if fd == 11] == [5, 3, 1]
        process.kill.assert_called_once()

    def test_pipe_eof_without_child_exit_still_obeys_deadline(self, child, monkeypatch):
        process = child[0]
        process.returncode = None
        monkeypatch.setattr(
            audio.time, "monotonic", MagicMock(side_effect=[0.0, 0.1, 0.2, 0.3, 2.0])
        )
        with pytest.raises(audio.AudioError, match="timed out"):
            audio._run(["pactl"], None, 1.0)
        process.kill.assert_called_once()
        process.wait.assert_called_once_with(timeout=audio._CLEANUP_SECONDS)

    def test_missing_executable(self, monkeypatch):
        popen = MagicMock(side_effect=FileNotFoundError("pactl"))
        monkeypatch.setattr(audio.subprocess, "Popen", popen)
        with pytest.raises(audio.AudioError, match="Could not start pactl"):
            audio.observe()
        assert popen.call_count == 1

    def test_timeout_kills_and_reaps(self, child, monkeypatch):
        process = child[0]
        process.returncode = None
        monkeypatch.setattr(audio.time, "monotonic", MagicMock(side_effect=[0.0, 2.0]))
        with pytest.raises(audio.AudioError, match="timed out"):
            audio._run(["pactl"], None, 1.0)
        process.kill.assert_called_once()
        process.wait.assert_called_once_with(timeout=audio._CLEANUP_SECONDS)

    def test_cancel_before_spawn(self, child):
        event = threading.Event()
        event.set()
        with pytest.raises(audio.AudioError, match="cancelled"):
            audio._run(["pactl"], event, audio.time.monotonic() + 1)
        child[1].assert_not_called()

    def test_cancel_after_spawn_kills_and_reaps(self, child):
        process, popen, _, _ = child
        process.returncode = None
        event = threading.Event()

        def spawn(*args, **kwargs):
            event.set()
            return process

        popen.side_effect = spawn
        with pytest.raises(audio.AudioError, match="cancelled"):
            audio._run(["pactl"], event, audio.time.monotonic() + 1)
        process.kill.assert_called_once()
        process.wait.assert_called_once_with(timeout=audio._CLEANUP_SECONDS)

    def test_cleanup_timeout_is_bounded_and_closes_pipes(self, child):
        process = child[0]
        process.wait.side_effect = subprocess.TimeoutExpired("pactl", audio._CLEANUP_SECONDS)
        with pytest.raises(audio.AudioError, match="cleanup.*unknown"):
            audio._run(["pactl"], None, audio.time.monotonic() + 1)
        process.wait.assert_called_once_with(timeout=audio._CLEANUP_SECONDS)
        process.stdout.close.assert_called_once()
        process.stderr.close.assert_called_once()

    def test_pipe_read_error_cleans_child(self, child, monkeypatch):
        process = child[0]
        process.returncode = None
        monkeypatch.setattr(audio.os, "read", MagicMock(side_effect=OSError("closed")))
        with pytest.raises(audio.AudioError, match="Could not read"):
            audio._run(["pactl"], None, audio.time.monotonic() + 1)
        process.kill.assert_called_once()
        process.stdout.close.assert_called_once()
        process.stderr.close.assert_called_once()
