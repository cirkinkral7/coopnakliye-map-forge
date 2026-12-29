"""Ollama tool-calling orchestrator with structured intent, deterministic layout, and self-healing."""

from __future__ import annotations

import json
from typing import Any

from orchestrator.ollama_client import OllamaClient
from orchestrator.planner import plan_mission, repair_mission
from tools.blender_bridge import build_blockout
from tools.catalog_scanner import scan_unity_repo
from tools.exporter import export_job
from tools.geometry_tools import (
    check_truck_clearance,
    check_winch_reach,
    place_obstacles_along_spline,
    propose_waypoints,
)
from tools.rag_search import search_assets, search_contracts
from tools.settings import ForgeSettings, load_settings
from tools.unity_validator import run_unity_batch_check, validate_mission
from rag.indexer import build_index

SYSTEM_PROMPT = (
    "You are a CoopNakliye mission planner. "
    "Never invent coordinates, asset IDs, or prefab names. "
    "Use tools. Return compact JSON only."
)

INTENT_SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "required": ["title", "theme"],
    "properties": {
        "title": {"type": "string"},
        "theme": {"type": "string", "enum": ["mud", "canyon", "ridge"]},
        "notes": {"type": "string"},
    },
}

TOOL_SPECS: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "search_assets",
            "description": "Search allowlisted assets",
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string"},
                    "category": {"type": "string"},
                },
                "required": ["query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "search_contracts",
            "description": "Search terrain, winch, truck, Netcode contracts",
            "parameters": {
                "type": "object",
                "properties": {"topic": {"type": "string"}},
                "required": ["topic"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "propose_waypoints",
            "description": "Deterministic waypoint proposal",
            "parameters": {
                "type": "object",
                "properties": {
                    "start": {"type": "array", "items": {"type": "number"}},
                    "end": {"type": "array", "items": {"type": "number"}},
                    "max_grade_pct": {"type": "number"},
                    "roughness": {"type": "number"},
                },
                "required": ["start", "end", "max_grade_pct", "roughness"],
            },
        },
    },
]


class ForgeAgent:
    def __init__(self, settings: ForgeSettings | None = None) -> None:
        self.settings = settings or load_settings()
        self.client = OllamaClient(self.settings)

    def ensure_catalog(self) -> None:
        if not self.settings.allowlist_path.is_file() or not self.settings.contracts_path.is_file():
            if self.settings.target_unity_repo_path.is_dir():
                scan_unity_repo(self.settings.target_unity_repo_path, self.settings)

    def ensure_index(self) -> None:
        docs = self.settings.rag_index_dir / "documents.json"
        if not docs.is_file():
            build_index(self.settings)

    def _dispatch_tool(self, name: str, arguments: dict[str, Any], seed: int) -> Any:
        if name == "search_assets":
            return search_assets(arguments.get("query", ""), arguments.get("category"), self.settings)
        if name == "search_contracts":
            return search_contracts(arguments.get("topic", ""), self.settings)
        if name == "propose_waypoints":
            return propose_waypoints(
                start=arguments["start"],
                end=arguments["end"],
                max_grade_pct=float(arguments["max_grade_pct"]),
                roughness=float(arguments["roughness"]),
                seed=seed,
            )
        if name == "place_obstacles_along_spline":
            return place_obstacles_along_spline(
                spline_id=arguments.get("spline_id", "main_route"),
                density=float(arguments.get("density", 0.3)),
                clearance_m=float(arguments.get("clearance_m", 1.5)),
                spline_points=arguments.get("spline_points"),
                seed=seed,
            )
        if name == "check_truck_clearance":
            return check_truck_clearance(arguments.get("route_points") or [], arguments.get("obstacles"))
        if name == "check_winch_reach":
            return check_winch_reach(arguments.get("route_points") or [], arguments.get("anchors") or [])
        raise ValueError(f"Unknown tool: {name}")

    def _ollama_intent(self, prompt: str, seed: int, errors: list[str] | None = None) -> dict[str, Any] | None:
        if not self.client.is_available():
            return None
        user = prompt if not errors else "Validator errors only:\n- " + "\n- ".join(errors)
        messages: list[dict[str, Any]] = [
            {"role": "system", "content": SYSTEM_PROMPT},
            {
                "role": "user",
                "content": (
                    "Choose a mission theme and title for this request. "
                    "Do not output coordinates.\n"
                    f"Request: {user}"
                ),
            },
        ]
        try:
            first = self.client.chat(messages, tools=TOOL_SPECS, seed=seed)
            message = first.get("message") or {}
            tool_calls = message.get("tool_calls") or []
            if tool_calls:
                messages.append(message)
                for call in tool_calls:
                    function = call.get("function") or {}
                    name = function.get("name", "")
                    raw_args = function.get("arguments") or {}
                    arguments = json.loads(raw_args) if isinstance(raw_args, str) else dict(raw_args)
                    result = self._dispatch_tool(name, arguments, seed)
                    messages.append(
                        {
                            "role": "tool",
                            "content": json.dumps(result, ensure_ascii=False)[:4000],
                        }
                    )
            structured = self.client.chat(messages, format_schema=INTENT_SCHEMA, seed=seed)
            intent = self.client.parse_json_content(structured)
            if intent.get("theme") not in {"mud", "canyon", "ridge"}:
                intent["theme"] = "mud"
            return intent
        except Exception:
            return None

    def build(
        self,
        mission: str,
        prompt: str,
        seed: int,
        job_id: str | None = None,
        with_blender: bool = False,
        with_unity_check: bool = False,
        mock: bool = False,
    ) -> dict[str, Any]:
        self.ensure_catalog()
        self.ensure_index()
        resolved_job = job_id or f"{mission}_{seed}"
        retries: list[dict[str, Any]] = []
        intent = None if mock else self._ollama_intent(prompt, seed)
        payload = plan_mission(mission, prompt, seed, self.settings, intent=intent)
        report = validate_mission(payload, self.settings)
        attempt = 0
        while not report["ok"] and attempt < self.settings.max_retries:
            attempt += 1
            errors = list(report["errors"])
            if not mock:
                intent = self._ollama_intent(prompt, seed + attempt, errors=errors) or intent
            payload = repair_mission(payload, errors, seed + attempt)
            if intent:
                payload["title"] = str(intent.get("title") or payload["title"])
            report = validate_mission(payload, self.settings)
            retries.append({"attempt": attempt, "errors_in": errors, "ok": report["ok"]})

        blender_result: dict[str, Any] | None = None
        assets_dir = self.settings.export_dir / resolved_job / "assets"
        if with_blender:
            blender_result = build_blockout(payload, assets_dir, self.settings, force_dry_run=False)
        else:
            blender_result = build_blockout(payload, assets_dir, self.settings, force_dry_run=True)

        unity_result = None
        if with_unity_check:
            unity_result = run_unity_batch_check(
                self.settings,
                log_path=self.settings.export_dir / resolved_job / "unity_batch.log",
            )

        validation_report = {
            "ok": report["ok"],
            "job_id": resolved_job,
            "mission_id": payload["mission_id"],
            "seed": seed,
            "prompt": prompt,
            "ollama_model": None if mock or not self.client.is_available() else self.client.active_model,
            "mock": mock or not self.client.is_available(),
            "retries": retries,
            "retry_count": len(retries),
            "errors": report["errors"],
            "warnings": report["warnings"],
            "allowlist_ok": report["allowlist_ok"],
            "used_assets": report["used_assets"],
            "checks": report["checks"],
            "blender": blender_result,
            "unity_batch": unity_result,
        }
        job_dir = export_job(
            resolved_job,
            payload,
            validation_report,
            self.settings,
            blender_result=blender_result,
        )
        return {
            "job_dir": str(job_dir),
            "ok": report["ok"],
            "mission_id": payload["mission_id"],
            "validation_report": validation_report,
        }
