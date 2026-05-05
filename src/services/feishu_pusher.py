"""
飞书推送服务。

当前为 mock 实现：接口与真实版本完全一致，但不调用飞书 API，
仅返回伪造的成功响应。配置好 FEISHU_APP_ID / FEISHU_APP_SECRET
后，将 _mock_mode() 替换为真实 HTTP 调用即可。

对外接口：
  FeishuPusher.push_file(file_path, chat_id)
      → 上传文件到飞书群消息
  FeishuPusher.push_bitable(table_name, records, app_token)
      → 写入多维表格（Bitable）
  FeishuPusher.push_card(chat_id, card_content)
      → 发送飞书交互卡片（Sub-B1）
  FeishuPusher.push_chart_as_image(chat_id, html_path)
      → 把 Plotly HTML 图表转 PNG 推送到飞书群（Sub-B2）
"""
from __future__ import annotations

import json as _json
import logging
import os
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional

try:
    import plotly.io as _pio  # type: ignore
    _KALEIDO_OK = True
except ImportError:
    _pio = None  # type: ignore
    _KALEIDO_OK = False

logger = logging.getLogger(__name__)

_APP_ID = os.getenv("FEISHU_APP_ID", "")
_APP_SECRET = os.getenv("FEISHU_APP_SECRET", "")


def _mock_mode() -> bool:
    return not (_APP_ID and _APP_SECRET)


class FeishuPusher:
    """
    飞书推送器。

    mock 模式（无凭据）：所有推送返回 {"success": True, "mock": True, ...}。
    真实模式（有凭据）：调用飞书开放平台 API。
    """

    def push_file(
        self,
        file_path: str,
        chat_id: str,
        message: str = "",
    ) -> Dict[str, Any]:
        """
        上传文件到飞书群。

        返回：
          {"success": True/False, "message_id": "...", "mock": True/False}
        """
        if _mock_mode():
            logger.info("[FeishuPusher] mock push_file: %s → chat=%s", file_path, chat_id)
            return {
                "success": True,
                "mock": True,
                "message_id": f"mock_msg_{uuid.uuid4().hex[:8]}",
                "file": Path(file_path).name,
                "chat_id": chat_id,
            }

        return self._real_push_file(file_path, chat_id, message)

    def push_text(
        self,
        chat_id: str,
        text: str,
    ) -> Dict[str, Any]:
        """
        发送纯文本消息到飞书群/单聊。

        周期 5 — 飞书 Bot 接收侧的回复通道。
        飞书 text 消息有 30000 字符上限；本方法不做截断，由调用方按需降级到 push_file。

        返回：
          {"success": True/False, "message_id": "...", "mock": True/False}
        """
        if _mock_mode():
            logger.info(
                "[FeishuPusher] mock push_text: chat=%s len=%d",
                chat_id, len(text or ""),
            )
            return {
                "success": True,
                "mock": True,
                "message_id": f"mock_msg_{uuid.uuid4().hex[:8]}",
                "chat_id": chat_id,
                "text_length": len(text or ""),
            }
        return self._real_push_text(chat_id, text)

    def push_bitable(
        self,
        table_name: str,
        records: List[Dict[str, Any]],
        app_token: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        写入飞书多维表格（Bitable）。

        返回：
          {"success": True/False, "app_token": "...", "table_id": "...",
           "rows_written": N, "mock": True/False}
        """
        if _mock_mode():
            logger.info(
                "[FeishuPusher] mock push_bitable: table=%s records=%d",
                table_name, len(records),
            )
            return {
                "success": True,
                "mock": True,
                "app_token": app_token or f"mock_app_{uuid.uuid4().hex[:8]}",
                "table_id": f"mock_tbl_{uuid.uuid4().hex[:8]}",
                "table_name": table_name,
                "rows_written": len(records),
            }

        return self._real_push_bitable(table_name, records, app_token)

    def push_card(
        self,
        chat_id: str,
        card_content: Dict[str, Any],
    ) -> Dict[str, Any]:
        """发送飞书交互卡片（interactive 消息类型）。Sub-B1。

        返回：
          {"success": True/False, "message_id": "...", "mock": True/False}
        """
        if _mock_mode():
            logger.info(
                "[FeishuPusher] mock push_card: chat=%s",
                chat_id,
            )
            return {
                "success": True,
                "mock": True,
                "message_id": f"mock_msg_{uuid.uuid4().hex[:8]}",
                "chat_id": chat_id,
            }
        return self._real_push_card(chat_id, card_content)

    def push_chart_as_image(
        self,
        chat_id: str,
        html_path: str,
    ) -> Dict[str, Any]:
        """把 Plotly HTML 图表转 PNG 推送到飞书群。Sub-B2。

        依赖 plotly + kaleido；未安装时返回 {"success": False, "error": "..."} 不中断主流程。
        成功则调 push_file(png_path, chat_id) 推图片。
        """
        if not _KALEIDO_OK:
            logger.warning("[FeishuPusher] push_chart_as_image: plotly/kaleido 未安装")
            return {"success": False, "error": "plotly/kaleido 未安装"}

        html_path_obj = Path(html_path)
        if not html_path_obj.exists():
            return {"success": False, "error": f"HTML 文件不存在: {html_path}"}

        png_path = html_path_obj.with_suffix(".png")
        try:
            # 从 HTML 文件内容中提取 Plotly JSON 数据
            html_text = html_path_obj.read_text(encoding="utf-8", errors="replace")
            # Plotly 生成的 HTML 含有 Plotly.newPlot(..., <json_data>, ...)
            import re as _re
            m = _re.search(
                r'Plotly\.newPlot\([^,]+,\s*(\[.*?\]|\{.*?\}),\s*(\{.*?\})',
                html_text,
                _re.DOTALL,
            )
            if m:
                import json as _j
                try:
                    data_json = _j.loads(m.group(1))
                    layout_json = _j.loads(m.group(2))
                    fig = _pio.from_json(
                        _j.dumps({"data": data_json, "layout": layout_json})
                    )
                    _pio.write_image(fig, str(png_path), format="png", width=1200, height=700)
                except Exception as inner_exc:
                    logger.warning(
                        "[FeishuPusher] push_chart_as_image JSON 解析失败，降级到全图截图: %s",
                        inner_exc,
                    )
                    return {"success": False, "error": f"图表数据解析失败: {inner_exc}"}
            else:
                logger.warning(
                    "[FeishuPusher] push_chart_as_image 未找到 Plotly 数据，跳过: %s",
                    html_path,
                )
                return {"success": False, "error": "未在 HTML 中找到 Plotly 数据"}
        except Exception as exc:
            logger.warning("[FeishuPusher] push_chart_as_image 转换失败: %s", exc)
            return {"success": False, "error": str(exc)}

        # 推送 PNG
        return self.push_file(str(png_path), chat_id)

    # ── 真实实现占位（凭据到位后替换） ──────────────────────────────────────

    def _get_tenant_token(self) -> str:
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

    def _real_push_text(
        self,
        chat_id: str,
        text: str,
    ) -> Dict[str, Any]:
        import json as _json
        import requests
        token = self._get_tenant_token()
        send_resp = requests.post(
            "https://open.feishu.cn/open-apis/im/v1/messages",
            headers={"Authorization": f"Bearer {token}"},
            params={"receive_id_type": "chat_id"},
            json={
                "receive_id": chat_id,
                "msg_type": "text",
                # 飞书 text 内容须为 JSON 字符串：{"text": "..."}
                "content": _json.dumps({"text": text or ""}, ensure_ascii=False),
            },
            timeout=15,
        ).json()
        if send_resp.get("code") != 0:
            return {"success": False, "error": send_resp.get("msg")}
        return {
            "success": True,
            "mock": False,
            "message_id": send_resp["data"]["message_id"],
        }

    def _real_push_file(
        self,
        file_path: str,
        chat_id: str,
        message: str,
    ) -> Dict[str, Any]:
        import requests
        token = self._get_tenant_token()
        path = Path(file_path)
        with open(file_path, "rb") as f:
            upload_resp = requests.post(
                "https://open.feishu.cn/open-apis/im/v1/files",
                headers={"Authorization": f"Bearer {token}"},
                data={"file_type": "xlsx", "file_name": path.name},
                files={"file": f},
                timeout=30,
            ).json()
        if upload_resp.get("code") != 0:
            return {"success": False, "error": upload_resp.get("msg")}
        file_key = upload_resp["data"]["file_key"]

        send_resp = requests.post(
            "https://open.feishu.cn/open-apis/im/v1/messages",
            headers={"Authorization": f"Bearer {token}"},
            params={"receive_id_type": "chat_id"},
            json={
                "receive_id": chat_id,
                "msg_type": "file",
                "content": f'{{"file_key": "{file_key}"}}',
            },
            timeout=15,
        ).json()
        if send_resp.get("code") != 0:
            return {"success": False, "error": send_resp.get("msg")}
        return {"success": True, "mock": False, "message_id": send_resp["data"]["message_id"]}

    def _real_push_bitable(
        self,
        table_name: str,
        records: List[Dict[str, Any]],
        app_token: Optional[str],
    ) -> Dict[str, Any]:
        import requests
        token = self._get_tenant_token()
        headers = {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}

        if not app_token:
            create_resp = requests.post(
                "https://open.feishu.cn/open-apis/bitable/v1/apps",
                headers=headers,
                json={"name": table_name},
                timeout=15,
            ).json()
            if create_resp.get("code") != 0:
                return {"success": False, "error": create_resp.get("msg")}
            app_token = create_resp["data"]["app"]["app_token"]

        tbl_resp = requests.post(
            f"https://open.feishu.cn/open-apis/bitable/v1/apps/{app_token}/tables",
            headers=headers,
            json={"table": {"name": table_name}},
            timeout=15,
        ).json()
        if tbl_resp.get("code") != 0:
            return {"success": False, "error": tbl_resp.get("msg")}
        table_id = tbl_resp["data"]["table_id"]

        batch_size = 500
        written = 0
        for i in range(0, len(records), batch_size):
            batch = records[i : i + batch_size]
            rows_resp = requests.post(
                f"https://open.feishu.cn/open-apis/bitable/v1/apps/{app_token}/tables/{table_id}/records/batch_create",
                headers=headers,
                json={"records": [{"fields": r} for r in batch]},
                timeout=30,
            ).json()
            if rows_resp.get("code") != 0:
                return {"success": False, "error": rows_resp.get("msg"), "rows_written": written}
            written += len(batch)

        return {
            "success": True,
            "mock": False,
            "app_token": app_token,
            "table_id": table_id,
            "table_name": table_name,
            "rows_written": written,
        }

    def _real_push_card(
        self,
        chat_id: str,
        card_content: Dict[str, Any],
    ) -> Dict[str, Any]:
        """发送飞书交互卡片（interactive 消息类型）真实实现。"""
        import requests
        token = self._get_tenant_token()
        send_resp = requests.post(
            "https://open.feishu.cn/open-apis/im/v1/messages",
            headers={"Authorization": f"Bearer {token}"},
            params={"receive_id_type": "chat_id"},
            json={
                "receive_id": chat_id,
                "msg_type": "interactive",
                "content": _json.dumps(card_content, ensure_ascii=False),
            },
            timeout=15,
        ).json()
        if send_resp.get("code") != 0:
            return {"success": False, "error": send_resp.get("msg"), "mock": False}
        return {
            "success": True,
            "mock": False,
            "message_id": send_resp.get("data", {}).get("message_id", ""),
        }
