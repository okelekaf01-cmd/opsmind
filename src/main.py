"""
OpsMind - 美化版 Streamlit Web 应用
实现高级 ChatGPT 风格的对话界面，集成所有后端服务
"""

import os
import sys
import streamlit as st
from datetime import datetime
from pathlib import Path
import pandas as pd

# 添加项目根目录到 Python 路径
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src.main_workflow import OpsMindCore, IntentType
from src.utils.database import ChatDatabase


# ==================== 页面配置 ====================
st.set_page_config(
    page_title="OpsMind - 智能运营决策中枢",
    page_icon="🚀",
    layout="wide",
    initial_sidebar_state="expanded",
)

# ================== 高级 CSS 美化 ====================
st.markdown("""
    <style>
    /* 全局样式 */
    * {
        font-family: 'Segoe UI', Tahoma, Geneva, Verdana, sans-serif;
    }
    
    /* 主容器 */
    .main {
        max-width: 1200px;
        margin: 0 auto;
        padding-top: 2rem;
    }
    
    /* 侧边栏美化 */
    [data-testid="stSidebar"] {
        background-color: #2d3748;
    }
    
    /* 卡片样式 */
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
    
    /* 聊天气泡 */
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
    
    /* 动画 */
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
    
    /* 文件上传区域 */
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
    
    /* 标题 */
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
    
    /* 指标卡片 */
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
    
    /* 图表容器 */
    .chart-container {
        background-color: #ffffff;
        border-radius: 12px;
        padding: 20px;
        border: 1px solid #f0f0f0;
        box-shadow: 0 2px 8px rgba(0, 0, 0, 0.08);
        margin: 15px 0;
    }
    
    /* 按钮样式 */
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
    </style>
""", unsafe_allow_html=True)


# ==================== 初始化 Session State ====================
def init_session_state():
    """初始化 Streamlit session state"""
    if "core" not in st.session_state:
        st.session_state.core = OpsMindCore()
    if "db" not in st.session_state:
        st.session_state.db = ChatDatabase()
    if "messages" not in st.session_state:
        # 从数据库加载历史消息
        st.session_state.messages = st.session_state.db.get_all_messages()
    if "uploaded_file" not in st.session_state:
        st.session_state.uploaded_file = None
    if "data_preview" not in st.session_state:
        st.session_state.data_preview = None
    if "chart_save_path" not in st.session_state:
        st.session_state.chart_save_path = "./data/exports/charts"


init_session_state()


# ==================== 工具函数 ====================
def get_data_dir():
    """获取数据目录"""
    data_dir = Path("./data/uploads")
    data_dir.mkdir(parents=True, exist_ok=True)
    return data_dir


def save_uploaded_file(uploaded_file):
    """保存上传的文件"""
    if uploaded_file is None:
        return None
    data_dir = get_data_dir()
    file_path = data_dir / uploaded_file.name
    with open(file_path, "wb") as f:
        f.write(uploaded_file.getbuffer())
    return str(file_path)


def format_timestamp():
    """获取格式化的时间戳"""
    return datetime.now().strftime("%H:%M")


def add_message(role: str, content: str, intent: str = None):
    """添加消息到历史"""
    timestamp = format_timestamp()
    message = {
        "role": role,
        "content": content,
        "timestamp": timestamp,
        "intent": intent
    }
    st.session_state.messages.append(message)
    # 同时保存到数据库
    st.session_state.db.add_message(role, content, timestamp, intent)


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
    """处理用户查询的主逻辑"""
    add_message("user", query)
    
    # 创建多步骤状态显示
    with st.status("处理中...", expanded=True) as status:
        
        # 第一步：意图识别
        st.write("🔍 正在进行意图分拣...")
        try:
            core = st.session_state.core
            intent, route_info = core.recognize_intent(query)
            st.write(f"✓ 识别意图: **{intent.value}**")
            status.update(label="正在逻辑推理...")
        except Exception as e:
            st.write(f"✗ 意图识别失败")
            add_message("error", f"意图识别失败: {str(e)}")
            status.update(label="错误", state="error")
            return
        
        # 第二步：根据意图路由处理
        if intent == IntentType.RAG:
            st.write("📚 正在查询知识库...")
            try:
                result = core._handle_rag_query(query)
                if result["status"] == "success":
                    st.write("✓ 知识库查询完成")
                    answer = result.get("answer", "未找到答案")
                    sources = result.get("sources", [])
                    content = answer
                    if sources:
                        content += f"\n\n📌 **从以下文档中获取:**\n"
                        for src in sources[:3]:
                            content += f"• {src}\n"
                    add_message("assistant", content, intent="RAG")
                    status.update(label="已完成", state="complete")
                else:
                    error_msg = result.get("error", "未知错误")
                    add_message("error", f"知识库查询失败: {error_msg}")
                    status.update(label="错误", state="error")
            except Exception as e:
                add_message("error", f"知识库查询错误: {str(e)}")
                status.update(label="错误", state="error")
        
        elif intent == IntentType.DATA:
            st.write("📊 正在进行数据分析...")
            
            if not st.session_state.uploaded_file:
                st.write("⚠️ 检测到未上传文件")
                add_message("info", "请先在侧边栏上传 Excel 或 CSV 文件，然后再提交分析请求。")
                status.update(label="等待文件", state="running")
                return
            
            try:
                # 确保 core 对象的文件路径已同步
                core.set_uploaded_file(st.session_state.uploaded_file)
                # 设置图表保存路径
                core.set_charts_path(st.session_state.chart_save_path)
                result = core._handle_data_query(query)
                if result["status"] == "success":
                    st.write("✓ 数据分析完成")
                    response = result.get("response", "无分析结果")
                    data_shape = result.get("data_shape", "")
                    content = response
                    if data_shape:
                        content += f"\n\n📊 **数据规模:** {data_shape}"
                    add_message("assistant", content, intent="DATA")
                    
                    # 显示生成的图表
                    chart_files = result.get("chart_files", [])
                    charts_path = result.get("charts_path", st.session_state.chart_save_path)
                    
                    if chart_files:
                        st.write(f"✓ 已生成 {len(chart_files)} 个分析图表：")
                        for chart_file in chart_files:
                            st.write(f"  • {chart_file}")
                        add_message("info", f"已生成 {len(chart_files)} 个分析图表到: `{charts_path}`")
                    
                    # 显示生成的表格
                    table_files = result.get("tables", [])
                    if table_files:
                        st.write(f"✓ 已生成 {len(table_files)} 个数据表格：")
                        for table_file in table_files:
                            st.write(f"  • {table_file}")
                        add_message("info", f"已生成 {len(table_files)} 个数据表格到: `{charts_path}`")
                    
                    status.update(label="已完成", state="complete")
                elif result["status"] == "waiting":
                    add_message("info", result.get("message", "请上传文件"))
                    status.update(label="等待文件", state="running")
                else:
                    error_msg = result.get("error", "未知错误")
                    add_message("error", f"数据分析失败: {error_msg}")
                    status.update(label="错误", state="error")
            except Exception as e:
                add_message("error", f"数据分析错误: {str(e)}")
                status.update(label="错误", state="error")


# ==================== 侧边栏 ====================
def render_sidebar():
    """渲染侧边栏"""
    with st.sidebar:
        st.title("⚙️ 系统设置")
        
        # 文件上传区
        st.subheader("📤 数据导入")
        st.markdown("**支持格式:** xlsx, xls, csv")
        
        uploaded_file = st.file_uploader(
            "选择文件",
            type=["xlsx", "xls", "csv"],
            label_visibility="collapsed"
        )
        
        if uploaded_file is not None:
            file_path = save_uploaded_file(uploaded_file)
            st.session_state.uploaded_file = file_path
            # 同时更新 core 对象的上传文件
            st.session_state.core.set_uploaded_file(file_path)
            
            st.success(f"✓ 已上传: {uploaded_file.name}")
            st.caption(f"大小: {uploaded_file.size / 1024:.1f} KB")
            
            # 数据预览
            with st.expander("📋 数据预览", expanded=False):
                df = get_preview_dataframe(file_path)
                if df is not None:
                    st.caption(f"数据形状: {df.shape[0]} 行 × {df.shape[1]} 列")
                    st.dataframe(df.head(5), use_container_width=True, height=200)
                else:
                    st.warning("无法读取文件")
        
        # 显示当前文件
        if st.session_state.uploaded_file:
            st.divider()
            st.subheader("📁 当前文件")
            st.caption(st.session_state.uploaded_file.split("/")[-1])
            
            if st.button("🗑️ 清除文件", use_container_width=True):
                st.session_state.core.clear_uploaded_file()
                st.session_state.uploaded_file = None
                st.rerun()
        
        # 图表设置
        st.divider()
        st.subheader("📊 图表设置")
        st.markdown("**配置图表保存位置**")
        
        # 显示当前路径
        st.caption(f"当前路径: `{st.session_state.chart_save_path}`")
        
        # 自定义路径输入框
        new_path = st.text_input(
            "图表保存路径",
            value=st.session_state.chart_save_path,
            placeholder="例如: ./data/my_charts 或 D:\\charts",
            label_visibility="collapsed"
        )
        
        # 应用新路径
        if new_path != st.session_state.chart_save_path:
            try:
                st.session_state.core.set_charts_path(new_path)
                st.session_state.chart_save_path = new_path
                st.success(f"✓ 路径已更新")
            except Exception as e:
                st.error(f"✗ 路径设置失败: {str(e)}")
        
        # 重置为默认路径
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
        
        # 会话管理
        st.divider()
        st.subheader("💬 对话管理")
        col1, col2 = st.columns(2)
        
        with col1:
            if st.button("🔄 清空", use_container_width=True):
                st.session_state.messages = []
                st.session_state.db.clear_all_messages()
                st.session_state.core.reset()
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
                    file_name="opsmind_chat.txt",
                    mime="text/plain",
                    use_container_width=True
                )
        
        # 系统信息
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


# ==================== 主界面 ====================
def render_main():
    """渲染主界面"""
    # 顶部标题
    st.markdown("""
        <div style="text-align: center; margin-bottom: 2rem;">
            <div class="main-title">🚀 OpsMind</div>
            <div class="subtitle">智能运营决策中枢</div>
        </div>
    """, unsafe_allow_html=True)
    
    # 顶部指标卡片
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
    
    # 对话区
    st.subheader("💬 对话框")
    message_container = st.container(border=True)
    
    with message_container:
        if len(st.session_state.messages) == 0:
            st.info("👋 欢迎使用 OpsMind！请提出您的问题或上传数据文件开始分析。", icon="👋")
        else:
            display_messages()
    
    st.divider()
    
    # 输入区
    st.subheader("📝 发送消息")
    col1, col2 = st.columns([0.9, 0.1])
    
    with col1:
        user_input = st.text_input(
            "您的消息",
            placeholder="例如：'分析销售数据' 或 '请假流程是什么？'",
            label_visibility="collapsed"
        )
    
    with col2:
        send_button = st.button("发送", use_container_width=True)
    
    if send_button and user_input:
        handle_query(user_input)
        st.rerun()


# ==================== 主函数 ====================
def main():
    """主函数"""
    render_sidebar()
    render_main()


if __name__ == "__main__":
    main()
