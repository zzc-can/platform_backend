"""违规类型字典表 — 从盒子 catalog 和硬编码 map 中汇集"""
from datetime import datetime
from sqlalchemy import Column, Integer, String, DateTime
from database import Base


class ViolationType(Base):
    __tablename__ = "violation_type_dict"

    id = Column(Integer, primary_key=True, autoincrement=True)
    code = Column(String(50), unique=True, nullable=False, comment="类型英文键，如 smoking")
    name = Column(String(100), nullable=False, comment="中文名称，如 抽烟")
    updated_at = Column(DateTime, default=datetime.now, onupdate=datetime.now, comment="最后更新时间")
