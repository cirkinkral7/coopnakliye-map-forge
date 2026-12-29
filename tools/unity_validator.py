"""Pure-Python mission validator plus optional Unity batchmode hook."""

from __future__ import annotations

import json
import math
import subprocess
from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator

from tools.catalog_scanner import allowed_asset_ids, load_contracts
from tools.geometry_tools import check_route_grades, check_truck_clearance, check_winch_reach
from tools.settings import ForgeSettings, load_settings


def _vec(value: Any) -> list[float] | None:
    if not isinstance(value, list) or len(value) < 3:
        return None
    try:
        coords = [float(value[0]), float(value[1]), float(value[2])]
    except (TypeError, ValueError):
        return None
    if any(math.isnan(v) or math.isinf(v) for v in coords):
        return None
    return coords


def _terrain_bounds(terrain: list[float]) -> tuple[list[float], list[float]]:
    center = [terrain[0] * 0.25, terrain[1] * 0.5, terrain[2] * 0.25]
    half = [terrain[0] * 0.5, terrain[1] * 0.5, terrain[2] * 0.5]
    minimum = [center[0] - half[0], center[1] - half[1], center[2] - half[2]]
    maximum = [center[0] + half[0], center[1] + half[1], center[2] + half[2]]
    return minimum, maximum


def _inside_bounds(position: list[float], terrain: list[float]) -> bool:
    minimum, maximum = _terrain_bounds(terrain)
    return (
        minimum[0] <= position[0] <= maximum[0]
        and minimum[2] <= position[2] <= maximum[2]
        and minimum[1] - 0.01 <= position[1] <= maximum[1]
    )


def _dist_xz(a: list[float], b: list[float]) -> float:
    return math.hypot(a[0] - b[0], a[2] - b[2])


def validate_mission(
    mission: dict[str, Any],
    settings: ForgeSettings | None = None,
) -> dict[str, Any]:
    cfg = settings or load_settings()
    contracts = load_contracts(cfg)
    allowlist = allowed_asset_ids(cfg)
    schema = json.loads(cfg.schema_path.read_text(encoding="utf-8"))
    errors: list[str] = []
    warnings: list[str] = []
    checks: dict[str, Any] = {}

    validator = Draft202012Validator(schema)
    schema_errors = sorted(validator.iter_errors(mission), key=lambda err: list(err.path))
    for err in schema_errors:
        path = ".".join(str(part) for part in err.path) or "<root>"
        errors.append(f"schema:{path}: {err.message}")
    checks["schema_ok"] = not schema_errors

    required = contracts.get("required_mission_fields", [])
    for field in required:
        if field not in mission:
            errors.append(f"missing required field: {field}")

    mission_id = str(mission.get("mission_id", ""))
    if mission_id and not mission_id.startswith("mission_"):
        errors.append("mission_id must start with mission_")

    environment = mission.get("environment") or {}
    terrain = _vec(environment.get("base_terrain_size"))
    if terrain is None or min(terrain) <= 0:
        errors.append("environment.base_terrain_size must contain three positive numbers")
        terrain = None
    else:
        min_extent = float(contracts["terrain"]["min_extent_m"])
        max_extent = float(contracts["terrain"]["max_extent_m"])
        if not (min_extent <= terrain[0] <= max_extent and min_extent <= terrain[2] <= max_extent):
            errors.append(f"base_terrain_size X/Z must be in {min_extent}-{max_extent}")
        road_width = float(environment.get("road_width_meters") or 0)
        if road_width <= 0 or road_width > min(terrain[0], terrain[2]):
            errors.append("environment.road_width_meters is invalid")

    def check_pos(label: str, value: Any) -> list[float] | None:
        coords = _vec(value)
        if coords is None:
            errors.append(f"{label} position is invalid")
            return None
        if terrain is not None and not _inside_bounds(coords, terrain):
            errors.append(f"{label} is outside base_terrain_size bounds: {coords}")
        return coords

    used_assets: list[str] = []
    spawns = mission.get("spawns") or {}
    vehicle = spawns.get("vehicle_spawn") or {}
    vehicle_pos = check_pos("spawns.vehicle_spawn", vehicle.get("position"))
    vehicle_id = str(vehicle.get("vehicle_prefab_id") or "")
    if vehicle_id:
        used_assets.append(vehicle_id)
        if vehicle_id not in allowlist:
            errors.append(f"HARD FAIL allowlist: vehicle_prefab_id '{vehicle_id}' is not allowed")

    players = spawns.get("player_spawns") or []
    if len(players) < int(contracts["spawn"]["min_players"]):
        errors.append("player_spawns must contain at least two players")
    slots: set[int] = set()
    player_positions: list[list[float]] = []
    vehicle_rot = _vec(vehicle.get("rotation_euler")) or [0.0, 0.0, 0.0]
    yaw = math.radians(vehicle_rot[1])
    for spawn in players:
        slot = int(spawn.get("slot", -1))
        label = f"player_spawns.slot{slot}"
        if slot < 0 or slot in slots:
            errors.append(f"{label} slot is invalid or duplicated")
        slots.add(slot)
        pos = check_pos(label, spawn.get("position"))
        if pos is None:
            continue
        if pos[1] < 0:
            errors.append(f"{label} is below ground")
        for other in player_positions:
            if _dist_xz(pos, other) < float(contracts["spawn"]["player_min_distance_m"]):
                errors.append(f"{label} overlaps another player spawn")
                break
        player_positions.append(pos)
        if vehicle_pos is not None:
            dx = pos[0] - vehicle_pos[0]
            dz = pos[2] - vehicle_pos[2]
            local_x = dx * math.cos(yaw) - dz * math.sin(yaw)
            local_z = dx * math.sin(yaw) + dz * math.cos(yaw)
            if abs(local_x) < float(contracts["spawn"]["vehicle_half_width_m"]) and abs(local_z) < float(
                contracts["spawn"]["vehicle_half_length_m"]
            ):
                errors.append(f"{label} is inside the vehicle spawn box")

    routes = mission.get("route_splines") or []
    route_points: list[dict[str, Any]] = []
    if not routes:
        errors.append("route_splines must contain at least one route")
    for route in routes:
        points = route.get("points") or []
        if len(points) < 2:
            errors.append(f"route {route.get('id', '?')} needs at least two points")
        for point in points:
            check_pos(f"route_splines.{route.get('id', '?')}", point.get("pos"))
            route_points.append(point)

    hazards = mission.get("hazards") or []
    hazard_positions: list[list[float]] = []
    allowed_hazards = set(contracts.get("hazard_types", []))
    for hazard in hazards:
        hazard_type = str(hazard.get("type") or "")
        if hazard_type not in allowed_hazards:
            errors.append(f"unsupported hazard type: {hazard_type}")
        pos = check_pos(f"hazards.{hazard.get('id', '?')}", hazard.get("position"))
        if pos is not None:
            hazard_positions.append(pos)
        size = _vec(hazard.get("size"))
        if size is None:
            errors.append(f"hazards.{hazard.get('id', '?')} size is invalid")
        if pos is not None and size is not None:
            for spawn_pos, spawn in zip(player_positions, players):
                dx = abs(spawn_pos[0] - pos[0])
                dy = abs(spawn_pos[1] - pos[1])
                dz = abs(spawn_pos[2] - pos[2])
                if dx <= size[0] * 0.5 and dz <= size[2] * 0.5 and dy <= size[1] * 0.5 + 2.0:
                    errors.append(f"player_spawns.slot{spawn.get('slot')} is inside hazard {hazard.get('id')}")

    anchors = mission.get("winch_anchors") or []
    for anchor in anchors:
        pos = check_pos(f"winch_anchors.{anchor.get('id', '?')}", anchor.get("position"))
        if pos is None:
            continue
        for spawn_pos, spawn in zip(player_positions, players):
            if abs(spawn_pos[1] - pos[1]) < 2.0 and _dist_xz(spawn_pos, pos) < float(
                contracts["spawn"]["spawn_clearance_m"]
            ):
                errors.append(f"player_spawns.slot{spawn.get('slot')} overlaps winch {anchor.get('id')}")

    cargo_items = mission.get("cargo_items") or []
    if not cargo_items:
        errors.append("cargo_items must contain at least one item")
    if len(cargo_items) > int(contracts["limits"]["max_cargo_items"]):
        errors.append("too many cargo_items")
    for cargo in cargo_items:
        prefab_id = str(cargo.get("prefab_id") or "")
        used_assets.append(prefab_id)
        if prefab_id not in allowlist:
            errors.append(f"HARD FAIL allowlist: cargo prefab_id '{prefab_id}' is not allowed")
        pos = check_pos(f"cargo_items.{cargo.get('id', '?')}", cargo.get("spawn_position"))
        mass = float(cargo.get("mass_kg") or 0)
        fragility = float(cargo.get("fragility") if cargo.get("fragility") is not None else -1)
        if mass <= 0:
            errors.append(f"cargo_items.{cargo.get('id')} mass_kg must be positive")
        if fragility < 0 or fragility > 1:
            errors.append(f"cargo_items.{cargo.get('id')} fragility must be in 0-1")
        if pos is not None:
            for spawn_pos, spawn in zip(player_positions, players):
                if abs(spawn_pos[1] - pos[1]) < 2.0 and _dist_xz(spawn_pos, pos) < float(
                    contracts["spawn"]["spawn_clearance_m"]
                ):
                    errors.append(f"player_spawns.slot{spawn.get('slot')} overlaps cargo {cargo.get('id')}")

    props = mission.get("props_scatter") or []
    for prop in props:
        prefab_id = str(prop.get("prefab_id") or "")
        used_assets.append(prefab_id)
        if prefab_id not in allowlist:
            errors.append(f"HARD FAIL allowlist: prop prefab_id '{prefab_id}' is not allowed")
        pos = check_pos(f"props_scatter.{prefab_id}", prop.get("position"))
        if pos is not None:
            for spawn_pos, spawn in zip(player_positions, players):
                if abs(spawn_pos[1] - pos[1]) < 2.0 and _dist_xz(spawn_pos, pos) < float(
                    contracts["spawn"]["spawn_clearance_m"]
                ):
                    errors.append(f"player_spawns.slot{spawn.get('slot')} overlaps prop {prefab_id}")

    delivery = mission.get("delivery_zone") or {}
    delivery_pos = check_pos("delivery_zone", delivery.get("position"))
    radius = float(delivery.get("radius") or 0)
    if radius <= 0:
        errors.append("delivery_zone.radius must be positive")
    if terrain is not None and delivery_pos is not None and radius > 0:
        if (
            delivery_pos[0] - radius < 0
            or delivery_pos[0] + radius > terrain[0]
            or delivery_pos[2] - radius < 0
            or delivery_pos[2] + radius > terrain[2]
        ):
            errors.append("delivery_zone extends outside base_terrain_size")

    grade_report = check_route_grades(
        route_points,
        hard_max_grade_pct=float(contracts["terrain"]["hard_max_grade_pct"]),
        recommended_max_grade_pct=float(contracts["terrain"]["recommended_max_grade_pct"]),
    ) if route_points else {"ok": False, "errors": ["no route points"], "warnings": [], "max_grade_pct": 0}
    errors.extend(grade_report.get("errors", []))
    warnings.extend(grade_report.get("warnings", []))
    checks["grades"] = grade_report

    clearance_report = check_truck_clearance(
        route_points,
        obstacles=props,
        truck_width_m=float(contracts["truck"]["width_m"]),
        truck_length_m=float(contracts["truck"]["length_m"]),
        safe_turn_radius_m=float(contracts["truck"]["safe_turn_radius_m"]),
        road_edge_clearance_m=float(contracts["truck"]["road_edge_clearance_m"]),
    ) if route_points else {"ok": False, "errors": ["no route points"]}
    errors.extend(clearance_report.get("errors", []))
    checks["truck_clearance"] = clearance_report

    winch_report = check_winch_reach(
        route_points,
        anchors,
        scan_range_m=float(contracts["winch"]["scan_range_m"]),
        break_distance_m=float(contracts["winch"]["break_distance_m"]),
        hazard_positions=hazard_positions or None,
    ) if route_points else {"ok": False, "errors": ["no route points"]}
    errors.extend(winch_report.get("errors", []))
    checks["winch"] = winch_report

    checkpoint_count = max(0, len(route_points) - 2) if len(route_points) >= 2 else 0
    if hazards:
        checkpoint_count = max(checkpoint_count, len(hazards))
    checks["checkpoints"] = {
        "estimated_count": checkpoint_count,
        "ok": checkpoint_count >= 1,
    }
    if checkpoint_count < 1:
        errors.append("mission needs enough route points or hazards to build checkpoints")

    unique_errors = list(dict.fromkeys(errors))
    unique_warnings = list(dict.fromkeys(warnings))
    return {
        "ok": not unique_errors,
        "errors": unique_errors,
        "warnings": unique_warnings,
        "used_assets": sorted(set(used_assets)),
        "allowlist_ok": all(asset in allowlist for asset in used_assets if asset),
        "checks": checks,
    }


def run_unity_batch_check(
    settings: ForgeSettings | None = None,
    log_path: Path | None = None,
) -> dict[str, Any]:
    cfg = settings or load_settings()
    unity_exe = cfg.unity_executable
    if unity_exe is None or not unity_exe.is_file():
        return {
            "ok": False,
            "skipped": True,
            "reason": "Unity executable not found; Python validator remains authoritative.",
        }
    if not cfg.target_unity_repo_path.is_dir():
        return {"ok": False, "skipped": True, "reason": "Unity repo path is missing."}

    log_file = log_path or (cfg.export_dir / "unity_batch.log")
    log_file.parent.mkdir(parents=True, exist_ok=True)
    command = [
        str(unity_exe),
        "-batchmode",
        "-nographics",
        "-quit",
        "-projectPath",
        str(cfg.target_unity_repo_path),
        "-logFile",
        str(log_file),
    ]
    try:
        completed = subprocess.run(
            command,
            check=False,
            timeout=180,
            capture_output=True,
            text=True,
        )
        return {
            "ok": completed.returncode == 0,
            "skipped": False,
            "returncode": completed.returncode,
            "log_file": str(log_file),
            "note": "Unity batchmode may refresh Library/Logs inside the game project.",
        }
    except subprocess.TimeoutExpired:
        return {"ok": False, "skipped": False, "reason": "Unity batchmode timed out."}
    except OSError as exc:
        return {"ok": False, "skipped": True, "reason": str(exc)}
