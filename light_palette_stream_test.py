from __future__ import annotations

import argparse
import colorsys
import http.client
import json
import queue
import threading
import time
import tkinter as tk
from dataclasses import dataclass
from typing import Iterable


PALETTE_WIDTH = 360
PALETTE_HEIGHT = 220
PREVIEW_SIZE = 72
DEFAULT_BRIGHTNESS = 180


@dataclass(frozen=True)
class CommandTarget:
    host: str
    port: int
    nwk: int
    endpoint: int
    timeout_ms: int
    brightness: int


@dataclass(frozen=True)
class LampCommand:
    state: str
    color: str | None
    brightness: int | None

    def to_json(self, target: CommandTarget) -> str:
        body: dict[str, object] = {
            "nwk": target.nwk,
            "endpoint": target.endpoint,
            "state": self.state,
            "timeout_ms": target.timeout_ms,
        }
        if self.brightness is not None:
            body["brightness"] = self.brightness
        if self.color is not None:
            body["color"] = self.color
        return json.dumps(body)


class PersistentCommandSender:
    def __init__(self, target: CommandTarget) -> None:
        self.target = target
        self._queue: queue.Queue[LampCommand | None] = queue.Queue(maxsize=1)
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._stop = threading.Event()
        self._connection: http.client.HTTPConnection | None = None
        self.last_error: str | None = None
        self.last_response: str | None = None

    def start(self) -> None:
        self._thread.start()

    def close(self) -> None:
        self._stop.set()
        self.enqueue(None)
        self._thread.join(timeout=2)
        self._close_connection()

    def enqueue(self, command: LampCommand | None) -> None:
        while True:
            try:
                self._queue.put_nowait(command)
                return
            except queue.Full:
                try:
                    self._queue.get_nowait()
                except queue.Empty:
                    pass

    def _ensure_connection(self) -> http.client.HTTPConnection:
        if self._connection is None:
            self._connection = http.client.HTTPConnection(self.target.host, self.target.port, timeout=10)
        return self._connection

    def _close_connection(self) -> None:
        if self._connection is not None:
            try:
                self._connection.close()
            except OSError:
                pass
            self._connection = None

    def _send(self, command: LampCommand) -> None:
        payload = command.to_json(self.target)
        connection = self._ensure_connection()
        connection.request(
            "POST",
            "/api/lights/command",
            body=payload.encode("utf-8"),
            headers={
                "Content-Type": "text/plain; charset=utf-8",
                "Accept": "application/json",
                "Connection": "keep-alive",
            },
        )
        response = connection.getresponse()
        body = response.read().decode("utf-8", errors="replace")
        if response.status >= 400:
            raise OSError(f"HTTP {response.status}: {body}")
        self.last_response = body
        self.last_error = None

    def _run(self) -> None:
        while not self._stop.is_set():
            command = self._queue.get()
            if command is None:
                continue
            try:
                self._send(command)
            except Exception as exc:
                self.last_error = str(exc)
                self._close_connection()
                time.sleep(0.1)


class PaletteApp:
    def __init__(self, root: tk.Tk, target: CommandTarget) -> None:
        self.root = root
        self.target = target
        self.sender = PersistentCommandSender(target)
        self.sender.start()

        self.root.title("Hue Palette Stream Test")
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)

        self.photo = tk.PhotoImage(width=PALETTE_WIDTH, height=PALETTE_HEIGHT)
        self._render_palette()

        frame = tk.Frame(root, padx=12, pady=12)
        frame.pack(fill="both", expand=True)

        self.canvas = tk.Label(frame, image=self.photo, cursor="crosshair", bd=1, relief="solid")
        self.canvas.grid(row=0, column=0, rowspan=3, sticky="nsew")
        self.canvas.bind("<Motion>", self._on_motion)
        self.canvas.bind("<Button-1>", self._on_motion)
        self.canvas.bind("<Button-3>", self._turn_off)

        self.preview = tk.Label(frame, width=PREVIEW_SIZE // 8, height=PREVIEW_SIZE // 16, bd=1, relief="solid")
        self.preview.grid(row=0, column=1, padx=(12, 0), sticky="new")

        self.color_var = tk.StringVar(value="#000000")
        self.status_var = tk.StringVar(value="Move the mouse over the palette.")
        self.info_var = tk.StringVar(value=self._target_text())

        tk.Label(frame, textvariable=self.color_var, font=("Consolas", 14, "bold")).grid(row=1, column=1, padx=(12, 0), sticky="nw")
        tk.Label(frame, textvariable=self.info_var, justify="left").grid(row=2, column=1, padx=(12, 0), sticky="nw")
        tk.Label(frame, textvariable=self.status_var, justify="left", wraplength=280).grid(row=3, column=0, columnspan=2, pady=(12, 0), sticky="sw")

        frame.columnconfigure(0, weight=1)
        frame.rowconfigure(0, weight=1)
        self.root.after(250, self._poll_status)

    def _target_text(self) -> str:
        return (
            f"ESP: {self.target.host}:{self.target.port}\n"
            f"Lamp: nwk={self.target.nwk} endpoint={self.target.endpoint}\n"
            f"Brightness: {self.target.brightness}"
        )

    def _render_palette(self) -> None:
        for y in range(PALETTE_HEIGHT):
            value = 1.0 - (y / max(1, PALETTE_HEIGHT - 1)) * 0.9
            row: list[str] = []
            for x in range(PALETTE_WIDTH):
                hue = x / max(1, PALETTE_WIDTH - 1)
                red, green, blue = colorsys.hsv_to_rgb(hue, 1.0, value)
                row.append(f"#{round(red * 255):02x}{round(green * 255):02x}{round(blue * 255):02x}")
            self.photo.put("{" + " ".join(row) + "}", to=(0, y))

    def _command_for_hex(self, color_hex: str) -> LampCommand:
        return LampCommand(state="ON", color=color_hex, brightness=self.target.brightness)

    @staticmethod
    def _normalize_tk_color(color_value: object) -> str:
        if isinstance(color_value, str):
            if color_value.startswith("#"):
                return color_value.lower()

            parts = color_value.split()
            if len(parts) == 3:
                try:
                    red, green, blue = (max(0, min(255, int(part))) for part in parts)
                except ValueError:
                    return "#000000"
                return f"#{red:02x}{green:02x}{blue:02x}"

        if isinstance(color_value, tuple) and len(color_value) == 3:
            try:
                red, green, blue = (max(0, min(255, int(part))) for part in color_value)
            except (TypeError, ValueError):
                return "#000000"
            return f"#{red:02x}{green:02x}{blue:02x}"

        return "#000000"

    def _send_color(self, color_hex: str) -> None:
        self.preview.configure(bg=color_hex)
        self.color_var.set(color_hex)
        self.sender.enqueue(self._command_for_hex(color_hex))

    def _on_motion(self, event: tk.Event[tk.Misc]) -> None:
        x = min(max(int(event.x), 0), PALETTE_WIDTH - 1)
        y = min(max(int(event.y), 0), PALETTE_HEIGHT - 1)
        color_hex = self._normalize_tk_color(self.photo.get(x, y))
        self._send_color(color_hex)

    def _turn_off(self, _event: tk.Event[tk.Misc]) -> None:
        self.preview.configure(bg="#000000")
        self.color_var.set("#000000")
        self.sender.enqueue(LampCommand(state="OFF", color=None, brightness=None))

    def _poll_status(self) -> None:
        if self.sender.last_error:
            self.status_var.set(f"Last send error: {self.sender.last_error}")
        elif self.sender.last_response:
            self.status_var.set(f"Last response: {self.sender.last_response}")
        else:
            self.status_var.set("Connected. Move the mouse to stream colors. Right click turns the lamp off.")
        self.root.after(250, self._poll_status)

    def _on_close(self) -> None:
        self.sender.close()
        self.root.destroy()


def parse_args(argv: Iterable[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Interactive color palette test over the ESP HTTP command endpoint")
    parser.add_argument("--host", default="192.168.178.44", help="ESP host name or IP")
    parser.add_argument("--port", type=int, default=80, help="ESP HTTP port")
    parser.add_argument("--nwk", type=lambda value: int(value, 0), required=True, help="Lamp network address, e.g. 23067 or 0x5a1b")
    parser.add_argument("--endpoint", type=lambda value: int(value, 0), default=11, help="Lamp endpoint")
    parser.add_argument("--timeout-ms", type=int, default=5000, help="Per-command timeout on the ESP")
    parser.add_argument("--brightness", type=int, default=DEFAULT_BRIGHTNESS, help="Brightness value from 1 to 254")
    return parser.parse_args(list(argv))


def main(argv: Iterable[str] | None = None) -> int:
    args = parse_args(argv or [])
    target = CommandTarget(
        host=args.host,
        port=args.port,
        nwk=args.nwk,
        endpoint=args.endpoint,
        timeout_ms=args.timeout_ms,
        brightness=max(1, min(254, args.brightness)),
    )
    root = tk.Tk()
    PaletteApp(root, target)
    root.mainloop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main(__import__("sys").argv[1:]))
