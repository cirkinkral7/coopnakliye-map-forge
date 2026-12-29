"""Load forge settings from YAML with environment overrides."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_SETTINGS_PATH = REPO_ROOT / "config" / "settings.yaml"
EXAMPLE_SETTINGS_PATH = REPO_ROOT / "config" / "settings.example.yaml"
LOCAL_SETTINGS_PATH = REPO_ROOT / "config" / "local_settings.yaml"


def _load_dotenv(path: Path) -> None:
    if not path.is_file():
        return
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        os.environ.setdefault(key, value)


def _as_path(value: str | Path, root: Path) -> Path:
    path = Path(value)
    if not path.is_absolute():
        path = (root / path).resolve()
    return path


@dataclass(frozen=True)
class ForgeSettings:
    repo_root: Path
    ollama_host: str
    ollama_model: str
    ollama_fallback_model: str
    ollama_embed_model: str
    ollama_timeout_sec: int
    ollama_temperature: float
    cooldown_sec: float
    max_retries: int
    default_seed: int
    blender_executable: Path | None
    unity_executable: Path | None
    target_unity_repo_path: Path
    export_dir: Path
    catalog_dir: Path
    rag_index_dir: Path
    unity_version: str
    mission_json_folder: str
    generated_models_folder: str
    rag_top_k: int
    embedding_dim: int

    @property
    def allowlist_path(self) -> Path:
        return self.catalog_dir / "assets_allowlist.json"

    @property
    def contracts_path(self) -> Path:
        return self.catalog_dir / "contracts.json"

    @property
    def schema_path(self) -> Path:
        return self.repo_root / "rag" / "schemas" / "mission_schema.json"


def _deep_merge(base: dict[str, Any], overlay: dict[str, Any]) -> dict[str, Any]:
    merged = dict(base)
    for key, value in overlay.items():
        if isinstance(value, dict) and isinstance(merged.get(key), dict):
            merged[key] = _deep_merge(merged[key], value)
        else:
            merged[key] = value
    return merged


def _read_yaml(path: Path) -> dict[str, Any]:
    return yaml.safe_load(path.read_text(encoding="utf-8")) or {}


def load_settings(settings_path: Path | None = None) -> ForgeSettings:
    _load_dotenv(REPO_ROOT / ".env")
    if settings_path is not None:
        path = settings_path
    elif DEFAULT_SETTINGS_PATH.is_file():
        path = DEFAULT_SETTINGS_PATH
    elif EXAMPLE_SETTINGS_PATH.is_file():
        path = EXAMPLE_SETTINGS_PATH
    else:
        raise FileNotFoundError(
            "config/settings.yaml bulunamadı. config/settings.example.yaml dosyasını kopyalayın."
        )
    data = _read_yaml(path)
    if LOCAL_SETTINGS_PATH.is_file() and settings_path is None:
        data = _deep_merge(data, _read_yaml(LOCAL_SETTINGS_PATH))

    ollama = data.get("ollama", {})
    runtime = data.get("runtime", {})
    paths = data.get("paths", {})
    unity = data.get("unity", {})
    rag = data.get("rag", {})

    blender_raw = os.environ.get("BLENDER_EXECUTABLE", paths.get("blender_executable") or "")
    unity_raw = os.environ.get("UNITY_EXECUTABLE", paths.get("unity_executable") or "")
    blender_path = Path(blender_raw) if str(blender_raw).strip() else None
    unity_path = Path(unity_raw) if str(unity_raw).strip() else None

    return ForgeSettings(
        repo_root=REPO_ROOT,
        ollama_host=os.environ.get("OLLAMA_HOST", ollama.get("host", "http://127.0.0.1:11434")).rstrip("/"),
        ollama_model=os.environ.get("OLLAMA_MODEL", ollama.get("model", "qwen2.5-coder:14b-instruct")),
        ollama_fallback_model=os.environ.get(
            "OLLAMA_FALLBACK_MODEL", ollama.get("fallback_model", "qwen2.5-coder:7b")
        ),
        ollama_embed_model=ollama.get("embed_model", "nomic-embed-text"),
        ollama_timeout_sec=int(os.environ.get("OLLAMA_TIMEOUT_SEC", ollama.get("timeout_sec", 120))),
        ollama_temperature=float(ollama.get("temperature", 0.0)),
        cooldown_sec=float(os.environ.get("COOLDOWN_SEC", runtime.get("cooldown_sec", 2))),
        max_retries=int(os.environ.get("MAX_RETRIES", runtime.get("max_retries", 3))),
        default_seed=int(os.environ.get("FORGE_SEED", runtime.get("default_seed", 42))),
        blender_executable=blender_path,
        unity_executable=unity_path,
        target_unity_repo_path=_as_path(
            os.environ.get("TARGET_UNITY_REPO_PATH", paths.get("target_unity_repo_path", "")),
            REPO_ROOT,
        ),
        export_dir=_as_path(os.environ.get("EXPORT_DIR", paths.get("export_dir", "exports")), REPO_ROOT),
        catalog_dir=_as_path(paths.get("catalog_dir", "catalog"), REPO_ROOT),
        rag_index_dir=_as_path(paths.get("rag_index_dir", "rag/index"), REPO_ROOT),
        unity_version=str(unity.get("version", "6000.7.1f1")),
        mission_json_folder=str(unity.get("mission_json_folder", "Assets/StreamingAssets/Missions")),
        generated_models_folder=str(unity.get("generated_models_folder", "Assets/Models/Generated")),
        rag_top_k=int(rag.get("top_k", 6)),
        embedding_dim=int(rag.get("embedding_dim", 256)),
    )
