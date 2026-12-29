"""Single-command CLI for the CoopNakliye map forge."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from orchestrator.agent import ForgeAgent
from rag.indexer import build_index
from tools.catalog_scanner import scan_unity_repo
from tools.settings import load_settings
from tools.unity_validator import validate_mission


REQUIRED_EXPORT_FILES = (
    "mission_payload.json",
    "validation_report.json",
    "manifest.json",
    "INTEGRATION_NOTES.md",
)


def cmd_scan_unity(repo: str | None) -> int:
    settings = load_settings()
    unity_repo = Path(repo) if repo else settings.target_unity_repo_path
    result = scan_unity_repo(unity_repo, settings)
    print(
        json.dumps(
            {
                "unity_repo": str(unity_repo),
                "assets": len(result["allowlist"]["assets"]),
                "allowlist": str(settings.allowlist_path),
                "contracts": str(settings.contracts_path),
            },
            indent=2,
            ensure_ascii=False,
        )
    )
    return 0


def cmd_index() -> int:
    settings = load_settings()
    engine = build_index(settings)
    print(json.dumps({"documents": len(engine.documents), "index_dir": str(settings.rag_index_dir)}, indent=2))
    return 0


def cmd_build(args: argparse.Namespace) -> int:
    agent = ForgeAgent()
    result = agent.build(
        mission=args.mission,
        prompt=args.prompt,
        seed=args.seed,
        job_id=args.job_id,
        with_blender=args.with_blender,
        with_unity_check=args.with_unity_check,
        mock=args.mock,
    )
    print(json.dumps({k: result[k] for k in ("job_dir", "ok", "mission_id")}, indent=2, ensure_ascii=False))
    return 0 if result["ok"] else 2


def _assert_export_package(job_dir: Path) -> None:
    missing = [name for name in REQUIRED_EXPORT_FILES if not (job_dir / name).is_file()]
    if missing:
        raise SystemExit(f"Export package missing files: {missing}")
    assets_dir = job_dir / "assets"
    if not assets_dir.is_dir():
        raise SystemExit("Export package missing assets/ directory")
    manifest = json.loads((job_dir / "manifest.json").read_text(encoding="utf-8"))
    for entry in manifest.get("files", []):
        for key in ("source_file", "target_relative_path", "action", "unity_dependencies", "sha256"):
            if key not in entry:
                raise SystemExit(f"manifest entry missing {key}: {entry}")
        if entry["action"] not in {"copy", "replace", "patch"}:
            raise SystemExit(f"invalid manifest action: {entry['action']}")
    payload = json.loads((job_dir / "mission_payload.json").read_text(encoding="utf-8"))
    report = validate_mission(payload)
    if not report["ok"]:
        raise SystemExit("smoke-test mission failed validation: " + "; ".join(report["errors"]))
    notes = (job_dir / "INTEGRATION_NOTES.md").read_text(encoding="utf-8")
    if "Mission Scene Builder" not in notes:
        raise SystemExit("INTEGRATION_NOTES.md is incomplete")


def cmd_smoke_test() -> int:
    settings = load_settings()
    if settings.target_unity_repo_path.is_dir():
        scan_unity_repo(settings.target_unity_repo_path, settings)
    build_index(settings)
    agent = ForgeAgent(settings)
    result = agent.build(
        mission="mission_04_smoke_test",
        prompt="çamur geçidi co-op teslimat rotası",
        seed=42,
        job_id="smoke_test_001",
        with_blender=False,
        with_unity_check=False,
        mock=True,
    )
    job_dir = Path(result["job_dir"])
    _assert_export_package(job_dir)
    print(
        json.dumps(
            {
                "ok": True,
                "job_dir": str(job_dir),
                "files": sorted(path.name for path in job_dir.iterdir()),
            },
            indent=2,
            ensure_ascii=False,
        )
    )
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="CoopNakliye map forge")
    sub = parser.add_subparsers(dest="command", required=True)

    scan = sub.add_parser("scan-unity", help="Read-only scan of the Unity repo")
    scan.add_argument("--repo", required=False, help="Path to CoopNakliye")

    sub.add_parser("index", help="Rebuild the local RAG index")

    build = sub.add_parser("build", help="Generate a mission export package")
    build.add_argument("--mission", required=True)
    build.add_argument("--prompt", required=True)
    build.add_argument("--seed", type=int, default=42)
    build.add_argument("--job-id", default=None)
    build.add_argument("--with-blender", action="store_true")
    build.add_argument("--with-unity-check", action="store_true")
    build.add_argument("--mock", action="store_true", help="Skip Ollama and use deterministic planner")

    sub.add_parser("smoke-test", help="Dry-run production of exports/smoke_test_001")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command == "scan-unity":
        return cmd_scan_unity(args.repo)
    if args.command == "index":
        return cmd_index()
    if args.command == "build":
        return cmd_build(args)
    if args.command == "smoke-test":
        return cmd_smoke_test()
    parser.error("unknown command")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
