"""
Streamlit 图表组件模块
封装交互式图表渲染和推荐展示功能
"""

import os
import streamlit as st
import plotly.io as pio
from typing import Dict, List, Any, Optional
import json

import sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
from src.config import Config


def render_interactive_chart(figure_json: str, 
                             use_container_width: bool = True,
                             height: int = None) -> None:
    """
    渲染交互式图表
    
    Args:
        figure_json: Plotly Figure 的 JSON 字符串
        use_container_width: 是否使用容器宽度
        height: 图表高度
    """
    try:
        fig = pio.from_json(figure_json)
        
        if height:
            fig.update_layout(height=height)
        
        st.plotly_chart(fig, use_container_width=use_container_width)
    
    except Exception as e:
        st.error(f"图表渲染失败: {str(e)}")


def render_chart_from_figure(fig, 
                              use_container_width: bool = True,
                              height: int = None) -> None:
    """
    从 Plotly Figure 对象渲染图表
    
    Args:
        fig: Plotly Figure 对象
        use_container_width: 是否使用容器宽度
        height: 图表高度
    """
    try:
        if height:
            fig.update_layout(height=height)
        
        st.plotly_chart(fig, use_container_width=use_container_width)
    
    except Exception as e:
        st.error(f"图表渲染失败: {str(e)}")


def render_recommendations(recommendations: List[Dict[str, Any]]) -> None:
    """
    渲染图表推荐列表
    
    Args:
        recommendations: 推荐列表
    """
    if not recommendations:
        return
    
    st.markdown("### 📊 智能推荐图表")
    
    for i, rec in enumerate(recommendations, 1):
        chart_type = rec.get("chart_type", "unknown")
        score = rec.get("score", 0)
        reason = rec.get("reason", "")
        
        score_percent = int(score * 100)
        
        col1, col2 = st.columns([0.15, 0.85])
        
        with col1:
            if score >= 0.8:
                st.success(f"**{score_percent}%**")
            elif score >= 0.6:
                st.info(f"**{score_percent}%**")
            else:
                st.warning(f"**{score_percent}%**")
        
        with col2:
            st.markdown(f"**{i}. {chart_type}**")
            st.caption(reason)
        
        st.divider()


def render_chart_gallery(interactive_charts: Dict[str, str],
                          recommendations: Optional[List[Dict]] = None) -> None:
    """
    渲染图表画廊
    
    Args:
        interactive_charts: 图表类型到 JSON 的映射
        recommendations: 推荐列表（可选）
    """
    if not interactive_charts:
        st.info("暂无图表数据")
        return
    
    st.markdown("### 📈 分析图表")
    
    chart_order = []
    if recommendations:
        chart_order = [r.get("chart_type") for r in recommendations]
    
    all_types = list(interactive_charts.keys())
    for chart_type in chart_order:
        if chart_type in all_types:
            all_types.remove(chart_type)
    chart_order.extend(all_types)
    
    for chart_type in chart_order:
        if chart_type not in interactive_charts:
            continue
        
        figure_json = interactive_charts[chart_type]
        
        with st.expander(f"📊 {chart_type}", expanded=True):
            render_interactive_chart(figure_json, height=500)


def render_chart_config_panel() -> Dict[str, Any]:
    """
    渲染图表配置面板
    
    Returns:
        配置字典
    """
    st.markdown("### ⚙️ 图表设置")
    
    col1, col2 = st.columns(2)
    
    with col1:
        theme = st.selectbox(
            "主题",
            options=["plotly_white", "plotly_dark", "ggplot2", "seaborn"],
            index=0,
        )
        
        width = st.number_input(
            "宽度",
            min_value=400,
            max_value=2000,
            value=Config.CHART_WIDTH,
            step=50,
        )
    
    with col2:
        color_scale = st.selectbox(
            "配色方案",
            options=["default", "viridis", "plasma", "set1", "set2", "pastel"],
            index=0,
        )
        
        height = st.number_input(
            "高度",
            min_value=300,
            max_value=1500,
            value=Config.CHART_HEIGHT,
            step=50,
        )
    
    export_format = st.selectbox(
        "导出格式",
        options=["png", "svg", "html"],
        index=0,
    )
    
    return {
        "theme": theme,
        "width": width,
        "height": height,
        "color_scale": color_scale,
        "export_format": export_format,
    }


def render_data_analysis_result(result: Dict[str, Any]) -> None:
    """
    渲染完整的数据分析结果
    
    Args:
        result: 分析结果字典
    """
    if result.get("status") != "success":
        st.error(f"分析失败: {result.get('error', '未知错误')}")
        return
    
    st.markdown("### 📝 分析结果")
    st.markdown(result.get("response", ""))
    
    st.divider()
    
    data_shape = result.get("data_shape", "")
    if data_shape:
        st.caption(f"📊 数据规模: {data_shape}")
    
    recommendations = result.get("chart_recommendations", [])
    if recommendations:
        render_recommendations(recommendations)
    
    interactive_charts = result.get("interactive_charts", {})
    if interactive_charts:
        render_chart_gallery(interactive_charts, recommendations)
    
    chart_files = result.get("chart_files", [])
    if chart_files:
        st.markdown("### 📁 导出文件")
        for f in chart_files:
            st.caption(f"• {f}")
    
    tables = result.get("tables", [])
    if tables:
        st.markdown("### 📋 数据表格")
        for t in tables:
            st.caption(f"• {t}")


def render_chart_type_selector(available_types: List[str]) -> List[str]:
    """
    渲染图表类型选择器
    
    Args:
        available_types: 可用的图表类型列表
    
    Returns:
        选中的图表类型列表
    """
    st.markdown("### 📊 选择图表类型")
    
    cols = st.columns(3)
    
    selected = []
    
    for i, chart_type in enumerate(available_types):
        col = cols[i % 3]
        with col:
            if st.checkbox(chart_type, key=f"chart_{chart_type}"):
                selected.append(chart_type)
    
    return selected


CHART_TYPE_NAMES = {
    "histogram": "直方图",
    "scatter": "散点图",
    "line": "折线图",
    "bar": "条形图",
    "pie": "饼图",
    "boxplot": "箱线图",
    "heatmap": "热力图",
    "violin": "小提琴图",
    "kde": "核密度图",
    "stacked_bar": "堆叠条形图",
    "grouped_bar": "分组条形图",
    "area": "面积图",
    "stacked_area": "堆叠面积图",
    "radar": "雷达图",
    "pairplot": "配对图",
}


def get_chart_display_name(chart_type: str) -> str:
    """
    获取图表类型的显示名称
    
    Args:
        chart_type: 图表类型标识符
    
    Returns:
        显示名称
    """
    return CHART_TYPE_NAMES.get(chart_type, chart_type)
