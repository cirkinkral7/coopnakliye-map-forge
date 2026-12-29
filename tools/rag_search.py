"""RAG tool wrappers used by the orchestrator."""

from __future__ import annotations

from typing import Any

from rag.indexer import load_or_build_index
from tools.settings import ForgeSettings, load_settings

_ENGINE = None
_SETTINGS: ForgeSettings | None = None


def _engine(settings: ForgeSettings | None = None):
    global _ENGINE, _SETTINGS
    cfg = settings or load_settings()
    if _ENGINE is None or _SETTINGS is not cfg:
        _ENGINE = load_or_build_index(cfg)
        _SETTINGS = cfg
    return _ENGINE, cfg


def search_assets(query: str, category: str | None = None, settings: ForgeSettings | None = None) -> list[dict[str, Any]]:
    engine, cfg = _engine(settings)
    results = engine.search(query=query, category="asset", top_k=cfg.rag_top_k)
    if category:
        filtered = [
            item
            for item in results
            if item.get("metadata", {}).get("asset_category") == category or item.get("title") == category
        ]
        if filtered:
            return filtered
        # Fall back to scanning indexed assets by category keyword.
        broader = engine.search(query=f"{query} {category}", category="asset", top_k=cfg.rag_top_k * 2)
        return [
            item
            for item in broader
            if item.get("metadata", {}).get("asset_category") == category
        ][: cfg.rag_top_k]
    return results


def search_contracts(topic: str, settings: ForgeSettings | None = None) -> list[dict[str, Any]]:
    engine, cfg = _engine(settings)
    return engine.search(query=topic, category="contract", top_k=cfg.rag_top_k)


def search_schemas(query: str, settings: ForgeSettings | None = None) -> list[dict[str, Any]]:
    engine, cfg = _engine(settings)
    return engine.search(query=query, category="schema", top_k=cfg.rag_top_k)
