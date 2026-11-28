"""现场资料证据保全接口。

固定路径必须先于通用资源路由 /api/{module} 注册，否则会被动态模块名抢先匹配。
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from app.evidence import evidence_store
from app.schemas import ActionResult
from app.services.check_result import CheckResultService

router = APIRouter(prefix="/api/evidence", tags=["证据保全"])


class SiteEvidencePayload(BaseModel):
    values: dict[str, Any] = Field(default_factory=dict)
    remark: str | None = None


@router.get("", response_model=list[dict])
def list_evidence() -> list[dict[str, Any]]:
    """列出全部证据回执，供巡检记录审核时逐条核验。"""
    return evidence_store.list_evidence()


@router.get("/submission/{submission_no}", response_model=dict)
def get_evidence_by_submission_no(submission_no: str) -> dict[str, Any]:
    """按任务提交编号找回原证据（后端重启后同样可查）。"""
    record = evidence_store.get_by_submission_no(submission_no)
    if record is None:
        raise HTTPException(status_code=404, detail=f"任务提交编号 {submission_no} 没有对应保全证据")
    return record


@router.post("/check-result/submit", response_model=ActionResult)
def submit_check_result_evidence(payload: SiteEvidencePayload) -> ActionResult:
    """班组提交/补发巡检现场资料，幂等保全并回写巡检记录。"""
    result = CheckResultService().submit_site_evidence(payload.values)
    return ActionResult(
        ok=bool(result["ok"]),
        message=result["message"],
        entry=result["entry"],
    )
