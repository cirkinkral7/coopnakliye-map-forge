"""Read-only scanner that extracts allowlisted assets and contracts from CoopNakliye."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from tools.readonly import assert_forge_write_path, assert_read_only_unity_path, read_text_readonly
from tools.settings import ForgeSettings, load_settings

PREFAB_ID_RE = re.compile(
    r'"(?:prefab_id|vehicle_prefab_id)"\s*:\s*"([a-z0-9_]+)"',
    re.IGNORECASE,
)
MAP_ID_RE = re.compile(r'"map_id"\s*:\s*"([^"]+)"')

KNOWN_LOGICAL_ASSETS: dict[str, dict[str, str]] = {
    "truck_flatbed_light": {
        "category": "vehicle",
        "unity_path": "Assets/_Prefabs/Truck_Coop.prefab",
        "notes": "Mission JSON vehicle_prefab_id",
    },
    "player_coop": {
        "category": "player",
        "unity_path": "Assets/_Prefabs/Player_Coop.prefab",
        "notes": "Co-op player prefab",
    },
    "cargo_box_coop": {
        "category": "cargo_prefab",
        "unity_path": "Assets/_Prefabs/CargoBox_Coop.prefab",
        "notes": "Runtime cargo prefab used by MissionSceneBuilder",
    },
    "cargo_glass_pallet": {
        "category": "cargo",
        "unity_path": "Assets/_Prefabs/CargoBox_Coop.prefab",
        "notes": "Fragile cargo catalog id",
    },
    "cargo_steel_drum": {
        "category": "cargo",
        "unity_path": "Assets/_Prefabs/CargoBox_Coop.prefab",
        "notes": "Heavy cargo catalog id",
    },
    "cargo_timber_bundle": {
        "category": "cargo",
        "unity_path": "Assets/_Prefabs/CargoBox_Coop.prefab",
        "notes": "Timber cargo catalog id",
    },
    "cargo_fuel_crate": {
        "category": "cargo",
        "unity_path": "Assets/_Prefabs/CargoBox_Coop.prefab",
        "notes": "Fuel cargo catalog id",
    },
    "barrier_concrete": {
        "category": "prop",
        "unity_path": "generated_marker",
        "notes": "MissionSceneBuilder marker Prop_barrier_concrete",
    },
    "sign_warning_mud": {
        "category": "prop",
        "unity_path": "generated_marker",
        "notes": "Mud warning sign marker",
    },
    "sign_warning_bridge": {
        "category": "prop",
        "unity_path": "generated_marker",
        "notes": "Bridge warning sign marker",
    },
    "sign_warning_ridge": {
        "category": "prop",
        "unity_path": "generated_marker",
        "notes": "Ridge warning sign marker",
    },
    "pickup_truck": {
        "category": "vehicle",
        "unity_path": "Assets/_Art/Vehicles/PickupTruck/Prefabs/CoopNakliye_Pickup_Truck.prefab",
        "notes": "Optional pickup vehicle",
    },
}


def _iter_files(root: Path, suffixes: tuple[str, ...]) -> list[Path]:
    files: list[Path] = []
    if not root.is_dir():
        return files
    for path in root.rglob("*"):
        if path.is_file() and path.suffix.lower() in suffixes:
            files.append(path)
    return files


def _rel_unity(path: Path, unity_root: Path) -> str:
    return path.resolve().relative_to(unity_root.resolve()).as_posix()


def scan_unity_repo(
    unity_repo: Path,
    settings: ForgeSettings | None = None,
) -> dict[str, Any]:
    cfg = settings or load_settings()
    unity_root = assert_read_only_unity_path(unity_repo, unity_repo)
    if not unity_root.is_dir():
        raise FileNotFoundError(f"Unity repo not found: {unity_root}")

    assets_root = unity_root / "Assets"
    prefabs = _iter_files(assets_root, (".prefab",))
    models = _iter_files(assets_root, (".fbx", ".glb", ".obj"))
    mission_dir = unity_root / "Assets" / "StreamingAssets" / "Missions"
    mission_files = sorted(mission_dir.glob("mission_*.json")) if mission_dir.is_dir() else []

    discovered_ids: set[str] = set(KNOWN_LOGICAL_ASSETS)
    map_ids: set[str] = set()
    scanned_missions: list[str] = []
    for mission_file in mission_files:
        text = read_text_readonly(mission_file, unity_root)
        scanned_missions.append(_rel_unity(mission_file, unity_root))
        discovered_ids.update(PREFAB_ID_RE.findall(text))
        map_ids.update(MAP_ID_RE.findall(text))

    assets: list[dict[str, str]] = []
    for asset_id in sorted(discovered_ids):
        meta = KNOWN_LOGICAL_ASSETS.get(
            asset_id,
            {
                "category": "discovered",
                "unity_path": "unknown",
                "notes": "Discovered from mission JSON; keep only if builder understands it",
            },
        )
        unity_path = meta["unity_path"]
        if unity_path not in {"generated_marker", "unknown"}:
            candidate = unity_root / unity_path
            if not candidate.is_file():
                meta = {**meta, "notes": meta["notes"] + " (prefab missing on disk)"}
        assets.append(
            {
                "asset_id": asset_id,
                "category": meta["category"],
                "unity_path": unity_path,
                "notes": meta["notes"],
            }
        )

    physical_prefabs = [
        {
            "asset_id": path.stem.lower(),
            "category": "unity_prefab",
            "unity_path": _rel_unity(path, unity_root),
            "notes": "Physical prefab found by read-only scan",
        }
        for path in prefabs
        if "_Prefabs" in path.as_posix() or "PickupTruck" in path.as_posix()
    ]

    allowlist = {
        "schema_version": "1.0.0",
        "source": "scan-unity",
        "unity_repo": str(unity_root).replace("\\", "/"),
        "scanned_missions": scanned_missions,
        "map_ids": sorted(map_ids),
        "physical_prefab_count": len(prefabs),
        "physical_model_count": len(models),
        "assets": assets,
        "physical_prefabs": physical_prefabs,
    }

    contracts = _build_contracts(unity_root, cfg)
    _write_catalog(cfg, allowlist, contracts)
    return {"allowlist": allowlist, "contracts": contracts}


def _read_optional(unity_root: Path, relative: str) -> str | None:
    path = unity_root / relative
    if not path.is_file():
        return None
    return read_text_readonly(path, unity_root)


def _extract_float(source: str | None, pattern: str, default: float) -> float:
    if not source:
        return default
    match = re.search(pattern, source)
    if not match:
        return default
    return float(match.group(1))


def _build_contracts(unity_root: Path, settings: ForgeSettings) -> dict[str, Any]:
    balance_text = _read_optional(unity_root, "Assets/StreamingAssets/Config/balance_profile.json")
    truck_text = _read_optional(unity_root, "Assets/_Scripts/Vehicle/SimpleTruckController.cs")
    version_text = _read_optional(unity_root, "ProjectSettings/ProjectVersion.txt")
    balance: dict[str, Any] = json.loads(balance_text) if balance_text else {}
    winch = balance.get("winch", {})

    unity_version = settings.unity_version
    if version_text:
        match = re.search(r"m_EditorVersion:\s*(\S+)", version_text)
        if match:
            unity_version = match.group(1)

    seed_contracts = json.loads(settings.contracts_path.read_text(encoding="utf-8"))
    seed_contracts["source"] = "scan-unity"
    seed_contracts["unity_version"] = unity_version
    seed_contracts["unity_repo"] = str(unity_root).replace("\\", "/")
    seed_contracts["winch"]["scan_range_m"] = float(winch.get("scan_range", 22.0))
    seed_contracts["winch"]["break_distance_m"] = float(winch.get("break_distance", 28.0))
    seed_contracts["winch"]["warning_ratio"] = float(winch.get("warning_ratio", 0.7))
    seed_contracts["truck"]["max_steer_deg"] = _extract_float(
        truck_text, r"_maxSteerAngle\s*=\s*([0-9.]+)f", 28.0
    )
    seed_contracts["truck"]["max_climb_angle_deg"] = _extract_float(
        truck_text, r"_maxClimbAngle\s*=\s*([0-9.]+)f", 30.0
    )
    seed_contracts["terrain"]["max_climb_angle_deg"] = seed_contracts["truck"]["max_climb_angle_deg"]
    return seed_contracts


def _write_catalog(settings: ForgeSettings, allowlist: dict[str, Any], contracts: dict[str, Any]) -> None:
    settings.catalog_dir.mkdir(parents=True, exist_ok=True)
    allow_path = assert_forge_write_path(
        settings.allowlist_path, settings.target_unity_repo_path, settings.repo_root
    )
    contracts_path = assert_forge_write_path(
        settings.contracts_path, settings.target_unity_repo_path, settings.repo_root
    )
    allow_path.write_text(json.dumps(allowlist, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    contracts_path.write_text(json.dumps(contracts, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def load_allowlist(settings: ForgeSettings | None = None) -> dict[str, Any]:
    cfg = settings or load_settings()
    return json.loads(cfg.allowlist_path.read_text(encoding="utf-8"))


def load_contracts(settings: ForgeSettings | None = None) -> dict[str, Any]:
    cfg = settings or load_settings()
    return json.loads(cfg.contracts_path.read_text(encoding="utf-8"))


def allowed_asset_ids(settings: ForgeSettings | None = None) -> set[str]:
    data = load_allowlist(settings)
    return {item["asset_id"] for item in data.get("assets", [])}


def main(repo: str | None = None) -> dict[str, Any]:
    settings = load_settings()
    unity_repo = Path(repo) if repo else settings.target_unity_repo_path
    return scan_unity_repo(unity_repo, settings)


if __name__ == "__main__":
    result = main()
    print(json.dumps({"assets": len(result["allowlist"]["assets"])}, indent=2))
