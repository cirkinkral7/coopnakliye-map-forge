"""Build the local RAG corpus from schemas, allowlist, and contracts."""

from __future__ import annotations

import json
from pathlib import Path

from rag.engine import HybridRagEngine, RagDocument
from tools.catalog_scanner import load_allowlist, load_contracts
from tools.settings import ForgeSettings, load_settings


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def collect_documents(settings: ForgeSettings) -> list[RagDocument]:
    documents: list[RagDocument] = []
    schema_dir = settings.repo_root / "rag" / "schemas"
    for path in sorted(schema_dir.glob("*")):
        if path.suffix.lower() not in {".json", ".md"}:
            continue
        documents.append(
            RagDocument(
                doc_id=f"schema:{path.name}",
                category="schema",
                title=path.name,
                text=_read(path),
                metadata={"path": str(path.relative_to(settings.repo_root)).replace("\\", "/")},
            )
        )

    contract_dir = settings.repo_root / "rag" / "contracts"
    for path in sorted(contract_dir.glob("*.md")):
        documents.append(
            RagDocument(
                doc_id=f"contract:{path.stem}",
                category="contract",
                title=path.stem,
                text=_read(path),
                metadata={"topic": path.stem},
            )
        )

    allowlist = load_allowlist(settings)
    for asset in allowlist.get("assets", []):
        text = (
            f"asset_id={asset['asset_id']} category={asset.get('category')} "
            f"unity_path={asset.get('unity_path')} notes={asset.get('notes', '')}"
        )
        documents.append(
            RagDocument(
                doc_id=f"asset:{asset['asset_id']}",
                category="asset",
                title=asset["asset_id"],
                text=text,
                metadata={
                    "asset_id": asset["asset_id"],
                    "asset_category": asset.get("category"),
                    "unity_path": asset.get("unity_path"),
                },
            )
        )

    contracts = load_contracts(settings)
    documents.append(
        RagDocument(
            doc_id="contract:contracts.json",
            category="contract",
            title="contracts.json",
            text=json.dumps(contracts, ensure_ascii=False, indent=2),
            metadata={"topic": "contracts"},
        )
    )
    documents.append(
        RagDocument(
            doc_id="allowlist:assets_allowlist.json",
            category="asset",
            title="assets_allowlist.json",
            text=json.dumps(allowlist, ensure_ascii=False, indent=2),
            metadata={"asset_category": "allowlist"},
        )
    )
    return documents


def build_index(settings: ForgeSettings | None = None) -> HybridRagEngine:
    cfg = settings or load_settings()
    engine = HybridRagEngine(embedding_dim=cfg.embedding_dim)
    engine.build(collect_documents(cfg))
    engine.save(cfg.rag_index_dir)
    return engine


def load_or_build_index(settings: ForgeSettings | None = None) -> HybridRagEngine:
    cfg = settings or load_settings()
    engine = HybridRagEngine(embedding_dim=cfg.embedding_dim)
    docs_path = cfg.rag_index_dir / "documents.json"
    if docs_path.is_file():
        engine.load(cfg.rag_index_dir)
        return engine
    return build_index(cfg)
