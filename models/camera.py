"""摄像头表"""
from datetime import datetime as dt
from sqlalchemy import Column, Integer, String, Boolean, DateTime, ForeignKey, Index
from database import Base


class Camera(Base):
    __tablename__ = "cameras"
    __table_args__ = (
        Index("idx_cameras_device_channel", "device_id", "channel_key"),
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    name = Column(String(100), nullable=False, comment="摄像头名称")
    channel_key = Column(String(50), default="", comment="盒子通道标识，如 ch1")
    device_id = Column(Integer, ForeignKey("devices.id", ondelete="CASCADE"), nullable=False, index=True, comment="所属盒子ID")
    stream_url = Column(String(255), comment="视频流地址（RTSP/RTMP等）")
    status = Column(String(20), default="在线", comment="状态：在线/离线")
    has_alert = Column(Boolean, default=False, comment="当前是否有告警")
    is_deleted = Column(Boolean, default=False, comment="软删除标记")


