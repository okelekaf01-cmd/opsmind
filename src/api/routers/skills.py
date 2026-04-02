"""
Skills 路由
GET  /api/skills          返回所有 Skill 定义（供前端渲染 SkillPicker）
POST /api/skills/render   渲染 prompt（传入 skill_name + args，返回最终 prompt 字符串）
"""
from fastapi import APIRouter
from pydantic import BaseModel
from typing import Dict

from src.skills.registry import SKILLS, render_prompt

router = APIRouter()


@router.get("/skills")
def list_skills():
    """返回所有 Skill 定义列表。"""
    return {"skills": SKILLS}


class RenderRequest(BaseModel):
    skill_name: str
    args: Dict[str, str] = {}


@router.post("/skills/render")
def render_skill_prompt(body: RenderRequest):
    """将用户填入的参数渲染为最终 prompt 字符串。"""
    try:
        prompt = render_prompt(body.skill_name, dict(body.args))
        return {"prompt": prompt}
    except ValueError as e:
        from fastapi import HTTPException
        raise HTTPException(status_code=404, detail=str(e))
