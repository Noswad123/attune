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
        "active_port": "analog-output",
        "ports": [{"name": "analog-output", "availability": "availability unknown"}],
    }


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
        assert snapshot.sinks == (audio.AudioSink(7, "alsa_output.test", "Speakers", True),)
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

    @pytest.mark.parametrize("field", ["index", "name", "description", "ports", "active_port"])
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
    @pytest.fixture
    def target(self):
        return audio.AudioSink(7, "alsa_output.test", "Old label", True)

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
        target = audio.AudioSink(7, sink_record["name"], "Old label", True)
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
