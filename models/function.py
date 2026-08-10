"""功能按钮表 — 每个菜单下的操作按钮"""
from sqlalchemy import Column, Integer, String, ForeignKey
from database import Base


class Function(Base):
    __tablename__ = "functions"

    id = Column(String(50), primary_key=True)
    label = Column(String(50), nullable=False, comment="功能名称")
    code = Column(String(50), unique=True, nullable=False, comment="功能标识，如 device:add")
    menu_id = Column(String(50), ForeignKey("menus.id"), nullable=False, comment="所属菜单ID")
