"""Headless Blender bridge with dry-run fallback and a Python top-down preview."""

from __future__ import annotations

import json
import shutil
import struct
import subprocess
import zlib
from pathlib import Path
from typing import Any

from tools.settings import ForgeSettings, load_settings


def find_blender(settings: ForgeSettings | None = None) -> Path | None:
    cfg = settings or load_settings()
    candidates: list[Path] = []
    if cfg.blender_executable:
        candidates.append(cfg.blender_executable)
    which = shutil.which("blender")
    if which:
        candidates.append(Path(which))
    foundation = Path("C:/Program Files/Blender Foundation")
    if foundation.is_dir():
        candidates.extend(sorted(foundation.glob("Blender */blender.exe"), reverse=True))
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    return None


def _png_chunk(tag: bytes, data: bytes) -> bytes:
    return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)


def write_png(path: Path, width: int, height: int, rgb: bytes) -> None:
    raw = b"".join(b"\x00" + rgb[y * width * 3 : (y + 1) * width * 3] for y in range(height))
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    png = b"\x89PNG\r\n\x1a\n" + _png_chunk(b"IHDR", ihdr) + _png_chunk(b"IDAT", zlib.compress(raw, 9)) + _png_chunk(
        b"IEND", b""
    )
    path.write_bytes(png)


def render_topdown_preview(mission: dict[str, Any], path: Path, size: int = 512) -> None:
    terrain = mission["environment"]["base_terrain_size"]
    width_m = float(terrain[0])
    depth_m = float(terrain[2])
    pixels = bytearray(size * size * 3)

    def set_px(x: int, y: int, color: tuple[int, int, int]) -> None:
        if 0 <= x < size and 0 <= y < size:
            idx = (y * size + x) * 3
            pixels[idx : idx + 3] = bytes(color)

    def world_to_px(wx: float, wz: float) -> tuple[int, int]:
        px = int((wx / max(width_m, 1.0)) * (size - 1))
        py = int((1.0 - wz / max(depth_m, 1.0)) * (size - 1))
        return px, py

    for y in range(size):
        for x in range(size):
            set_px(x, y, (46, 92, 48))

    def draw_line(a: tuple[int, int], b: tuple[int, int], color: tuple[int, int, int], thickness: int = 2) -> None:
        x0, y0 = a
        x1, y1 = b
        steps = max(abs(x1 - x0), abs(y1 - y0), 1)
        for step in range(steps + 1):
            t = step / steps
            x = int(x0 + (x1 - x0) * t)
            y = int(y0 + (y1 - y0) * t)
            for oy in range(-thickness, thickness + 1):
                for ox in range(-thickness, thickness + 1):
                    set_px(x + ox, y + oy, color)

    for route in mission.get("route_splines") or []:
        points = route.get("points") or []
        for index in range(len(points) - 1):
            a = world_to_px(points[index]["pos"][0], points[index]["pos"][2])
            b = world_to_px(points[index + 1]["pos"][0], points[index + 1]["pos"][2])
            draw_line(a, b, (196, 176, 92), thickness=3)

    for hazard in mission.get("hazards") or []:
        px, py = world_to_px(hazard["position"][0], hazard["position"][2])
        for oy in range(-4, 5):
            for ox in range(-4, 5):
                set_px(px + ox, py + oy, (176, 64, 48))

    delivery = mission["delivery_zone"]["position"]
    px, py = world_to_px(delivery[0], delivery[2])
    for oy in range(-6, 7):
        for ox in range(-6, 7):
            if ox * ox + oy * oy <= 36:
                set_px(px + ox, py + oy, (64, 140, 220))

    write_png(path, size, size, bytes(pixels))


def build_blockout(
    mission: dict[str, Any],
    assets_dir: Path,
    settings: ForgeSettings | None = None,
    force_dry_run: bool = False,
) -> dict[str, Any]:
    cfg = settings or load_settings()
    assets_dir.mkdir(parents=True, exist_ok=True)
    preview_path = assets_dir / "preview_topdown.png"
    render_topdown_preview(mission, preview_path)

    blender = None if force_dry_run else find_blender(cfg)
    if blender is None:
        warning = (
            "Blender bulunamadı. Dry-run: blockout mesh üretilmedi, yalnızca Python top-down önizleme yazıldı. "
            "BLENDER_EXECUTABLE ayarlayın veya Blender'ı PATH'e ekleyin."
        )
        print(warning)
        return {
            "ok": True,
            "dry_run": True,
            "warning": warning,
            "preview": str(preview_path),
            "outputs": [str(preview_path)],
        }

    mission_json = assets_dir / "_mission_for_blender.json"
    mission_json.write_text(json.dumps(mission, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    script = cfg.repo_root / "tools" / "blender_scripts" / "build_blockout.py"
    command = [
        str(blender),
        "--background",
        "--python",
        str(script),
        "--",
        str(mission_json),
        str(assets_dir),
    ]
    completed = subprocess.run(command, check=False, capture_output=True, text=True, timeout=180)
    outputs = [str(preview_path)]
    for name in ("blockout.glb", "blockout.fbx", "preview_topdown.png"):
        candidate = assets_dir / name
        if candidate.is_file():
            outputs.append(str(candidate))
    if mission_json.exists():
        mission_json.unlink()
    return {
        "ok": completed.returncode == 0,
        "dry_run": False,
        "returncode": completed.returncode,
        "stdout": completed.stdout[-2000:],
        "stderr": completed.stderr[-2000:],
        "outputs": outputs,
        "preview": str(preview_path),
    }
