"""logo配置表 — 系统logo（单行，id=1）"""
from datetime import datetime
from sqlalchemy import Column, Integer, String, DateTime
from database import Base


class AppLogo(Base):
    __tablename__ = "app_logo"

    id = Column(Integer, primary_key=True, comment="固定为1（单行）")
    logo_path = Column(String(255), default="", comment="logo 相对路径")
    created_at = Column(DateTime, default=datetime.now, comment="创建时间")
    updated_at = Column(DateTime, default=datetime.now, onupdate=datetime.now, comment="更新时间")