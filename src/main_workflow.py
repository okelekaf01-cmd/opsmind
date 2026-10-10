"""
OpsMind 中枢大脑 - 工作流集成
将意图识别、知识库、数据分析、数据库连接、会话与鉴权能力
整合为一个完整的工作流程
"""

import os
import sys
import logging
import inspect
from typing import Dict, Optional, Any, Tuple, List, TYPE_CHECKING
from enum import Enum
from datetime import datetime
from pathlib import Path
from dotenv import load_dotenv

project_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if project_root not in sys.path:
    sys.path.insert(0, project_root)

from src.router import get_intent, route_query, classify_query, IntentResult, Domain, LogicPattern
from src.services.context_manager import ContextManager, SessionContext, get_context_manager
from src.agent import OpsMindAgent
from src.utils.auth import (
    create_access_token,
    hash_password,
    normalize_email,
    validate_password_strength,
    verify_password,
)
from src.utils.email_sender import send_verification_code
from src.utils.chat_assets import (
    build_response_blocks_from_markdown,
    build_chart_items,
    normalize_response_blocks,
    build_table_items,
    build_tool_items,
    resolve_charts_dir,
)
from src.utils.artifact_naming import ArtifactNamer

if TYPE_CHECKING:
    from src.services import ChromaKBEngine, DataAnalysisEngine, ChatAssistantEngine

load_dotenv()

logger = logging.getLogger(__name__)
logging.basicConfig(
    level=os.getenv("LOG_LEVEL", "INFO"),
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)

KB_DOCS_DIR = Path("./data/kb_docs")
DEFAULT_WORKBENCH_SETTINGS = {
    "theme": "dark",
    "default_home": "chat",
    "default_report_format": "md",
    "context_auto_compress_enabled": True,
    "context_auto_compress_threshold": 24,
    "context_summary_refresh_interval": 8,
    "recent_messages_with_summary": 8,
}
DEFAULT_ADMIN_SETTINGS = {
    "charts_path": "./data/exports/charts",
    "report_default_format": "md",
    "context_auto_compress_enabled": True,
    "context_auto_compress_threshold": 24,
    "context_summary_refresh_interval": 8,
    "recent_messages_with_summary": 8,
}


class IntentType(str, Enum):
    """意图类型枚举（一级路由）"""
    CHAT = "CHAT"
    RAG  = "RAG"
    DATA = "DATA"
    MIXED = "MIXED"
    SCHEMA = "SCHEMA"  # PRD 4.29 阶段 A：数据空间元信息查询（哪些表/字段/能否 join）


class WorkflowState(str, Enum):
    """工作流状态枚举"""
    IDLE = "idle"
    PROCESSING = "processing"
    WAITING_FILE = "waiting_file"
    SUCCESS = "success"
    ERROR = "error"


class OpsMindCore:
    """
    OpsMind 中枢大脑
    
    核心职责：
    1. 接收用户输入
    2. 识别用户意图
    3. 路由到相应的处理引擎
    4. 管理会话状态和上下文
    5. 返回最终结果
    """
    
    def __init__(self,
                 charts_path: str = "./data/exports/charts",
                 timeout: int = 30,
                 db_path: str = "./data/opsmind.db",
                 *,
                 initialize_application: bool = True,
                 context_manager: Optional[ContextManager] = None,
                 artifact_namer: Optional[ArtifactNamer] = None):
        """
        初始化 OpsMind 中枢大脑
        
        Args:
            charts_path: 图表保存路径
            timeout: 请求超时时间（秒）
            db_path: 数据库路径
        """
        self.charts_path = charts_path
        self.timeout = timeout

        self.context_manager = context_manager or ContextManager(
            db_path=db_path,
            initialize_default_session=initialize_application,
        )
        self.artifact_namer = artifact_namer or ArtifactNamer()
        self.chat_engine: Optional["ChatAssistantEngine"] = None
        self.kb_engine: Optional["ChromaKBEngine"] = None
        self.data_engine: Optional["DataAnalysisEngine"] = None
        self.agent: Optional[OpsMindAgent] = None

        self.current_state = WorkflowState.IDLE
        self.current_intent: Optional[IntentType] = None
        self._last_intent_result: Optional[IntentResult] = None  # 最近一次三维分类结果（保留备用）
        self._email_codes: Dict[str, tuple] = {}  # email -> (code, expire_timestamp)
        if initialize_application:
            self._ensure_default_admin_user()
            self._load_persisted_admin_settings()
            self._warm_system_docs_kb()

        logger.info("OpsMind 中枢大脑初始化完成（会话管理已就绪，运行时引擎按需加载）")

    def _warm_system_docs_kb(self) -> None:
        """后台预热产品操作手册 KB，避免首次查询时阻塞请求。"""
        import threading
        def _run():
            try:
                from src.services.system_docs_kb import get_system_docs_kb
                get_system_docs_kb().ensure_indexed()
            except Exception as exc:
                logger.warning("产品手册 KB 预热失败（不影响功能）: %s", exc)
        threading.Thread(target=_run, daemon=True).start()

    def _ensure_default_admin_user(self) -> None:
        if self.context_manager.db.count_users() > 0:
            return

        admin_email = normalize_email(os.getenv("ADMIN_EMAIL") or "admin@opsmind.local")
        admin_password = os.getenv("ADMIN_PASSWORD")
        app_env = (os.getenv("APP_ENV") or "development").strip().lower()
        if not admin_password and app_env in {"production", "prod"}:
            raise RuntimeError("生产环境未配置 ADMIN_PASSWORD，无法初始化默认管理员")
        if not admin_password:
            admin_password = "admin123456"
            logger.warning(
                "未检测到 ADMIN_PASSWORD，开发环境将使用默认管理员密码 admin123456，请尽快在 .env 中覆盖。"
            )

        validate_password_strength(admin_password)
        self.context_manager.db.ensure_default_admin(
            email=admin_email,
            password_hash=hash_password(admin_password),
            display_name="管理员",
        )
        logger.info("已初始化默认管理员账号: %s", admin_email)

    def _sanitize_user(self, user: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
        if not user:
            return None
        return {
            "id": user["id"],
            "email": user["email"],
            "display_name": user["display_name"],
            "is_active": bool(user["is_active"]),
            "is_admin": bool(user["is_admin"]),
            "auth_provider": user.get("auth_provider", "local"),
            "created_at": user["created_at"],
            "last_login_at": user.get("last_login_at"),
        }

    def _normalize_display_name(
        self,
        display_name: Optional[str],
        *,
        fallback_email: Optional[str] = None,
    ) -> str:
        normalized = str(display_name or "").strip()
        if not normalized and fallback_email:
            normalized = fallback_email.split("@")[0]
        if not normalized:
            raise ValueError("显示名不能为空")
        if len(normalized) > 80:
            raise ValueError("显示名不能超过 80 个字符")
        return normalized

    def _issue_auth_payload(self, user: Dict[str, Any]) -> Dict[str, Any]:
        self.context_manager.db.mark_user_login(user["id"])
        refreshed = self.context_manager.db.get_user(user["id"]) or user
        return {
            "access_token": create_access_token(user["id"]),
            "token_type": "bearer",
            "user": self._sanitize_user(refreshed),
        }

    def _load_persisted_admin_settings(self) -> None:
        settings = self.get_admin_settings()
        charts_path = str(settings.get("charts_path") or self.charts_path)
        self.set_charts_path(charts_path)

    def get_workbench_settings(self, user_id: str) -> Dict[str, Any]:
        settings = dict(DEFAULT_WORKBENCH_SETTINGS)
        user_preferences = self.context_manager.db.get_user_preferences(user_id)
        settings.update(user_preferences)
        admin_defaults = self.get_admin_settings()
        for key in (
            "context_auto_compress_enabled",
            "context_auto_compress_threshold",
            "context_summary_refresh_interval",
            "recent_messages_with_summary",
        ):
            settings[key] = settings.get(key, admin_defaults.get(key))
            if key in admin_defaults and key not in user_preferences:
                settings[key] = admin_defaults[key]
        return settings

    def update_workbench_settings(self, user_id: str, updates: Dict[str, Any]) -> Dict[str, Any]:
        payload = {
            key: value
            for key, value in dict(updates or {}).items()
            if key in DEFAULT_WORKBENCH_SETTINGS and value is not None
        }
        if payload:
            self.context_manager.db.update_user_preferences(user_id, payload)
        return self.get_workbench_settings(user_id)

    def get_admin_settings(self) -> Dict[str, Any]:
        settings = dict(DEFAULT_ADMIN_SETTINGS)
        settings.update(self.context_manager.db.get_app_settings())
        return settings

    def update_admin_settings(self, user_id: str, updates: Dict[str, Any]) -> Dict[str, Any]:
        payload = {
            key: value
            for key, value in dict(updates or {}).items()
            if key in DEFAULT_ADMIN_SETTINGS and value is not None
        }
        if payload:
            self.context_manager.db.upsert_app_settings(payload, updated_by=user_id)
            if "charts_path" in payload:
                self.set_charts_path(str(payload["charts_path"]))
        return self.get_admin_settings()

    def get_user(self, user_id: str) -> Optional[Dict[str, Any]]:
        return self.context_manager.db.get_user(user_id)

    def get_user_info(self, user_id: str) -> Optional[Dict[str, Any]]:
        return self._sanitize_user(self.get_user(user_id))

    def _require_user_record(self, user_id: str) -> Dict[str, Any]:
        user = self.get_user(user_id)
        if user is None:
            raise ValueError("用户不存在")
        return user

    def list_users(self, admin_user_id: str) -> List[Dict[str, Any]]:
        admin_user = self._require_user_record(admin_user_id)
        if not bool(admin_user.get("is_admin")):
            raise PermissionError("当前操作需要管理员权限")
        return [
            self._sanitize_user(user)
            for user in self.context_manager.db.list_users()
        ]

    def admin_update_user(
        self,
        admin_user_id: str,
        target_user_id: str,
        *,
        display_name: Optional[str] = None,
        is_active: Optional[bool] = None,
    ) -> Dict[str, Any]:
        admin_user = self._require_user_record(admin_user_id)
        if not bool(admin_user.get("is_admin")):
            raise PermissionError("当前操作需要管理员权限")

        target_user = self._require_user_record(target_user_id)
        updates: Dict[str, Any] = {}

        if display_name is not None:
            updates["display_name"] = self._normalize_display_name(
                display_name,
                fallback_email=target_user.get("email"),
            )

        if is_active is not None:
            next_is_active = bool(is_active)
            if target_user_id == admin_user_id and not next_is_active:
                raise ValueError("不能停用当前管理员账号")
            if bool(target_user.get("is_admin")) and not next_is_active:
                active_admin_count = sum(
                    1
                    for user in self.context_manager.db.list_users()
                    if bool(user.get("is_admin")) and bool(user.get("is_active"))
                )
                if active_admin_count <= 1:
                    raise ValueError("至少需要保留一个启用中的管理员账号")
            updates["is_active"] = next_is_active

        if not updates:
            return dict(self.get_user_info(target_user_id) or {})

        success = self.context_manager.db.update_user(target_user_id, **updates)
        if not success:
            raise ValueError("用户不存在")
        return dict(self.get_user_info(target_user_id) or {})

    def admin_reset_user_password(
        self,
        admin_user_id: str,
        target_user_id: str,
        new_password: str,
    ) -> bool:
        admin_user = self._require_user_record(admin_user_id)
        if not bool(admin_user.get("is_admin")):
            raise PermissionError("当前操作需要管理员权限")

        target_user = self._require_user_record(target_user_id)
        if str(target_user.get("auth_provider") or "local") != "local":
            raise ValueError("只能重置本地认证用户的密码")

        success = self.context_manager.db.update_user(
            target_user_id,
            password_hash=hash_password(validate_password_strength(new_password)),
        )
        if not success:
            raise ValueError("用户不存在")
        return True

    def send_email_code(self, email: str) -> None:
        import random
        import time
        normalized_email = normalize_email(email)
        existing = self.context_manager.db.get_user_by_email(normalized_email)
        if existing is not None and bool(existing.get("is_active")):
            raise ValueError("邮箱已被注册")
        code = f"{random.randint(0, 999999):06d}"
        self._email_codes[normalized_email] = (code, time.time() + 300)
        try:
            send_verification_code(normalized_email, code)
        except Exception as exc:
            raise ValueError(f"验证码发送失败，请稍后重试：{exc}") from exc

    def register_user(
        self,
        email: str,
        password: str,
        display_name: Optional[str] = None,
        code: str = "",
    ) -> Dict[str, Any]:
        import time
        normalized_email = normalize_email(email)
        entry = self._email_codes.get(normalized_email)
        if not entry:
            raise ValueError("请先获取验证码")
        stored_code, expire_at = entry
        if time.time() > expire_at:
            self._email_codes.pop(normalized_email, None)
            raise ValueError("验证码已过期，请重新获取")
        if code != stored_code:
            raise ValueError("验证码错误")
        normalized_password = validate_password_strength(password)
        normalized_display_name = self._normalize_display_name(
            display_name,
            fallback_email=normalized_email,
        )

        existing = self.context_manager.db.get_user_by_email(normalized_email)
        if existing is not None and bool(existing.get("is_active")):
            raise ValueError("邮箱已被注册")

        if existing is not None:
            self.context_manager.db.update_user(
                existing["id"],
                password_hash=hash_password(normalized_password),
                display_name=normalized_display_name,
                is_active=True,
            )
            user = self.context_manager.db.get_user(existing["id"])
        else:
            user = self.context_manager.db.create_user(
                email=normalized_email,
                password_hash=hash_password(normalized_password),
                display_name=normalized_display_name,
                is_active=True,
                is_admin=False,
            )

        self._email_codes.pop(normalized_email, None)
        return self._issue_auth_payload(user)

    def verify_email(self, token: str) -> Dict[str, Any]:
        user = self.context_manager.db.get_user_by_verify_token(token)
        if user is None:
            raise ValueError("验证链接无效或已过期")
        if bool(user.get("is_active")):
            raise ValueError("该账号已完成验证，请直接登录")

        self.context_manager.db.update_user(
            user["id"],
            is_active=True,
            email_verify_token=None,
        )
        # 重新读取最新用户状态
        verified_user = self.context_manager.db.get_user(user["id"])
        return self._issue_auth_payload(verified_user)

    def login(self, email: str, password: str) -> Dict[str, Any]:
        try:
            normalized_email = normalize_email(email)
        except ValueError as exc:
            raise PermissionError("邮箱或密码错误") from exc

        user = self.context_manager.db.get_user_by_email(normalized_email)
        if (
            user is None
            or not bool(user.get("is_active"))
            or not verify_password(password, str(user.get("password_hash") or ""))
        ):
            raise PermissionError("邮箱或密码错误")

        return self._issue_auth_payload(user)

    def get_or_create_feishu_user(
        self,
        union_id: str,
        display_name: str = "飞书用户",
    ) -> Dict[str, Any]:
        """根据飞书 union_id 查找或自动注册用户（Bot 侧触发）。"""
        db = self.context_manager.db
        user = db.get_user_by_auth_provider("feishu", union_id)
        if user:
            db.mark_user_login(user["id"])
            return user
        synthetic_email = f"feishu_{union_id}@bot.opsmind"
        user = db.create_user(
            email=synthetic_email,
            password_hash="!feishu",
            display_name=display_name or "飞书用户",
            is_active=True,
            is_admin=False,
            auth_provider="feishu",
            auth_provider_id=union_id,
        )
        logger.info("[FeishuAuth] 自动注册飞书用户 union_id=%s user_id=%s", union_id, user["id"])
        return user

    def feishu_oauth_login(self, code: str, redirect_uri: str) -> Dict[str, Any]:
        """飞书 OAuth 2.0 Web 登录：换取用户信息 → 查找/创建用户 → 颁发 JWT。"""
        import os as _os
        import requests as _req

        app_id = _os.getenv("FEISHU_APP_ID", "")
        app_secret = _os.getenv("FEISHU_APP_SECRET", "")
        if not app_id or not app_secret:
            raise ValueError("飞书 OAuth 未配置（缺少 FEISHU_APP_ID / FEISHU_APP_SECRET）")

        app_token = self._get_feishu_app_access_token(app_id, app_secret)
        token_resp = _req.post(
            "https://open.feishu.cn/open-apis/authen/v1/access_token",
            json={"app_access_token": app_token, "code": code, "grant_type": "authorization_code"},
            timeout=10,
        ).json()
        if token_resp.get("code") != 0:
            raise PermissionError(f"飞书授权失败：{token_resp.get('msg')}")

        user_token = token_resp["data"]["access_token"]
        info_resp = _req.get(
            "https://open.feishu.cn/open-apis/authen/v1/user_info",
            headers={"Authorization": f"Bearer {user_token}"},
            timeout=10,
        ).json()
        if info_resp.get("code") != 0:
            raise PermissionError(f"获取飞书用户信息失败：{info_resp.get('msg')}")

        data = info_resp.get("data") or {}
        union_id = str(data.get("union_id") or data.get("open_id") or "").strip()
        if not union_id:
            raise PermissionError("飞书未返回有效用户标识")

        display_name = str(data.get("name") or data.get("en_name") or "飞书用户").strip()
        real_email = str(data.get("email") or "").strip().lower() or None

        db = self.context_manager.db
        user = db.get_user_by_auth_provider("feishu", union_id)
        if user:
            updates: Dict[str, Any] = {}
            if real_email and (user.get("email") or "").endswith("@bot.opsmind"):
                updates["email"] = real_email
            if display_name and display_name != user.get("display_name"):
                updates["display_name"] = display_name
            if updates:
                db.update_user(user["id"], **updates)
                user = db.get_user(user["id"]) or user
        else:
            email = real_email or f"feishu_{union_id}@bot.opsmind"
            user = db.create_user(
                email=email,
                password_hash="!feishu",
                display_name=display_name,
                is_active=True,
                is_admin=False,
                auth_provider="feishu",
                auth_provider_id=union_id,
            )
            logger.info("[FeishuAuth] OAuth 注册飞书用户 union_id=%s user_id=%s", union_id, user["id"])

        return self._issue_auth_payload(user)

    @staticmethod
    def _get_feishu_app_access_token(app_id: str, app_secret: str) -> str:
        import requests as _req
        resp = _req.post(
            "https://open.feishu.cn/open-apis/auth/v3/app_access_token/internal",
            json={"app_id": app_id, "app_secret": app_secret},
            timeout=10,
        ).json()
        if resp.get("code") != 0:
            raise RuntimeError(f"获取飞书 app_access_token 失败: {resp.get('msg')}")
        return resp["app_access_token"]

    def change_password(self, user_id: str, old_password: str, new_password: str) -> bool:
        user = self.get_user(user_id)
        if user is None:
            raise ValueError("用户不存在")
        if not verify_password(old_password, str(user.get("password_hash") or "")):
            raise PermissionError("旧密码验证失败")
        return self.context_manager.db.update_user(
            user_id,
            password_hash=hash_password(validate_password_strength(new_password)),
        )

    def update_profile(self, user_id: str, display_name: str) -> Dict[str, Any]:
        normalized = self._normalize_display_name(display_name)
        if not normalized:
            raise ValueError("显示名不能为空")
        success = self.context_manager.db.update_user(user_id, display_name=normalized)
        if not success:
            raise ValueError("用户不存在")
        return dict(self.get_user_info(user_id) or {})

    def _require_session(self, session_id: str, user_id: Optional[str] = None) -> Dict[str, Any]:
        session = self.context_manager.db.get_session(session_id, user_id=user_id)
        if session is None:
            raise ValueError("会话不存在")
        return session

    def _kb_query_kwargs(self, user_id: Optional[str] = None) -> Dict[str, Any]:
        if not user_id:
            return {}
        user = self.get_user(user_id)
        if user and user.get("is_admin"):
            return {"collection_priority": ["enterprise", "system"]}
        return {
            "metadata_filters": {"uploaded_by": user_id},
            "collection_priority": ["enterprise", "system"],
        }

    def _ask_knowledge_base(self, query: str, user_id: Optional[str] = None) -> Dict[str, Any]:
        return self._ensure_kb_engine().ask_knowledge_base(
            query,
            **self._kb_query_kwargs(user_id),
        )

    def _maybe_refresh_context_summary(self, session_id: str, user_id: Optional[str] = None) -> None:
        try:
            self.context_manager.maybe_auto_compress_context(session_id, user_id=user_id)
        except Exception:
            logger.warning("自动压缩上下文失败: %s", session_id, exc_info=True)

    def _ensure_kb_engine(self) -> "ChromaKBEngine":
        """按需初始化知识库引擎。"""
        if self.kb_engine is None:
            from src.services import ChromaKBEngine
            logger.info("按需初始化知识库引擎...")
            self.kb_engine = ChromaKBEngine(embedding_mode="api")
        return self.kb_engine

    def _ensure_chat_engine(self) -> "ChatAssistantEngine":
        """按需初始化轻量聊天引擎。"""
        if self.chat_engine is None:
            from src.services import ChatAssistantEngine
            logger.info("按需初始化轻量聊天引擎...")
            self.chat_engine = ChatAssistantEngine()
        return self.chat_engine

    def _ensure_data_engine(self) -> "DataAnalysisEngine":
        """按需初始化数据分析引擎。"""
        if self.data_engine is None:
            from src.services import DataAnalysisEngine
            logger.info("按需初始化数据分析引擎...")
            self.data_engine = DataAnalysisEngine(
                save_charts=True,
                charts_path=self.charts_path,
                artifact_namer=self.artifact_namer,
            )
        return self.data_engine

    def _ensure_agent(self) -> OpsMindAgent:
        """按需初始化 ReAct Agent。"""
        if self.agent is None:
            logger.info("按需初始化 ReAct Agent...")
            self.agent = OpsMindAgent(
                knowledge_engine=self._ensure_kb_engine,
                data_engine=self._ensure_data_engine,
                attach_data_file=self.set_uploaded_file,
                charts_path=self.charts_path,
                artifact_namer=self.artifact_namer,
            )
        return self.agent

    def create_query_scope(self, run_context: Optional[Any] = None) -> "OpsMindCore":
        """Create an isolated, side-effect-free Core for one Runtime run."""
        context_manager = ContextManager(
            initialize_default_session=False,
            database=self.context_manager.db,
        )
        return type(self)(
            charts_path=self.charts_path,
            timeout=self.timeout,
            initialize_application=False,
            context_manager=context_manager,
            artifact_namer=ArtifactNamer(
                getattr(run_context, "run_id", None)
            ),
        )

    def close_query_scope(self) -> None:
        """Close clients owned by an isolated query scope."""
        closed: set[int] = set()
        for component in (self.agent, self.data_engine, self.chat_engine, self.kb_engine):
            for candidate in (component, getattr(component, "client", None)):
                if candidate is None or id(candidate) in closed:
                    continue
                close = getattr(candidate, "close", None)
                if not callable(close):
                    continue
                try:
                    close()
                    closed.add(id(candidate))
                except Exception:  # noqa: BLE001
                    logger.warning("查询 scope 客户端关闭失败", exc_info=True)
    
    @property
    def current_session_id(self) -> str:
        """获取当前会话ID"""
        return self.context_manager.current_session_id
    
    def create_session(self, title: str = None, user_id: Optional[str] = None) -> str:
        """
        创建新会话
        
        Args:
            title: 会话标题
            
        Returns:
            新会话ID
        """
        session_id = self.context_manager.create_session(title, user_id=user_id)
        self.current_state = WorkflowState.IDLE
        self.current_intent = None

        if self.data_engine is not None:
            if hasattr(self.data_engine, "set_table_config"):
                self.data_engine.set_table_config(None)
            if hasattr(self.data_engine, "set_preprocess_config"):
                self.data_engine.set_preprocess_config(None)
        return session_id
    
    def switch_session(self, session_id: str, user_id: Optional[str] = None) -> bool:
        """
        切换会话
        
        Args:
            session_id: 目标会话ID
            
        Returns:
            是否切换成功
        """
        result = self.context_manager.switch_session(session_id, user_id=user_id)
        if result:
            self.current_state = WorkflowState.IDLE
            self.current_intent = None

            file_path = self.context_manager.get_session_file(session_id, user_id=user_id)
            if file_path and os.path.exists(file_path) and self.data_engine is not None:
                self.data_engine.charts_path = self.charts_path
            if self.data_engine is not None:
                self._sync_data_engine_preprocess_state(session_id, data_engine=self.data_engine)
        return result
    
    def delete_session(self, session_id: str, user_id: Optional[str] = None) -> bool:
        """
        删除会话
        
        Args:
            session_id: 会话ID
            
        Returns:
            是否删除成功
        """
        return self.context_manager.delete_session(session_id, user_id=user_id)
    
    def list_sessions(self, user_id: Optional[str] = None) -> List[Dict]:
        """
        获取会话列表
        
        Returns:
            会话列表
        """
        return self.context_manager.list_sessions(user_id=user_id)
    
    def get_current_session(self) -> SessionContext:
        """
        获取当前会话上下文
        
        Returns:
            SessionContext 对象
        """
        return self.context_manager.get_current_session()
    
    def set_uploaded_file(
        self,
        file_path: str,
        session_id: str = None,
        user_id: Optional[str] = None,
    ) -> None:
        """
        设置上传的文件
        
        Args:
            file_path: 文件路径
            session_id: 会话ID，默认当前会话
        """
        if not os.path.exists(file_path):
            raise FileNotFoundError(f"文件不存在: {file_path}")
        
        if session_id is None:
            session_id = self.current_session_id
        elif user_id is not None:
            self._require_session(session_id, user_id=user_id)
        
        self.context_manager.set_session_file(session_id, file_path, user_id=user_id)
        session_meta = self._get_session_metadata(session_id, user_id=user_id)
        session_meta.pop("table_config", None)
        session_meta.pop("preprocess_config", None)
        self.context_manager.db.update_session(
            session_id,
            user_id=user_id,
            metadata=self._metadata_for_storage(session_meta),
        )
        if self.data_engine is not None:
            if hasattr(self.data_engine, "set_table_config"):
                self.data_engine.set_table_config(None)
            if hasattr(self.data_engine, "set_preprocess_config"):
                self.data_engine.set_preprocess_config(None)
        logger.info(f"上传文件: {file_path} -> 会话: {session_id}")

    def ingest_knowledge_document(self, file_path: str, source_name: Optional[str] = None) -> Dict[str, Any]:
        """
        将文档写入共享知识库，若同名文档已存在则先替换旧块。
        """
        from src.services import KBIngestor

        if not os.path.exists(file_path):
            raise FileNotFoundError(f"文件不存在: {file_path}")

        source = source_name or Path(file_path).name
        kb_engine = self._ensure_kb_engine()
        removed_chunks = kb_engine.delete_documents_by_source(source)
        ingestor = KBIngestor(kb_engine)
        chunks_added = ingestor.ingest_file(file_path, source_name=source)
        stats = kb_engine.get_stats()
        return {
            "success": True,
            "filename": source,
            "chunks_added": chunks_added,
            "replaced_chunks_removed": removed_chunks,
            "total_chunks": stats.get("document_chunks", 0),
            "collection": stats.get("collection"),
        }

    def list_knowledge_documents(
        self,
        *,
        search: str = "",
        offset: int = 0,
        limit: int = 20,
    ) -> Dict[str, Any]:
        """列出本地知识库文档目录中的文件，支持搜索与分页。"""
        KB_DOCS_DIR.mkdir(parents=True, exist_ok=True)
        normalized_search = search.strip().lower()
        all_documents: List[Dict[str, Any]] = []
        for path in sorted(KB_DOCS_DIR.iterdir(), key=lambda p: p.stat().st_mtime, reverse=True):
            if not path.is_file():
                continue
            if normalized_search and normalized_search not in path.name.lower():
                continue
            stat = path.stat()
            all_documents.append({
                "filename": path.name,
                "size_bytes": stat.st_size,
                "updated_at": datetime.fromtimestamp(stat.st_mtime).isoformat(),
            })

        safe_offset = max(0, offset)
        safe_limit = max(1, min(limit, 100))
        sliced_documents = all_documents[safe_offset:safe_offset + safe_limit]
        return {
            "documents": sliced_documents,
            "total_documents": len(all_documents),
            "offset": safe_offset,
            "limit": safe_limit,
            "has_more": safe_offset + safe_limit < len(all_documents),
        }

    def delete_knowledge_document(self, filename: str) -> Dict[str, Any]:
        """删除本地知识库文档及其对应向量块。"""
        safe_name = Path(filename).name
        target = KB_DOCS_DIR / safe_name
        removed_chunks = self._ensure_kb_engine().delete_documents_by_source(safe_name)
        if target.exists():
            target.unlink()
        return {
            "success": True,
            "filename": safe_name,
            "removed_chunks": removed_chunks,
        }
    
    def get_uploaded_file(self, session_id: str = None, user_id: Optional[str] = None) -> Optional[str]:
        """
        获取当前会话关联的文件
        
        Args:
            session_id: 会话ID，默认当前会话
            
        Returns:
            文件路径
        """
        return self.context_manager.get_session_file(session_id, user_id=user_id)
    
    def set_charts_path(self, charts_path: str) -> None:
        """
        设置图表保存路径
        
        Args:
            charts_path: 图表保存路径
        """
        resolved_path = str(resolve_charts_dir(charts_path))
        Path(resolved_path).mkdir(parents=True, exist_ok=True)
        self.charts_path = resolved_path
        if self.data_engine is not None:
            self.data_engine.charts_path = resolved_path
        if self.agent is not None:
            self.agent.charts_path = resolved_path
        logger.info(f"图表保存路径已设置: {resolved_path}")
    
    def clear_uploaded_file(self, session_id: str = None, user_id: Optional[str] = None) -> None:
        """
        清除上传的文件
        
        Args:
            session_id: 会话ID，默认当前会话
        """
        if session_id is None:
            session_id = self.current_session_id
        elif user_id is not None:
            self._require_session(session_id, user_id=user_id)
        self.context_manager.set_session_file(session_id, None, user_id=user_id)
        session_meta = self._get_session_metadata(session_id, user_id=user_id)
        session_meta.pop("table_config", None)
        session_meta.pop("preprocess_config", None)
        self.context_manager.db.update_session(
            session_id,
            user_id=user_id,
            metadata=self._metadata_for_storage(session_meta),
        )
        if self.data_engine is not None:
            if hasattr(self.data_engine, "set_table_config"):
                self.data_engine.set_table_config(None)
            if hasattr(self.data_engine, "set_preprocess_config"):
                self.data_engine.set_preprocess_config(None)
        logger.info(f"已清除会话 {session_id} 的文件")
    
    def recognize_intent(
        self,
        query: str,
        use_context: bool = True,
        session_id: Optional[str] = None,
    ) -> Tuple[IntentType, Dict[str, Any]]:
        """
        识别用户意图（三维分类：primary + domain + logic）

        Args:
            query: 用户查询
            use_context: 是否使用上下文增强查询

        Returns:
            (IntentType, route_info_dict)
            route_info 中包含 primary/domain/logic/domain_context/logic_context
        """
        try:
            logger.info(f"识别意图: {query}")

            if use_context:
                enhanced_query = self.context_manager.build_enhanced_query(
                    query,
                    session_id=session_id,
                )
                logger.debug(f"增强查询: {enhanced_query}")
            else:
                enhanced_query = query

            # 单次 LLM 调用，同时获得 primary + domain + logic
            intent_result: IntentResult = classify_query(enhanced_query)
            self._last_intent_result = intent_result   # 缓存供 _handle_data_query 使用

            intent = IntentType(intent_result.primary)
            self.current_intent = intent

            route_info = {
                **intent_result.to_dict(),
                "query":          enhanced_query,
                "handler":        (
                    "CHAT Handler" if intent == IntentType.CHAT
                    else "RAG Handler" if intent == IntentType.RAG
                    else "DATA Handler"
                ),
                "domain_context": intent_result.domain_context,
                "logic_context":  intent_result.logic_context,
            }

            logger.info(
                f"识别结果: primary={intent.value}, "
                f"domain={intent_result.domain}, logic={intent_result.logic}"
            )
            return intent, route_info

        except Exception as e:
            logger.error(f"意图识别失败: {str(e)}")
            raise

    def _handle_chat_query(
        self,
        query: str,
        session_id: str = None,
        session_messages: Optional[List[Dict[str, Any]]] = None,
        status_callback=None,
    ) -> Dict[str, Any]:
        """
        处理纯聊天请求：直接走轻量对话模型，不进入工具链。
        """
        if session_id is None:
            session_id = self.current_session_id

        try:
            self.current_state = WorkflowState.PROCESSING
            logger.info(f"处理 CHAT 查询: {query}")

            has_file = self.context_manager.get_session_file(session_id) is not None
            result = self._ensure_chat_engine().chat(
                query=query,
                session_messages=session_messages,
                status_callback=status_callback,
                has_file=has_file,
            )

            self.current_state = WorkflowState.SUCCESS
            result["intent"] = IntentType.CHAT.value
            result["type"] = "纯聊天"
            result["session_id"] = session_id
            result.setdefault("timestamp", datetime.now().isoformat())
            return result
        except Exception as e:
            logger.error(f"CHAT 查询处理失败: {str(e)}", exc_info=True)
            self.current_state = WorkflowState.ERROR
            return {
                "status": "error",
                "intent": IntentType.CHAT.value,
                "query": query,
                "type": "纯聊天",
                "error": str(e),
                "timestamp": datetime.now().isoformat(),
                "session_id": session_id,
            }

    def _handle_schema_query(
        self,
        query: str,
        session_id: str = None,
        session_metadata: Optional[Dict[str, Any]] = None,
        status_callback=None,
        user_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        处理 SCHEMA（数据空间元信息）类问题（PRD 4.29 Sub-A1）。

        强制走 db_list_tables / SemanticStore.list_tables() 取真实表名，
        模板化渲染答案；LLM 不参与"决定有哪些表"，避免凭训练先验编造
        （B5 实测复现：fact_order 不存在却被 LLM 自信列出）。
        """
        if session_id is None:
            session_id = self.current_session_id
        session_metadata = session_metadata or {}
        tool_calls_log: List[Dict[str, Any]] = []

        try:
            self.current_state = WorkflowState.PROCESSING
            logger.info(f"处理 SCHEMA 查询: {query}")

            if status_callback:
                status_callback("intent", {"primary": IntentType.SCHEMA.value, "logic": None, "domain": None})
                status_callback("status", {"message": "正在读取数据空间元信息..."})

            tables_info, source = self._collect_schema_tables(session_metadata, tool_calls_log, status_callback)

            answer = self._render_schema_answer(query=query, tables_info=tables_info, source=source)

            if status_callback:
                chunk_size = 24
                for i in range(0, len(answer), chunk_size):
                    status_callback("token", {"content": answer[i:i + chunk_size]})

            self.current_state = WorkflowState.SUCCESS

            return {
                "status": "success",
                "intent": IntentType.SCHEMA.value,
                "query": query,
                "type": "数据空间元信息",
                "response": answer,
                "answer": answer,
                "sources": [],
                "tool_calls_log": tool_calls_log,
                "response_streamed": bool(status_callback),
                "schema_source": source,
                "schema_tables": tables_info,
                "timestamp": datetime.now().isoformat(),
                "session_id": session_id,
            }
        except Exception as e:
            logger.error(f"SCHEMA 查询处理失败: {str(e)}", exc_info=True)
            self.current_state = WorkflowState.ERROR
            return {
                "status": "error",
                "intent": IntentType.SCHEMA.value,
                "query": query,
                "type": "数据空间元信息",
                "error": str(e),
                "tool_calls_log": tool_calls_log,
                "timestamp": datetime.now().isoformat(),
                "session_id": session_id,
            }

    def _collect_schema_tables(
        self,
        session_metadata: Dict[str, Any],
        tool_calls_log: List[Dict[str, Any]],
        status_callback=None,
    ) -> Tuple[List[Dict[str, Any]], str]:
        """按优先级取真实表名：DB 模式 → DataSpace KB → 无可用上下文。

        返回 (tables_info, source)；tables_info 每项包含 name/business_meaning/grain
        （DB 模式下后两者为空字符串）。
        """
        # 优先级 1：DB 模式 → 调用真实数据库连接
        is_db_mode = (
            str(session_metadata.get("session_mode") or "").lower() == "db"
            and bool(session_metadata.get("db_config"))
        )
        if is_db_mode:
            if status_callback:
                status_callback("tool", {"name": "db_list_tables", "status": "running"})
            try:
                from src.services.db_engine import get_or_create_connector
                connector = get_or_create_connector(session_metadata.get("db_config") or {})
                tables = connector.list_tables() or []
                tool_calls_log.append({
                    "name": "db_list_tables",
                    "args": {},
                    "status": "success",
                })
                if status_callback:
                    status_callback("tool", {"name": "db_list_tables", "status": "done"})
                return (
                    [{"name": str(t), "business_meaning": "", "grain": ""} for t in tables],
                    "db",
                )
            except Exception as exc:  # noqa: BLE001
                tool_calls_log.append({
                    "name": "db_list_tables",
                    "args": {},
                    "status": "error",
                    "error": str(exc),
                })
                if status_callback:
                    status_callback("tool", {"name": "db_list_tables", "status": "error", "errorMsg": str(exc)})
                logger.warning("[SCHEMA] db_list_tables 失败: %s", exc)
                # fallthrough to KB

        # 优先级 2：DataSpace KB SemanticStore
        space_id = session_metadata.get("dataspace_id") if isinstance(session_metadata, dict) else None
        if isinstance(space_id, str) and space_id.strip():
            if status_callback:
                status_callback("tool", {"name": "kb_list_tables", "status": "running"})
            try:
                from src.services.knowledge_base import SemanticStore
                store = SemanticStore(space_id.strip())
                names = store.list_tables() or []
                items: List[Dict[str, Any]] = []
                for name in names:
                    ts = store.get_table(name)
                    items.append({
                        "name": name,
                        "business_meaning": (ts.business_meaning if ts else "") or "",
                        "grain": (ts.grain if ts else "") or "",
                    })
                tool_calls_log.append({
                    "name": "kb_list_tables",
                    "args": {"dataspace_id": space_id},
                    "status": "success",
                })
                if status_callback:
                    status_callback("tool", {"name": "kb_list_tables", "status": "done"})
                return items, "kb"
            except Exception as exc:  # noqa: BLE001
                tool_calls_log.append({
                    "name": "kb_list_tables",
                    "args": {"dataspace_id": space_id},
                    "status": "error",
                    "error": str(exc),
                })
                if status_callback:
                    status_callback("tool", {"name": "kb_list_tables", "status": "error", "errorMsg": str(exc)})
                logger.warning("[SCHEMA] kb SemanticStore.list_tables 失败: %s", exc)

        return [], "none"

    @staticmethod
    def _render_schema_answer(
        query: str,
        tables_info: List[Dict[str, Any]],
        source: str,
    ) -> str:
        """模板化渲染 SCHEMA 答案。LLM 不参与"决定有哪些表"。

        - 强约束：列出来的表名 100% 来自真实 list_tables() 结果
        - 模板：N 张 + 名称列表（KB 模式额外展示业务含义/粒度）
        """
        if source == "none":
            return (
                "当前会话尚未绑定数据库连接或 DataSpace 知识库，无法列出真实表清单。\n\n"
                "你可以：\n"
                "- 在前端「数据空间」中绑定一个 DataSpace；或\n"
                "- 在数据仓库会话中配置数据库连接。\n\n"
                "绑定后再问「哪些表/字段/结构」等问题，系统会从真实元数据返回，避免编造。"
            )

        n = len(tables_info)
        if n == 0:
            origin = "数据库" if source == "db" else "DataSpace 知识库"
            return f"已成功访问当前{origin}，但其中目前没有可见表。"

        header = (
            f"当前数据空间共 **{n}** 张表"
            + ("（来源：实时数据库连接）" if source == "db" else "（来源：DataSpace 知识库）")
            + "：\n"
        )

        lines: List[str] = []
        for idx, item in enumerate(tables_info, 1):
            name = item.get("name") or ""
            meaning = (item.get("business_meaning") or "").strip()
            grain = (item.get("grain") or "").strip()
            extra_parts: List[str] = []
            if meaning:
                extra_parts.append(meaning)
            if grain:
                extra_parts.append(f"粒度：{grain}")
            extra = f" — {' / '.join(extra_parts)}" if extra_parts else ""
            lines.append(f"{idx}. `{name}`{extra}")

        footer = (
            "\n\n如需查看某张表的字段/结构，请告诉我表名（例如：「`{first}` 的字段有哪些」），"
            "我会调用 `db_describe_table` / `kb_search_tables` 获取真实字段清单。"
        ).format(first=tables_info[0].get("name") or "...")

        return header + "\n".join(lines) + footer

    def _handle_rag_query(
        self,
        query: str,
        session_id: str = None,
        status_callback=None,
        user_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        处理 RAG（知识库查询）类问题
        
        Args:
            query: 用户查询
            session_id: 会话ID
            status_callback: 可选流式进度回调
            
        Returns:
            处理结果
        """
        if session_id is None:
            session_id = self.current_session_id
        
        try:
            self.current_state = WorkflowState.PROCESSING
            logger.info(f"处理 RAG 查询: {query}")

            tool_calls_log: List[Dict[str, Any]] = []
            if status_callback:
                status_callback("intent", {"primary": IntentType.RAG.value, "logic": None, "domain": None})
                status_callback("status", {"message": "正在查询知识库..."})
                status_callback("tool", {"name": "query_knowledge_base", "status": "running"})

            result = self._ask_knowledge_base(query, user_id=user_id)
            success = result.get("status") == "success"
            error = result.get("error")
            tool_calls_log.append({
                "name": "query_knowledge_base",
                "args": {"query": query},
                "status": "success" if success else "error",
                **({"error": error} if error else {}),
            })

            if status_callback:
                event = {"name": "query_knowledge_base", "status": "done" if success else "error"}
                if error:
                    event["errorMsg"] = error
                status_callback("tool", event)

            if not success:
                raise RuntimeError(error or "知识库查询失败")

            answer = result.get("answer") or ""
            if status_callback:
                status_callback("status", {"message": "正在组织回答..."})
                chunk_size = 24
                for i in range(0, len(answer), chunk_size):
                    status_callback("token", {"content": answer[i:i + chunk_size]})

            self.current_state = WorkflowState.SUCCESS
            
            return {
                "status": "success",
                "intent": IntentType.RAG.value,
                "query": query,
                "type": "知识库查询",
                "response": answer,
                "answer": answer,
                "sources": result.get("sources", []),
                "confidence": result.get("confidence", 0),
                "tool_calls_log": tool_calls_log,
                "response_streamed": True,
                "timestamp": datetime.now().isoformat(),
                "session_id": session_id
            }
        
        except Exception as e:
            logger.error(f"RAG 查询处理失败: {str(e)}")
            self.current_state = WorkflowState.ERROR
            
            return {
                "status": "error",
                "intent": IntentType.RAG.value,
                "query": query,
                "type": "知识库查询",
                "error": str(e),
                "tool_calls_log": [
                    {
                        "name": "query_knowledge_base",
                        "args": {"query": query},
                        "status": "error",
                        "error": str(e),
                    }
                ],
                "timestamp": datetime.now().isoformat(),
                "session_id": session_id
            }

    def _get_session_table_config(self, session_id: str, user_id: Optional[str] = None) -> Optional[Dict[str, Any]]:
        """读取会话级宽表转换配置。"""
        session_meta = self.context_manager.db.get_session(session_id, user_id=user_id)
        meta = (session_meta or {}).get("metadata") or {}
        return meta.get("table_config")

    def _get_session_metadata(self, session_id: str, user_id: Optional[str] = None) -> Dict[str, Any]:
        session_row = self.context_manager.db.get_session(session_id, user_id=user_id)
        meta = dict((session_row or {}).get("metadata") or {})
        # A Data Project is the authoritative source when present.  Legacy
        # sessions keep their original row-level config during the migration.
        if session_row:
            project_id = session_row.get("project_id")
            if project_id and user_id:
                from src.services.data_project import DataProjectError, DataProjectService

                try:
                    source = DataProjectService(
                        self.context_manager.db,
                    ).resolve_session_context(session_id, user_id)
                except DataProjectError as exc:
                    # Never fall back to stale session credentials once a
                    # project reference exists.  The agent will report the
                    # missing source through its existing no-DB path.
                    logger.warning("数据项目来源解析失败 (session=%s): %s", session_id, exc)
                    meta.pop("db_config", None)
                    meta.pop("dataspace_id", None)
                    meta["session_mode"] = "file"
                    meta["project_id"] = project_id
                    return meta
                if source:
                    meta["project_id"] = source["project_id"]
                    meta["session_mode"] = "db"
                    meta["db_config"] = source["db_config"]
                    if source.get("dataspace_id"):
                        meta["dataspace_id"] = source["dataspace_id"]
                    else:
                        meta.pop("dataspace_id", None)
                    return meta

            # 数据仓库模式字段存储在 sessions 行上，需注入给下游 agent 使用
            session_mode = session_row.get("session_mode") or "file"
            meta.setdefault("session_mode", session_mode)
            db_config = session_row.get("db_config")
            if db_config:
                meta.setdefault("db_config", db_config)
        return meta

    @staticmethod
    def _metadata_for_storage(metadata: Dict[str, Any]) -> Dict[str, Any]:
        """Remove transient runtime source details before writing session metadata."""
        stored = dict(metadata or {})
        stored.pop("db_config", None)
        stored.pop("session_mode", None)
        stored.pop("project_id", None)
        return stored

    def _get_session_preprocess_config(self, session_id: str, user_id: Optional[str] = None) -> Optional[Dict[str, Any]]:
        config = self._get_session_metadata(session_id, user_id=user_id).get("preprocess_config")
        if not isinstance(config, dict):
            return None
        pending_confirmations = list(
            config.get("pending_confirmations")
            or config.get("pending_fixes")
            or []
        )
        return {
            "checked": bool(config.get("checked")),
            "fixes": list(config.get("fixes", []) or []),
            "pending_confirmations": pending_confirmations,
            "pending_fixes": pending_confirmations,
            "suggested_fixes": list(config.get("suggested_fixes", []) or []),
            "requires_confirmation": bool(config.get("requires_confirmation")),
            "last_issues": dict(config.get("last_issues", {}) or {}),
        }

    def _save_session_preprocess_config(
        self,
        session_id: str,
        config: Dict[str, Any],
        user_id: Optional[str] = None,
    ) -> None:
        meta = self._get_session_metadata(session_id, user_id=user_id)
        meta["preprocess_config"] = {
            "checked": bool(config.get("checked")),
            "fixes": list(config.get("fixes", []) or []),
            "pending_confirmations": list(config.get("pending_confirmations", []) or []),
            "pending_fixes": list(config.get("pending_confirmations", []) or []),
            "suggested_fixes": list(config.get("suggested_fixes", []) or []),
            "requires_confirmation": bool(config.get("requires_confirmation")),
            "last_issues": dict(config.get("last_issues", {}) or {}),
        }

        wide_fix = next(
            (
                fix for fix in meta["preprocess_config"].get("fixes", []) or []
                if isinstance(fix, dict)
                and (fix.get("issue_type") or fix.get("type")) == "wide_table"
            ),
            None,
        )
        if isinstance(wide_fix, dict):
            params = wide_fix.get("params")
            if params is None:
                params = {k: v for k, v in wide_fix.items() if k not in {"type", "issue_type"}}
            meta["table_config"] = dict(params)
        else:
            meta.pop("table_config", None)

        self.context_manager.db.update_session(
            session_id,
            user_id=user_id,
            metadata=self._metadata_for_storage(meta),
        )

    def _normalize_preprocess_issue(self, issue: Dict[str, Any]) -> Dict[str, Any]:
        issue_type = issue.get("issue_type") or issue.get("type")
        params = issue.get("params")
        if params is None:
            params = issue.get("fix_params")
        confidence = issue.get("confidence")
        if confidence is None:
            confidence = issue.get("llm_confidence", 0.0)
        user_message = issue.get("user_message") or issue.get("suggestion_text") or issue.get("summary") or ""
        try:
            normalized_confidence = float(confidence or 0.0)
        except (TypeError, ValueError):
            normalized_confidence = 0.0
        return {
            "issue_type": str(issue_type or ""),
            "user_message": str(user_message or "").strip(),
            "params": dict(params or {}),
            "confidence": normalized_confidence,
        }

    def _normalize_preprocess_payload(self, payload: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
        if not isinstance(payload, dict):
            return None
        normalized = {
            "auto_applied": [],
            "ask_issues": [],
            "inform_issues": [],
        }
        for bucket in ("auto_applied", "ask_issues", "inform_issues"):
            for raw_issue in payload.get(bucket, []) or []:
                if not isinstance(raw_issue, dict):
                    continue
                issue = self._normalize_preprocess_issue(raw_issue)
                if issue["issue_type"]:
                    normalized[bucket].append(issue)
        if "requires_confirmation" in payload:
            normalized["requires_confirmation"] = bool(payload.get("requires_confirmation"))
        return normalized

    def _build_fix_entry_from_issue(self, issue: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        normalized = self._normalize_preprocess_issue(issue)
        if not normalized["issue_type"]:
            return None
        return {
            "issue_type": normalized["issue_type"],
            "type": normalized["issue_type"],
            "params": normalized["params"],
        }

    def _build_runtime_preprocess_config(
        self,
        session_id: str,
    ) -> Optional[Dict[str, Any]]:
        stored = self._get_session_preprocess_config(session_id) or {}
        fixes = [dict(item) for item in stored.get("fixes", []) if isinstance(item, dict)]

        legacy_table_config = self._get_session_table_config(session_id)
        has_wide_fix = any(
            (item.get("issue_type") or item.get("type")) == "wide_table"
            for item in fixes
        )
        if legacy_table_config and not has_wide_fix:
            fixes.append({"issue_type": "wide_table", "params": dict(legacy_table_config)})

        if not fixes:
            return None

        return {
            "checked": bool(stored.get("checked")),
            "fixes": fixes,
        }

    def _sync_data_engine_preprocess_state(
        self,
        session_id: str,
        *,
        data_engine: Optional["DataAnalysisEngine"] = None,
    ) -> Optional[Dict[str, Any]]:
        engine = data_engine or self._ensure_data_engine()
        runtime_config = self._build_runtime_preprocess_config(session_id)
        if hasattr(engine, "set_preprocess_config"):
            engine.set_preprocess_config(runtime_config)

        wide_fix_present = False
        if runtime_config:
            wide_fix_present = any(
                isinstance(item, dict)
                and (item.get("issue_type") or item.get("type")) == "wide_table"
                for item in (runtime_config.get("fixes", []) or [])
            )

        if hasattr(engine, "set_table_config"):
            engine.set_table_config(None if wide_fix_present else self._get_session_table_config(session_id))
        return runtime_config

    def update_preprocess_fix(
        self,
        session_id: str,
        issue_type: str,
        action: str,
        fix_params: Optional[Dict[str, Any]] = None,
    ) -> bool:
        session = self.context_manager.db.get_session(session_id)
        if session is None:
            return False

        config = self._get_session_preprocess_config(session_id) or {
            "checked": True,
            "fixes": [],
            "pending_confirmations": [],
            "suggested_fixes": [],
            "requires_confirmation": False,
            "last_issues": {},
        }
        action = str(action or "").strip().lower()
        if action not in {"confirm", "revert", "apply"}:
            raise ValueError(f"不支持的预处理动作: {action}")

        fixes = [
            item for item in config.get("fixes", [])
            if isinstance(item, dict) and (item.get("issue_type") or item.get("type")) != issue_type
        ]
        pending = [
            item for item in config.get("pending_confirmations", [])
            if isinstance(item, dict)
        ]
        suggested = [
            item for item in config.get("suggested_fixes", [])
            if isinstance(item, dict)
        ]

        pending_target = next(
            (
                item for item in pending
                if (item.get("issue_type") or item.get("type")) == issue_type
            ),
            None,
        )
        suggested_target = next(
            (
                item for item in suggested
                if (item.get("issue_type") or item.get("type")) == issue_type
            ),
            None,
        )

        if action == "confirm":
            if pending_target is None:
                return True
            fix_entry = self._build_fix_entry_from_issue(pending_target)
            if fix_entry is not None:
                fixes.append(fix_entry)
            pending = [
                item for item in pending
                if (item.get("issue_type") or item.get("type")) != issue_type
            ]

        elif action == "apply":
            source_issue = suggested_target or pending_target
            if source_issue is None:
                return True
            fix_entry = self._build_fix_entry_from_issue(source_issue)
            if fix_entry is not None:
                fixes.append(fix_entry)
            pending = [
                item for item in pending
                if (item.get("issue_type") or item.get("type")) != issue_type
            ]
            suggested = [
                item for item in suggested
                if (item.get("issue_type") or item.get("type")) != issue_type
            ]

        elif action == "revert":
            pending = [
                item for item in pending
                if (item.get("issue_type") or item.get("type")) != issue_type
            ]
            suggested = [
                item for item in suggested
                if (item.get("issue_type") or item.get("type")) != issue_type
            ]

        last_issues = self._normalize_preprocess_payload(config.get("last_issues")) or {
            "auto_applied": [],
            "ask_issues": [],
            "inform_issues": [],
        }
        last_issues["ask_issues"] = [
            item for item in last_issues.get("ask_issues", [])
            if item.get("issue_type") != issue_type
        ]
        last_issues["inform_issues"] = [
            item for item in last_issues.get("inform_issues", [])
            if item.get("issue_type") != issue_type
        ]

        config["fixes"] = fixes
        config["pending_confirmations"] = pending
        config["suggested_fixes"] = suggested
        config["last_issues"] = last_issues
        config["requires_confirmation"] = bool(pending)

        self._save_session_preprocess_config(session_id, config)
        if self.data_engine is not None:
            self._sync_data_engine_preprocess_state(session_id, data_engine=self.data_engine)
        return True

    def _check_and_advise_preprocessing(
        self,
        file_path: str,
        query: str,
        session_id: str,
        status_callback=None,
    ) -> Optional[Dict[str, Any]]:
        existing = self._get_session_preprocess_config(session_id)
        if existing is not None and existing.get("checked") is True:
            cached_payload = self._normalize_preprocess_payload(existing.get("last_issues")) or {
                "auto_applied": [],
                "ask_issues": [],
                "inform_issues": [],
            }
            if existing.get("requires_confirmation"):
                self._sync_data_engine_preprocess_state(session_id, data_engine=None)
                if status_callback:
                    status_callback("status", {"message": "这份表格还有待确认的调整，我先把可调预览重新打开。"})
                    status_callback("tool", {"name": "preprocess_data", "status": "done"})
                    if cached_payload:
                        status_callback("preprocessing_issues", cached_payload)
                return {
                    **cached_payload,
                    "requires_confirmation": True,
                } if cached_payload else {
                    "auto_applied": [],
                    "ask_issues": [],
                    "inform_issues": [],
                    "requires_confirmation": True,
                }
            if status_callback:
                status_callback("status", {"message": "正在读取已确认的数据调整..."})
            self._sync_data_engine_preprocess_state(
                session_id,
                data_engine=self.data_engine if self.data_engine is not None else None,
            )
            if status_callback and (existing.get("fixes") or []):
                status_callback("status", {"message": "已沿用当前会话的数据调整设置"})
                status_callback("tool", {"name": "preprocess_data", "status": "done"})
            return None

        data_engine = self._ensure_data_engine()
        if not hasattr(data_engine, "load_data") or not hasattr(data_engine, "preprocessor"):
            logger.info("当前数据引擎不支持预处理诊断，跳过 preprocessing advisor")
            return None

        if status_callback:
            status_callback("status", {"message": "正在检查数据格式..."})
            status_callback("tool", {"name": "preprocess_data", "status": "running"})

        try:
            df = data_engine.load_data(file_path)
        except Exception as exc:
            logger.warning(f"预处理诊断加载文件失败，跳过: {exc}")
            if status_callback:
                status_callback("tool", {
                    "name": "preprocess_data",
                    "status": "error",
                    "errorMsg": "读取数据失败，无法执行预处理检查",
                })
            return None

        preprocessor = getattr(data_engine, "preprocessor", None)
        if preprocessor is None or not hasattr(preprocessor, "llm_diagnose_and_evaluate"):
            if status_callback:
                status_callback("tool", {
                    "name": "preprocess_data",
                    "status": "error",
                    "errorMsg": "当前环境未启用预处理能力",
                })
            return None

        if status_callback:
            status_callback("status", {"message": "正在识别表头、时间列和异常结构..."})

        evaluated = preprocessor.llm_diagnose_and_evaluate(df, query)

        auto_applied: List[Dict[str, Any]] = []
        ask_issues: List[Dict[str, Any]] = []
        inform_issues: List[Dict[str, Any]] = []
        persisted_fixes: List[Dict[str, Any]] = []
        pending_confirmations: List[Dict[str, Any]] = []
        suggested_fixes: List[Dict[str, Any]] = []

        for issue in evaluated:
            payload = issue.to_payload() if hasattr(issue, "to_payload") else self._normalize_preprocess_issue(issue)
            decision = getattr(issue, "decision", None)
            if decision is None and isinstance(issue, dict):
                decision = issue.get("decision")
            if decision is None:
                decision = payload.get("decision")
            decision = str(decision or "").strip().lower()
            fix_entry = self._build_fix_entry_from_issue(payload)

            if decision == "auto":
                auto_applied.append(payload)
                if fix_entry is not None:
                    persisted_fixes.append(fix_entry)
            elif decision == "ask":
                ask_issues.append(payload)
                pending_confirmations.append(payload)
            elif decision == "inform":
                inform_issues.append(payload)
                suggested_fixes.append(payload)

        payload = {
            "auto_applied": auto_applied,
            "ask_issues": ask_issues,
            "inform_issues": inform_issues,
            "requires_confirmation": bool(ask_issues),
        }

        self._save_session_preprocess_config(
            session_id,
            {
                "checked": True,
                "fixes": persisted_fixes,
                "pending_confirmations": pending_confirmations,
                "suggested_fixes": suggested_fixes,
                "requires_confirmation": bool(ask_issues),
                "last_issues": payload if (auto_applied or ask_issues or inform_issues) else {},
            },
        )
        self._sync_data_engine_preprocess_state(session_id, data_engine=data_engine)

        if status_callback:
            if auto_applied:
                status_callback(
                    "status",
                    {"message": "已自动修复：" + "；".join(item["user_message"] for item in auto_applied)},
                )
            if auto_applied or ask_issues or inform_issues:
                if ask_issues:
                    status_callback("status", {"message": "发现需要你确认的结构调整，先看一下预处理卡片。"})
                status_callback("preprocessing_issues", payload)
            status_callback("tool", {"name": "preprocess_data", "status": "done"})

        if auto_applied or ask_issues or inform_issues:
            return payload
        return None

    def _derive_route_capabilities(
        self,
        query: str,
        intent: IntentType,
        route_info: Dict[str, Any],
        has_file: bool,
    ) -> Dict[str, Any]:
        """
        兼容新旧路由结构，推断 mixed 编排所需能力信号。

        当 router 尚未返回 needs_kb/needs_data 时，使用轻量关键词兜底，
        避免 mixed 能力被并行开发阻塞。
        """
        needs_kb = route_info.get("needs_kb")
        needs_data = route_info.get("needs_data")
        mix_mode = route_info.get("mix_mode")

        normalized = query.lower()
        kb_keywords = (
            "制度", "流程", "规则", "政策", "规范", "口径",
            "依据", "标准", "阈值", "要求", "报销", "请假",
        )
        data_keywords = (
            "分析", "统计", "图表", "趋势", "异常", "核查",
            "检查", "对比", "数据", "表", "报表", "明细",
            "记录", "csv", "excel", "xlsx",
        )
        keyword_mixed = (
            any(keyword in normalized for keyword in kb_keywords)
            and any(keyword in normalized for keyword in data_keywords)
        )

        if needs_kb is None:
            needs_kb = intent == IntentType.RAG or keyword_mixed
        if needs_data is None:
            needs_data = intent == IntentType.DATA or (keyword_mixed and has_file)

        # 无文件时，只要语义上明确是“按规则分析数据”，也允许进入 mixed waiting 分支
        if keyword_mixed and has_file is False:
            needs_data = True

        if mix_mode is None and needs_kb and needs_data:
            mix_mode = "kb_then_data"

        return {
            "needs_kb": bool(needs_kb),
            "needs_data": bool(needs_data),
            "mix_mode": mix_mode,
        }

    def _apply_low_confidence_route_fallback(
        self,
        query: str,
        intent: IntentType,
        route_info: Dict[str, Any],
        *,
        has_file: bool,
    ) -> Tuple[IntentType, Dict[str, Any]]:
        """
        Apply a conservative fallback for low-confidence CHAT routes.

        When a file-backed data analysis request is misclassified as CHAT with
        low confidence, prefer routing it back to DATA to avoid skipping the
        analysis path.
        """
        confidence = route_info.get("confidence")
        try:
            confidence = float(confidence)
        except (TypeError, ValueError):
            return intent, route_info

        normalized = query.lower()

        if intent != IntentType.CHAT or confidence >= 0.65 or not has_file:
            return intent, route_info

        data_keywords = (
            "分析", "统计", "图表", "趋势", "异常", "核查",
            "检查", "对比", "数据", "表", "报表", "明细",
            "记录", "环比", "同比", "折线图", "柱状图",
        )
        if not any(keyword in normalized for keyword in data_keywords):
            return intent, route_info

        logger.info("低置信 CHAT 命中数据词且会话有文件，降级为 DATA 处理")
        return (
            IntentType.DATA,
            {
                **route_info,
                "primary": IntentType.DATA.value,
                "needs_data": True,
                "route_reason": "low_confidence_chat_demoted_to_data",
            },
        )

    def _build_business_context(self, query: str, kb_result: Dict[str, Any]) -> str:
        """将知识库结果压缩为可注入数据分析的业务上下文。"""
        answer = (kb_result.get("answer") or "").strip()
        if len(answer) > 1200:
            answer = answer[:1200] + "…（规则摘要已截断）"
        sources = kb_result.get("sources", []) or []
        sources_line = f"来源文档：{'、'.join(sources)}" if sources else "来源文档：未提供"

        return (
            "以下是与本次数据分析直接相关的企业规则/口径摘要，请在分析图表规划、指标解释和结论撰写时优先参考，"
            "不要与其冲突。\n"
            f"用户问题：{query}\n"
            f"{sources_line}\n"
            f"规则摘要：{answer}"
        )

    @staticmethod
    def _resolve_dispatch_intent(intent: IntentType, capabilities: Dict[str, Any]) -> IntentType:
        if capabilities.get("needs_kb") and capabilities.get("needs_data"):
            return IntentType.MIXED
        return intent

    def _apply_ner_guard(
        self,
        result: Dict[str, Any],
        session_metadata: Optional[Dict[str, Any]],
    ) -> None:
        """对最终回答执行 NER Guard 命名实体校验（PRD 4.29 Sub-A2）。

        - 仅当会话绑定了 dataspace_id 且 SemanticStore 可用时启用，
          否则直接 skip（不影响纯聊天/无 KB 场景）。
        - 起步策略：未命中只 mark + 写入 result["ner_guard"] 元信息，不阻断回复。
        - 回炉重生成接口预留（reject_enabled 默认 False）。
        """
        if not isinstance(result, dict):
            return
        if result.get("status") not in ("success", "waiting"):
            return

        space_id = None
        if isinstance(session_metadata, dict):
            sid = session_metadata.get("dataspace_id")
            if isinstance(sid, str) and sid.strip():
                space_id = sid.strip()
        if not space_id:
            return  # 无 KB 上下文，跳过；result 不变

        try:
            from src.services.knowledge_base import SemanticStore
            from src.services import ner_guard as _ner_guard
        except Exception as exc:  # noqa: BLE001
            logger.warning("[NERGuard] 模块加载失败，跳过校验: %s", exc)
            return

        try:
            store = SemanticStore(space_id)
        except Exception as exc:  # noqa: BLE001
            logger.warning("[NERGuard] SemanticStore(%s) 初始化失败: %s", space_id, exc)
            return

        text = result.get("response") or result.get("answer") or ""
        if not text:
            return

        try:
            outcome = _ner_guard.validate(text=text, semantic_store=store)
        except Exception as exc:  # noqa: BLE001
            logger.warning("[NERGuard] 校验异常，跳过: %s", exc, exc_info=True)
            return

        result["ner_guard"] = outcome.to_dict()
        if outcome.action == "mark" and outcome.marked_text and outcome.marked_text != text:
            result["response"] = outcome.marked_text
            result["answer"] = outcome.marked_text

    def _apply_grounding_verifier(
        self,
        result: Dict[str, Any],
        session_metadata: Optional[Dict[str, Any]],
    ) -> None:
        """对最终回答执行 GroundingVerifier 事实校验（PRD 4.29 Sub-B2/B3）。

        - 有 fact_card → 跑规则 + LLM 兜底级联校验
        - 无 fact_card → 仅跑野生数字白名单扫描（B1/B3 兜底场景）
        - 起步策略：未验证内容 mark + 写入 result["grounding"]，不阻断回复；
          should_regenerate 为 True 时仅记录元信息，回炉重生成接口预留
        """
        if not isinstance(result, dict):
            return
        if result.get("status") not in ("success", "waiting"):
            return

        text = result.get("response") or result.get("answer") or ""
        if not text:
            return

        # 解析事实卡（来自 data_engine.execute_analysis）
        fact_card_obj = None
        fact_card_payload = result.get("fact_card")
        if isinstance(fact_card_payload, dict):
            try:
                from src.services import fact_card as _fc
                fact_card_obj = _fc.FactCard.from_dict(fact_card_payload)
            except Exception as exc:  # noqa: BLE001
                logger.warning("[GroundingVerifier] fact_card schema 解析失败: %s", exc)
                fact_card_obj = None

        # 收集可用 DataFrame：当前 result 中的 result_df / 表格 dfs（若可解析）
        result_df = None
        extra_dfs: List[Any] = []
        try:
            tables = result.get("tables") or []
            for path in tables:
                if not isinstance(path, str):
                    continue
                try:
                    import pandas as _pd
                    lower = path.lower()
                    if lower.endswith(".parquet"):
                        df_t = _pd.read_parquet(path)
                    elif lower.endswith(".csv"):
                        df_t = _pd.read_csv(path)
                    else:
                        continue
                    extra_dfs.append(df_t)
                    if result_df is None:
                        result_df = df_t
                except Exception as exc:  # noqa: BLE001
                    logger.debug("[GroundingVerifier] 读取表 %s 失败: %s", path, exc)
        except Exception:  # noqa: BLE001
            pass

        # 没有事实卡也没有任何 df 时直接 skip（无对账材料）
        if fact_card_obj is None and not extra_dfs and result_df is None:
            return

        # SemanticStore 可选
        store = None
        space_id = None
        if isinstance(session_metadata, dict):
            sid = session_metadata.get("dataspace_id")
            if isinstance(sid, str) and sid.strip():
                space_id = sid.strip()
        if space_id:
            try:
                from src.services.knowledge_base import SemanticStore
                store = SemanticStore(space_id)
            except Exception as exc:  # noqa: BLE001
                logger.debug("[GroundingVerifier] SemanticStore 初始化跳过: %s", exc)

        try:
            from src.services import grounding_verifier as _gv
            outcome = _gv.verify(
                fact_card=fact_card_obj,
                result_df=result_df,
                rendered_text=text,
                extra_dfs=extra_dfs or None,
                semantic_store=store,
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning("[GroundingVerifier] 校验异常，跳过: %s", exc, exc_info=True)
            return

        result["grounding"] = outcome.to_dict()
        # 仅在确实有变更时覆盖文本，避免破坏原 response_blocks
        if outcome.marked_text and outcome.marked_text != text:
            result["response"] = outcome.marked_text
            result["answer"] = outcome.marked_text

        # PRD 4.29 阶段 D · Sub-D1：写 grounding_events，喂仪表盘
        try:
            from src.services import grounding_metrics
            grounding_metrics.record_grounding_event(
                grounding=outcome.to_dict(),
                dataspace_id=space_id,
                session_id=result.get("session_id"),
                intent=str(result.get("intent") or ""),
                source="live",
            )
        except Exception as exc:  # noqa: BLE001
            logger.debug("[GroundingVerifier] metrics 写入失败: %s", exc)

        # PRD 4.29 阶段 D · Sub-D4：把 GroundingVerifier 不通过的事实当作一条 sanity 事件
        # 起步将该 issue 写入 sanity_events，便于阶段 D 仪表盘统一统计触发率
        try:
            from src.services import grounding_metrics
            wild_unverified_n = len(outcome.wild_numbers_unverified or [])
            if outcome.unverified > 0 or wild_unverified_n > 0:
                if outcome.miss_ratio >= 0.30 or wild_unverified_n >= 2:
                    severity = "warn"
                else:
                    severity = "info"
                grounding_metrics.record_sanity_event(
                    rule_kind="grounding_unverified",
                    severity=severity,
                    description=(
                        f"事实卡未验证 {outcome.unverified}/{outcome.total_claims} 条；"
                        f"野生数字 {wild_unverified_n}/{len(outcome.wild_numbers or [])} 未在结果中找到"
                    ),
                    dataspace_id=space_id,
                    session_id=result.get("session_id"),
                    source="live",
                )
        except Exception as exc:  # noqa: BLE001
            logger.debug("[GroundingVerifier] sanity 事件写入失败: %s", exc)

    def _record_sanity_issues_to_metrics(
        self,
        result: Dict[str, Any],
        session_metadata: Optional[Dict[str, Any]],
    ) -> None:
        """把 Agent 已经收集的 sanity_issues 落到指标库（PRD 4.29 Sub-D3）。

        - 数据来源：result["sanity_issues"]（由 agent.py 的 ResultSanityChecker 产出）
        - 严格只读、失败不阻断
        """
        if not isinstance(result, dict):
            return
        issues = result.get("sanity_issues")
        if not isinstance(issues, list) or not issues:
            return

        space_id = None
        if isinstance(session_metadata, dict):
            sid = session_metadata.get("dataspace_id")
            if isinstance(sid, str) and sid.strip():
                space_id = sid.strip()
        session_id = result.get("session_id")

        try:
            from src.services import grounding_metrics
        except Exception as exc:  # noqa: BLE001
            logger.debug("[Sanity] grounding_metrics 加载失败: %s", exc)
            return

        for issue in issues:
            if not isinstance(issue, dict):
                continue
            kind = issue.get("kind")
            sev = issue.get("severity") or "info"
            desc = issue.get("description") or ""
            if not kind:
                continue
            try:
                grounding_metrics.record_sanity_event(
                    rule_kind=str(kind),
                    severity=str(sev),
                    description=str(desc),
                    dataspace_id=space_id,
                    session_id=session_id,
                    source="live",
                )
            except Exception as exc:  # noqa: BLE001
                logger.debug("[Sanity] 单条事件写入失败 kind=%s: %s", kind, exc)

    def _build_mixed_partial_success(
        self,
        *,
        data_result: Dict[str, Any],
        query: str,
        kb_error: str,
        tool_calls_log: List[Dict[str, Any]],
        domain: Optional[str],
        logic: Optional[str],
        kb_sources: Optional[List[str]] = None,
    ) -> Dict[str, Any]:
        base_response = (data_result.get("response") or data_result.get("answer") or "").strip()
        mixed_response = (
            f"数据分析结果：\n{base_response}\n\n"
            f"补充说明：已完成数据分析，但在查询制度/业务口径时失败（{kb_error or '未知错误'}），"
            "因此暂时无法完成规则核对。"
        )
        response_blocks = list(data_result.get("response_blocks", []) or [])
        response_blocks.extend(
            build_response_blocks_from_markdown(
                f"补充说明：已完成数据分析，但在查询制度/业务口径时失败（{kb_error or '未知错误'}），因此暂时无法完成规则核对。"
            )
        )
        return {
            **data_result,
            "status": "success",
            "intent": IntentType.MIXED.value,
            "query": query,
            "type": "混合分析",
            "response": mixed_response,
            "answer": mixed_response,
            "sources": kb_sources or [],
            "tool_calls_log": tool_calls_log,
            "response_blocks": response_blocks or build_response_blocks_from_markdown(mixed_response),
            "logic": logic,
            "domain": domain,
            "timestamp": datetime.now().isoformat(),
        }

    @staticmethod
    def _query_mentions_visual_memory_reuse(query: str) -> bool:
        normalized = str(query or "").lower()
        keywords = (
            "上次", "之前", "前面", "那张图", "这个图", "那份分析",
            "沿用", "继续", "对比之前", "拿出来", "复用", "图表",
        )
        return any(keyword in normalized for keyword in keywords)

    @staticmethod
    def _history_has_visual_memory(history: List[Dict[str, Any]]) -> bool:
        for message in history:
            metadata = message.get("metadata") or {}
            if metadata.get("charts") or metadata.get("response_blocks") or metadata.get("chart_plan"):
                return True
        return False

    @staticmethod
    def _drop_current_query_from_history(
        history: Optional[List[Dict[str, Any]]],
        query: str,
    ) -> List[Dict[str, Any]]:
        messages = list(history or [])
        if not messages:
            return messages

        latest_message = messages[-1]
        if (
            latest_message.get("role") == "user"
            and latest_message.get("content") == query
        ):
            messages.pop()
        return messages

    @staticmethod
    def _merge_asset_items(
        existing_items: Optional[List[Dict[str, Any]]],
        generated_items: Optional[List[Dict[str, Any]]],
        *,
        key_fields: Tuple[str, ...],
    ) -> List[Dict[str, Any]]:
        merged: List[Dict[str, Any]] = []
        seen = set()
        for items in (existing_items, generated_items):
            if not isinstance(items, list):
                continue
            for item in items:
                if not isinstance(item, dict):
                    continue
                key = tuple(item.get(field) for field in key_fields)
                if all(part is None for part in key):
                    key = ("__fallback__", json.dumps(item, ensure_ascii=False, sort_keys=True, default=str))
                if key in seen:
                    continue
                seen.add(key)
                merged.append(item)
        return merged

    def _analyze_with_optional_business_context(
        self,
        data_engine: "DataAnalysisEngine",
        file_path: str,
        query: str,
        *,
        domain: Optional[str],
        logic: Optional[str],
        business_context: str,
    ) -> Dict[str, Any]:
        """
        兼容 data_engine 新旧签名。

        若 analyze 已支持 business_context，则显式传入；否则平滑回退到旧接口。
        """
        analyze_sig = inspect.signature(data_engine.analyze)
        if "business_context" in analyze_sig.parameters:
            return data_engine.analyze(
                file_path,
                query,
                domain=domain,
                logic=logic,
                business_context=business_context,
            )
        return data_engine.analyze(file_path, query, domain=domain, logic=logic)

    def _handle_mixed_query(
        self,
        query: str,
        session_id: str,
        *,
        file_path: Optional[str],
        route_info: Dict[str, Any],
        status_callback=None,
        user_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        最小 mixed 编排：优先 kb_then_data。

        先查询企业规则/口径，再将规则摘要作为 business_context 注入数据分析链路。
        无文件时返回等待态，同时保留规则摘要给用户。
        """
        if route_info.get("mix_mode") == "data_then_kb":
            return self._handle_mixed_data_then_kb(
                query=query,
                session_id=session_id,
                file_path=file_path,
                route_info=route_info,
                status_callback=status_callback,
                user_id=user_id,
            )

        self.current_state = WorkflowState.PROCESSING
        logger.info("处理 MIXED 查询: %s", query)

        domain = route_info.get("domain")
        logic = route_info.get("logic")
        tool_calls_log: List[Dict[str, Any]] = []

        if status_callback:
            status_callback("status", {"message": "先查询相关制度与业务口径..."})
            status_callback("tool", {"name": "query_knowledge_base", "status": "running"})

        kb_result = self._ask_knowledge_base(query, user_id=user_id)
        kb_success = kb_result.get("status") == "success"
        kb_error = kb_result.get("error")
        tool_calls_log.append({
            "name": "query_knowledge_base",
            "args": {"query": query},
            "status": "success" if kb_success else "error",
            **({"error": kb_error} if kb_error else {}),
        })

        if status_callback:
            event = {"name": "query_knowledge_base", "status": "done" if kb_success else "error"}
            if kb_error:
                event["errorMsg"] = kb_error
            status_callback("tool", event)

        if not kb_success:
            if file_path:
                if status_callback:
                    status_callback("status", {"message": "制度/口径查询失败，先退回到纯数据分析结果..."})
                    status_callback("tool", {"name": "analyze_data", "status": "running"})

                data_engine = self._ensure_data_engine()
                self._sync_data_engine_preprocess_state(session_id, data_engine=data_engine)
                data_result = self._analyze_with_optional_business_context(
                    data_engine,
                    file_path,
                    query,
                    domain=domain,
                    logic=logic,
                    business_context="",
                )
                data_success = data_result.get("status") == "success"
                data_error = data_result.get("error")
                tool_calls_log.append({
                    "name": "analyze_data",
                    "args": {
                        "file_path": file_path,
                        "query": query,
                        "domain": domain,
                        "logic": logic,
                    },
                    "status": "success" if data_success else "error",
                    **({"error": data_error} if data_error else {}),
                })
                if status_callback:
                    tool_event = {"name": "analyze_data", "status": "done" if data_success else "error"}
                    if data_error:
                        tool_event["errorMsg"] = data_error
                    status_callback("tool", tool_event)

                if data_success:
                    self.current_state = WorkflowState.SUCCESS
                    return self._build_mixed_partial_success(
                        data_result=data_result,
                        query=query,
                        kb_error=kb_error or "知识库查询失败",
                        tool_calls_log=tool_calls_log,
                        domain=domain,
                        logic=logic,
                    )

            self.current_state = WorkflowState.ERROR
            return {
                "status": "error",
                "intent": IntentType.MIXED.value,
                "query": query,
                "type": "混合分析",
                "error": kb_error or "知识库查询失败",
                "timestamp": datetime.now().isoformat(),
                "session_id": session_id,
                "tool_calls_log": tool_calls_log,
                "sources": [],
                "logic": logic,
                "domain": domain,
            }

        business_context = self._build_business_context(query, kb_result)
        kb_answer = (kb_result.get("answer") or "").strip()
        kb_sources = kb_result.get("sources", []) or []

        if not file_path:
            self.current_state = WorkflowState.WAITING_FILE
            response = (
                "我先查到了和这次分析相关的制度/业务口径：\n\n"
                f"{kb_answer}\n\n"
                "如果你要我继续按这套规则核查数据，请上传 Excel 或 CSV 文件，我会继续做混合分析。"
            )
            return {
                "status": "waiting",
                "intent": IntentType.MIXED.value,
                "query": query,
                "type": "混合分析",
                "message": "请上传 Excel 或 CSV 文件，我会按检索到的规则继续分析数据",
                "accepted_formats": [".xlsx", ".xls", ".csv"],
                "response": response,
                "answer": response,
                "sources": kb_sources,
                "tool_calls_log": tool_calls_log,
                "response_blocks": build_response_blocks_from_markdown(response),
                "logic": logic,
                "domain": domain,
                "timestamp": datetime.now().isoformat(),
                "session_id": session_id,
            }

        data_engine = self._ensure_data_engine()
        self._sync_data_engine_preprocess_state(session_id, data_engine=data_engine)

        if status_callback:
            status_callback("status", {"message": "正在结合规则分析数据..."})
            status_callback("tool", {"name": "analyze_data", "status": "running"})

        data_result = self._analyze_with_optional_business_context(
            data_engine,
            file_path,
            query,
            domain=domain,
            logic=logic,
            business_context=business_context,
        )
        data_success = data_result.get("status") == "success"
        data_error = data_result.get("error")
        tool_calls_log.append({
            "name": "analyze_data",
            "args": {
                "file_path": file_path,
                "query": query,
                "domain": domain,
                "logic": logic,
            },
            "status": "success" if data_success else "error",
            **({"error": data_error} if data_error else {}),
        })

        if status_callback:
            event = {"name": "analyze_data", "status": "done" if data_success else "error"}
            if data_error:
                event["errorMsg"] = data_error
            status_callback("tool", event)

        if not data_success:
            self.current_state = WorkflowState.ERROR
            return {
                "status": "error",
                "intent": IntentType.MIXED.value,
                "query": query,
                "type": "混合分析",
                "error": data_error or "数据分析失败",
                "answer": kb_answer,
                "sources": kb_sources,
                "tool_calls_log": tool_calls_log,
                "logic": logic,
                "domain": domain,
                "timestamp": datetime.now().isoformat(),
                "session_id": session_id,
            }

        mixed_intro = "规则依据摘要：\n" + kb_answer if kb_answer else ""
        data_response = data_result.get("response") or data_result.get("answer") or ""
        if mixed_intro and data_response:
            mixed_response = f"{mixed_intro}\n\n基于上述规则的数据分析结果：\n{data_response}"
        else:
            mixed_response = data_response or mixed_intro

        kb_blocks = build_response_blocks_from_markdown(mixed_intro) if mixed_intro else []
        data_blocks = list(data_result.get("response_blocks", []) or [])
        mixed_blocks = kb_blocks + (
            [*build_response_blocks_from_markdown("基于上述规则的数据分析结果：")] + data_blocks
            if mixed_intro and data_blocks
            else data_blocks
        )

        self.current_state = WorkflowState.SUCCESS
        return {
            **data_result,
            "status": "success",
            "intent": IntentType.MIXED.value,
            "type": "混合分析",
            "response": mixed_response,
            "answer": mixed_response,
            "sources": kb_sources,
            "tool_calls_log": tool_calls_log,
            "response_blocks": mixed_blocks or data_result.get("response_blocks"),
            "domain": domain,
            "logic": logic,
            "session_id": session_id,
            "timestamp": datetime.now().isoformat(),
        }

    def _handle_mixed_data_then_kb(
        self,
        query: str,
        session_id: str,
        *,
        file_path: Optional[str],
        route_info: Dict[str, Any],
        status_callback=None,
        user_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        """先分析数据，再基于数据发现补充制度/规则核验。"""
        self.current_state = WorkflowState.PROCESSING
        logger.info("处理 MIXED 查询（data_then_kb）: %s", query)

        domain = route_info.get("domain")
        logic = route_info.get("logic")
        tool_calls_log: List[Dict[str, Any]] = []

        if not file_path:
            self.current_state = WorkflowState.WAITING_FILE
            response = (
                "要先做数据分析再核对制度/业务口径，请先上传 Excel 或 CSV 文件。\n\n"
                "收到文件后，我会先定位异常或关键指标，再去匹配相关规则并给出结论。"
            )
            return {
                "status": "waiting",
                "intent": IntentType.MIXED.value,
                "query": query,
                "type": "混合分析",
                "message": "请上传 Excel 或 CSV 文件，我会先分析数据再结合规则校验",
                "accepted_formats": [".xlsx", ".xls", ".csv"],
                "response": response,
                "answer": response,
                "sources": [],
                "tool_calls_log": tool_calls_log,
                "response_blocks": build_response_blocks_from_markdown(response),
                "logic": logic,
                "domain": domain,
                "timestamp": datetime.now().isoformat(),
                "session_id": session_id,
            }

        data_engine = self._ensure_data_engine()
        self._sync_data_engine_preprocess_state(session_id, data_engine=data_engine)

        if status_callback:
            status_callback("status", {"message": "先分析数据中的异常与关键指标..."})
            status_callback("tool", {"name": "analyze_data", "status": "running"})

        data_result = self._analyze_with_optional_business_context(
            data_engine,
            file_path,
            query,
            domain=domain,
            logic=logic,
            business_context="",
        )
        data_success = data_result.get("status") == "success"
        data_error = data_result.get("error")
        tool_calls_log.append({
            "name": "analyze_data",
            "args": {
                "file_path": file_path,
                "query": query,
                "domain": domain,
                "logic": logic,
            },
            "status": "success" if data_success else "error",
            **({"error": data_error} if data_error else {}),
        })

        if status_callback:
            event = {"name": "analyze_data", "status": "done" if data_success else "error"}
            if data_error:
                event["errorMsg"] = data_error
            status_callback("tool", event)

        if not data_success:
            self.current_state = WorkflowState.ERROR
            return {
                "status": "error",
                "intent": IntentType.MIXED.value,
                "query": query,
                "type": "混合分析",
                "error": data_error or "数据分析失败",
                "sources": [],
                "tool_calls_log": tool_calls_log,
                "logic": logic,
                "domain": domain,
                "timestamp": datetime.now().isoformat(),
                "session_id": session_id,
            }

        data_response = (data_result.get("response") or data_result.get("answer") or "").strip()
        kb_query = query
        if data_response:
            kb_query = (
                f"{query}\n\n"
                "以下是这次数据分析得到的关键发现，请优先检索与这些发现相关的制度、规则、阈值或审批要求：\n"
                f"{data_response[:800]}"
            )

        if status_callback:
            status_callback("status", {"message": "正在补充相关制度与业务口径..."})
            status_callback("tool", {"name": "query_knowledge_base", "status": "running"})

        kb_result = self._ask_knowledge_base(kb_query, user_id=user_id)
        kb_success = kb_result.get("status") == "success"
        kb_error = kb_result.get("error")
        tool_calls_log.append({
            "name": "query_knowledge_base",
            "args": {"query": query},
            "status": "success" if kb_success else "error",
            **({"error": kb_error} if kb_error else {}),
        })

        if status_callback:
            event = {"name": "query_knowledge_base", "status": "done" if kb_success else "error"}
            if kb_error:
                event["errorMsg"] = kb_error
            status_callback("tool", event)

        if not kb_success:
            self.current_state = WorkflowState.SUCCESS
            return self._build_mixed_partial_success(
                data_result=data_result,
                query=query,
                kb_error=kb_error or "未知错误",
                tool_calls_log=tool_calls_log,
                domain=domain,
                logic=logic,
            )

        kb_answer = (kb_result.get("answer") or "").strip()
        kb_sources = kb_result.get("sources", []) or []
        kb_intro = "相关制度/口径依据：\n" + kb_answer if kb_answer else ""

        if data_response and kb_intro:
            mixed_response = f"数据分析结果：\n{data_response}\n\n{kb_intro}"
        else:
            mixed_response = data_response or kb_intro

        mixed_blocks = list(data_result.get("response_blocks", []) or [])
        if kb_intro:
            mixed_blocks = mixed_blocks + build_response_blocks_from_markdown(kb_intro)

        self.current_state = WorkflowState.SUCCESS
        return {
            **data_result,
            "status": "success",
            "intent": IntentType.MIXED.value,
            "type": "混合分析",
            "response": mixed_response,
            "answer": mixed_response,
            "sources": kb_sources,
            "tool_calls_log": tool_calls_log,
            "response_blocks": mixed_blocks or data_result.get("response_blocks"),
            "domain": domain,
            "logic": logic,
            "session_id": session_id,
            "timestamp": datetime.now().isoformat(),
        }
    
    def _handle_data_query(self, query: str, session_id: str = None) -> Dict[str, Any]:
        """
        兼容旧版 Streamlit 入口的 DATA 处理路径。

        新的主链路已经统一走 process_query() -> Agent / mixed 编排；
        这里保留是为了兼容 src/main.py 等历史直接调用场景。
        
        Args:
            query: 用户查询
            session_id: 会话ID
            
        Returns:
            处理结果或等待状态
        """
        if session_id is None:
            session_id = self.current_session_id
        
        try:
            self.current_state = WorkflowState.PROCESSING
            logger.info(f"处理 DATA 查询: {query}")
            
            uploaded_file = self.context_manager.get_session_file(session_id)
            
            if not uploaded_file:
                logger.warning("未上传文件，等待用户上传")
                self.current_state = WorkflowState.WAITING_FILE
                
                return {
                    "status": "waiting",
                    "intent": IntentType.DATA.value,
                    "query": query,
                    "type": "数据分析",
                    "message": "请上传 Excel 或 CSV 文件，我会帮你分析数据",
                    "accepted_formats": [".xlsx", ".xls", ".csv"],
                    "timestamp": datetime.now().isoformat(),
                    "session_id": session_id
                }
            
            if not os.path.exists(uploaded_file):
                logger.error("上传的文件已被删除或移动")
                self.clear_uploaded_file(session_id)
                self.current_state = WorkflowState.WAITING_FILE
                
                return {
                    "status": "waiting",
                    "intent": IntentType.DATA.value,
                    "query": query,
                    "type": "数据分析",
                    "message": "上传的文件已被删除，请重新上传文件",
                    "timestamp": datetime.now().isoformat(),
                    "session_id": session_id
                }
            
            # 从最近的意图分类结果中提取 domain/logic（若有）
            ir = self._last_intent_result
            domain = ir.domain if ir else None
            logic  = ir.logic  if ir else None
            data_engine = self._ensure_data_engine()
            self._sync_data_engine_preprocess_state(session_id, data_engine=data_engine)

            logger.info(f"分析文件: {uploaded_file} (domain={domain}, logic={logic})")
            result = data_engine.analyze(uploaded_file, query, domain=domain, logic=logic)
            
            self.current_state = WorkflowState.SUCCESS
            
            result["intent"]  = IntentType.DATA.value
            result["type"]    = "数据分析"
            result["file"]    = uploaded_file
            result["timestamp"] = datetime.now().isoformat()
            result["session_id"] = session_id
            result["domain"]  = domain
            result["logic"]   = logic
            
            return result
        
        except Exception as e:
            logger.error(f"DATA 查询处理失败: {str(e)}")
            self.current_state = WorkflowState.ERROR
            
            return {
                "status": "error",
                "intent": IntentType.DATA.value,
                "query": query,
                "type": "数据分析",
                "file": self.context_manager.get_session_file(session_id),
                "error": str(e),
                "timestamp": datetime.now().isoformat(),
                "session_id": session_id
            }

    def _finalize_evidence(
        self,
        result: Dict[str, Any],
        *,
        assistant_message_id: int,
        session_id: str,
        user_id: Optional[str],
    ) -> None:
        draft = result.pop("_evidence_draft", None)
        if not isinstance(draft, dict):
            return

        from src.services.evidence_pack import EvidencePack

        resolved_user_id = user_id
        if not resolved_user_id:
            session = self.context_manager.db.get_session(session_id)
            resolved_user_id = str((session or {}).get("user_id") or "unknown")

        artifacts = {
            "charts": [
                item.get("url") or item.get("filename", "")
                for item in (result.get("chart_items") or [])
                if isinstance(item, dict)
            ],
            "tables": [
                item.get("url") or item.get("filename", "")
                for item in (result.get("table_items") or [])
                if isinstance(item, dict)
            ],
            "downloads": [
                result["db_query_export"].get("download_url", "")
            ] if isinstance(result.get("db_query_export"), dict) else [],
        }
        try:
            pack_id = EvidencePack.create(
                session_id=session_id,
                message_id=str(assistant_message_id),
                user_id=str(resolved_user_id),
                verified=bool(draft.get("verified")),
                execution_mode=str(draft.get("execution_mode") or "unknown"),
                tool_calls_log=list(draft.get("tool_calls_log") or []),
                artifacts=artifacts,
                model_version=str(draft.get("model_version") or ""),
                error_info=draft.get("error_info"),
                data_fingerprint=draft.get("data_fingerprint"),
                sql_lineage=draft.get("sql_lineage"),
                database=self.context_manager.db,
            )
            result["pack_id"] = pack_id
        except Exception as exc:  # noqa: BLE001
            result["verified"] = False
            result["evidence_error"] = str(exc)
            logger.warning("Evidence 写入失败，答案保留为未验证: %s", exc)
    
    def process_query(
        self,
        query: str,
        session_id: str = None,
        status_callback=None,
        user_id: Optional[str] = None,
        # model_preset: "fast"(默认) | "deep" | "pro"
        # deep_thinking=True 会被上游 chat.py 映射为 "deep"
        model_preset: str = "fast",
        cancel_event: Optional[Any] = None,
    ) -> Dict[str, Any]:
        """Compatibility entrypoint retained while callers migrate to QueryRuntime."""
        return self._process_query_legacy(
            query,
            session_id,
            status_callback,
            user_id,
            model_preset,
            cancel_event,
        )

    def _process_query_legacy(
        self,
        query: str,
        session_id: str = None,
        status_callback=None,
        user_id: Optional[str] = None,
        model_preset: str = "fast",
        cancel_event: Optional[Any] = None,
    ) -> Dict[str, Any]:
        """
        处理用户查询的主流程。

        完整流程：
        1. 保存用户消息到会话
        2. 获取上传文件和会话历史
        3. 根据意图与能力信号分流到聊天、知识库、mixed 编排或 Agent
        4. 保存助手回复到会话
        5. 返回结果

        Args:
            query: 用户查询文本
            session_id: 会话ID，默认当前会话

        Returns:
            处理结果字典
        """
        if session_id is None:
            session_id = self.current_session_id
        elif user_id is not None:
            self._require_session(session_id, user_id=user_id)

        try:
            logger.info(f"开始处理查询: {query} (会话: {session_id})")
            self.current_state = WorkflowState.PROCESSING

            if status_callback:
                status_callback("status", {"message": "正在思考..."})

            # 保存用户消息
            self.context_manager.add_message(
                role="user",
                content=query,
                session_id=session_id
            )

            # 获取会话关联的文件
            file_path = self.context_manager.get_session_file(session_id, user_id=user_id)
            session_metadata = self._get_session_metadata(session_id, user_id=user_id)
            if user_id is not None:
                user = self.get_user(user_id)
                if user:
                    session_metadata["__user_id"] = user_id
                    session_metadata["__is_admin"] = bool(user.get("is_admin"))
            # 若有文件但文件已不存在，清除并提示
            if file_path and not os.path.exists(file_path):
                logger.warning(f"文件已丢失: {file_path}，清除会话文件记录")
                self.clear_uploaded_file(session_id, user_id=user_id)
                file_path = None

            # 获取会话历史：聊天路径使用“摘要 + 最近消息”，Agent 路径使用“摘要 + 原始最近消息”
            raw_history = self._drop_current_query_from_history(
                self.context_manager.get_messages(session_id)[-10:],
                query,
            )
            chat_history = self._drop_current_query_from_history(
                self.context_manager.build_context_for_llm(
                    session_id,
                    max_messages=12,
                    user_id=user_id,
                ),
                query,
            )
            summary_message = self.context_manager.build_context_summary_message(session_id, user_id=user_id)
            history = [*([summary_message] if summary_message else []), *raw_history]

            # 先做一级意图识别，再根据 capabilities 显式提升到 MIXED 调度。
            recognizer_parameters = inspect.signature(self.recognize_intent).parameters
            if "session_id" in recognizer_parameters:
                intent, route_info = self.recognize_intent(
                    query,
                    session_id=session_id,
                )
            else:
                intent, route_info = self.recognize_intent(query)
            intent, route_info = self._apply_low_confidence_route_fallback(
                query=query,
                intent=intent,
                route_info=route_info,
                has_file=file_path is not None,
            )
            capabilities = self._derive_route_capabilities(
                query=query,
                intent=intent,
                route_info=route_info,
                has_file=file_path is not None,
            )
            dispatch_intent = self._resolve_dispatch_intent(intent, capabilities)
            force_agent_for_visual_memory = (
                dispatch_intent == IntentType.CHAT
                and self._query_mentions_visual_memory_reuse(query)
                and self._history_has_visual_memory(raw_history)
            )
            if force_agent_for_visual_memory:
                logger.info("检测到视觉记忆复用请求，CHAT 直答改走 Agent")
            preprocessing_issues = None
            if file_path and capabilities.get("needs_data"):
                preprocessing_issues = self._check_and_advise_preprocessing(
                    file_path=file_path,
                    query=query,
                    session_id=session_id,
                    status_callback=status_callback,
                )
                if preprocessing_issues and preprocessing_issues.get("requires_confirmation"):
                    waiting_response = (
                        "我先替你试做了一版数据整理，但这份表格还有歧义。"
                        "你可以直接看预览并调整源表理解方式，确认后我再继续分析。"
                    )
                    result = {
                        "status": "waiting",
                        "intent": dispatch_intent.value,
                        "query": query,
                        "type": "预处理确认",
                        "message": "请先确认数据整理方式，我会在你确认后继续分析",
                        "response": waiting_response,
                        "answer": waiting_response,
                        "accepted_formats": [".xlsx", ".xls", ".csv"],
                        "preprocessing_issues": preprocessing_issues,
                        "domain": route_info.get("domain"),
                        "logic": route_info.get("logic"),
                        "tool_calls_log": [{"name": "preprocess_data", "status": "done"}],
                    }
                    result["session_id"] = session_id
                    result.setdefault("timestamp", datetime.now().isoformat())
                    asset_ts = self.artifact_namer.timestamp_token()
                    result["chart_items"] = self._merge_asset_items(
                        result.get("chart_items"),
                        build_chart_items(result, asset_ts),
                        key_fields=("ref", "filename", "url"),
                    )
                    result["table_items"] = self._merge_asset_items(
                        result.get("table_items"),
                        build_table_items(result, asset_ts),
                        key_fields=("ref", "filename", "url"),
                    )
                    result["tool_items"] = build_tool_items(result.get("tool_calls_log", []))
                    result["response_blocks"] = normalize_response_blocks(
                        result.get("response_blocks"),
                        content=result.get("response") or result.get("answer", ""),
                        charts=result.get("chart_items"),
                        tables=result.get("table_items"),
                    )

                    self.current_state = WorkflowState.WAITING_FILE
                    self.current_intent = dispatch_intent

                    self.context_manager.add_message(
                        role="assistant",
                        content=waiting_response,
                        intent=intent.value,
                        session_id=session_id,
                        metadata={
                            "sources": [],
                            "charts": [],
                            "tables": [],
                            "tool_calls": result.get("tool_calls_log", []),
                            "tools": result.get("tool_items", []),
                            "agent_trace": result.get("agent_trace", []),
                            "response_blocks": result.get("response_blocks", []),
                            "logic": result.get("logic"),
                            "domain": result.get("domain"),
                            "analysis_query": query,
                            "preprocessing_issues": preprocessing_issues,
                        }
                    )
                    self.context_manager.auto_title_from_first_message(session_id)
                    self._maybe_refresh_context_summary(session_id, user_id=user_id)
                    return result

            # 数据仓库模式：除纯聊天/知识库/元信息外的查询强制走 Agent，以便调用 db_* 工具
            is_db_mode = (
                str(session_metadata.get("session_mode") or "").lower() == "db"
                and bool(session_metadata.get("db_config"))
            )
            if is_db_mode and dispatch_intent not in (
                IntentType.CHAT, IntentType.RAG, IntentType.SCHEMA,
            ):
                dispatch_intent = IntentType.DATA

            if dispatch_intent == IntentType.SCHEMA:
                result = self._handle_schema_query(
                    query=query,
                    session_id=session_id,
                    session_metadata=session_metadata,
                    status_callback=status_callback,
                    user_id=user_id,
                )
            elif dispatch_intent == IntentType.CHAT and not force_agent_for_visual_memory:
                result = self._handle_chat_query(
                    query=query,
                    session_id=session_id,
                    session_messages=chat_history,
                    status_callback=status_callback,
                )
            elif dispatch_intent == IntentType.RAG and not capabilities["needs_data"]:
                result = self._handle_rag_query(
                    query=query,
                    session_id=session_id,
                    status_callback=status_callback,
                    user_id=user_id,
                )
            elif dispatch_intent == IntentType.MIXED and capabilities.get("mix_mode") != "agent_decides":
                result = self._handle_mixed_query(
                    query=query,
                    session_id=session_id,
                    file_path=file_path,
                    route_info={**(route_info or {}), **capabilities},
                    status_callback=status_callback,
                    user_id=user_id,
                )
            else:
                # 委托 Agent 执行 ReAct 循环
                agent = self._ensure_agent()
                run_kwargs = {
                    "query": query,
                    "file_path": file_path,
                    "session_messages": history,
                    "progress_callback": status_callback,
                }
                signature = inspect.signature(agent.run)
                if "session_id" in signature.parameters:
                    run_kwargs["session_id"] = session_id
                if "session_metadata" in signature.parameters:
                    run_kwargs["session_metadata"] = session_metadata
                if "model_preset" in signature.parameters:
                    run_kwargs["model_preset"] = model_preset
                if "cancel_event" in signature.parameters:
                    run_kwargs["cancel_event"] = cancel_event
                result = agent.run(**run_kwargs)

            # 补充会话/时间信息
            result["session_id"] = session_id
            result.setdefault("timestamp", datetime.now().isoformat())
            asset_ts = self.artifact_namer.timestamp_token()
            result["chart_items"] = self._merge_asset_items(
                result.get("chart_items"),
                build_chart_items(result, asset_ts),
                key_fields=("ref", "filename", "url"),
            )
            result["table_items"] = self._merge_asset_items(
                result.get("table_items"),
                build_table_items(result, asset_ts),
                key_fields=("ref", "filename", "url"),
            )
            result["tool_items"] = build_tool_items(result.get("tool_calls_log", []))

            # NER Guard（PRD 4.29 Sub-A2）：在 response_blocks 归一化前对最终回答做命名实体校验
            self._apply_ner_guard(result, session_metadata)
            # GroundingVerifier（PRD 4.29 Sub-B2/B3）：事实卡对账 + 野生数字白名单扫描
            self._apply_grounding_verifier(result, session_metadata)
            # Sanity 事件落库（PRD 4.29 Sub-D3）：既有 sanity rule 与新加 grounding rule 共用 sanity_events 表
            self._record_sanity_issues_to_metrics(result, session_metadata)

            result["response_blocks"] = normalize_response_blocks(
                result.get("response_blocks"),
                content=result.get("response") or result.get("answer", ""),
                charts=result.get("chart_items"),
                tables=result.get("table_items"),
            )
            if preprocessing_issues is not None:
                result["preprocessing_issues"] = preprocessing_issues

            # 更新当前意图状态（兼容 get_status()）
            intent_str = result.get("intent", "RAG")
            try:
                self.current_intent = IntentType(
                    intent_str if intent_str in ("CHAT", "RAG", "DATA", "MIXED", "SCHEMA") else "RAG"
                )
            except ValueError:
                self.current_intent = IntentType.RAG
            result_status = result.get("status")
            if result_status == "waiting":
                self.current_state = WorkflowState.WAITING_FILE
            elif result_status == "error":
                self.current_state = WorkflowState.ERROR
            else:
                self.current_state = WorkflowState.SUCCESS

            # 保存助手回复到会话
            answer_content = result.get("response") or result.get("answer", "")
            cancellation_requested = bool(
                cancel_event is not None
                and getattr(cancel_event, "is_set", lambda: False)()
            )
            if not cancellation_requested and result.get("status") in ("success", "waiting") and (
                answer_content or result.get("response_blocks")
            ):
                assistant_message_id = self.context_manager.add_message(
                    role="assistant",
                    content=answer_content,
                    intent=intent_str,
                    session_id=session_id,
                    metadata={
                        "sources": result.get("sources", []),
                        "charts": result.get("chart_items", []),
                        "tables": result.get("table_items", []),
                        "tool_calls": result.get("tool_calls_log", []),
                        "tools": result.get("tool_items", []),
                        "agent_trace": result.get("agent_trace", []),
                        "response_blocks": result.get("response_blocks", []),
                        "logic": result.get("logic"),
                        "domain": result.get("domain"),
                        "analysis_query": result.get("query") or query,
                        "data_shape": result.get("data_shape"),
                        "columns": result.get("columns", []),
                        "chart_plan": result.get("chart_plan"),
                        "table_plan": result.get("table_plan"),
                        "preprocessing_issues": result.get("preprocessing_issues"),
                        "db_query_export": result.get("db_query_export"),
                        "file_path": file_path,
                    }
                )
                self._finalize_evidence(
                    result,
                    assistant_message_id=assistant_message_id,
                    session_id=session_id,
                    user_id=user_id,
                )
                self.context_manager.auto_title_from_first_message(session_id)
                self._maybe_refresh_context_summary(session_id, user_id=user_id)
            else:
                result.pop("_evidence_draft", None)

            logger.info(f"查询处理完成，intent={intent_str}, 状态: {self.current_state.value}")
            return result

        except Exception as e:
            logger.error(f"查询处理失败: {str(e)}", exc_info=True)
            self.current_state = WorkflowState.ERROR

            return {
                "status": "error",
                "query": query,
                "error": f"处理失败: {str(e)}",
                "timestamp": datetime.now().isoformat(),
                "session_id": session_id
            }
    
    def get_status(self, session_id: str = None, user_id: Optional[str] = None) -> Dict[str, Any]:
        """
        获取当前工作流状态
        
        Returns:
            状态信息
        """
        if session_id is None:
            if user_id is None:
                session_id = self.current_session_id
            else:
                sessions = self.list_sessions(user_id=user_id)
                if not sessions:
                    session_id = self.create_session("新对话", user_id=user_id)
                else:
                    session_id = sessions[0]["session_id"]
        session = self.context_manager.get_session_context(session_id, user_id=user_id)
        
        return {
            "state": self.current_state.value,
            "intent": self.current_intent.value if self.current_intent else None,
            "has_file": session.uploaded_file is not None,
            "file_path": session.uploaded_file,
            "session_id": session.session_id,
            "session_title": session.title,
            "message_count": len(session.messages),
            "timestamp": datetime.now().isoformat()
        }
    
    def get_session_stats(self, session_id: str = None) -> Dict:
        """
        获取会话统计信息
        
        Args:
            session_id: 会话ID，默认当前会话
            
        Returns:
            统计信息
        """
        return self.context_manager.get_session_stats(session_id)
    
    def clear_session(self, session_id: str = None, user_id: Optional[str] = None) -> bool:
        """
        清空会话消息
        
        Args:
            session_id: 会话ID，默认当前会话
            
        Returns:
            是否成功
        """
        if session_id is None:
            session_id = self.current_session_id
        
        result = self.context_manager.clear_session(session_id, user_id=user_id)
        self.current_state = WorkflowState.IDLE
        self.current_intent = None
        return result
    
    def reset(self) -> None:
        """重置工作流状态"""
        self.current_state = WorkflowState.IDLE
        self.current_intent = None
        self.clear_session()
        logger.info("工作流已重置")
    
    def compress_context(self, session_id: str = None) -> Optional[str]:
        """
        压缩会话上下文
        
        Args:
            session_id: 会话ID，默认当前会话
            
        Returns:
            生成的摘要
        """
        return self.context_manager.compress_context(session_id)


_core_instance: Optional[OpsMindCore] = None


def get_core() -> OpsMindCore:
    """获取全局 OpsMindCore 实例"""
    global _core_instance
    if _core_instance is None:
        _core_instance = OpsMindCore()
    return _core_instance


def init_core() -> OpsMindCore:
    """初始化全局 OpsMindCore 实例"""
    global _core_instance
    _core_instance = OpsMindCore()
    return _core_instance


if __name__ == "__main__":
    print("=" * 70)
    print("OpsMind 中枢大脑 - 工作流演示（含上下文管理）")
    print("=" * 70)
    
    core = OpsMindCore()
    
    print(f"\n当前会话: {core.current_session_id}")
    
    session_id = core.create_session("测试会话")
    print(f"创建新会话: {session_id}")
    
    core.switch_session(session_id)
    
    test_cases = [
        {
            "name": "RAG 测试 - 询问流程",
            "query": "公司的请假流程是怎样的？",
        },
        {
            "name": "DATA 测试 - 无文件",
            "query": "帮我分析一下销售数据",
        },
    ]
    
    for i, test_case in enumerate(test_cases, 1):
        print(f"\n{'='*70}")
        print(f"Test {i}: {test_case['name']}")
        print(f"{'='*70}")
        
        query = test_case["query"]
        print(f"\nQuery: {query}")
        
        try:
            result = core.process_query(query)
            
            print(f"\nStatus: {result.get('status', 'N/A')}")
            print(f"Intent: {result.get('intent', 'N/A')}")
            print(f"Session: {result.get('session_id', 'N/A')}")
            
            if result["status"] == "success":
                if result.get("intent") == IntentType.RAG.value:
                    print(f"Answer: {result.get('answer', 'N/A')[:100]}...")
                elif result.get("intent") == IntentType.DATA.value:
                    print(f"Analysis: {result.get('response', 'N/A')[:100]}...")
            
            elif result["status"] == "waiting":
                print(f"Waiting: {result.get('message', 'N/A')}")
            
            elif result["status"] == "error":
                print(f"Error: {result.get('error', 'Unknown error')}")
            
            status = core.get_status()
            print(f"\nCurrent Status:")
            print(f"   State: {status['state']}")
            print(f"   Intent: {status['intent']}")
            print(f"   Session: {status['session_id']}")
            print(f"   Messages: {status['message_count']}")
        
        except Exception as e:
            print(f"Processing Error: {str(e)}")
    
    stats = core.get_session_stats()
    print(f"\n会话统计:")
    print(f"   消息数: {stats['message_count']}")
    print(f"   RAG 查询: {stats['rag_query_count']}")
    print(f"   DATA 查询: {stats['data_query_count']}")
    
    sessions = core.list_sessions()
    print(f"\n会话列表 ({len(sessions)} 个):")
    for s in sessions:
        print(f"   - {s['session_id']}: {s['title']}")
    
    print("\n" + "=" * 70)
    print("Demo Complete!")
    print("=" * 70)
    
    print("\nUsage Example:")
    print("""
from src.main_workflow import OpsMindCore

# Initialize
core = OpsMindCore()

# Create and switch session
session_id = core.create_session("新对话")
core.switch_session(session_id)

# Upload file (optional)
core.set_uploaded_file("sales_data.xlsx")

# Process query with context
result = core.process_query("分析销售趋势")

# Get session stats
stats = core.get_session_stats()

# List all sessions
sessions = core.list_sessions()
    """)
