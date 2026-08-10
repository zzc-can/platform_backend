"""用户菜单权限关联表 — 用于控制纯展示菜单（没有功能按钮的菜单）的可见性"""
from sqlalchemy import Column, Integer, String, ForeignKey, UniqueConstraint
from database import Base


class UserMenuPermission(Base):
    __tablename__ = "user_menu_permissions"
    __table_args__ = (
        UniqueConstraint("user_id", "menu_id", name="uq_user_menu"),
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, comment="用户ID")
    menu_id = Column(String(50), ForeignKey("menus.id", ondelete="CASCADE"), nullable=False, comment="菜单ID")
