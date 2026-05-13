from __future__ import annotations

import argparse
import sys
import time
from dataclasses import dataclass
from typing import Iterable

import mss

from esp_http_client import build_light_command_payload, stream_light_commands
from screen_ambilight import ColorConfig, apply_color_pipeline, average_rect, capture_status, clamp, color_hex


ZoneName = str
ZONE_NAMES: tuple[ZoneName, ...] = (
    "full",
    "left",
    "right",
    "top",
    "bottom",
    "top_left",
    "top_right",
    "bottom_left",
    "bottom_right",
    "center",
)


@dataclass(frozen=True)
class ZoneTarget:
    zone: ZoneName
    nwk: int
    endpoint: int = 11


@dataclass(frozen=True)
class StreamConfig:
    host: str
    port: int
    monitor: int
    fps: int
    sample_scale: float
    brightness: float
    minimum_brightness: float
    smoothing: float
    gamma: float
    timeout_ms: int
    off_threshold: float
    brightness_threshold: int
    color_threshold: int


@dataclass(frozen=True)
class SentState:
    state: str
    brightness: int
    color: str


def parse_target(spec: str) -> ZoneTarget:
    try:
        zone_text, device_text = spec.split("=", 1)
        nwk_text, endpoint_text = device_text.split(":", 1)
    except ValueError as exc:
        raise ValueError(f"Invalid --device value {spec!r}. Use zone=nwk:endpoint") from exc

    zone = zone_text.strip().lower()
    if zone not in ZONE_NAMES:
        allowed = ", ".join(ZONE_NAMES)
        raise ValueError(f"Unsupported zone {zone!r}. Use one of: {allowed}")

    return ZoneTarget(zone=zone, nwk=int(nwk_text, 0), endpoint=int(endpoint_text, 0))


def zone_bounds(zone: ZoneName, width: int, height: int) -> tuple[int, int, int, int]:
    half_width = max(1, width // 2)
    half_height = max(1, height // 2)
    third_width = max(1, width // 3)
    third_height = max(1, height // 3)

    bounds = {
        "full": (0, 0, width, height),
        "left": (0, 0, half_width, height),
        "right": (half_width, 0, width, height),
        "top": (0, 0, width, half_height),
        "bottom": (0, half_height, width, height),
        "top_left": (0, 0, half_width, half_height),
        "top_right": (half_width, 0, width, half_height),
        "bottom_left": (0, half_height, half_width, height),
        "bottom_right": (half_width, half_height, width, height),
        "center": (third_width, third_height, width - third_width, height - third_height),
    }[zone]
    x0, y0, x1, y1 = bounds
    return x0, y0, max(x0 + 1, x1), max(y0 + 1, y1)


def capture_zone_color(raw: bytes, width: int, height: int, zone: ZoneName, sample_scale: float) -> tuple[float, float, float]:
    x0, y0, x1, y1 = zone_bounds(zone, width, height)
    step = max(1, round(1 / clamp(sample_scale, 0.05, 1.0)))
    return average_rect(raw, width, x0, y0, x1, y1, step)


def brightness_level(color: tuple[float, float, float]) -> float:
    red, green, blue = color
    return clamp(max(red, green, blue), 0.0, 1.0)


def color_distance(left: tuple[float, float, float], right: tuple[float, float, float]) -> float:
    lr, lg, lb = left
    rr, rg, rb = right
    return ((lr - rr) ** 2 + (lg - rg) ** 2 + (lb - rb) ** 2) ** 0.5 * 255.0


def should_send(previous: SentState | None, state: str, brightness: int, color: str, color_value: tuple[float, float, float], previous_color: tuple[float, float, float] | None, cfg: StreamConfig) -> bool:
    if previous is None or previous_color is None:
        return True
    if previous.state != state:
        return True
    if state == "OFF":
        return False
    if abs(previous.brightness - brightness) >= cfg.brightness_threshold:
        return True
    return color_distance(previous_color, color_value) >= cfg.color_threshold


def build_light_command(color: tuple[float, float, float], cfg: StreamConfig) -> tuple[str, int, str]:
    level = brightness_level(color)
    if level <= cfg.off_threshold:
        return "OFF", 0, "#000000"
    return "ON", max(1, round(level * 254)), color_hex(color)


def run_stream(targets: list[ZoneTarget], cfg: StreamConfig) -> int:
    frame_time = 1.0 / max(1, cfg.fps)
    pipeline = ColorConfig(
        brightness=cfg.brightness,
        minimum_brightness=cfg.minimum_brightness,
        smoothing=cfg.smoothing,
        gamma=cfg.gamma,
    )
    previous_colors: list[tuple[float, float, float]] | None = None
    previous_sent: dict[str, SentState] = {}
    previous_sent_colors: dict[str, tuple[float, float, float]] = {}
    warning_state: str | None = None

    with mss.mss() as sct:
        if cfg.monitor >= len(sct.monitors):
            raise ValueError(f"Monitor {cfg.monitor} not found. Available: 1-{len(sct.monitors) - 1}")

        monitor = sct.monitors[cfg.monitor]
        print(
            f"Streaming {len(targets)} zones to {cfg.host}:{cfg.port} | monitor={cfg.monitor} | fps={cfg.fps}",
        )

        while True:
            started = time.perf_counter()
            shot = sct.grab(monitor)
            status = capture_status(shot.bgra, shot.width, shot.height, cfg.sample_scale)
            if status != warning_state and status is not None:
                print(status)
            warning_state = status

            raw_colors = [capture_zone_color(shot.bgra, shot.width, shot.height, target.zone, cfg.sample_scale) for target in targets]
            processed_colors = apply_color_pipeline(raw_colors, previous_colors, pipeline)
            previous_colors = processed_colors
            commands_to_send: list[dict[str, object]] = []

            for target, color in zip(targets, processed_colors):
                state, brightness, color_hex_value = build_light_command(color, cfg)
                previous = previous_sent.get(target.zone)
                previous_color = previous_sent_colors.get(target.zone)
                if not should_send(previous, state, brightness, color_hex_value, color, previous_color, cfg):
                    continue

                commands_to_send.append(
                    build_light_command_payload(
                        target.nwk,
                        target.endpoint,
                        state=state,
                        brightness=None if state == "OFF" else brightness,
                        color=None if state == "OFF" else color_hex_value,
                        timeout_ms=cfg.timeout_ms,
                    )
                )
                previous_sent[target.zone] = SentState(state=state, brightness=brightness, color=color_hex_value)
                previous_sent_colors[target.zone] = color

            if commands_to_send:
                ok, response = stream_light_commands(
                    cfg.host,
                    cfg.port,
                    commands_to_send,
                    timeout=max(10, int((cfg.timeout_ms / 1000) * max(1, len(commands_to_send))) + 5),
                )
                if not ok:
                    message = response.get("message", "unknown error")
                    print(f"stream send failed: {message}", file=sys.stderr)
                    for target, color in zip(targets, processed_colors):
                        previous_sent.pop(target.zone, None)
                        previous_sent_colors.pop(target.zone, None)

            line = " | ".join(
                f"{target.zone}:{build_light_command(color, cfg)[2]}"
                for target, color in zip(targets, processed_colors)
            )
            sys.stdout.write("\r" + line[: min(len(line), 220)].ljust(220))
            sys.stdout.flush()

            elapsed = time.perf_counter() - started
            time.sleep(max(0.0, frame_time - elapsed))


def parse_args(argv: Iterable[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Stream screen zones to Zigbee lamps via the ESP HTTP API")
    parser.add_argument("--host", default="192.168.178.44", help="ESP host name or IP")
    parser.add_argument("--port", type=int, default=80, help="ESP HTTP port")
    parser.add_argument("--monitor", type=int, default=1, help="MSS monitor index, usually 1")
    parser.add_argument("--fps", type=int, default=4, help="Capture and send rate")
    parser.add_argument("--sample-scale", type=float, default=0.2, help="Sampling density from 0.05 to 1.0")
    parser.add_argument("--brightness", type=float, default=1.0, help="Global brightness multiplier")
    parser.add_argument("--minimum-brightness", type=float, default=0.0, help="Floor before OFF logic")
    parser.add_argument("--smoothing", type=float, default=0.72, help="Higher is calmer, lower is more direct")
    parser.add_argument("--gamma", type=float, default=2.0, help="Gamma correction before sending")
    parser.add_argument("--timeout-ms", type=int, default=3500, help="Per-lamp HTTP command timeout on the ESP")
    parser.add_argument("--off-threshold", type=float, default=0.035, help="Below this brightness the lamp is turned OFF")
    parser.add_argument("--brightness-threshold", type=int, default=6, help="Minimum brightness change before re-sending")
    parser.add_argument("--color-threshold", type=int, default=14, help="Minimum RGB distance before re-sending")
    parser.add_argument(
        "--device",
        dest="devices",
        action="append",
        default=[],
        help="Zone mapping like left=23067:11 or full=0x5a1b:11. Repeat for multiple lamps.",
    )
    return parser.parse_args(list(argv))


def main(argv: Iterable[str] | None = None) -> int:
    args = parse_args(sys.argv[1:] if argv is None else argv)
    if not args.devices:
        print("Add at least one --device zone=nwk:endpoint mapping.", file=sys.stderr)
        print("Example: python screen_light_stream.py --device left=23067:11 --device right=0x1234:11", file=sys.stderr)
        return 2

    try:
        targets = [parse_target(item) for item in args.devices]
        config = StreamConfig(
            host=args.host,
            port=args.port,
            monitor=args.monitor,
            fps=max(1, args.fps),
            sample_scale=args.sample_scale,
            brightness=args.brightness,
            minimum_brightness=args.minimum_brightness,
            smoothing=args.smoothing,
            gamma=args.gamma,
            timeout_ms=args.timeout_ms,
            off_threshold=args.off_threshold,
            brightness_threshold=max(0, args.brightness_threshold),
            color_threshold=max(0, args.color_threshold),
        )
        run_stream(targets, config)
    except KeyboardInterrupt:
        print("\nStopped.")
        return 0
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return 2

    return 0


if __name__ == "__main__":
    raise SystemExit(main())