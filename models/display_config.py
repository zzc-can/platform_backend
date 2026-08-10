"""展示配置表 — 场景布局、跑马灯（单行，id=1）"""
from datetime import datetime
from sqlalchemy import Column, Integer, String, DateTime
from database import Base


class DisplayConfig(Base):
    __tablename__ = "display_config"

    id = Column(Integer, primary_key=True, comment="固定为1（单行）")
    home_title = Column(String(100), default="AI智能监控平台", comment="首页标题")
    page_preview_layout = Column(Integer, default=1, comment="首页场景布局：1=1路 2=4路 3=9路 4=16路")
    marquee_text = Column(String(200), default="", comment="跑马灯文字")
    updated_at = Column(DateTime, default=datetime.now, onupdate=datetime.now, comment="更新时间")
