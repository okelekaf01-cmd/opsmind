"""
日志工具模块
"""

from src.config import logger


def get_logger(name: str = "opsmind"):
    """获取 logger 实例"""
    return logger


def log_info(message: str):
    """记录信息日志"""
    logger.info(message)


def log_warning(message: str):
    """记录警告日志"""
    logger.warning(message)


def log_error(message: str):
    """记录错误日志"""
    logger.error(message)


def log_debug(message: str):
    """记录调试日志"""
    logger.debug(message)
