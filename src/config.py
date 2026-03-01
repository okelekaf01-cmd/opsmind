"""
配置管理模块
从环境变量加载配置信息
"""

import os
from dotenv import load_dotenv
import logging

# 加载 .env 文件
load_dotenv()


class Config:
    """应用配置类"""
    
    # DeepSeek API 配置
    DEEPSEEK_API_KEY = os.getenv("DEEPSEEK_API_KEY", "")
    DEEPSEEK_API_BASE = os.getenv("DEEPSEEK_API_BASE", "https://api.deepseek.com/v1")
    
    # MaxKB API 配置
    MAXKB_API_KEY = os.getenv("MAXKB_API_KEY", "")
    MAXKB_BASE_URL = os.getenv("MAXKB_BASE_URL", "http://localhost:8080")
    
    # 应用配置
    APP_ENV = os.getenv("APP_ENV", "development")
    LOG_LEVEL = os.getenv("LOG_LEVEL", "INFO")
    
    # Streamlit 配置
    STREAMLIT_THEME = "dark"
    
    # 可视化配置
    CHART_THEME = os.getenv("CHART_THEME", "plotly_white")
    CHART_WIDTH = int(os.getenv("CHART_WIDTH", "800"))
    CHART_HEIGHT = int(os.getenv("CHART_HEIGHT", "600"))
    CHART_FONT_FAMILY = os.getenv("CHART_FONT_FAMILY", "SimHei, Arial")
    CHART_COLOR_SCALE = os.getenv("CHART_COLOR_SCALE", "Viridis")
    CHART_EXPORT_FORMAT = os.getenv("CHART_EXPORT_FORMAT", "png")
    CHART_DPI = int(os.getenv("CHART_DPI", "150"))
    
    # 推荐引擎配置
    RECOMMEND_MAX_CHARTS = int(os.getenv("RECOMMEND_MAX_CHARTS", "3"))
    RECOMMEND_MAX_TABLES = int(os.getenv("RECOMMEND_MAX_TABLES", "2"))
    RECOMMEND_MIN_SCORE = float(os.getenv("RECOMMEND_MIN_SCORE", "0.3"))
    
    @classmethod
    def validate(cls):
        """验证必要的配置"""
        errors = []
        
        if not cls.DEEPSEEK_API_KEY:
            errors.append("DEEPSEEK_API_KEY 未设置")
        
        if not cls.MAXKB_API_KEY:
            errors.append("MAXKB_API_KEY 未设置")
        
        if errors:
            raise ValueError("配置验证失败:\n" + "\n".join(errors))
        
        return True


def setup_logging(name: str = "opsmind"):
    """
    设置日志系统
    
    Args:
        name: logger 名称
    
    Returns:
        logger 实例
    """
    logger = logging.getLogger(name)
    log_level = getattr(logging, Config.LOG_LEVEL, logging.INFO)
    logger.setLevel(log_level)
    
    # 创建日志处理器
    log_dir = "logs"
    os.makedirs(log_dir, exist_ok=True)
    
    handler = logging.FileHandler(os.path.join(log_dir, "opsmind.log"))
    handler.setLevel(log_level)
    
    # 创建日志格式
    formatter = logging.Formatter(
        '%(asctime)s - %(name)s - %(levelname)s - %(message)s',
        datefmt='%Y-%m-%d %H:%M:%S'
    )
    handler.setFormatter(formatter)
    
    # 添加控制台处理器
    console_handler = logging.StreamHandler()
    console_handler.setLevel(log_level)
    console_handler.setFormatter(formatter)
    
    if not logger.handlers:
        logger.addHandler(handler)
        logger.addHandler(console_handler)
    
    return logger


# 初始化全局 logger
logger = setup_logging()
