"""Package a production job into exports/<job_id>/ for Cursor integration."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from tools.hashing import sha256_file
from tools.readonly import assert_forge_write_path
from tools.settings import ForgeSettings, load_settings


def _write_json(path: Path, payload: dict[str, Any]) -> None:
    path.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def _manifest_entry(
    source_file: str,
    target_relative_path: str,
    action: str,
    unity_dependencies: list[str],
    absolute_source: Path,
) -> dict[str, Any]:
    return {
        "source_file": source_file,
        "target_relative_path": target_relative_path,
        "action": action,
        "unity_dependencies": unity_dependencies,
        "sha256": sha256_file(absolute_source),
    }


def build_integration_notes(
    job_id: str,
    mission: dict[str, Any],
    settings: ForgeSettings,
    blender_dry_run: bool,
) -> str:
    mission_id = mission["mission_id"]
    mission_target = f"{settings.mission_json_folder}/{mission_id}.json"
    models_target = f"{settings.generated_models_folder}/{mission_id}"
    blender_line = (
        "Blender dry-run kullanıldı; `assets/preview_topdown.png` Python önizlemesidir. Mesh yoksa Unity blockout JSON'dan kurulur."
        if blender_dry_run
        else f"Blender çıktıları `{models_target}/` altına kopyalanır."
    )
    return f"""# INTEGRATION NOTES — {job_id}

Bu paket `coopnakliye-map-forge` tarafından üretildi. Unity reposuna otomatik yazılmadı.

## Kopyala-yapıştır

1. `{mission_target}` dosyasını oluştur veya değiştir:
   - Kaynak: `exports/{job_id}/mission_payload.json`
   - Action: `copy`
2. Varsa üretilmiş mesh/önizleme dosyalarını kopyala:
   - Kaynak klasör: `exports/{job_id}/assets/`
   - Hedef: `{models_target}/`
3. Unity'de `Assets/StreamingAssets/Missions/{mission_id}.json` göründükten sonra:
   - `Tools/UglyDev/Validate All Missions`
   - `Tools/UglyDev/Mission Scene Builder` ile JSON'dan sahneyi kur
   - `Tools/UglyDev/Check Active Map Contract`
4. Sahne kökünün `MissionRoot_{mission_id}` olduğunu, Hazard/WinchAnchor/DeliveryZone gruplarının geldiğini kontrol et.
5. `map_id` değeri `{mission.get("map_id")}` — varsayılan çalışma sahnesi `Map_Test`.

## Bağımlılıklar

- Araç: `truck_flatbed_light` → `Assets/_Prefabs/Truck_Coop.prefab`
- Kargo: `Assets/_Prefabs/CargoBox_Coop.prefab`
- Oyuncu: `Assets/_Prefabs/Player_Coop.prefab`
- Builder: `Assets/Editor/MissionSceneBuilder.cs`
- Katalog: `MissionCatalogService` + `MissionCatalogValidator`

## Notlar

- {blender_line}
- Allowlist dışı `asset_id` bu pakette yoktur; validator hard fail uygular.
- `manifest.json` içindeki `sha256` değerlerini kopyalamadan önce doğrula.
- CoopNakliye reposuna bu fabrikadan yazma yapılmaz.
"""


def export_job(
    job_id: str,
    mission: dict[str, Any],
    validation_report: dict[str, Any],
    settings: ForgeSettings | None = None,
    blender_result: dict[str, Any] | None = None,
) -> Path:
    cfg = settings or load_settings()
    job_dir = assert_forge_write_path(cfg.export_dir / job_id, cfg.target_unity_repo_path, cfg.repo_root)
    assets_dir = job_dir / "assets"
    job_dir.mkdir(parents=True, exist_ok=True)
    assets_dir.mkdir(parents=True, exist_ok=True)

    payload_path = job_dir / "mission_payload.json"
    _write_json(payload_path, mission)

    report_path = job_dir / "validation_report.json"
    _write_json(report_path, validation_report)

    blender_dry_run = True if blender_result is None else bool(blender_result.get("dry_run", True))
    notes_path = job_dir / "INTEGRATION_NOTES.md"
    notes_path.write_text(
        build_integration_notes(job_id, mission, cfg, blender_dry_run),
        encoding="utf-8",
    )

    mission_id = mission["mission_id"]
    dependencies = [
        "Assets/_Prefabs/Truck_Coop.prefab",
        "Assets/_Prefabs/CargoBox_Coop.prefab",
        "Assets/_Prefabs/Player_Coop.prefab",
        "Assets/Editor/MissionSceneBuilder.cs",
        "MissionCatalogService",
        "HazardZoneController",
        "WinchSystem",
    ]
    files: list[dict[str, Any]] = [
        _manifest_entry(
            "mission_payload.json",
            f"{cfg.mission_json_folder}/{mission_id}.json",
            "copy",
            dependencies,
            payload_path,
        )
    ]

    for asset_path in sorted(assets_dir.glob("*")):
        if not asset_path.is_file():
            continue
        files.append(
            _manifest_entry(
                f"assets/{asset_path.name}",
                f"{cfg.generated_models_folder}/{mission_id}/{asset_path.name}",
                "copy",
                ["MissionSceneBuilder", mission_id],
                asset_path,
            )
        )

    files.append(
        _manifest_entry(
            "validation_report.json",
            f"Assets/Data/Missions/{mission_id}/validation_report.json",
            "copy",
            ["MissionCatalogValidator"],
            report_path,
        )
    )
    files.append(
        _manifest_entry(
            "INTEGRATION_NOTES.md",
            f"Assets/Data/Missions/{mission_id}/INTEGRATION_NOTES.md",
            "copy",
            ["MissionSceneBuilder"],
            notes_path,
        )
    )

    manifest = {
        "job_id": job_id,
        "mission_id": mission_id,
        "created_utc": datetime.now(timezone.utc).isoformat(),
        "unity_version": cfg.unity_version,
        "target_unity_repo_path": str(cfg.target_unity_repo_path).replace("\\", "/"),
        "read_only_unity": True,
        "files": files,
    }
    manifest_path = job_dir / "manifest.json"
    _write_json(manifest_path, manifest)
    return job_dir
