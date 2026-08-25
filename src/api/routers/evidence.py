"""
Evidence Pack 只读 API。

GET /api/sessions/{session_id}/evidence-packs  — 列出某会话的所有凭证包
GET /api/evidence-packs/{pack_id}              — 查看某条凭证包详情
GET /api/admin/events                          — 管理员查询埋点事件（支持 CSV 导出）
"""

from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import StreamingResponse

from src.api.dependencies import get_current_user
from src.api.deps import get_opsmind_core
from src.main_workflow import OpsMindCore
from src.services.evidence_pack import EvidencePack

router = APIRouter()


@router.get("/sessions/{session_id}/evidence-packs")
def list_evidence_packs(
    session_id: str,
    current_user=Depends(get_current_user),
    core: OpsMindCore = Depends(get_opsmind_core),
):
    user_id = current_user["id"]
    if core.context_manager.db.get_session(session_id, user_id=user_id) is None:
        raise HTTPException(status_code=404, detail="会话不存在")
    packs = EvidencePack.get_by_session(
        session_id,
        user_id=user_id,
        database=core.context_manager.db,
    )
    return {"session_id": session_id, "packs": packs, "total": len(packs)}


@router.get("/evidence-packs/{pack_id}")
def get_evidence_pack(
    pack_id: str,
    current_user=Depends(get_current_user),
    core: OpsMindCore = Depends(get_opsmind_core),
):
    pack = EvidencePack.get_by_id(
        pack_id,
        user_id=current_user["id"],
        database=core.context_manager.db,
    )
    if pack is None:
        raise HTTPException(status_code=404, detail="Evidence Pack 不存在")
    return pack


@router.get("/admin/events")
def list_events(
    event_type: Optional[str] = Query(None),
    start: Optional[str] = Query(None),
    end: Optional[str] = Query(None),
    format: Optional[str] = Query(None, description="传 csv 时返回 CSV 文件"),
    current_user=Depends(get_current_user),
    core: OpsMindCore = Depends(get_opsmind_core),
):
    if not current_user.get("is_admin"):
        raise HTTPException(status_code=403, detail="仅管理员可访问")
    events = EvidencePack.list_events(
        event_type=event_type,
        start=start,
        end=end,
        database=core.context_manager.db,
    )

    if format == "csv":
        import csv, io
        buf = io.StringIO()
        if events:
            writer = csv.DictWriter(buf, fieldnames=list(events[0].keys()))
            writer.writeheader()
            writer.writerows(events)
        return StreamingResponse(
            iter([buf.getvalue()]),
            media_type="text/csv",
            headers={"Content-Disposition": "attachment; filename=events.csv"},
        )

    return {"events": events, "total": len(events)}
