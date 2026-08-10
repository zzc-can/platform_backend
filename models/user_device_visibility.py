"""用户-设备可见性表（盒子级别数据权限）"""
from sqlalchemy import Column, Integer, ForeignKey, UniqueConstraint
from database import Base


class UserDeviceVisibility(Base):
    """控制某个用户能看到哪些盒子（device级别）"""
    __tablename__ = "user_device_visibility"
    __table_args__ = (
        UniqueConstraint("user_id", "device_id", name="uq_user_device"),
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, comment="用户ID")
    device_id = Column(Integer, ForeignKey("devices.id", ondelete="CASCADE"), nullable=False, comment="设备（盒子）ID")
