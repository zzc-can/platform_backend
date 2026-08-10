"""菜单表 — 左侧菜单栏"""
from sqlalchemy import Column, Integer, String
from database import Base


class Menu(Base):
    __tablename__ = "menus"

    id = Column(String(50), primary_key=True)
    label = Column(String(50), nullable=False, comment="菜单名称")
    icon = Column(String(50), default="", comment="图标类名")
    parent_id = Column(String(50), default=None, nullable=True, comment="父菜单ID，null=一级菜单")
    sort = Column(Integer, default=0, comment="排序号")


