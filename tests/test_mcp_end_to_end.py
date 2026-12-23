"""The whole write path with nothing mocked but Live itself.

A real MCP process, a real app server process and the real Remote Script code share a throwaway home. Only the
Song is a fake. It shows that the parts fit together. It proves nothing about Ableton Live.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import patch

from tests.test_chat_bridge_safety import load_bridge

ROOT = Path(__file__).resolve().parents[1]


class UndoSong:
    """A Set whose undo list behaves as Live 12.3.2 was seen to: writes outside a step join the newest one."""

    def __init__(self, folder: Path) -> None:
        self.tempo, self.signature_numerator, self.signature_denominator = 124.0, 4, 4
        self.file_path = str(folder / "Demo vibelton-working-copy.als")
        self.scenes, self.cue_points, self.undo_list = [], [], [[]]
        self.tracks = [self.track("Bass"), self.track("Keys")]

    def track(self, name: str) -> NS:
        control = self.parameter("Filter Freq", 20.0, 135.0, 90.0)
        device = NS(name="My filter", class_name="AutoFilter2", parameters=[self.parameter("Device On", 0.0, 1.0, 1.0), control])
        rack = NS(name="My rack", class_name="AudioEffectGroupDevice", parameters=[self.parameter("Secret macro", 0.0, 127.0, 0.0)])
        return NS(name=name, has_midi_input=True, devices=[device, rack], arrangement_clips=[], clip_slots=[],
                  output_routing_type=NS(display_name="Main"),
                  mixer_device=NS(volume=self.parameter("Volume", 0.0, 1.0, .85), panning=self.parameter("Pan", -1.0, 1.0, 0.0), sends=[]))

    def parameter(self, name: str, low: float, high: float, value: float) -> NS:
        song = self

        class Parameter:
            is_quantized = False

            @property
            def value(self) -> float:
                return self.held

            @value.setter
            def value(self, new: float) -> None:
                song.undo_list[-1].append((self, self.held))
                self.held = float(new)

        made = Parameter()
        made.name, made.min, made.max, made.held = name, low, high, value
        return made

    def begin_undo_step(self) -> None:
        self.undo_list.append([])

    def end_undo_step(self) -> None:
        pass

    def undo(self) -> None:
        for parameter, value in reversed(self.undo_list.pop()):
            parameter.held = value


class Studio:
    """The three real parts around the fake Set."""

    def __init__(self, home: Path, port: int) -> None:
        self.home, self.port, self.folder = home, port, home / ".vibelton"
        self.folder.mkdir(exist_ok=True)
        self.song, self.offset, self.number = UndoSong(home), 0, 0
        self.env = {"HOME": str(home), "PATH": os.environ.get("PATH", ""), "VIBELTON_PORT": str(port), "VIBELTON_DAEMON": "1",
                    "PYTHONDONTWRITEBYTECODE": "1"}
        bridge_class = load_bridge()
        self.names = {n: str(self.folder / f) for n, f in (("COMMANDS_FILE", "commands.jsonl"), ("EVENTS_FILE", "events.jsonl"),
                                                           ("STATE_FILE", "state.json"))}
        self.names["QUEUE_DIR"] = str(self.folder)
        self.scope = bridge_class._write_state.__globals__
        self.bridge = object.__new__(bridge_class)
        self.bridge.song = lambda: self.song
        self.bridge._composition_init()
        for name in ("commands.jsonl", "events.jsonl"):
            (self.folder / name).touch()
        self.poll()
        self.server = subprocess.Popen([sys.executable, "-m", "vibelton.server"], cwd=ROOT, env=self.env,
                                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.mcp = subprocess.Popen([sys.executable, str(ROOT / "scripts" / "vibelton_mcp.py")], cwd=home, env=self.env, text=True,
                                    stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        self.rpc("initialize", protocolVersion="2025-11-25", capabilities={}, clientInfo={"name": "test", "version": "1"})
        for _ in range(100):
            try:
                self.app("GET", "/api/mcp/requests")
                return
            except urllib.error.URLError:
                time.sleep(.05)
        raise RuntimeError("The app server did not start")

    def close(self) -> None:
        self.mcp.stdin.close()
        self.mcp.stdout.close()
        for process in (self.server, self.mcp):
            process.terminate()
            process.wait(10)

    def poll(self) -> None:
        """What the Remote Script does on each tick: run new commands, then export state."""
        with patch.dict(self.scope, self.names), patch.dict(os.environ, {"HOME": str(self.home)}):
            lines = (self.folder / "commands.jsonl").read_text(encoding="utf-8").splitlines()
            for line in lines[self.offset:]:
                self.bridge._handle_command(line)
            self.offset = len(lines)
            time.sleep(.01)
            self.bridge._write_state("connected")

    def rpc(self, method: str, **params) -> dict:
        self.number += 1
        self.mcp.stdin.write(json.dumps({"jsonrpc": "2.0", "id": self.number, "method": method, "params": params}) + "\n")
        self.mcp.stdin.flush()
        return json.loads(self.mcp.stdout.readline())["result"]

    def tool(self, name: str, **arguments) -> dict:
        return self.rpc("tools/call", name=name, arguments=arguments)["structuredContent"]

    def app(self, method: str, path: str, body: dict | None = None) -> dict:
        base = "http://127.0.0.1:%d" % self.port
        headers = {"Content-Type": "application/json"}
        if method == "POST":
            page = urllib.request.urlopen(base + "/", timeout=5).read().decode()
            headers["X-Vibelton-Token"] = re.search(r'name="vibelton-token" content="([^"]+)"', page).group(1)
        request = urllib.request.Request(base + path, method=method, headers=headers, data=json.dumps(body).encode() if body else None)
        try:
            return json.loads(urllib.request.urlopen(request, timeout=5).read())
        except urllib.error.HTTPError as error:
            with error:
                return json.loads(error.read())

    def ask(self, key: str, pan: float, frequency: float) -> str:
        status = self.tool("live_status")
        track = status["tracks"][0]["track_id"]
        preview = self.tool("preview_batch", snapshot_id=status["snapshot_id"], actions=[
            {"type": "set_track_mixer", "track_id": track, "pan": pan},
            {"type": "set_device_parameter", "track_id": track, "device_index": 0, "parameter_index": 1, "value": frequency}])
        return self.tool("request_apply", preview_id=preview["preview_id"], idempotency_key=key)["request_id"]

    def approve(self, request_id: str, hold: float) -> dict:
        card = next(r for r in self.app("GET", "/api/mcp/requests")["requests"] if r["id"] == request_id)
        target = {"request_id": request_id, "digest": card["digest"]}
        held = self.app("POST", "/api/mcp/hold", target)
        time.sleep(hold)
        return self.app("POST", "/api/mcp/approve", {**target, "hold_id": held["hold_id"]})


def free_port() -> int:
    import socket
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


class EndToEndTest(unittest.TestCase):
    def test_request_hold_apply_verify_and_one_undo(self) -> None:
        if (ROOT / ".env.local").exists():
            self.skipTest(".env.local is present, and the app server would load it")
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        studio = Studio(Path(tmp.name), free_port())
        self.addCleanup(studio.close)
        track = studio.song.tracks[0]
        values = lambda: (track.mixer_device.panning.value, track.devices[0].parameters[1].value)

        first = studio.ask("first", -.25, 60.0)
        studio.poll()
        self.assertEqual((0.0, 90.0), values())                                # asking changed nothing
        self.assertIn("Hold the button", studio.approve(first, .2)["error"])    # nor did a short press
        studio.poll()
        self.assertEqual((0.0, 90.0), values())
        self.assertEqual("waiting_for_approval", studio.tool("job_status", job_id=first)["result"])

        self.assertEqual("approved", studio.approve(first, 1.55)["state"])
        studio.poll()
        self.assertEqual((-.25, 60.0), values())
        status = studio.tool("job_status", job_id=first)
        self.assertEqual(("verified", "one_undo"), (status["result"], status["undo"]))

        second = studio.ask("second", .5, 100.0)
        self.assertEqual("approved", studio.approve(second, 1.55)["state"])
        studio.poll()
        self.assertEqual((.5, 100.0), values())
        studio.song.undo()                                                     # one Undo: the second batch only
        self.assertEqual((-.25, 60.0), values())
        studio.poll()
        self.assertEqual("differs_from_live_now", studio.tool("job_status", job_id=second)["result"])
        self.assertNotIn("My filter", json.dumps(studio.tool("live_status")))
        self.assertEqual(2, len((studio.folder / "commands.jsonl").read_text().splitlines()))


if __name__ == "__main__":
    unittest.main()
