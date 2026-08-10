"""
日志管理模块 — 生产级配置
- 同时输出到控制台 + 文件
- 按天自动轮转，保留 30 天
- 启动后接管 uvicorn 的日志，统一格式
"""
import logging
import os
import sys
from logging.handlers import TimedRotatingFileHandler

from config import LOG_DIR, LOG_LEVEL, LOG_MAX_DAYS

# 日志格式：时间 | 级别 | 模块:行号 | 消息
LOG_FORMAT = "%(asctime)s | %(levelname)-7s | %(name)s:%(lineno)d | %(message)s"
DATE_FORMAT = "%Y-%m-%d %H:%M:%S"


def _is_verbose_enabled(name: str) -> bool:
    """某些模块默认关闭 DEBUG，避免刷屏"""
    noisy = ("sqlalchemy.engine", "passlib", "jose", "pymysql", "watchfiles")
    return name.startswith(noisy)


def setup_logging() -> None:
    """初始化全局日志系统（在一切 import 之后、app 创建之前调用）"""
    # 1. 确保日志目录存在
    os.makedirs(LOG_DIR, exist_ok=True)

    # 2. 根 logger 先清空默认 handler，避免重复输出
    root = logging.getLogger()
    root.handlers.clear()
    root.setLevel(getattr(logging, LOG_LEVEL.upper(), logging.INFO))

    # 3. 控制台 handler（开发时直观，生产环境放到后台也能用）
    #    用 stderr 而非 stdout：stderr 默认无缓冲，Windows 上也不会被吞
    console = logging.StreamHandler(sys.stderr)
    console.setLevel(logging.DEBUG)
    console.setFormatter(logging.Formatter(LOG_FORMAT, DATE_FORMAT))
    root.addHandler(console)

    # 4. 文件 handler（按天轮转，每天午夜切割）
    log_file = os.path.join(LOG_DIR, "backend.log")
    file_handler = TimedRotatingFileHandler(
        log_file,
        when="midnight",
        interval=1,
        backupCount=LOG_MAX_DAYS,
        encoding="utf-8",
    )
    file_handler.suffix = "%Y-%m-%d"
    file_handler.setLevel(logging.DEBUG)
    file_handler.setFormatter(logging.Formatter(LOG_FORMAT, DATE_FORMAT))
    root.addHandler(file_handler)

    # 5. 错误日志单独写一份（方便快速定位问题）
    error_file = os.path.join(LOG_DIR, "error.log")
    error_handler = TimedRotatingFileHandler(
        error_file,
        when="midnight",
        interval=1,
        backupCount=LOG_MAX_DAYS,
        encoding="utf-8",
    )
    error_handler.suffix = "%Y-%m-%d"
    error_handler.setLevel(logging.WARNING)
    error_handler.setFormatter(logging.Formatter(LOG_FORMAT, DATE_FORMAT))
    root.addHandler(error_handler)

    # 6. 降低第三方库的日志噪音
    for name in logging.root.manager.loggerDict:
        if _is_verbose_enabled(name):
            logging.getLogger(name).setLevel(logging.WARNING)

    # 7. 接管 uvicorn 日志
    for logger_name in ("uvicorn", "uvicorn.access", "uvicorn.error"):
        uvicorn_logger = logging.getLogger(logger_name)
        uvicorn_logger.handlers.clear()
        uvicorn_logger.propagate = True

    # 8. 静音 auto-reload 监控日志（watchfiles 每秒都在喊 "1 change detected"）
    logging.getLogger("watchfiles").setLevel(logging.WARNING)

    # 写一条启动标记
    root.info("=" * 60)
    root.info("日志系统初始化完成 | 日志目录: %s | 保留 %d 天", LOG_DIR, LOG_MAX_DAYS)
    root.info("=" * 60)


def get_logger(name: str) -> logging.Logger:
    """获取模块级 logger"""
    return logging.getLogger(name)
