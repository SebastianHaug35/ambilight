from __future__ import annotations

import argparse
import json
import socket
import sys
import time
import tkinter as tk
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable


Color = tuple[float, float, float]
Corner = str


@dataclass(frozen=True)
class WledConfig:
    host: str
    port: int = 4048


@dataclass(frozen=True)
class CaptureConfig:
    monitor: int = 1
    fps: int = 30
    sample_depth: int = 36
    resize_scale: float = 0.35


@dataclass(frozen=True)
class LedConfig:
    top: int
    right: int
    bottom: int
    left: int
    start_corner: Corner = "bottom_left"
    clockwise: bool = True

    @property
    def count(self) -> int:
        return self.top + self.right + self.bottom + self.left


@dataclass(frozen=True)
class ColorConfig:
    brightness: float = 0.8
    minimum_brightness: float = 0.02
    smoothing: float = 0.55
    gamma: float = 2.2


@dataclass(frozen=True)
class AppConfig:
    wled: WledConfig
    capture: CaptureConfig
    leds: LedConfig
    color: ColorConfig


def load_config(path: Path) -> AppConfig:
    data = json.loads(path.read_text(encoding="utf-8"))
    return AppConfig(
        wled=WledConfig(**data["wled"]),
        capture=CaptureConfig(**data.get("capture", {})),
        leds=LedConfig(**data["leds"]),
        color=ColorConfig(**data.get("color", {})),
    )


def clamp(value: float, minimum: float, maximum: float) -> float:
    return max(minimum, min(maximum, value))


def average_rect(raw: bytes, width: int, x0: int, y0: int, x1: int, y1: int, step: int) -> Color:
    red = 0
    green = 0
    blue = 0
    count = 0

    for y in range(y0, y1, step):
        row = y * width * 4
        for x in range(x0, x1, step):
            offset = row + x * 4
            blue += raw[offset]
            green += raw[offset + 1]
            red += raw[offset + 2]
            count += 1

    if count == 0:
        return 0.0, 0.0, 0.0
    return red / count, green / count, blue / count


def split_edges(length: int, count: int) -> list[tuple[int, int]]:
    if count <= 0:
        return []
    edges = [round(length * i / count) for i in range(count + 1)]
    return [(edges[i], max(edges[i] + 1, edges[i + 1])) for i in range(count)]


def edge_colors(raw: bytes, width: int, height: int, leds: LedConfig, sample_depth: int, scale: float) -> dict[str, list[Color]]:
    depth = min(sample_depth, max(1, height // 3), max(1, width // 3))
    step = max(1, round(1 / clamp(scale, 0.05, 1.0)))

    top = [
        average_rect(raw, width, start, 0, end, depth, step)
        for start, end in split_edges(width, leds.top)
    ]
    right = [
        average_rect(raw, width, width - depth, start, width, end, step)
        for start, end in split_edges(height, leds.right)
    ]
    bottom = [
        average_rect(raw, width, start, height - depth, end, height, step)
        for start, end in split_edges(width, leds.bottom)
    ][::-1]
    left = [
        average_rect(raw, width, 0, start, depth, end, step)
        for start, end in split_edges(height, leds.left)
    ][::-1]

    return {
        "top_left": top,
        "top_right": right,
        "bottom_right": bottom,
        "bottom_left": left,
    }


def display_edge_colors(raw: bytes, width: int, height: int, config: AppConfig) -> dict[str, list[Color]]:
    depth = min(config.capture.sample_depth, max(1, height // 3), max(1, width // 3))
    step = max(1, round(1 / clamp(config.capture.resize_scale, 0.05, 1.0)))
    leds = config.leds

    return {
        "top": [
            average_rect(raw, width, start, 0, end, depth, step)
            for start, end in split_edges(width, leds.top)
        ],
        "right": [
            average_rect(raw, width, width - depth, start, width, end, step)
            for start, end in split_edges(height, leds.right)
        ],
        "bottom": [
            average_rect(raw, width, start, height - depth, end, height, step)
            for start, end in split_edges(width, leds.bottom)
        ],
        "left": [
            average_rect(raw, width, 0, start, depth, end, step)
            for start, end in split_edges(height, leds.left)
        ],
    }


def ordered_leds(raw: bytes, width: int, height: int, config: AppConfig) -> list[Color]:
    segments = edge_colors(
        raw,
        width,
        height,
        config.leds,
        config.capture.sample_depth,
        config.capture.resize_scale,
    )
    clockwise_order = ["bottom_left", "top_left", "top_right", "bottom_right"]
    if config.leds.start_corner not in clockwise_order:
        allowed = ", ".join(clockwise_order)
        raise ValueError(f"Invalid start_corner {config.leds.start_corner!r}. Use one of: {allowed}")

    order = clockwise_order if config.leds.clockwise else list(reversed(clockwise_order))
    while order[0] != config.leds.start_corner:
        order.append(order.pop(0))

    colors: list[Color] = []
    for name in order:
        colors.extend(segments[name])
    return colors


def apply_color_pipeline(colors: list[Color], previous: list[Color] | None, cfg: ColorConfig) -> list[Color]:
    brightness = clamp(cfg.brightness, 0.0, 1.0)
    minimum = clamp(cfg.minimum_brightness, 0.0, 1.0)
    smoothing = clamp(cfg.smoothing, 0.0, 0.98)
    processed: list[Color] = []

    for index, color in enumerate(colors):
        red, green, blue = (max(minimum, ((channel / 255.0) ** cfg.gamma) * brightness) for channel in color)
        if previous is not None:
            old_red, old_green, old_blue = previous[index]
            red = old_red * smoothing + red * (1.0 - smoothing)
            green = old_green * smoothing + green * (1.0 - smoothing)
            blue = old_blue * smoothing + blue * (1.0 - smoothing)
        processed.append((red, green, blue))

    return processed


def to_payload(colors: list[Color]) -> bytes:
    payload = bytearray()
    for red, green, blue in colors:
        payload.extend(
            (
                round(clamp(red, 0.0, 1.0) * 255),
                round(clamp(green, 0.0, 1.0) * 255),
                round(clamp(blue, 0.0, 1.0) * 255),
            )
        )
    return bytes(payload)


def ddp_packet(payload: bytes) -> bytes:
    header = bytes(
        [
            0x41,
            0x00,
            0x00,
            0x01,
            0x00,
            0x00,
            0x00,
            0x00,
            (len(payload) >> 8) & 0xFF,
            len(payload) & 0xFF,
        ]
    )
    return header + payload


class DdpSender:
    def __init__(self, host: str, port: int) -> None:
        self.address = (host, port)
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)

    def send(self, colors: list[Color]) -> None:
        self.sock.sendto(ddp_packet(to_payload(colors)), self.address)

    def close(self) -> None:
        self.sock.close()


def preview_line(colors: list[Color], width: int = 48) -> str:
    if not colors:
        return ""

    blocks = []
    for i in range(min(width, len(colors))):
        color = colors[round(i * (len(colors) - 1) / max(1, width - 1))]
        red, green, blue = (round(clamp(channel, 0.0, 1.0) * 255) for channel in color)
        blocks.append(f"\x1b[48;2;{red};{green};{blue}m \x1b[0m")
    return "".join(blocks)


def color_hex(color: Color) -> str:
    red, green, blue = (round(clamp(channel, 0.0, 1.0) * 255) for channel in color)
    return f"#{red:02x}{green:02x}{blue:02x}"


def average_brightness(colors: list[Color]) -> float:
    if not colors:
        return 0.0
    return sum((red + green + blue) / 3.0 for red, green, blue in colors) / len(colors)


def capture_status(raw: bytes, width: int, height: int, scale: float) -> str | None:
    step = max(12, round(1 / clamp(scale, 0.05, 1.0)) * 10)
    brightness_values: list[float] = []

    for y in range(0, height, step):
        row = y * width * 4
        for x in range(0, width, step):
            offset = row + x * 4
            blue = raw[offset]
            green = raw[offset + 1]
            red = raw[offset + 2]
            brightness_values.append((red + green + blue) / (3 * 255))

    if not brightness_values:
        return None

    average = sum(brightness_values) / len(brightness_values)
    variance = sum((value - average) ** 2 for value in brightness_values) / len(brightness_values)
    if average < 0.015 and variance < 0.00008:
        return "Bildschirmaufnahme ist fast schwarz. Bei Prime/Netflix liegt das meist an DRM-Schutz."
    return None


class AmbilightUi:
    def __init__(self, config: AppConfig) -> None:
        import mss

        self.config = config
        self.sct = mss.mss()
        if config.capture.monitor >= len(self.sct.monitors):
            raise ValueError(f"Monitor {config.capture.monitor} not found. Available: 1-{len(self.sct.monitors) - 1}")

        self.monitor = self.sct.monitors[config.capture.monitor]
        self.previous: list[Color] | None = None
        self.frame_ms = round(1000 / max(1, config.capture.fps))

        self.root = tk.Tk()
        self.root.title("Screen Ambilight Preview")
        self.root.geometry("920x560")
        self.root.minsize(520, 340)
        self.root.configure(bg="#111111")
        self.root.protocol("WM_DELETE_WINDOW", self.close)

        self.canvas = tk.Canvas(self.root, bg="#111111", highlightthickness=0)
        self.canvas.pack(fill=tk.BOTH, expand=True)

    def run(self) -> None:
        self.update()
        self.root.mainloop()

    def close(self) -> None:
        self.sct.close()
        self.root.destroy()

    def update(self) -> None:
        shot = self.sct.grab(self.monitor)
        status = capture_status(shot.bgra, shot.width, shot.height, self.config.capture.resize_scale)
        edges = display_edge_colors(shot.bgra, shot.width, shot.height, self.config)
        flat = edges["top"] + edges["right"] + edges["bottom"] + edges["left"]
        processed = apply_color_pipeline(flat, self.previous, self.config.color)
        self.previous = processed

        top_end = self.config.leds.top
        right_end = top_end + self.config.leds.right
        bottom_end = right_end + self.config.leds.bottom
        processed_edges = {
            "top": processed[:top_end],
            "right": processed[top_end:right_end],
            "bottom": processed[right_end:bottom_end],
            "left": processed[bottom_end:],
        }
        self.draw(processed_edges, average_brightness(processed), status)
        self.root.after(self.frame_ms, self.update)

    def draw(self, edges: dict[str, list[Color]], brightness: float, status: str | None) -> None:
        self.canvas.delete("all")
        width = max(1, self.canvas.winfo_width())
        height = max(1, self.canvas.winfo_height())
        margin = 54
        led_gap = 5
        led_size = max(8, min(22, min(width, height) // 24))
        inner_x0 = margin + led_size
        inner_y0 = margin + led_size
        inner_x1 = width - margin - led_size
        inner_y1 = height - margin - led_size

        glow = round(20 + brightness * 120)
        self.canvas.create_rectangle(0, 0, width, height, fill="#111111", outline="")
        self.canvas.create_rectangle(
            inner_x0,
            inner_y0,
            inner_x1,
            inner_y1,
            fill="#1b1b1b",
            outline="#333333",
            width=2,
        )
        self.canvas.create_text(
            width / 2,
            height / 2,
            fill="#d6d6d6",
            font=("Segoe UI", 16, "bold"),
            text="Live Screen Ambilight",
        )
        self.canvas.create_text(
            width / 2,
            height / 2 + 30,
            fill="#8f8f8f",
            font=("Segoe UI", 10),
            text=f"{self.config.leds.count} virtuelle LEDs  |  Helligkeit {brightness * 100:.0f}%",
        )
        if status is not None:
            self.canvas.create_text(
                width / 2,
                height / 2 + 62,
                fill="#ffcf70",
                font=("Segoe UI", 10),
                text=status,
                width=max(240, width - 180),
            )

        self.draw_row(edges["top"], inner_x0, margin, inner_x1, margin + led_size, led_gap)
        self.draw_row(edges["bottom"], inner_x0, height - margin - led_size, inner_x1, height - margin, led_gap)
        self.draw_column(edges["left"], margin, inner_y0, margin + led_size, inner_y1, led_gap)
        self.draw_column(edges["right"], width - margin - led_size, inner_y0, width - margin, inner_y1, led_gap)

        self.canvas.create_rectangle(
            inner_x0 - 8,
            inner_y0 - 8,
            inner_x1 + 8,
            inner_y1 + 8,
            outline=f"#{glow:02x}{glow:02x}{glow:02x}",
            width=1,
        )

    def draw_row(self, colors: list[Color], x0: int, y0: int, x1: int, y1: int, gap: int) -> None:
        if not colors:
            return
        total_gap = gap * max(0, len(colors) - 1)
        cell = max(4, (x1 - x0 - total_gap) / len(colors))
        for index, color in enumerate(colors):
            left = x0 + index * (cell + gap)
            self.canvas.create_rectangle(left, y0, left + cell, y1, fill=color_hex(color), outline="")

    def draw_column(self, colors: list[Color], x0: int, y0: int, x1: int, y1: int, gap: int) -> None:
        if not colors:
            return
        total_gap = gap * max(0, len(colors) - 1)
        cell = max(4, (y1 - y0 - total_gap) / len(colors))
        for index, color in enumerate(colors):
            top = y0 + index * (cell + gap)
            self.canvas.create_rectangle(x0, top, x1, top + cell, fill=color_hex(color), outline="")


def capture_loop(config: AppConfig, preview: bool) -> None:
    import mss

    sender = None if preview else DdpSender(config.wled.host, config.wled.port)
    previous: list[Color] | None = None
    frame_time = 1.0 / max(1, config.capture.fps)

    try:
        with mss.mss() as sct:
            if config.capture.monitor >= len(sct.monitors):
                raise ValueError(f"Monitor {config.capture.monitor} not found. Available: 1-{len(sct.monitors) - 1}")
            monitor = sct.monitors[config.capture.monitor]

            while True:
                started = time.perf_counter()
                shot = sct.grab(monitor)
                colors = ordered_leds(shot.bgra, shot.width, shot.height, config)
                processed = apply_color_pipeline(colors, previous, config.color)
                previous = processed

                if sender is None:
                    sys.stdout.write("\r" + preview_line(processed))
                    sys.stdout.flush()
                else:
                    sender.send(processed)

                elapsed = time.perf_counter() - started
                time.sleep(max(0.0, frame_time - elapsed))
    finally:
        if sender is not None:
            sender.close()


def parse_args(argv: Iterable[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Screen Ambilight for WLED via DDP")
    parser.add_argument("--config", type=Path, default=Path("config.json"))
    parser.add_argument(
        "--mode",
        choices=("ui", "terminal", "wled"),
        default="ui",
        help="ui shows virtual LEDs, terminal prints color blocks, wled sends DDP packets",
    )
    parser.add_argument("--preview", action="store_true", help="Alias for --mode terminal")
    parser.add_argument("--send-wled", action="store_true", help="Alias for --mode wled")
    return parser.parse_args(argv)


def main(argv: Iterable[str] | None = None) -> int:
    args = parse_args(sys.argv[1:] if argv is None else argv)
    config_path = args.config

    if not config_path.exists():
        fallback_path = Path("config.example.json")
        if config_path == Path("config.json") and fallback_path.exists():
            config_path = fallback_path
            print("Using config.example.json. Create config.json when you want custom LED counts.")
        else:
            print(f"Config not found: {config_path}", file=sys.stderr)
            print("Copy config.example.json to config.json and adjust it.", file=sys.stderr)
            return 2

    config = load_config(config_path)
    mode = args.mode
    if args.preview:
        mode = "terminal"
    if args.send_wled:
        mode = "wled"

    print(f"LEDs: {config.leds.count} | FPS: {config.capture.fps} | Mode: {mode}")
    try:
        if mode == "ui":
            AmbilightUi(config).run()
        else:
            capture_loop(config, preview=mode == "terminal")
    except KeyboardInterrupt:
        print("\nStopped.")
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
