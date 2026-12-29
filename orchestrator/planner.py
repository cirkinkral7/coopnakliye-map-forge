"""Deterministic mission planner. Same prompt + seed always yields the same layout."""

from __future__ import annotations

import hashlib
import re
from typing import Any

from tools.catalog_scanner import allowed_asset_ids, load_contracts
from tools.geometry_tools import (
    heading_deg,
    offset_point,
    place_obstacles_along_spline,
    propose_waypoints,
)
from tools.rag_search import search_assets, search_contracts
from tools.settings import ForgeSettings, load_settings

SLUG_RE = re.compile(r"[^a-z0-9_]+")


def normalize_mission_id(mission: str) -> str:
    raw = mission.strip().lower().replace("-", "_").replace(" ", "_")
    raw = SLUG_RE.sub("_", raw).strip("_")
    if re.fullmatch(r"mission_[0-9]{2}_[a-z0-9_]+", raw):
        return raw[:60]
    if raw.startswith("mission_"):
        raw = raw[len("mission_") :]
    slug = raw or "generated_route"
    if not slug[0].isdigit():
        return f"mission_04_{slug}"[:60]
    return f"mission_{slug}"[:60]


def _theme_from_prompt(prompt: str) -> dict[str, Any]:
    text = prompt.lower()
    if any(word in text for word in ("kanyon", "canyon", "köprü", "kopru", "bridge")):
        return {
            "title": "Kanyon Geçişi",
            "terrain": [300.0, 40.0, 300.0],
            "surfaces": ["asphalt", "gravel", "rock", "rock", "bridge_narrow", "asphalt"],
            "hazards": [("rockfall", "canyon_gap"), ("narrow_bridge", "bridge")],
            "sign": "sign_warning_bridge",
            "cargo": [("cargo_glass_pallet", 180.0, 0.85), ("cargo_steel_drum", 420.0, 0.2)],
            "reward": 1250,
        }
    if any(word in text for word in ("sırt", "sirt", "ridge", "tırman", "tirman", "climb")):
        return {
            "title": "Sırt Rotası",
            "terrain": [320.0, 50.0, 320.0],
            "surfaces": ["asphalt", "gravel", "rock", "rock", "gravel", "asphalt"],
            "hazards": [("loose_rock", "ridge_scree"), ("narrow_pass", "narrow_pass")],
            "sign": "sign_warning_ridge",
            "cargo": [("cargo_timber_bundle", 320.0, 0.35), ("cargo_fuel_crate", 260.0, 0.65)],
            "reward": 1500,
        }
    return {
        "title": "Çamur Geçidi",
        "terrain": [280.0, 40.0, 280.0],
        "surfaces": ["asphalt", "gravel", "mud_deep", "bridge_narrow", "gravel", "asphalt"],
        "hazards": [("mud_zone", "mud_pit"), ("narrow_bridge", "bridge")],
        "sign": "sign_warning_mud",
        "cargo": [("cargo_glass_pallet", 180.0, 0.85), ("cargo_steel_drum", 420.0, 0.2)],
        "reward": 1250,
    }


def _stable_seed(prompt: str, seed: int) -> int:
    digest = hashlib.sha256(f"{seed}:{prompt}".encode("utf-8")).hexdigest()
    return int(digest[:8], 16)


def plan_mission(
    mission_id: str,
    prompt: str,
    seed: int,
    settings: ForgeSettings | None = None,
    intent: dict[str, Any] | None = None,
) -> dict[str, Any]:
    cfg = settings or load_settings()
    contracts = load_contracts(cfg)
    allowlist = allowed_asset_ids(cfg)
    theme = _theme_from_prompt(prompt)
    if intent:
        if intent.get("title"):
            theme["title"] = str(intent["title"])
        if intent.get("theme") in {"mud", "canyon", "ridge"}:
            theme = _theme_from_prompt(str(intent["theme"]))
            if intent.get("title"):
                theme["title"] = str(intent["title"])

    search_assets(prompt or "cargo truck barrier", category="cargo", settings=cfg)
    search_contracts("winch scan_range terrain grade truck clearance", settings=cfg)

    layout_seed = _stable_seed(prompt, seed)
    rng_shift = (layout_seed % 17) - 8
    terrain = list(theme["terrain"])
    start = [float(12 + (layout_seed % 9)), 0.0, 14.0]
    end = [
        float(min(terrain[0] - 24.0, 78.0 + rng_shift)),
        float(8.0 + (layout_seed % 5)),
        float(min(terrain[2] - 28.0, 176.0 + (layout_seed % 11))),
    ]
    max_grade = float(contracts["terrain"]["recommended_max_grade_pct"])
    roughness = 0.25 + ((layout_seed % 20) / 100.0)
    waypoints = propose_waypoints(
        start=start,
        end=end,
        max_grade_pct=max_grade,
        roughness=roughness,
        seed=layout_seed,
        point_count=6,
        surfaces=theme["surfaces"],
        widths=[6.5, 6.0, 5.5, 5.2, 5.0, 7.5],
    )

    vehicle_pos = [waypoints[0]["pos"][0], 0.2, max(6.0, waypoints[0]["pos"][2] - 6.0)]
    yaw = heading_deg(waypoints[0]["pos"], waypoints[1]["pos"])
    player_a = offset_point(vehicle_pos, yaw, -3.2, 0.0)
    player_b = offset_point(vehicle_pos, yaw, 3.2, 0.0)
    player_a[1] = 0.2
    player_b[1] = 0.2

    hazards: list[dict[str, Any]] = []
    anchors: list[dict[str, Any]] = []
    hazard_indices = [2, 4] if len(waypoints) > 4 else [1, len(waypoints) - 2]
    for index, (hazard_type, hazard_key) in enumerate(theme["hazards"]):
        point = waypoints[min(hazard_indices[index], len(waypoints) - 1)]
        pos = list(point["pos"])
        size = [12.0, 1.4, 20.0] if "mud" in hazard_type or "rock" in hazard_type else [5.2, 0.8, 24.0]
        if hazard_type in {"narrow_bridge", "narrow_pass"}:
            size = [5.2, 1.8 if hazard_type == "narrow_pass" else 0.7, 24.0]
        hazards.append(
            {
                "id": f"{hazard_key}_{index + 1:02d}",
                "type": hazard_type,
                "position": [round(pos[0], 3), round(pos[1] + 0.2, 3), round(pos[2], 3)],
                "size": size,
            }
        )
        side = -1.0 if index % 2 == 0 else 1.0
        anchor_pos = [
            round(pos[0] + side * 8.5, 3),
            round(pos[1] + 1.1, 3),
            round(pos[2] + 3.0, 3),
        ]
        anchors.append(
            {
                "id": f"anchor_{hazard_key}_{index + 1:02d}",
                "position": anchor_pos,
                "max_pull_force": 18000 + index * 4000,
            }
        )

    cargo_items = []
    for index, (prefab_id, mass, fragility) in enumerate(theme["cargo"]):
        if prefab_id not in allowlist:
            prefab_id = "cargo_steel_drum" if "cargo_steel_drum" in allowlist else next(iter(allowlist))
        cargo_pos = offset_point(vehicle_pos, yaw, 0.0 if index == 0 else 2.2, 10.0)
        cargo_pos[1] = 1.2
        cargo_items.append(
            {
                "id": f"crate_{index + 1:02d}",
                "prefab_id": prefab_id,
                "spawn_position": cargo_pos,
                "mass_kg": mass,
                "fragility": fragility,
            }
        )

    sign_id = theme["sign"] if theme["sign"] in allowlist else "barrier_concrete"
    props = place_obstacles_along_spline(
        spline_id="main_route",
        density=0.35,
        clearance_m=float(contracts["truck"]["road_edge_clearance_m"]),
        spline_points=waypoints,
        seed=layout_seed,
        prefab_ids=["barrier_concrete", sign_id],
    )

    delivery_pos = list(waypoints[-1]["pos"])
    mission = {
        "schema_version": "1.0.0",
        "mission_id": normalize_mission_id(mission_id),
        "title": theme["title"],
        "map_id": contracts.get("default_map_id", "Map_Test"),
        "unit_scale_meters": 1.0,
        "environment": {
            "base_terrain_size": terrain,
            "road_width_meters": 6.5,
        },
        "spawns": {
            "vehicle_spawn": {
                "position": [round(vehicle_pos[0], 3), 0.2, round(vehicle_pos[2], 3)],
                "rotation_euler": [0.0, round(yaw, 3), 0.0],
                "vehicle_prefab_id": "truck_flatbed_light",
            },
            "player_spawns": [
                {
                    "slot": 0,
                    "role_hint": "driver",
                    "position": player_a,
                    "rotation_euler": [0.0, round(yaw + 90.0, 3), 0.0],
                },
                {
                    "slot": 1,
                    "role_hint": "rigger",
                    "position": player_b,
                    "rotation_euler": [0.0, round(yaw - 90.0, 3), 0.0],
                },
            ],
        },
        "route_splines": [{"id": "main_route", "loop": False, "points": waypoints}],
        "hazards": hazards,
        "winch_anchors": anchors,
        "cargo_items": cargo_items,
        "props_scatter": props,
        "delivery_zone": {
            "id": f"drop_yard_{normalize_mission_id(mission_id).split('_')[-1]}",
            "position": delivery_pos,
            "radius": 9.0,
            "base_reward": int(theme["reward"]),
        },
    }
    return mission


def repair_mission(mission: dict[str, Any], errors: list[str], seed: int) -> dict[str, Any]:
    """Apply deterministic repairs for common validator failures."""
    repaired = json_clone(mission)
    text = " | ".join(errors).lower()
    route = repaired["route_splines"][0]["points"]
    if "grade" in text:
        start = route[0]["pos"]
        end = route[-1]["pos"]
        repaired["route_splines"][0]["points"] = propose_waypoints(
            start=start,
            end=[end[0], min(end[1], start[1] + 8.0), end[2]],
            max_grade_pct=16.0,
            roughness=0.15,
            seed=seed,
            point_count=len(route),
            surfaces=[point["surface"] for point in route],
            widths=[point["width"] for point in route],
        )
        route = repaired["route_splines"][0]["points"]
        repaired["delivery_zone"]["position"] = list(route[-1]["pos"])
    if "winch" in text or "anchor" in text:
        anchors = []
        for index, hazard in enumerate(repaired.get("hazards") or []):
            pos = hazard["position"]
            anchors.append(
                {
                    "id": f"anchor_repair_{index + 1:02d}",
                    "position": [round(pos[0] + 7.0, 3), round(pos[1] + 0.8, 3), round(pos[2] + 2.0, 3)],
                    "max_pull_force": 22000,
                }
            )
        repaired["winch_anchors"] = anchors
    if "allowlist" in text:
        repaired["spawns"]["vehicle_spawn"]["vehicle_prefab_id"] = "truck_flatbed_light"
        for cargo in repaired.get("cargo_items") or []:
            cargo["prefab_id"] = "cargo_steel_drum"
        for prop in repaired.get("props_scatter") or []:
            prop["prefab_id"] = "barrier_concrete"
    if "turn radius" in text or "clearance" in text or "road width" in text:
        for point in route:
            point["width"] = max(float(point.get("width", 6.5)), 5.5)
        repaired["props_scatter"] = place_obstacles_along_spline(
            spline_id="main_route",
            density=0.25,
            clearance_m=2.2,
            spline_points=route,
            seed=seed,
            prefab_ids=["barrier_concrete"],
        )
    if "delivery_zone extends" in text:
        terrain = repaired["environment"]["base_terrain_size"]
        pos = repaired["delivery_zone"]["position"]
        radius = float(repaired["delivery_zone"]["radius"])
        pos[0] = min(max(pos[0], radius + 1.0), terrain[0] - radius - 1.0)
        pos[2] = min(max(pos[2], radius + 1.0), terrain[2] - radius - 1.0)
        repaired["delivery_zone"]["position"] = pos
    return repaired


def json_clone(payload: dict[str, Any]) -> dict[str, Any]:
    import json

    return json.loads(json.dumps(payload))
