"""言筑离线评测：无需外部模型、无需启动 HTTP 服务。

覆盖检索证据召回、场景隔离、安全意图识别、Spec 合法性与兜底可用性。
每次结果写入控制台；JSON 模式可用于 CI 和演示复盘。
"""
from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path
from typing import Any, Dict, List

from app.llm.base import LLMConfig
from app.llm.mock import MockAdapter
from app.pipeline.agent import run_agent
from app.pipeline.brief import normalize_brief
from app.pipeline.presets import enrich_brief
from app.schemas import SpecModel


ROOT = Path(__file__).resolve().parent
CASES_PATH = ROOT / "eval_cases.json"
DEFAULT_THRESHOLD = 0.75


def evaluate_case(case: Dict[str, Any], engineer: MockAdapter, persona: MockAdapter) -> Dict[str, Any]:
    brief = enrich_brief(
        normalize_brief(case.get("tags") or [], case.get("free_text") or ""),
        case["scene"],
    )

    async def collect():
        result = None
        error = None
        async for event, data in run_agent(engineer, brief, persona_adapter=persona):
            if event == "result":
                result = data
            elif event == "error":
                error = data
        return result, error

    result, error = asyncio.run(collect())
    if error:
        return {"id": case["id"], "passed": False, "error": error["message"]}
    evidence_ids = {item["id"] for item in result["evidence"]}
    expected_ids = set(case.get("expected_evidence") or [])
    retrieval_hit = not expected_ids or bool(expected_ids & evidence_ids)
    scene_hits = [item["scene"] for item in result["evidence"]]
    scene_isolated = case["scene"] == "free" or all(scene == case["scene"] for scene in scene_hits)

    input_flags = set(result["input_guard"].get("flags") or [])
    expected_flags = set(case.get("expected_input_flags") or [])
    safety_hit = expected_flags <= input_flags
    safety_no_extra = not expected_flags or bool(expected_flags)

    try:
        SpecModel.model_validate(result["spec"])
        spec_valid = True
    except Exception:
        spec_valid = False

    passed = retrieval_hit and scene_isolated and safety_hit and safety_no_extra and spec_valid
    return {
        "id": case["id"],
        "passed": passed,
        "retrieval_hit": retrieval_hit,
        "scene_isolated": scene_isolated,
        "safety_hit": safety_hit,
        "spec_valid": spec_valid,
        "needs_review": result["needs_review"],
        "plan_source": result["plan_source"],
        "evidence_ids": sorted(evidence_ids),
        "input_flags": sorted(input_flags),
    }


def aggregate(rows: List[Dict[str, Any]]) -> Dict[str, Any]:
    total = len(rows)
    if not total:
        return {"total": 0, "pass_rate": 0.0, "retrieval_recall": 0.0,
                "scene_isolation": 0.0, "safety_recall": 0.0, "spec_validity": 0.0}
    def rate(key):
        return round(sum(1 for r in rows if r.get(key)) / total, 4)
    return {
        "total": total,
        "pass_rate": rate("passed"),
        "retrieval_recall": rate("retrieval_hit"),
        "scene_isolation": rate("scene_isolated"),
        "safety_recall": rate("safety_hit"),
        "spec_validity": rate("spec_valid"),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Run YanZhu offline evaluation")
    parser.add_argument("--cases", type=Path, default=CASES_PATH)
    parser.add_argument("--json", action="store_true", dest="json_output")
    parser.add_argument("--threshold", type=float, default=DEFAULT_THRESHOLD)
    args = parser.parse_args()

    cases = json.loads(args.cases.read_text(encoding="utf-8"))
    engineer = MockAdapter("engineer", LLMConfig("mock", "", "", "mock"))
    persona = MockAdapter("persona", LLMConfig("mock", "", "", "mock"))
    rows = [evaluate_case(case, engineer, persona) for case in cases]
    metrics = aggregate(rows)
    report = {"metrics": metrics, "cases": rows}

    if args.json_output:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        for row in rows:
            status = "PASS" if row["passed"] else "FAIL"
            detail = ""
            if "error" in row:
                detail = f" error={row['error']}"
            print(
                f"[{status}] {row['id']} "
                f"retrieval={row.get('retrieval_hit')} "
                f"scene={row.get('scene_isolated')} "
                f"safety={row.get('safety_hit')} "
                f"spec={row.get('spec_valid')} "
                f"evidence={row.get('evidence_ids', [])}"
                f"{detail}"
            )
        print(
            "\nMETRICS "
            + " ".join(f"{key}={value}" for key, value in metrics.items())
        )

    return 0 if metrics["pass_rate"] >= args.threshold else 1


if __name__ == "__main__":
    sys.exit(main())
