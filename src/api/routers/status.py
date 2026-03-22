"""
系统状态路由
GET /api/status  ← 返回当前会话状态、意图、消息数等
"""
from fastapi import APIRouter, Depends

from src.api.deps import get_opsmind_core
from src.api.schemas import StatusResponse
from src.main_workflow import OpsMindCore

router = APIRouter()


@router.get("/status", response_model=StatusResponse)
def get_status(core: OpsMindCore = Depends(get_opsmind_core)):
    """
    获取系统当前状态。

    供前端顶部状态卡片轮询使用（B 负责的 StatusCard 组件）。
    返回字段：state / intent / has_file / file_path /
              session_id / session_title / message_count / timestamp
    """
    raw = core.get_status()
    return StatusResponse(**raw)
