"""飞书多维表格（Bitable）连接器 — Sub-C1 / Sub-C3。

功能：
  - 读取 Bitable 字段定义
  - 分页读取所有记录
  - 直接返回 pandas DataFrame
  - 解析 Bitable URL（支持多种格式）
  - 权限 403 友好提示（不 raise）

环境变量：
  FEISHU_APP_ID / FEISHU_APP_SECRET — 同 feishu_pusher.py；未配置时走 mock 模式。
"""
from __future__ import annotations

import logging
import os
import re
from typing import Any, Dict, List, Optional, Tuple

logger = logging.getLogger(__name__)

_APP_ID = os.getenv("FEISHU_APP_ID", "")
_APP_SECRET = os.getenv("FEISHU_APP_SECRET", "")


def _mock_mode() -> bool:
    return not (_APP_ID and _APP_SECRET)


class FeishuConnector:
    """读取飞书多维表格（Bitable）数据。

    mock 模式（无凭据）：read_bitable_records 返回空列表，bitable_to_dataframe 返回空 DataFrame。
    真实模式（有凭据）：调用飞书开放平台 API，自动分页。
    """

    def __init__(self) -> None:
        self._token_cache: Optional[str] = None

    # ── 鉴权 ────────────────────────────────────────────────────────────────

    def _get_tenant_token(self) -> str:
        """获取 tenant_access_token，复用 feishu_pusher.py 同名逻辑。"""
        import requests
        resp = requests.post(
            "https://open.feishu.cn/open-apis/auth/v3/tenant_access_token/internal",
            json={"app_id": _APP_ID, "app_secret": _APP_SECRET},
            timeout=10,
        )
        data = resp.json()
        if data.get("code") != 0:
            raise RuntimeError(f"获取飞书 token 失败: {data.get('msg')}")
        return data["tenant_access_token"]

    def _headers(self) -> Dict[str, str]:
        token = self._get_tenant_token()
        return {
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
        }

    # ── 字段读取 ─────────────────────────────────────────────────────────────

    def read_bitable_fields(
        self,
        app_token: str,
        table_id: str,
    ) -> List[Dict[str, Any]]:
        """GET /bitable/v1/apps/{app_token}/tables/{table_id}/fields。

        返回字段列表，每项含 field_name, type。
        mock 模式返回空列表。
        """
        if _mock_mode():
            logger.info("[FeishuConnector] mock read_bitable_fields app=%s tbl=%s", app_token, table_id)
            return []

        import requests
        try:
            resp = requests.get(
                f"https://open.feishu.cn/open-apis/bitable/v1/apps/{app_token}/tables/{table_id}/fields",
                headers=self._headers(),
                timeout=15,
            ).json()
        except Exception as exc:
            logger.warning("[FeishuConnector] read_bitable_fields 请求失败: %s", exc)
            return []

        if resp.get("code") == 1254040:  # 403 类
            logger.warning("[FeishuConnector] 权限不足 app=%s tbl=%s", app_token, table_id)
            return [{"error": "权限不足，请将应用添加为「查看者」并在表格设置里开启应用权限"}]
        if resp.get("code") != 0:
            logger.warning("[FeishuConnector] read_bitable_fields 失败: %s", resp.get("msg"))
            return []

        items = (resp.get("data") or {}).get("items") or []
        return [
            {"field_name": it.get("field_name"), "type": it.get("type")}
            for it in items
        ]

    # ── 记录读取（自动分页） ──────────────────────────────────────────────────

    def read_bitable_records(
        self,
        app_token: str,
        table_id: str,
        page_size: int = 500,
        filter_formula: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        """分页读取所有记录，返回 dict 列表（每项为一条记录的完整结构）。

        自动翻页：page_token 循环直到 has_more=False。
        遇到 403 时返回含 error 信息的列表，不 raise。
        mock 模式返回空列表。
        """
        if _mock_mode():
            logger.info("[FeishuConnector] mock read_bitable_records app=%s tbl=%s", app_token, table_id)
            return []

        import requests
        url = f"https://open.feishu.cn/open-apis/bitable/v1/apps/{app_token}/tables/{table_id}/records"
        page_size = min(max(1, page_size), 500)

        all_records: List[Dict[str, Any]] = []
        page_token: Optional[str] = None

        while True:
            params: Dict[str, Any] = {"page_size": page_size}
            if page_token:
                params["page_token"] = page_token
            if filter_formula:
                params["filter"] = filter_formula

            try:
                resp = requests.get(
                    url,
                    headers=self._headers(),
                    params=params,
                    timeout=20,
                ).json()
            except Exception as exc:
                logger.warning("[FeishuConnector] read_bitable_records 请求失败: %s", exc)
                break

            code = resp.get("code")
            if code in (1254040, 403, 11232):
                logger.warning(
                    "[FeishuConnector] 权限不足 app=%s tbl=%s code=%s",
                    app_token, table_id, code,
                )
                return [{"error": "权限不足，请将应用添加为「查看者」并在表格设置里开启应用权限"}]
            if code != 0:
                logger.warning(
                    "[FeishuConnector] read_bitable_records 失败 code=%s msg=%s",
                    code, resp.get("msg"),
                )
                break

            data = resp.get("data") or {}
            items = data.get("items") or []
            all_records.extend(items)

            if not data.get("has_more"):
                break
            page_token = data.get("page_token")
            if not page_token:
                break

        return all_records

    # ── DataFrame ────────────────────────────────────────────────────────────

    def bitable_to_dataframe(
        self,
        app_token: str,
        table_id: str,
        filter_formula: Optional[str] = None,
    ) -> "pd.DataFrame":
        """直接返回 pandas DataFrame。

        每条记录的 fields 字段展开为列。
        mock 模式或无数据时返回空 DataFrame。
        """
        import pandas as pd

        if _mock_mode():
            logger.info("[FeishuConnector] mock bitable_to_dataframe")
            return pd.DataFrame()

        records = self.read_bitable_records(app_token, table_id, filter_formula=filter_formula)
        if not records:
            return pd.DataFrame()

        # 检查是否返回了权限错误
        if len(records) == 1 and "error" in records[0]:
            logger.warning("[FeishuConnector] bitable_to_dataframe 权限错误: %s", records[0]["error"])
            return pd.DataFrame()

        rows = [r.get("fields", r) for r in records]
        return pd.DataFrame(rows)

    # ── URL 解析 ─────────────────────────────────────────────────────────────

    def parse_bitable_url(self, url: str) -> Tuple[str, str]:
        """从飞书 Bitable 链接解析 (app_token, table_id)。

        支持以下 URL 格式：
          https://xxx.feishu.cn/base/BkAbcXXX?table=tblYYY
          https://xxx.feishu.cn/wiki/xxx?appToken=BkAbcXXX&table=tblYYY
          https://xxx.larksuite.com/base/BkAbcXXX?table=tblYYY

        若解析失败，raise ValueError。
        """
        # 先从 query 参数尝试提取
        app_token: Optional[str] = None
        table_id: Optional[str] = None

        # appToken 参数（wiki 格式）
        m = re.search(r"[?&]appToken=([A-Za-z0-9_-]+)", url)
        if m:
            app_token = m.group(1)

        # table 参数
        m = re.search(r"[?&]table=([A-Za-z0-9_-]+)", url)
        if m:
            table_id = m.group(1)

        # 从路径提取 app_token（/base/<token> 格式）
        if not app_token:
            m = re.search(r"/base/([A-Za-z0-9_-]+)", url)
            if m:
                app_token = m.group(1)

        if not app_token:
            raise ValueError(f"无法从 URL 解析 app_token: {url}")
        if not table_id:
            raise ValueError(f"无法从 URL 解析 table_id（缺少 ?table=tblXXX 参数）: {url}")

        return app_token, table_id
