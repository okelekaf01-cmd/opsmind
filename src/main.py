"""
OpsMind - 美化版 Streamlit Web 应用
实现高级 ChatGPT 风格的对话界面，集成所有后端服务
支持多会话管理和上下文保持
"""

# ── 必须在 numpy/pandas 之前加载，避免 HNSW DLL 冲突（Windows）──────────────
import chromadb as _chroma
_chroma.PersistentClient(path="./data/chroma_db")
del _chroma
# ─────────────────────────────────────────────────────────────────────────────

import os
import sys
import json
import streamlit as st
from datetime import datetime
from pathlib import Path
import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src.main_workflow import OpsMindCore
from src.utils.database import ChatDatabase
from src.ui.chart_components import render_interactive_chart, render_recommendations, render_chart_gallery
from src.services.kb_ingestor import KBIngestor


st.set_page_config(
    page_title="OpsMind - 智能运营决策中枢",
    page_icon="🚀",
    layout="wide",
    initial_sidebar_state="expanded",
)

st.markdown("""
    <style>
    * {
        font-family: 'Segoe UI', Tahoma, Geneva, Verdana, sans-serif;
    }
    
    .main {
        max-width: 1200px;
        margin: 0 auto;
        padding-top: 2rem;
    }
    
    [data-testid="stSidebar"] {
        background-color: #2d3748;
    }
    
    .card-container {
        background-color: #ffffff;
        border-radius: 12px;
        padding: 20px;
        margin: 10px 0;
        box-shadow: 0 2px 8px rgba(0, 0, 0, 0.08);
        border: 1px solid #f0f0f0;
        transition: all 0.3s ease;
    }
    
    .card-container:hover {
        box-shadow: 0 4px 12px rgba(0, 0, 0, 0.12);
        transform: translateY(-2px);
    }
    
    .user-message {
        background: linear-gradient(135deg, #667eea 0%, #764ba2 100%);
        color: #ffffff;
        padding: 14px 18px;
        border-radius: 18px 18px 4px 18px;
        margin: 8px 0 8px auto;
        max-width: 75%;
        word-wrap: break-word;
        box-shadow: 0 2px 6px rgba(102, 126, 234, 0.3);
        animation: slideInRight 0.3s ease;
    }
    
    .assistant-message {
        background: linear-gradient(135deg, #1e293b 0%, #334155 100%);
        color: #f1f5f9;
        padding: 14px 18px;
        border-radius: 18px 18px 18px 4px;
        margin: 8px 0 8px auto;
        max-width: 75%;
        word-wrap: break-word;
        border: 1px solid #475569;
        box-shadow: 0 2px 6px rgba(0, 0, 0, 0.3);
        animation: slideInLeft 0.3s ease;
    }
    
    .info-message {
        background-color: #dbeafe;
        color: #1e40af;
        padding: 12px 16px;
        border-radius: 8px;
        border-left: 4px solid #3b82f6;
        margin: 8px 0;
    }
    
    .error-message {
        background-color: #fee2e2;
        color: #991b1b;
        padding: 12px 16px;
        border-radius: 8px;
        border-left: 4px solid #ef4444;
        margin: 8px 0;
    }
    
    @keyframes slideInRight {
        from {
            opacity: 0;
            transform: translateX(20px);
        }
        to {
            opacity: 1;
            transform: translateX(0);
        }
    }
    
    @keyframes slideInLeft {
        from {
            opacity: 0;
            transform: translateX(-20px);
        }
        to {
            opacity: 1;
            transform: translateX(0);
        }
    }
    
    .upload-area {
        border: 2px dashed #cbd5e1;
        border-radius: 12px;
        padding: 20px;
        background-color: #f8fafc;
        transition: all 0.3s ease;
    }
    
    .upload-area:hover {
        border-color: #3b82f6;
        background-color: #eff6ff;
    }
    
    .main-title {
        color: #1f2937;
        font-size: 2.5em;
        font-weight: 700;
        margin-bottom: 0.5rem;
        background: linear-gradient(135deg, #667eea 0%, #764ba2 100%);
        -webkit-background-clip: text;
        -webkit-text-fill-color: transparent;
        background-clip: text;
    }
    
    .subtitle {
        color: #6b7280;
        font-size: 1.1em;
        margin-bottom: 2rem;
    }
    
    .metric-card {
        background: linear-gradient(135deg, #667eea 0%, #764ba2 100%);
        color: white;
        padding: 20px;
        border-radius: 12px;
        text-align: center;
        box-shadow: 0 4px 12px rgba(102, 126, 234, 0.2);
    }
    
    .metric-label {
        font-size: 0.9em;
        opacity: 0.9;
        margin-bottom: 8px;
    }
    
    .metric-value {
        font-size: 1.8em;
        font-weight: 700;
    }
    
    .chart-container {
        background-color: #ffffff;
        border-radius: 12px;
        padding: 20px;
        border: 1px solid #f0f0f0;
        box-shadow: 0 2px 8px rgba(0, 0, 0, 0.08);
        margin: 15px 0;
    }
    
    .stButton > button {
        background: linear-gradient(135deg, #667eea 0%, #764ba2 100%);
        color: white;
        border: none;
        border-radius: 8px;
        padding: 10px 20px;
        font-weight: 600;
        transition: all 0.3s ease;
    }
    
    .stButton > button:hover {
        transform: translateY(-2px);
        box-shadow: 0 4px 12px rgba(102, 126, 234, 0.3);
    }
    
    .session-item {
        padding: 10px 12px;
        border-radius: 8px;
        margin: 4px 0;
        cursor: pointer;
        transition: all 0.2s ease;
    }
    
    .session-item:hover {
        background-color: rgba(255, 255, 255, 0.1);
    }
    
    .session-item.active {
        background-color: rgba(102, 126, 234, 0.3);
        border-left: 3px solid #667eea;
    }
    
    .session-title {
        font-weight: 500;
        color: #f1f5f9;
        font-size: 0.95em;
        white-space: nowrap;
        overflow: hidden;
        text-overflow: ellipsis;
    }
    
    .session-meta {
        font-size: 0.75em;
        color: #94a3b8;
        margin-top: 2px;
    }
    
    [data-testid="stSidebar"] [data-testid="stExpander"] {
        background-color: transparent;
    }
    
    [data-testid="stSidebar"] [data-testid="stExpander"] details {
        background-color: rgba(255, 255, 255, 0.05);
        border-radius: 8px;
    }
    
    section[data-testid="stSidebar"] {
        min-width: 280px !important;
    }
    
    section.main {
        position: relative;
    }
    
    .chat-input-fixed {
        position: sticky;
        bottom: 0;
        background: linear-gradient(180deg, rgba(255,255,255,0) 0%, rgba(255,255,255,0.98) 15%, #ffffff 100%);
        padding: 25px 0 15px 0;
        margin-top: auto;
        z-index: 100;
        border-top: 1px solid #e5e7eb;
        box-shadow: 0 -8px 30px rgba(0, 0, 0, 0.08);
    }
    
    .chat-messages-container {
        flex: 1;
        overflow-y: auto;
        max-height: calc(100vh - 350px);
        padding-right: 8px;
        padding-bottom: 10px;
    }
    
    .chat-messages-container::-webkit-scrollbar {
        width: 6px;
    }
    
    .chat-messages-container::-webkit-scrollbar-track {
        background: #f1f5f9;
        border-radius: 3px;
    }
    
    .chat-messages-container::-webkit-scrollbar-thumb {
        background: #cbd5e1;
        border-radius: 3px;
    }
    
    .chat-messages-container::-webkit-scrollbar-thumb:hover {
        background: #94a3b8;
    }
    
    .chat-layout-wrapper {
        display: flex;
        flex-direction: column;
        min-height: calc(100vh - 280px);
    }
    
    .scroll-to-bottom {
        scroll-behavior: smooth;
    }
    </style>
    
    <script>
    function scrollToBottom() {
        const containers = document.querySelectorAll('.chat-messages-container');
        containers.forEach(container => {
            container.scrollTop = container.scrollHeight;
        });
    }
    
    setTimeout(scrollToBottom, 100);
    </script>
""", unsafe_allow_html=True)


def init_session_state():
    """初始化 Streamlit session state"""
    if "core" not in st.session_state:
        st.session_state.core = OpsMindCore()
    if "db" not in st.session_state:
        st.session_state.db = ChatDatabase()
    if "current_session_id" not in st.session_state:
        st.session_state.current_session_id = st.session_state.core.current_session_id
    if "messages" not in st.session_state:
        st.session_state.messages = st.session_state.core.context_manager.get_messages(
            st.session_state.current_session_id
        )
    if "uploaded_file" not in st.session_state:
        st.session_state.uploaded_file = st.session_state.core.get_uploaded_file(
            st.session_state.current_session_id
        )
    if "data_preview" not in st.session_state:
        st.session_state.data_preview = None
    if "chart_save_path" not in st.session_state:
        st.session_state.chart_save_path = "./data/exports/charts"
    if "refresh_sessions" not in st.session_state:
        st.session_state.refresh_sessions = False
    if "table_config" not in st.session_state:
        st.session_state.table_config = None
    if "kb_ingested_files" not in st.session_state:
        # 记录本次会话已入库的文件名，防止 Streamlit rerun 时重复入库
        st.session_state.kb_ingested_files = set()
    if "kb_startup_ingested" not in st.session_state:
        st.session_state.kb_startup_ingested = False


init_session_state()


def get_data_dir():
    """获取数据文件目录"""
    data_dir = Path("./data/uploads")
    data_dir.mkdir(parents=True, exist_ok=True)
    return data_dir


def get_kb_docs_dir():
    """获取知识库文档目录"""
    kb_dir = Path("./data/kb_docs")
    kb_dir.mkdir(parents=True, exist_ok=True)
    return kb_dir


_MANIFEST_PATH = Path("./data/kb_docs/.ingested_manifest.json")
_KB_SUPPORTED_EXTS = {".txt", ".md", ".pdf", ".docx"}


def _load_manifest() -> dict:
    """读取已入库文件清单"""
    if _MANIFEST_PATH.exists():
        try:
            return json.loads(_MANIFEST_PATH.read_text(encoding="utf-8"))
        except Exception:
            return {}
    return {}


def _save_manifest(manifest: dict):
    """持久化已入库文件清单"""
    _MANIFEST_PATH.write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
    )


def auto_ingest_kb_docs():
    """启动时扫描 ./data/kb_docs/，将未入库或已变更的文件写入向量库"""
    kb_dir = get_kb_docs_dir()
    manifest = _load_manifest()
    kb_engine = st.session_state.core.kb_engine
    ingestor = KBIngestor(kb_engine)
    changed = False

    for fpath in sorted(kb_dir.iterdir()):
        if fpath.suffix.lower() not in _KB_SUPPORTED_EXTS:
            continue
        fname = fpath.name
        stat = fpath.stat()
        prev = manifest.get(fname, {})
        # 文件未变化则只补充到 session set，跳过入库
        if prev.get("size") == stat.st_size and prev.get("mtime") == stat.st_mtime:
            st.session_state.kb_ingested_files.add(fname)
            continue
        # 新文件或已变更，重新入库
        try:
            ingestor.ingest_file(str(fpath))
            manifest[fname] = {"size": stat.st_size, "mtime": stat.st_mtime}
            st.session_state.kb_ingested_files.add(fname)
            changed = True
        except Exception:
            pass  # 不阻断启动流程

    if changed:
        _save_manifest(manifest)


def save_uploaded_file(uploaded_file):
    """保存数据文件到 uploads 目录"""
    if uploaded_file is None:
        return None
    data_dir = get_data_dir()
    file_path = data_dir / uploaded_file.name
    with open(file_path, "wb") as f:
        f.write(uploaded_file.getbuffer())
    return str(file_path)


def save_kb_file(uploaded_file):
    """保存知识库文档到 kb_docs 目录"""
    kb_dir = get_kb_docs_dir()
    file_path = kb_dir / uploaded_file.name
    with open(file_path, "wb") as f:
        f.write(uploaded_file.getbuffer())
    return str(file_path)


def format_timestamp():
    """获取格式化的时间戳"""
    return datetime.now().strftime("%H:%M")



def display_message(message: dict):
    """显示单个消息"""
    role = message.get("role", "assistant")
    content = message.get("content", "")
    timestamp = message.get("timestamp", "")
    intent = message.get("intent", "")
    
    if role == "user":
        col1, col2 = st.columns([0.1, 0.9])
        with col1:
            st.write("👤")
        with col2:
            st.markdown(f"**你** · {timestamp}")
            st.markdown(f"<div class='user-message'>{content}</div>", unsafe_allow_html=True)
    
    elif role == "assistant":
        col1, col2 = st.columns([0.1, 0.9])
        with col1:
            st.write("🤖")
        with col2:
            if intent:
                st.markdown(f"**OpsMind 助手** · **【{intent}】** · {timestamp}")
            else:
                st.markdown(f"**OpsMind 助手** · {timestamp}")
            st.markdown(f"<div class='assistant-message'>{content}</div>", unsafe_allow_html=True)
    
    elif role == "info":
        st.markdown(f"<div class='info-message'>ℹ️ 提示: {content}</div>", unsafe_allow_html=True)
    
    elif role == "error":
        st.markdown(f"<div class='error-message'>❌ 错误: {content}</div>", unsafe_allow_html=True)


def display_messages():
    """显示所有历史消息"""
    for message in st.session_state.messages:
        display_message(message)


def get_preview_dataframe(file_path):
    """获取文件的数据预览"""
    try:
        if file_path.endswith('.csv'):
            df = pd.read_csv(file_path)
        else:
            df = pd.read_excel(file_path)
        return df
    except Exception as e:
        return None


def handle_query(query: str):
    """处理用户查询（通过 ReAct Agent）"""
    timestamp = format_timestamp()
    # 仅更新显示列表；写入 context_manager 由 process_query 负责
    st.session_state.messages.append({
        "role": "user",
        "content": query,
        "timestamp": timestamp,
        "intent": None,
    })

    with st.status("处理中...", expanded=True) as status:
        core = st.session_state.core
        core.set_charts_path(st.session_state.chart_save_path)
        try:
            result = core.process_query(query, st.session_state.current_session_id)
            status_val = result.get("status", "error")
            intent = result.get("intent", "RAG")

            if status_val == "success":
                response = result.get("response") or result.get("answer", "无分析结果")
                data_shape = result.get("data_shape", "")
                sources = result.get("sources", [])
                content = response
                if data_shape:
                    content += f"\n\n📊 **数据规模:** {data_shape}"
                if sources:
                    content += "\n\n📌 **从以下文档中获取:**\n"
                    for src in sources[:3]:
                        content += f"• {src}\n"

                # 仅追加到显示列表（context_manager 已由 process_query 写入）
                st.session_state.messages.append({
                    "role": "assistant",
                    "content": content,
                    "timestamp": format_timestamp(),
                    "intent": intent,
                })

                if intent in ("DATA", "MIXED"):
                    chart_recommendations = result.get("chart_recommendations", [])
                    if chart_recommendations:
                        st.write("✓ 智能推荐图表：")
                        for rec in chart_recommendations:
                            score = int(rec.get("score", 0) * 100)
                            st.write(f"  • {rec['chart_type']} (匹配度: {score}%)")

                    interactive_charts = result.get("interactive_charts", {})
                    if interactive_charts:
                        st.write(f"✓ 已生成 {len(interactive_charts)} 个交互式图表")
                        st.session_state.last_interactive_charts = interactive_charts
                        st.session_state.last_recommendations = chart_recommendations

                    chart_files = result.get("chart_files", [])
                    if chart_files:
                        st.write(f"✓ 已导出 {len(chart_files)} 个图表文件")

                    table_files = result.get("tables", [])
                    if table_files:
                        st.write(f"✓ 已生成 {len(table_files)} 个数据表格")

                    chart_suggestions = result.get("chart_suggestions", {})
                    if chart_suggestions and chart_suggestions.get("tips"):
                        st.write("💡 **图表优化建议：**")
                        for tip in chart_suggestions["tips"]:
                            st.info(f"{tip['message']}\n\n{tip['hint']}")
                else:
                    st.write("✓ 知识库查询完成")

                status.update(label="已完成", state="complete")

            elif status_val == "waiting":
                content = result.get("message", "请上传文件")
                st.session_state.messages.append({
                    "role": "info",
                    "content": content,
                    "timestamp": format_timestamp(),
                })
                status.update(label="等待文件", state="running")

            else:
                error_msg = result.get("error", "未知错误")
                st.session_state.messages.append({
                    "role": "error",
                    "content": f"处理失败: {error_msg}",
                    "timestamp": format_timestamp(),
                })
                status.update(label="错误", state="error")

        except Exception as e:
            st.session_state.messages.append({
                "role": "error",
                "content": f"处理错误: {str(e)}",
                "timestamp": format_timestamp(),
            })
            status.update(label="错误", state="error")


def switch_to_session(session_id: str):
    """切换到指定会话"""
    if st.session_state.core.switch_session(session_id):
        st.session_state.current_session_id = session_id
        st.session_state.messages = st.session_state.core.context_manager.get_messages(session_id)
        st.session_state.uploaded_file = st.session_state.core.get_uploaded_file(session_id)
        st.rerun()


def create_new_session():
    """创建新会话"""
    session_id = st.session_state.core.create_session()
    switch_to_session(session_id)


def delete_current_session():
    """删除当前会话"""
    current_id = st.session_state.current_session_id
    st.session_state.core.delete_session(current_id)
    sessions = st.session_state.core.list_sessions()
    if sessions:
        switch_to_session(sessions[0]["session_id"])
    else:
        create_new_session()


def render_session_list():
    """渲染会话列表"""
    sessions = st.session_state.core.list_sessions()
    
    st.markdown("### 💬 会话列表")
    
    if st.button("➕ 新建会话", use_container_width=True, key="new_session_btn"):
        create_new_session()
    
    st.divider()
    
    for session in sessions:
        is_active = session["session_id"] == st.session_state.current_session_id
        active_class = "active" if is_active else ""
        
        col1, col2 = st.columns([0.85, 0.15])
        
        with col1:
            if st.button(
                f"{'▶ ' if is_active else ''}{session['title'][:20]}{'...' if len(session['title']) > 20 else ''}",
                key=f"session_{session['session_id']}",
                use_container_width=True,
            ):
                if not is_active:
                    switch_to_session(session["session_id"])
        
        with col2:
            if is_active:
                if st.button("🗑️", key=f"del_{session['session_id']}", help="删除会话"):
                    delete_current_session()
        
        if is_active:
            st.caption(f"📁 {session.get('file_path', '无文件')[-30:] if session.get('file_path') else '无关联文件'}")


def show_structure_ui(detection: dict, df: pd.DataFrame):
    """
    统一的表格结构配置 UI：行属性 + 列属性。

    支持所有格式：宽表、长表、交叉表、带装饰性表头行的表格。
    - 行属性：选择实际表头行（解决装饰性首行/单位行问题）
    - 列属性：为每列分配角色（维度列 / 展开列 / 忽略列）
    """
    suggested        = detection.get("suggested_config") or {}
    year_cols        = detection.get("year_cols", [])
    date_str_cols    = detection.get("date_str_cols", [])
    all_time_cols    = year_cols + date_str_cols
    nan_cols         = detection.get("nan_cols", [])
    inferred         = detection.get("inferred_names", {})
    suggested_header = detection.get("suggested_header_row")  # int or None

    def _apply_config(cfg):
        st.session_state.table_config = cfg
        st.session_state.core.data_engine.set_table_config(cfg)

    with st.expander("📐 表格结构配置", expanded=True):

        # ─── 原始数据预览 ──────────────────────────────────────────────────
        st.caption("原始数据预览（前 3 行）")
        st.dataframe(df.head(3), use_container_width=True, height=130)

        # ─── 行属性：表头行选择 ────────────────────────────────────────────
        st.markdown("**行属性**")
        header_row_val = st.number_input(
            "实际表头所在行（-1 = 不改变；0 = 第1行为表头；1 = 第2行为表头…）",
            min_value=-1,
            max_value=min(4, max(0, len(df) - 1)),
            value=int(suggested_header) if isinstance(suggested_header, int) else -1,
            step=1,
            key="struct_header_row",
        )

        # 动态计算有效列名（随 header_row_val 实时更新）
        if 0 <= header_row_val < len(df):
            eff_cols = [
                str(v).strip() if pd.notna(v) else f"Col_{i}"
                for i, v in enumerate(df.iloc[header_row_val])
            ]
            st.caption(
                "新列名预览: "
                + ", ".join(str(c) for c in eff_cols[:10])
                + ("…" if len(eff_cols) > 10 else "")
            )
        else:
            eff_cols = [str(c) for c in df.columns]

        # ─── 列属性：角色分配 ──────────────────────────────────────────────
        st.markdown("**列属性**")

        # 根据是否改变了表头行，计算预选默认值
        if header_row_val >= 0:
            raw_id_default   = [eff_cols[0]] if eff_cols else []
            raw_val_default  = eff_cols[1:] if len(eff_cols) > 1 else []
            raw_drop_default = []
        else:
            raw_id_default   = suggested.get("id_vars", []) or [
                c for c in eff_cols
                if c not in all_time_cols and not c.startswith("Unnamed:")
            ][:1]
            raw_val_default  = suggested.get("value_vars", []) or all_time_cols
            raw_drop_default = suggested.get("drop_cols", []) or nan_cols

        id_default   = [c for c in raw_id_default   if c in eff_cols]
        val_default  = [c for c in raw_val_default   if c in eff_cols]
        drop_default = [c for c in raw_drop_default  if c in eff_cols]

        # 将 header_row_val 嵌入 key，使列名改变时 multiselect 状态重置
        suffix = f"_h{header_row_val}"

        id_vars_sel = st.multiselect(
            "维度列（行标识，保留不展开）",
            options=eff_cols,
            default=id_default,
            key=f"struct_id_vars{suffix}",
            help="区分每行唯一性的标识列，如省份、公司名、产品名",
        )
        remaining_for_val = [c for c in eff_cols if c not in id_vars_sel]
        value_vars_sel = st.multiselect(
            "展开列（转为行；留空则不做 melt）",
            options=remaining_for_val,
            default=[c for c in val_default if c in remaining_for_val],
            key=f"struct_value_vars{suffix}",
            help="需要转置展开的列，如年份列（2009, 2010…）",
        )
        remaining_for_drop = [
            c for c in eff_cols if c not in id_vars_sel and c not in value_vars_sel
        ]
        drop_cols_sel = st.multiselect(
            "忽略列（删除，不参与分析）",
            options=remaining_for_drop,
            default=[c for c in drop_default if c in remaining_for_drop],
            key=f"struct_drop_cols{suffix}",
            help="无意义的列，如全空列、单位说明列",
        )

        # ─── 列名设置（仅在有展开列时显示）───────────────────────────────
        if value_vars_sel:
            st.markdown("**列名设置**（melt 后新列的名称）")
            col_a, col_b, col_c = st.columns(3)
            with col_a:
                var_name = st.text_input(
                    "展开列名",
                    value=suggested.get("var_name", "年份" if all_time_cols else "类别"),
                    key="struct_var_name",
                )
            with col_b:
                value_name = st.text_input(
                    "值列名",
                    value=suggested.get("value_name", "值"),
                    key="struct_value_name",
                )
            with col_c:
                default_rename = (
                    inferred.get(id_vars_sel[0], id_vars_sel[0])
                    if id_vars_sel else "类别"
                )
                rename_id_var = st.text_input(
                    "维度列重命名",
                    value=default_rename,
                    key="struct_rename_id",
                )
        else:
            var_name      = suggested.get("var_name", "年份")
            value_name    = suggested.get("value_name", "值")
            rename_id_var = id_vars_sel[0] if id_vars_sel else ""

        # ─── 转换预览 ─────────────────────────────────────────────────────
        if value_vars_sel or header_row_val >= 0 or drop_cols_sel:
            with st.expander("👁 转换预览（前 5 行）", expanded=False):
                try:
                    df_pv = df.copy()
                    df_pv.columns = [str(c) for c in df_pv.columns]
                    if 0 <= header_row_val < len(df_pv):
                        new_cols_pv = [
                            str(v).strip() if pd.notna(v) else f"Col_{i}"
                            for i, v in enumerate(df_pv.iloc[header_row_val])
                        ]
                        df_pv = df_pv.iloc[header_row_val + 1:].reset_index(drop=True)
                        df_pv.columns = new_cols_pv
                    drop_actual = [c for c in drop_cols_sel if c in df_pv.columns]
                    if drop_actual:
                        df_pv = df_pv.drop(columns=drop_actual)
                    if value_vars_sel:
                        act_id  = [c for c in id_vars_sel   if c in df_pv.columns]
                        act_val = [c for c in value_vars_sel if c in df_pv.columns]
                        if act_val:
                            df_pv = df_pv.melt(
                                id_vars=act_id,
                                value_vars=act_val,
                                var_name=var_name,
                                value_name=value_name,
                            )
                            if rename_id_var and act_id and act_id[0] != rename_id_var:
                                df_pv = df_pv.rename(columns={act_id[0]: rename_id_var})
                    st.caption(f"结果: {df_pv.shape[0]} 行 × {df_pv.shape[1]} 列")
                    st.dataframe(df_pv.head(5), use_container_width=True, height=150)
                except Exception as e:
                    st.warning(f"预览失败: {e}")

        # ─── 应用按钮 ──────────────────────────────────────────────────────
        st.divider()
        col_apply, col_keep = st.columns(2)
        with col_apply:
            if st.button("✓ 应用配置", use_container_width=True, key="struct_apply"):
                cfg = {
                    "action":        "melt" if value_vars_sel else "none",
                    "header_row":    int(header_row_val) if header_row_val >= 0 else None,
                    "id_vars":       id_vars_sel,
                    "value_vars":    value_vars_sel,
                    "var_name":      var_name,
                    "value_name":    value_name,
                    "rename_id_var": rename_id_var,
                    "drop_cols":     drop_cols_sel,
                }
                _apply_config(cfg)
                st.success("配置已应用，发送查询时将自动处理。")
        with col_keep:
            if st.button("✗ 保持原格式", use_container_width=True, key="struct_keep"):
                _apply_config({"action": "none"})
                st.info("已保持原始格式。")

        if st.session_state.get("table_config"):
            cur = st.session_state.table_config
            parts = [f"action={cur.get('action', 'none')}"]
            if cur.get("header_row") is not None:
                parts.append(f"header_row={cur['header_row']}")
            st.caption("当前配置: " + "，".join(parts))


def render_sidebar():
    """渲染侧边栏"""
    with st.sidebar:
        render_session_list()
        
        st.divider()
        st.title("⚙️ 系统设置")
        
        st.subheader("📤 数据导入")
        st.markdown("**支持格式:** xlsx, xls, csv")
        
        uploaded_file = st.file_uploader(
            "选择文件",
            type=["xlsx", "xls", "csv"],
            label_visibility="collapsed"
        )
        
        if uploaded_file is not None:
            file_path = save_uploaded_file(uploaded_file)
            # 新文件上传时清除旧的宽表配置
            if st.session_state.uploaded_file != file_path:
                st.session_state.table_config = None
                st.session_state.core.data_engine.set_table_config(None)
            st.session_state.uploaded_file = file_path
            st.session_state.core.set_uploaded_file(
                file_path,
                st.session_state.current_session_id
            )

            st.success(f"✓ 已上传: {uploaded_file.name}")
            st.caption(f"大小: {uploaded_file.size / 1024:.1f} KB")

            df_preview = get_preview_dataframe(file_path)
            with st.expander("📋 数据预览", expanded=False):
                if df_preview is not None:
                    st.caption(f"数据形状: {df_preview.shape[0]} 行 × {df_preview.shape[1]} 列")
                    st.dataframe(df_preview.head(5), use_container_width=True, height=200)
                else:
                    st.warning("无法读取文件")

            # 宽表结构检测 UI
            if df_preview is not None:
                detection = st.session_state.core.data_engine.preprocessor.detect_structure(df_preview)
                if detection["needs_attention"]:
                    show_structure_ui(detection, df_preview)
        
        if st.session_state.uploaded_file:
            st.divider()
            st.subheader("📁 当前文件")
            st.caption(st.session_state.uploaded_file.split("/")[-1])

            if st.button("🗑️ 清除文件", use_container_width=True):
                st.session_state.core.clear_uploaded_file(st.session_state.current_session_id)
                st.session_state.uploaded_file = None
                st.rerun()

        # ── 知识库管理 ────────────────────────────────────────────────────────
        st.divider()
        st.subheader("📚 知识库管理")

        kb_engine = st.session_state.core.kb_engine
        kb_stats = kb_engine.get_stats()
        st.caption(f"当前文档块：{kb_stats['document_chunks']} 个 | 路径：`./data/kb_docs/`")

        kb_file = st.file_uploader(
            "上传知识库文档",
            type=["txt", "md", "pdf", "docx"],
            label_visibility="collapsed",
            key="kb_file_uploader",
        )

        if kb_file is not None and kb_file.name not in st.session_state.kb_ingested_files:
            file_path = save_kb_file(kb_file)
            try:
                ingestor = KBIngestor(kb_engine)
                count = ingestor.ingest_file(file_path)
                st.session_state.kb_ingested_files.add(kb_file.name)
                # 同步更新 manifest，下次启动不重复入库
                fpath_obj = Path(file_path)
                stat = fpath_obj.stat()
                manifest = _load_manifest()
                manifest[kb_file.name] = {"size": stat.st_size, "mtime": stat.st_mtime}
                _save_manifest(manifest)
                st.success(f"✓ 已入库：{kb_file.name}（{count} 块）")
                st.rerun()
            except Exception as e:
                st.error(f"入库失败：{e}")
        elif kb_file is not None:
            st.info(f"「{kb_file.name}」本次会话已入库，无需重复导入。")

        if kb_stats["document_chunks"] > 0:
            if st.button("🗑️ 清空知识库", use_container_width=True, key="clear_kb_btn"):
                kb_engine.clear_collection()
                st.session_state.kb_ingested_files.clear()
                st.success("知识库已清空")
                st.rerun()

        st.divider()
        st.subheader("📊 图表设置")
        st.markdown("**配置图表保存位置**")
        
        st.caption(f"当前路径: `{st.session_state.chart_save_path}`")
        
        new_path = st.text_input(
            "图表保存路径",
            value=st.session_state.chart_save_path,
            placeholder="例如: ./data/my_charts 或 D:\\charts",
            label_visibility="collapsed"
        )
        
        if new_path != st.session_state.chart_save_path:
            try:
                st.session_state.core.set_charts_path(new_path)
                st.session_state.chart_save_path = new_path
                st.success(f"✓ 路径已更新")
            except Exception as e:
                st.error(f"✗ 路径设置失败: {str(e)}")
        
        col1, col2 = st.columns(2)
        with col1:
            if st.button("🔄 默认路径", use_container_width=True):
                default_path = "./data/exports/charts"
                st.session_state.core.set_charts_path(default_path)
                st.session_state.chart_save_path = default_path
                st.rerun()
        
        with col2:
            if st.button("📁 打开文件夹", use_container_width=True):
                st.info(f"图表将保存到: {st.session_state.chart_save_path}")
        
        st.divider()
        st.subheader("💬 对话管理")
        col1, col2 = st.columns(2)
        
        with col1:
            if st.button("🔄 清空当前", use_container_width=True):
                st.session_state.messages = []
                st.session_state.core.clear_session(st.session_state.current_session_id)
                st.rerun()
        
        with col2:
            if st.button("💾 导出", use_container_width=True):
                chat_text = "\n".join([
                    f"[{msg['timestamp']}] {msg['role']}: {msg['content']}"
                    for msg in st.session_state.messages
                ])
                st.download_button(
                    "下载文本",
                    chat_text,
                    file_name=f"opsmind_chat_{st.session_state.current_session_id}.txt",
                    mime="text/plain",
                    use_container_width=True
                )
        
        st.divider()
        st.subheader("ℹ️ 系统状态")
        
        col1, col2 = st.columns(2)
        with col1:
            st.metric("消息数", len(st.session_state.messages))
        with col2:
            core_status = st.session_state.core.get_status()
            st.metric("当前意图", core_status['intent'] or "—")
        
        status = st.session_state.core.get_status()
        status_emoji = {
            "idle": "⏸️",
            "processing": "⚙️",
            "waiting_file": "📁",
            "success": "✓",
            "error": "✗"
        }
        st.caption(f"{status_emoji.get(status['state'], '❓')} {status['state']}")
        st.caption(f"会话: {status.get('session_title', '—')}")


def render_main():
    """渲染主界面"""
    st.markdown("""
        <div style="text-align: center; margin-bottom: 2rem;">
            <div class="main-title">🚀 OpsMind</div>
            <div class="subtitle">智能运营决策中枢</div>
        </div>
    """, unsafe_allow_html=True)
    
    col1, col2, col3 = st.columns(3)
    
    core_status = st.session_state.core.get_status()
    
    with col1:
        st.markdown("""
            <div class="metric-card">
                <div class="metric-label">当前模型</div>
                <div class="metric-value">DeepSeek</div>
            </div>
        """, unsafe_allow_html=True)
    
    with col2:
        st.markdown("""
            <div class="metric-card">
                <div class="metric-label">知识库状态</div>
                <div class="metric-value">✓ 就绪</div>
            </div>
        """, unsafe_allow_html=True)
    
    with col3:
        file_status = "✓ 已加载" if st.session_state.uploaded_file else "— 未加载"
        st.markdown(f"""
            <div class="metric-card">
                <div class="metric-label">数据文件</div>
                <div class="metric-value">{file_status}</div>
            </div>
        """, unsafe_allow_html=True)
    
    st.divider()
    
    current_session = st.session_state.core.get_current_session()
    st.subheader(f"💬 对话框 - {current_session.title}")
    
    st.markdown('<div class="message-scroll-container" id="message-container">', unsafe_allow_html=True)
    
    if len(st.session_state.messages) == 0:
        st.info("👋 欢迎使用 OpsMind！请提出您的问题或上传数据文件开始分析。", icon="👋")
    else:
        display_messages()
    
    st.markdown('</div>', unsafe_allow_html=True)
    
    if "last_interactive_charts" in st.session_state and st.session_state.last_interactive_charts:
        st.divider()
        st.subheader("📊 交互式图表")
        
        interactive_charts = st.session_state.last_interactive_charts
        recommendations = st.session_state.get("last_recommendations", [])
        
        if recommendations:
            with st.expander("🎯 智能推荐", expanded=False):
                for rec in recommendations:
                    score = int(rec.get("score", 0) * 100)
                    reason = rec.get("reason", "")
                    st.markdown(f"**{rec['chart_type']}** (匹配度: {score}%)")
                    st.caption(reason)
        
        chart_tabs = st.tabs(list(interactive_charts.keys()))
        for tab, (chart_type, figure_json) in zip(chart_tabs, interactive_charts.items()):
            with tab:
                render_interactive_chart(figure_json, height=500)
    
    st.markdown('<div class="main-content-wrapper"></div>', unsafe_allow_html=True)
    
    st.markdown('<div class="fixed-input-container">', unsafe_allow_html=True)
    
    col1, col2 = st.columns([0.9, 0.1])
    
    with col1:
        user_input = st.text_input(
            "您的消息",
            placeholder="例如：'分析销售数据' 或 '请假流程是什么？'",
            label_visibility="collapsed",
            key="user_message_input"
        )
    
    with col2:
        send_button = st.button("发送", use_container_width=True)
    
    st.markdown('</div>', unsafe_allow_html=True)
    
    if send_button and user_input:
        handle_query(user_input)
        st.rerun()


def main():
    """主函数"""
    if not st.session_state.kb_startup_ingested:
        auto_ingest_kb_docs()
        st.session_state.kb_startup_ingested = True
    render_sidebar()
    render_main()


if __name__ == "__main__":
    main()
