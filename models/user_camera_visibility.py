"""用户-摄像头可见性表（用户级别数据权限）"""
from sqlalchemy import Column, Integer, ForeignKey, UniqueConstraint
from database import Base


class UserCameraVisibility(Base):
    """控制某个用户能看到哪些摄像头（盒子+通道）"""
    __tablename__ = "user_camera_visibility"
    __table_args__ = (
        UniqueConstraint("user_id", "camera_id", name="uq_user_camera"),
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, comment="用户ID")
    camera_id = Column(Integer, ForeignKey("cameras.id", ondelete="CASCADE"), nullable=False, comment="摄像头ID")
