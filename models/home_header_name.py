"""头部名称表 — 首页顶部可选的标题名称"""
from datetime import datetime
from sqlalchemy import Column, Integer, String, DateTime, Boolean
from database import Base


class HomeHeaderName(Base):
    __tablename__ = "home_header_names"

    id = Column(Integer, primary_key=True, autoincrement=True)
    header_name = Column(String(100), nullable=False, comment="头部名称文字")
    is_home_selected = Column(Boolean, default=False, comment="是否选中作为首页标题")
    created_at = Column(DateTime, default=datetime.now, comment="创建时间")
    updated_at = Column(DateTime, default=datetime.now, onupdate=datetime.now, comment="更新时间")
