"""
OpsMind - 美化版 Streamlit Web 应用
实现高级 ChatGPT 风格的对话界面，集成所有后端服务
支持多会话管理和上下文保持
"""

import os
import sys
import streamlit as st
from datetime import datetime
from pathlib import Path
import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src.main_workflow import OpsMindCore
from src.utils.database import ChatDatabase
from src.ui.chart_components import render_interactive_chart, render_recommendations, render_chart_gallery


st.set_page_config(
    page_title="OpsMind - 智能运营决策中枢",
    page_icon="🚀",
    layout="wide",
    initial_sidebar_state="expanded",
)

st.markdown("""
    <style>
    @import url('https://fonts.googleapis.com/css2?family=Inter:wght@300;400;500;600;700&display=swap');
    @import url('https://fonts.googleapis.com/icon?family=Material+Icons+Round');

    /* ─────────────────────────────────────────
       BASE — Light Airy Foundation
    ───────────────────────────────────────── */
    *, *::before, *::after {
        font-family: 'Inter', -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif !important;
        box-sizing: border-box;
        -webkit-font-smoothing: antialiased;
    }

    /* App background: warm near-white, never pure white */
    .stApp,
    [data-testid="stAppViewContainer"],
    [data-testid="stMain"] {
        background: #F2F2F7 !important;
        color: #1A1A1E !important;
    }
    [data-testid="stHeader"] {
        background: rgba(242,242,247,0.85) !important;
        backdrop-filter: blur(20px) !important;
        -webkit-backdrop-filter: blur(20px) !important;
    }

    .main .block-container {
        max-width: 840px !important;
        padding-top: 2.4rem !important;
        padding-bottom: 3.6rem !important;
        padding-left: 2rem !important;
        padding-right: 2rem !important;
    }

    /* ─────────────────────────────────────────
       SIDEBAR — Frosted Glass Panel
    ───────────────────────────────────────── */
    [data-testid="stSidebar"],
    [data-testid="stSidebar"] > div {
        background: rgba(248,248,252,0.88) !important;
        backdrop-filter: blur(24px) !important;
        -webkit-backdrop-filter: blur(24px) !important;
        border-right: 1px solid rgba(0,0,0,0.06) !important;
    }
    section[data-testid="stSidebar"] { min-width: 272px !important; }

    /* Sidebar text */
    [data-testid="stSidebar"] p,
    [data-testid="stSidebar"] label,
    [data-testid="stSidebar"] .stMarkdown { color: #6E6E73 !important; font-size: 0.875rem !important; }
    [data-testid="stSidebar"] .stCaption  { color: #AEAEB2 !important; font-size: 0.80rem !important; }

    /* Sidebar all buttons — no background, hover only */
    [data-testid="stSidebar"] .stButton > button {
        background: transparent !important;
        color: #3A3A3E !important;
        border: none !important;
        border-radius: 10px !important;
        padding: 10px 14px !important;
        font-size: 0.9rem !important;
        font-weight: 400 !important;
        min-height: 40px !important;
        width: 100% !important;
        box-shadow: none !important;
        transform: none !important;
        transition: background 0.12s ease !important;
        text-align: left !important;
        justify-content: flex-start !important;
    }
    [data-testid="stSidebar"] .stButton > button:hover {
        background: rgba(0,0,0,0.05) !important;
        color: #1A1A1E !important;
        transform: none !important;
        box-shadow: none !important;
    }

    /* New session button — accent outline, no fill */
    [data-testid="stSidebar"] .stButton:first-of-type > button {
        background: transparent !important;
        border: 1px solid rgba(107,92,231,0.35) !important;
        color: #6B5CE7 !important;
        font-weight: 500 !important;
        justify-content: center !important;
        border-radius: 8px !important;
        height: 38px !important;
        box-shadow: 0 2px 10px rgba(107,92,231,0.10) !important;
    }
    [data-testid="stSidebar"] .stButton:first-of-type > button:hover {
        background: rgba(107,92,231,0.07) !important;
        border-color: rgba(107,92,231,0.55) !important;
    }

    /* Session row */
    [data-testid="stSidebar"] [data-testid="stHorizontalBlock"] {
        gap: 4px !important;
        align-items: center !important;
    }
    [data-testid="stSidebar"] [data-testid="stHorizontalBlock"] .stButton { margin-bottom: 0 !important; }
    [data-testid="stSidebar"] [data-testid="stHorizontalBlock"] [data-testid="stColumn"]:first-child .stButton > button {
        justify-content: flex-start !important;
        color: #3A3A3E !important;
        padding: 10px 10px 10px 14px !important;
        min-height: 40px !important;
        overflow: hidden !important;
    }
    /* Truncate long session titles */
    [data-testid="stSidebar"] [data-testid="stHorizontalBlock"] [data-testid="stColumn"]:first-child .stButton > button p,
    [data-testid="stSidebar"] [data-testid="stHorizontalBlock"] [data-testid="stColumn"]:first-child .stButton > button span {
        white-space: nowrap !important;
        overflow: hidden !important;
        text-overflow: ellipsis !important;
        max-width: 100% !important;
        display: block !important;
    }
    [data-testid="stSidebar"] [data-testid="stHorizontalBlock"] [data-testid="stColumn"]:not(:first-child) .stButton > button {
        padding: 0 !important;
        min-height: 40px !important;
        width: 36px !important;
        max-width: 36px !important;
        justify-content: center !important;
        font-size: 0.82rem !important;
        opacity: 0.28 !important;
        flex-shrink: 0 !important;
    }
    [data-testid="stSidebar"] [data-testid="stHorizontalBlock"] [data-testid="stColumn"]:not(:first-child) .stButton > button:hover {
        opacity: 1 !important; background: rgba(0,0,0,0.05) !important;
    }

    /* Session metadata */
    .session-meta-row {
        display: flex; align-items: center; gap: 4px;
        padding: 0 10px 8px 16px; margin-top: -2px; line-height: 1.2;
    }
    .meta-date  { font-size: 0.70rem; color: #AEAEB2; white-space: nowrap; flex-shrink: 0; }
    .meta-sep   { font-size: 0.70rem; color: rgba(174,174,178,0.5); flex-shrink: 0; }
    .meta-file  { font-size: 0.70rem; color: #AEAEB2; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; max-width: 130px; }

    /* Sidebar headings */
    [data-testid="stSidebar"] h1,
    [data-testid="stSidebar"] h2,
    [data-testid="stSidebar"] h3 {
        color: #AEAEB2 !important;
        font-size: 0.72rem !important; font-weight: 600 !important;
        letter-spacing: 0.08em !important; text-transform: uppercase !important;
        margin-top: 1.4rem !important; margin-bottom: 0.5rem !important;
        padding-bottom: 0 !important; border-bottom: none !important;
    }

    /* Sidebar expanders */
    [data-testid="stSidebar"] [data-testid="stExpander"] {
        background: rgba(255,255,255,0.60) !important;
        border: none !important;
        border-radius: 12px !important;
        box-shadow: 0 1px 4px rgba(0,0,0,0.06) !important;
    }
    [data-testid="stSidebar"] [data-testid="stExpander"] summary { color: #3A3A3E !important; font-size: 0.875rem !important; }

    /* Sidebar file uploader */
    [data-testid="stSidebar"] [data-testid="stFileUploader"] {
        background: rgba(255,255,255,0.70) !important;
        border: 1.5px dashed rgba(107,92,231,0.25) !important;
        border-radius: 12px !important; padding: 4px 0 !important;
    }

    /* Sidebar text / number inputs */
    [data-testid="stSidebar"] .stTextInput input,
    [data-testid="stSidebar"] .stNumberInput input {
        background: rgba(255,255,255,0.80) !important;
        border: none !important;
        border-bottom: 1.5px solid rgba(0,0,0,0.12) !important;
        border-radius: 0 !important;
        color: #1A1A1E !important; font-size: 0.875rem !important;
        box-shadow: none !important;
    }
    [data-testid="stSidebar"] .stTextInput input:focus,
    [data-testid="stSidebar"] .stNumberInput input:focus {
        border-bottom-color: #6B5CE7 !important;
        box-shadow: none !important;
    }

    /* Sidebar multiselect */
    [data-testid="stSidebar"] .stMultiSelect > div > div {
        background: rgba(255,255,255,0.80) !important;
        border: none !important; border-radius: 10px !important; color: #1A1A1E !important;
        box-shadow: 0 1px 4px rgba(0,0,0,0.07) !important;
    }

    /* Sidebar divider */
    [data-testid="stSidebar"] hr {
        border: none !important; height: 1px !important;
        background: rgba(0,0,0,0.07) !important; margin: 0.9rem 0 !important;
    }

    /* Code / inline-code in sidebar: strip green, use neutral */
    [data-testid="stSidebar"] code,
    [data-testid="stSidebar"] .stCaption code,
    [data-testid="stSidebar"] .stMarkdown code {
        background: #F3F4F6 !important;
        color: #4B5563 !important;
        border: 1px solid #E5E7EB !important;
        border-radius: 5px !important;
        padding: 1px 6px !important;
        font-size: 0.82rem !important;
        font-family: 'SF Mono', 'Fira Code', monospace !important;
    }
    [data-testid="stSidebar"] [data-testid="stFileUploader"],
    [data-testid="stSidebar"] .stMarkdown { padding-left: 0 !important; }

    /* ─────────────────────────────────────────
       STATUS BAR (replaces metric cards)
    ───────────────────────────────────────── */
    .status-bar {
        display: flex;
        align-items: center;
        gap: 8px;
        padding: 8px 0 16px;
        flex-wrap: wrap;
    }
    .s-item {
        display: inline-flex;
        align-items: center;
        gap: 6px;
        background: rgba(0,0,0,0.04);
        padding: 4px 11px 4px 9px;
        border-radius: 99px;
        line-height: 1;
        transition: background 0.12s ease;
    }
    .s-item:hover { background: rgba(107,92,231,0.07); }
    .s-dot {
        width: 6px; height: 6px; border-radius: 50%;
        background: #34C759; flex-shrink: 0;
        display: inline-block;
        vertical-align: middle;
        position: relative; top: -0.5px;
        box-shadow: 0 0 0 2px rgba(52,199,89,0.18);
    }
    .s-dot.inactive { background: #AEAEB2; box-shadow: none; }
    .s-dot.accent   { background: #6B5CE7; box-shadow: 0 0 0 2px rgba(107,92,231,0.18); }
    .s-text {
        font-size: 0.80rem;
        color: #6E6E73;
        font-weight: 400;
        line-height: 1;
        vertical-align: middle;
    }
    .s-sep  { color: #D1D1D6; font-size: 0.8rem; user-select: none; line-height: 1; }

    /* ─────────────────────────────────────────
       MESSAGES — Airy Floating Cards
    ───────────────────────────────────────── */
    .user-message {
        background: rgba(107,92,231,0.10);
        color: #2C2C30;
        padding: 13px 18px;
        border-radius: 18px 18px 4px 18px;
        margin: 8px 0 8px auto;
        max-width: 76%;
        word-wrap: break-word;
        font-size: 0.925rem;
        line-height: 1.65;
    }

    .assistant-message {
        background: rgba(255,255,255,0.85);
        backdrop-filter: blur(12px);
        -webkit-backdrop-filter: blur(12px);
        color: #1A1A1E;
        padding: 16px 20px;
        border-radius: 4px 18px 18px 18px;
        margin: 8px auto 8px 0;
        max-width: 88%;
        word-wrap: break-word;
        font-size: 0.925rem;
        line-height: 1.75;
        box-shadow: 0 2px 16px rgba(0,0,0,0.07), 0 0 0 1px rgba(0,0,0,0.04);
    }

    .info-message {
        background: rgba(52,199,89,0.08);
        color: #1A7A38;
        padding: 12px 18px;
        border-radius: 10px;
        border-left: 3px solid #34C759;
        margin: 8px 0; font-size: 0.875rem;
    }
    .error-message {
        background: rgba(255,59,48,0.07);
        color: #C0392B;
        padding: 12px 18px;
        border-radius: 10px;
        border-left: 3px solid #FF3B30;
        margin: 8px 0; font-size: 0.875rem;
    }

    /* ─────────────────────────────────────────
       GLOBAL BUTTONS — Minimal, no heavy fill
    ───────────────────────────────────────── */
    .stButton > button {
        background: rgba(255,255,255,0.80) !important;
        color: #3A3A3E !important;
        border: none !important;
        border-radius: 10px !important;
        padding: 9px 18px !important;
        font-weight: 500 !important;
        font-size: 0.875rem !important;
        transition: background 0.12s ease, box-shadow 0.12s ease !important;
        box-shadow: 0 1px 6px rgba(0,0,0,0.09) !important;
        transform: none !important;
    }
    .stButton > button:hover {
        background: rgba(255,255,255,0.96) !important;
        box-shadow: 0 2px 12px rgba(0,0,0,0.13) !important;
        transform: none !important;
    }
    .stButton > button:active {
        background: rgba(240,240,245,1) !important;
        box-shadow: 0 1px 4px rgba(0,0,0,0.08) !important;
        transform: none !important;
    }

    /* Send button — accent fill */
    [data-testid="stHorizontalBlock"] > [data-testid="column"]:last-child .stButton > button {
        background: #6B5CE7 !important;
        color: #ffffff !important;
        border: none !important;
        border-radius: 8px !important;
        height: 38px !important;
        min-height: 38px !important;
        padding: 0 20px !important;
        display: flex !important;
        align-items: center !important;
        justify-content: center !important;
        box-shadow: 0 2px 10px rgba(107,92,231,0.25) !important;
    }
    [data-testid="stHorizontalBlock"] > [data-testid="column"]:last-child .stButton > button:hover {
        background: #5A4DD6 !important;
        box-shadow: 0 4px 14px rgba(107,92,231,0.35) !important;
    }

    /* ─────────────────────────────────────────
       TEXT INPUT — Floating card, no border
    ───────────────────────────────────────── */
    .stTextInput > div > div > input,
    .stTextArea > div > div > textarea {
        border: 1px solid #E5E7EB !important;
        border-radius: 8px !important;
        background: #ffffff !important;
        color: #1A1A1E !important;
        font-size: 0.9rem !important;
        line-height: 1.5 !important;
        padding: 9px 14px !important;
        box-shadow: 0 1px 3px rgba(0,0,0,0.06) !important;
        transition: border-color 0.15s ease, box-shadow 0.15s ease !important;
        vertical-align: middle !important;
    }
    .stTextInput > div > div > input:focus,
    .stTextArea > div > div > textarea:focus {
        border-color: #6B5CE7 !important;
        box-shadow: 0 0 0 3px rgba(107,92,231,0.12), 0 1px 3px rgba(0,0,0,0.06) !important;
        background: #ffffff !important;
    }
    /* Wrapper: strip Streamlit's own border/shadow so only input ring shows */
    .stTextInput > div,
    .stTextInput > div > div {
        border: none !important;
        box-shadow: none !important;
        background: transparent !important;
        padding: 0 !important;
        display: flex !important;
        align-items: center !important;
    }
    .stTextInput > div > div > input::placeholder,
    .stTextArea > div > div > textarea::placeholder { color: #AEAEB2 !important; }

    /* ─────────────────────────────────────────
       MISC — divider, scrollbar, expanders, tabs
    ───────────────────────────────────────── */
    hr {
        border: none !important; height: 1px !important;
        background: rgba(0,0,0,0.07) !important; margin: 1.2rem 0 !important;
    }

    ::-webkit-scrollbar { width: 4px; }
    ::-webkit-scrollbar-track { background: transparent; }
    ::-webkit-scrollbar-thumb { background: rgba(0,0,0,0.15); border-radius: 4px; }
    ::-webkit-scrollbar-thumb:hover { background: rgba(107,92,231,0.35); }

    /* Expanders (main area) */
    [data-testid="stExpander"] {
        background: rgba(255,255,255,0.70) !important;
        border: none !important; border-radius: 14px !important;
        box-shadow: 0 1px 8px rgba(0,0,0,0.06) !important;
    }

    /* Streamlit status widget */
    [data-testid="stStatusContainer"] {
        background: rgba(255,255,255,0.75) !important;
        border: none !important; border-radius: 14px !important;
        box-shadow: 0 2px 12px rgba(0,0,0,0.07) !important;
    }

    /* Selectbox / multiselect */
    .stSelectbox > div > div, .stMultiSelect > div > div {
        background: rgba(255,255,255,0.80) !important;
        border: none !important; border-radius: 10px !important;
        color: #1A1A1E !important;
        box-shadow: 0 1px 6px rgba(0,0,0,0.07) !important;
    }

    /* Tabs */
    .stTabs [data-baseweb="tab-list"] {
        background: rgba(0,0,0,0.04) !important;
        border-radius: 12px !important; padding: 4px !important; gap: 4px !important;
    }
    .stTabs [data-baseweb="tab"] {
        background: transparent !important; color: #6E6E73 !important;
        border-radius: 9px !important; padding: 6px 16px !important; font-size: 0.875rem !important;
    }
    .stTabs [aria-selected="true"] {
        background: rgba(255,255,255,0.90) !important; color: #1A1A1E !important;
        box-shadow: 0 1px 4px rgba(0,0,0,0.10) !important;
    }

    /* Dataframe */
    [data-testid="stDataFrame"] {
        border: none !important; border-radius: 12px !important;
        box-shadow: 0 1px 8px rgba(0,0,0,0.07) !important;
    }

    /* Metrics widget */
    [data-testid="stMetricValue"] { color: #1A1A1E !important; }
    [data-testid="stMetricLabel"] { color: #8E8E93 !important; }

    /* Caption */
    .stCaption, [data-testid="stCaptionContainer"] { color: #AEAEB2 !important; }

    /* Alerts */
    .stAlert { border-radius: 12px !important; box-shadow: 0 1px 6px rgba(0,0,0,0.06) !important; }

    /* ─────────────────────────────────────────
       SIDEBAR COLLAPSE BUTTON
    ───────────────────────────────────────── */
    [data-testid="stSidebarCollapseButton"] span,
    [data-testid="stSidebarNavCollapseButton"] span,
    button[data-testid="stBaseButton-headerNoPadding"] span {
        font-family: 'Material Icons Round', 'Material Icons' !important;
        font-size: 20px !important; color: #8E8E93 !important;
        font-style: normal; font-weight: normal; line-height: 1;
        text-rendering: optimizeLegibility;
        -webkit-font-feature-settings: 'liga';
    }
    [data-testid="stSidebarCollapseButton"] button,
    [data-testid="stSidebarNavCollapseButton"] button,
    button[data-testid="stBaseButton-headerNoPadding"] {
        background: rgba(0,0,0,0.05) !important;
        border: none !important; border-radius: 8px !important;
        width: 32px !important; height: 32px !important;
        display: flex !important; align-items: center !important; justify-content: center !important;
        padding: 0 !important; cursor: pointer !important;
        transition: background 0.12s ease !important;
        box-shadow: none !important; transform: none !important;
    }
    [data-testid="stSidebarCollapseButton"] button:hover,
    button[data-testid="stBaseButton-headerNoPadding"]:hover {
        background: rgba(107,92,231,0.12) !important;
        transform: none !important; box-shadow: none !important;
    }


    /* ─────────────────────────────────────────
       LIGHT-THEME GLOBAL FIXES
       Force every dark Streamlit default to light
    ───────────────────────────────────────── */

    /* ── Root / body override (Streamlit dark-mode guard) ── */
    body, .stApp { color-scheme: light !important; }

    /* ── File uploader dropzone ── */
    [data-testid="stFileUploader"],
    [data-testid="stFileUploaderDropzone"],
    section[data-testid="stFileUploadDropzone"] {
        background: rgba(255,255,255,0.75) !important;
        border: 1.5px dashed rgba(107,92,231,0.28) !important;
        border-radius: 14px !important;
        box-shadow: none !important;
    }
    [data-testid="stFileUploaderDropzone"] label,
    [data-testid="stFileUploaderDropzone"] p,
    [data-testid="stFileUploaderDropzone"] span,
    section[data-testid="stFileUploadDropzone"] span,
    section[data-testid="stFileUploadDropzone"] p {
        color: #8E8E93 !important;
    }
    /* "Browse files" button inside uploader */
    [data-testid="stFileUploaderDropzone"] button,
    section[data-testid="stFileUploadDropzone"] button {
        background: rgba(107,92,231,0.10) !important;
        color: #6B5CE7 !important;
        border: 1px solid rgba(107,92,231,0.28) !important;
        border-radius: 8px !important;
        box-shadow: none !important;
    }
    [data-testid="stFileUploaderDropzone"] button:hover,
    section[data-testid="stFileUploadDropzone"] button:hover {
        background: rgba(107,92,231,0.18) !important;
    }

    /* ── All Streamlit native button variants ── */
    button[kind="secondary"],
    button[kind="primary"],
    button[kind="tertiary"],
    button[kind="borderless"],
    button[data-testid="stBaseButton-secondary"],
    button[data-testid="stBaseButton-primary"],
    button[data-testid="stBaseButton-tertiary"],
    button[data-testid="stBaseButton-borderless"] {
        background: rgba(255,255,255,0.80) !important;
        color: #3A3A3E !important;
        border: none !important;
        border-radius: 10px !important;
        box-shadow: 0 1px 6px rgba(0,0,0,0.09) !important;
    }
    button[kind="secondary"]:hover,
    button[kind="primary"]:hover,
    button[kind="tertiary"]:hover,
    button[kind="borderless"]:hover,
    button[data-testid="stBaseButton-secondary"]:hover,
    button[data-testid="stBaseButton-primary"]:hover {
        background: rgba(255,255,255,0.96) !important;
        box-shadow: 0 2px 12px rgba(0,0,0,0.12) !important;
    }

    /* ── Download button ── */
    [data-testid="stDownloadButton"] button {
        background: rgba(255,255,255,0.80) !important;
        color: #3A3A3E !important;
        border: none !important;
        border-radius: 10px !important;
        box-shadow: 0 1px 6px rgba(0,0,0,0.09) !important;
    }

    /* ── Number input ── */
    .stNumberInput input {
        background: rgba(255,255,255,0.90) !important;
        border: none !important;
        border-radius: 10px !important;
        color: #1A1A1E !important;
        box-shadow: 0 1px 6px rgba(0,0,0,0.08) !important;
    }
    .stNumberInput [data-testid="stNumberInputContainer"] {
        background: rgba(255,255,255,0.90) !important;
        border: none !important;
        border-radius: 10px !important;
        box-shadow: 0 1px 6px rgba(0,0,0,0.08) !important;
    }
    /* +/- stepper buttons */
    .stNumberInput button {
        background: transparent !important;
        color: #6E6E73 !important;
        border: none !important;
        box-shadow: none !important;
    }

    /* ── Select box dropdown ── */
    .stSelectbox [data-baseweb="select"] > div,
    .stSelectbox [data-baseweb="select"] input,
    [data-baseweb="popover"],
    [data-baseweb="menu"] {
        background: rgba(255,255,255,0.95) !important;
        border: none !important;
        border-radius: 10px !important;
        color: #1A1A1E !important;
        box-shadow: 0 4px 20px rgba(0,0,0,0.12) !important;
    }
    [data-baseweb="option"] { color: #1A1A1E !important; background: transparent !important; }
    [data-baseweb="option"]:hover { background: rgba(107,92,231,0.08) !important; }

    /* ── Multiselect tags ── */
    [data-baseweb="tag"] {
        background: rgba(107,92,231,0.12) !important;
        color: #6B5CE7 !important;
        border-radius: 6px !important;
        border: none !important;
    }

    /* ── Slider ── */
    [data-testid="stSlider"] [data-baseweb="slider"] [data-testid="stThumbValue"] {
        background: #6B5CE7 !important; color: white !important;
    }

    /* ── Streamlit block containers (prevent dark backgrounds) ── */
    [data-testid="stVerticalBlock"],
    [data-testid="stHorizontalBlock"],
    [data-testid="element-container"],
    [data-testid="stColumn"] {
        background: transparent !important;
    }

    /* ── Streamlit form ── */
    [data-testid="stForm"] {
        background: rgba(255,255,255,0.60) !important;
        border: none !important;
        border-radius: 14px !important;
        box-shadow: 0 1px 8px rgba(0,0,0,0.06) !important;
        padding: 1rem !important;
    }

    /* ── Streamlit info/success/warning/error alerts ── */
    [data-testid="stAlert"][data-baseweb="notification"] {
        background: rgba(255,255,255,0.75) !important;
        border-radius: 12px !important;
        border: none !important;
        box-shadow: 0 1px 6px rgba(0,0,0,0.07) !important;
    }
    .stSuccess { background: rgba(52,199,89,0.10) !important; color: #1A6B32 !important; }
    .stInfo    { background: rgba(107,92,231,0.08) !important; color: #3A3059 !important; }
    .stWarning { background: rgba(255,149,0,0.10) !important;  color: #7A4800 !important; }
    .stError   { background: rgba(255,59,48,0.08) !important;  color: #8B1A14 !important; }

    /* ── Streamlit spinner ── */
    .stSpinner > div { border-top-color: #6B5CE7 !important; }

    /* ── Checkbox / radio ── */
    [data-testid="stCheckbox"] label,
    [data-testid="stRadio"] label { color: #3A3A3E !important; }

    /* ── Dataframe header ── */
    [data-testid="stDataFrame"] th {
        background: rgba(242,242,247,1) !important;
        color: #6E6E73 !important;
    }
    [data-testid="stDataFrame"] td { color: #1A1A1E !important; background: white !important; }

    /* ── stMarkdown links ── */
    a { color: #6B5CE7 !important; }
    a:hover { color: #5A4DD6 !important; }

    /* ── Caption / small text ── */
    small, .stCaption { color: #AEAEB2 !important; }

    /* ── Streamlit progress bar ── */
    [data-testid="stProgressBar"] > div { background: #6B5CE7 !important; }
    [data-testid="stProgressBar"] { background: rgba(107,92,231,0.12) !important; border-radius: 99px !important; }


    section.main { position: relative; }
    </style>

    <script>
    setTimeout(function() { window.scrollTo(0, document.body.scrollHeight); }, 150);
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
    if "renaming_session" not in st.session_state:
        st.session_state.renaming_session = None


init_session_state()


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



def display_message(message: dict):
    """显示单个消息"""
    role = message.get("role", "assistant")
    content = message.get("content", "")
    timestamp = message.get("timestamp", "")
    intent = message.get("intent", "")

    if role == "user":
        # 用户消息：右对齐，图标在右侧
        col_msg, _spacer = st.columns([0.82, 0.18])
        with col_msg:
            st.markdown(
                f"<div style='text-align:right;font-size:0.75rem;color:#AEAEB2;margin-bottom:3px;padding-right:2px;'>你 · {timestamp}</div>",
                unsafe_allow_html=True
            )
            st.markdown(f"<div class='user-message'>{content}</div>", unsafe_allow_html=True)

    elif role == "assistant":
        # 助手消息：左对齐，图标在左侧
        col_icon, col_msg = st.columns([0.06, 0.94])
        with col_icon:
            st.markdown(
                "<div style='width:28px;height:28px;border-radius:50%;"
                "background:linear-gradient(135deg,#7c3aed,#4f46e5);"
                "display:flex;align-items:center;justify-content:center;"
                "font-size:0.72rem;color:white;margin-top:4px;font-weight:700;"
                "box-shadow:0 2px 8px rgba(124,58,237,0.40);'>O</div>",
                unsafe_allow_html=True
            )
        with col_msg:
            meta = "OpsMind"
            if intent:
                meta += f" · {intent}"
            meta += f" · {timestamp}"
            st.markdown(
                f"<div style='font-size:0.75rem;color:#AEAEB2;margin-bottom:4px;font-weight:400;'>{meta}</div>",
                unsafe_allow_html=True
            )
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
    """处理用户查询（流式输出版）"""
    timestamp = format_timestamp()
    st.session_state.messages.append({
        "role": "user",
        "content": query,
        "timestamp": timestamp,
        "intent": None,
    })

    core = st.session_state.core
    core.set_charts_path(st.session_state.chart_save_path)
    gen = core.process_query_streaming(query, st.session_state.current_session_id)

    result = None
    first_non_progress = None

    # ── 阶段 1：工具调用进度（在 status 框内实时更新）─────────────────────────
    with st.status("思考中...", expanded=True) as status:
        for event_type, event_data in gen:
            if event_type == "progress":
                status.write(event_data)
            else:
                first_non_progress = (event_type, event_data)
                break
        status.update(label="✅ 分析完成", state="complete")

    # ── 阶段 2：流式输出最终回答（在 status 框下方）─────────────────────────
    col_icon, col_msg = st.columns([0.06, 0.94])
    with col_icon:
        st.markdown(
            "<div style='width:26px;height:26px;border-radius:50%;background:#6B5CE7;"
            "display:flex;align-items:center;justify-content:center;"
            "font-size:0.72rem;color:white;margin-top:4px;font-weight:600;"
            "box-shadow:0 1px 6px rgba(107,92,231,0.30);'>O</div>",
            unsafe_allow_html=True
        )
    with col_msg:
        st.markdown(
            f"<div style='font-size:0.75rem;color:#AEAEB2;margin-bottom:4px;font-weight:400;'>OpsMind · {format_timestamp()}</div>",
            unsafe_allow_html=True
        )
        response_area = st.empty()
        full_response = ""

        # 处理 break 出 status 循环前拿到的第一个非 progress 事件
        def _process_event(evt, data):
            nonlocal full_response, result
            if evt == "chunk":
                full_response += data
                response_area.markdown(
                    f"<div class='assistant-message'>{full_response}▌</div>",
                    unsafe_allow_html=True
                )
            elif evt == "done":
                result = data

        if first_non_progress:
            _process_event(*first_non_progress)

        # 继续消费剩余事件
        for event_type, event_data in gen:
            _process_event(event_type, event_data)

        # 最终渲染（去掉光标 ▌）
        if full_response:
            response_area.markdown(
                f"<div class='assistant-message'>{full_response}</div>",
                unsafe_allow_html=True
            )

    # ── 阶段 3：处理结果、写入 session state、渲染图表 ──────────────────────
    if result is None:
        result = {"status": "error", "error": "未收到结果"}

    status_val = result.get("status", "error")
    intent = result.get("intent", "RAG")

    if status_val == "success":
        # 构建完整回答内容（含数据规模、来源）
        response_text = full_response or result.get("response") or result.get("answer", "")
        data_shape = result.get("data_shape", "")
        sources = result.get("sources", [])
        content = response_text
        if data_shape:
            content += f"\n\n📊 **数据规模:** {data_shape}"
        if sources:
            content += "\n\n📌 **从以下文档中获取:**\n"
            for src in sources[:3]:
                content += f"• {src}\n"

        st.session_state.messages.append({
            "role": "assistant",
            "content": content,
            "timestamp": format_timestamp(),
            "intent": intent,
        })

        if intent in ("DATA", "MIXED"):
            interactive_charts = result.get("interactive_charts", {})
            chart_recommendations = result.get("chart_recommendations", [])
            if interactive_charts:
                st.session_state.last_interactive_charts = interactive_charts
                st.session_state.last_recommendations = chart_recommendations

    elif status_val == "waiting":
        content = result.get("message", "请上传文件")
        st.session_state.messages.append({
            "role": "info",
            "content": content,
            "timestamp": format_timestamp(),
        })

    else:
        error_msg = result.get("error", "未知错误")
        st.session_state.messages.append({
            "role": "error",
            "content": f"处理失败: {error_msg}",
            "timestamp": format_timestamp(),
        })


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


def delete_current_session(session_id: str = None):
    """删除指定会话（默认删除当前会话）"""
    target_id = session_id or st.session_state.current_session_id
    st.session_state.core.delete_session(target_id)
    sessions = st.session_state.core.list_sessions()
    if sessions:
        switch_to_session(sessions[0]["session_id"])
    else:
        create_new_session()


def render_session_list():
    """渲染会话列表（含重命名功能）"""
    sessions = st.session_state.core.list_sessions()
    current_sid = st.session_state.current_session_id

    st.markdown("### 💬 会话")

    if st.button("＋  新建会话", use_container_width=True, key="new_session_btn"):
        create_new_session()

    if not sessions:
        st.markdown(
            '<p style="color:#718096;font-size:0.78rem;'
            'text-align:center;padding:16px 0;margin:0;">暂无会话</p>',
            unsafe_allow_html=True,
        )
        return

    st.markdown('<div style="height:4px;"></div>', unsafe_allow_html=True)

    for session in sessions:
        sid = session["session_id"]
        is_active = sid == current_sid
        is_renaming = st.session_state.renaming_session == sid
        title = session["title"]
        title_display = title[:22] + ("…" if len(title) > 22 else "")

        # Compact timestamp: "MM-DD HH:MM"
        raw_ts = session.get("updated_at", "") or ""
        short_ts = raw_ts[5:16] if len(raw_ts) >= 16 else raw_ts[:10]

        # File name only (no full path)
        raw_fp = session.get("file_path", "") or ""
        file_name = Path(raw_fp).name if raw_fp else ""

        if is_renaming:
            new_title = st.text_input(
                "新名称",
                value=title,
                key=f"rename_input_{sid}",
                max_chars=50,
                label_visibility="collapsed",
            )
            c1, c2 = st.columns(2)
            with c1:
                if st.button("✓ 确认", key=f"rename_ok_{sid}", use_container_width=True):
                    if new_title.strip():
                        st.session_state.core.rename_session(sid, new_title.strip())
                    st.session_state.renaming_session = None
                    st.rerun()
            with c2:
                if st.button("✗ 取消", key=f"rename_cancel_{sid}", use_container_width=True):
                    st.session_state.renaming_session = None
                    st.rerun()
            continue

        # Hidden marker — JS reads data-active to apply gradient highlight
        st.markdown(
            f'<div class="session-marker" data-sid="{sid}" '
            f'data-active="{"true" if is_active else "false"}" '
            f'style="height:0;overflow:hidden;margin:0;padding:0;"></div>',
            unsafe_allow_html=True,
        )

        # Session row: title button + icon actions
        col_t, col_e, col_d = st.columns([0.70, 0.15, 0.15])
        with col_t:
            if st.button(title_display, key=f"session_{sid}", use_container_width=True):
                if not is_active:
                    switch_to_session(sid)
        with col_e:
            if st.button("✏", key=f"rename_{sid}", help="重命名", use_container_width=True):
                st.session_state.renaming_session = sid
                st.rerun()
        with col_d:
            if st.button("✕", key=f"del_{sid}", help="删除", use_container_width=True):
                delete_current_session(sid)

        # Metadata: timestamp · filename
        meta_parts = []
        if short_ts:
            meta_parts.append(f'<span class="meta-date">{short_ts}</span>')
        if file_name:
            meta_parts.append(f'<span class="meta-file">⌁ {file_name}</span>')
        if meta_parts:
            st.markdown(
                '<div class="session-meta-row">'
                + '<span class="meta-sep"> · </span>'.join(meta_parts)
                + '</div>',
                unsafe_allow_html=True,
            )

    # JS: apply active-session gradient highlight after Streamlit renders
    st.markdown("""
        <script>
        (function applyActiveStyles() {
            document.querySelectorAll('.session-marker[data-active="true"]').forEach(function(m) {
                var ec = m.closest('[data-testid="element-container"]');
                if (!ec) return;
                var next = ec.nextElementSibling;
                if (!next) return;
                var hb = next.querySelector('[data-testid="stHorizontalBlock"]');
                if (!hb) return;
                var btn = hb.querySelector('[data-testid="stColumn"]:first-child button');
                if (btn) {
                    btn.style.setProperty('background',
                        'rgba(255, 255, 255, 0.05)',
                        'important');
                    btn.style.setProperty('border-left',
                        '3px solid #805ad5', 'important');
                    btn.style.setProperty('border-radius', '0 8px 8px 0', 'important');
                    btn.style.setProperty('margin-left', '-3px', 'important');
                    btn.style.setProperty('color', '#d6bcfa', 'important');
                    btn.style.setProperty('font-weight', '500', 'important');
                    btn.style.setProperty('padding-left', '10px', 'important');
                }
            });
        })();
        [120, 400, 900].forEach(function(t) { setTimeout(applyActiveStyles, t); });
        </script>
    """, unsafe_allow_html=True)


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
        
        st.markdown("<div style='margin-top:24px;'></div>", unsafe_allow_html=True)
        st.divider()
        st.markdown("<div style=\"font-size:0.95rem;font-weight:600;color:#1A1A1E;letter-spacing:-0.01em;margin:0.4rem 0 1rem;padding-bottom:0.5rem;border-bottom:1px solid rgba(0,0,0,0.07)\">设置</div>", unsafe_allow_html=True)
        
        st.markdown("<div style=\"font-size:0.72rem;font-weight:600;letter-spacing:0.08em;text-transform:uppercase;color:#AEAEB2;margin:1rem 0 0.4rem\">数据导入</div>", unsafe_allow_html=True)
        st.markdown("<div style=\"font-size:0.8rem;color:#AEAEB2;margin-bottom:8px;\">xlsx · xls · csv</div>", unsafe_allow_html=True)
        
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
            st.markdown("<div style=\"font-size:0.72rem;font-weight:600;letter-spacing:0.08em;text-transform:uppercase;color:#AEAEB2;margin-bottom:6px;\">当前文件</div>", unsafe_allow_html=True)
            fname = st.session_state.uploaded_file.split("/")[-1]
            st.markdown(f"<div style=\"font-size:0.82rem;color:#3A3A3E;background:rgba(255,255,255,0.75);border-radius:8px;padding:8px 12px;word-break:break-all;box-shadow:0 1px 4px rgba(0,0,0,0.07);\">\U0001f4c4 {fname}</div>", unsafe_allow_html=True)
            
            if st.button("🗑️ 清除文件", use_container_width=True):
                st.session_state.core.clear_uploaded_file(st.session_state.current_session_id)
                st.session_state.uploaded_file = None
                st.rerun()
        
        st.divider()
        st.markdown("<div style=\"font-size:0.72rem;font-weight:600;letter-spacing:0.08em;text-transform:uppercase;color:#AEAEB2;margin-bottom:4px;\">图表设置</div>", unsafe_allow_html=True)
        st.markdown("<div style=\"font-size:0.8rem;color:#AEAEB2;margin-bottom:8px;\">配置图表保存位置</div>", unsafe_allow_html=True)
        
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
        st.markdown("<div style=\"font-size:0.72rem;font-weight:600;letter-spacing:0.08em;text-transform:uppercase;color:#AEAEB2;margin-bottom:8px;\">对话管理</div>", unsafe_allow_html=True)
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
        st.markdown("<div style=\"font-size:0.72rem;font-weight:600;letter-spacing:0.08em;text-transform:uppercase;color:#AEAEB2;margin-bottom:8px;\">系统状态</div>", unsafe_allow_html=True)
        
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
        <div style='margin-bottom:1.2rem;padding:0 0 1.6rem;border-bottom:1px solid rgba(0,0,0,0.07);'>
            <div style='font-size:1.9rem;font-weight:700;letter-spacing:-0.04em;line-height:1.1;color:#1A1A1E;'>OpsMind</div>
            <div style='font-size:0.875rem;color:#8E8E93;margin-top:5px;font-weight:400;'>智能运营决策中枢</div>
        </div>
    """, unsafe_allow_html=True)
    
    _has_file = bool(st.session_state.uploaded_file)
    _file_label = st.session_state.uploaded_file.split('/')[-1] if _has_file else '未加载'
    _file_dot_cls = 'accent' if _has_file else 'inactive'
    st.markdown(f"""
        <div class='status-bar'>
            <div class='s-item'><span class='s-dot accent'></span><span class='s-text'>DeepSeek</span></div>
            <span class='s-sep'>·</span>
            <div class='s-item'><span class='s-dot'></span><span class='s-text'>知识库就绪</span></div>
            <span class='s-sep'>·</span>
            <div class='s-item'><span class='s-dot {_file_dot_cls}'></span><span class='s-text'>数据 {_file_label}</span></div>
        </div>
    """, unsafe_allow_html=True)
    
    current_session = st.session_state.core.get_current_session()
    st.markdown(
        f"<div style='font-size:0.95rem;font-weight:600;color:#3A3A3E;margin:0.4rem 0 1.2rem;letter-spacing:-0.01em;'>{current_session.title}</div>",
        unsafe_allow_html=True
    )
    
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
    render_sidebar()
    render_main()


if __name__ == "__main__":
    main()
