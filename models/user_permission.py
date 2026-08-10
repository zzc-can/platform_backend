"""用户功能权限关联表"""
from sqlalchemy import Column, Integer, ForeignKey, UniqueConstraint, String
from database import Base


class UserPermission(Base):
    __tablename__ = "user_permissions"
    __table_args__ = (
        UniqueConstraint("user_id", "function_id", name="uq_user_function"),
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, comment="用户ID")
    function_id = Column(String(50), ForeignKey("functions.id", ondelete="CASCADE"), nullable=False, comment="功能ID")
