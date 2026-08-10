"""告警记录表"""
from datetime import datetime
from sqlalchemy import Column, Integer, String, Boolean, DateTime, DECIMAL, ForeignKey, Text, text, Index
from database import Base


class Alert(Base):
    __tablename__ = "alerts"
    __table_args__ = (
        Index("idx_alerts_list", "is_deleted", "alert_time"),
        Index("idx_alerts_dedup", "is_deleted", "device_id", "camera_id", "type", "alert_time"),
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    level = Column(String(20), nullable=False, comment="告警等级：严重/警告/提示")
    type = Column(String(50), nullable=False, comment="告警类型：未佩戴安全帽/烟火识别等")
    message = Column(String(500), comment="告警消息描述")
    marked_image_url = Column(String(255), comment="标注/带框图")


    original_image_url = Column(String(500), nullable=True, comment="全景原图 ")

    video_url = Column(String(500), comment="告警视频URL（盒子推送的3秒违规片段）")
    confidence = Column(DECIMAL(5, 2), comment="AI置信度（如98.50）")
    device_id = Column(Integer, ForeignKey("devices.id", ondelete="CASCADE"), nullable=False, index=True, comment="所属盒子ID")
    camera_id = Column(Integer, ForeignKey("cameras.id"), nullable=True, index=True, comment="所属摄像头ID")
    status = Column(String(20), default="pending", comment="处理状态：pending待处理 / processed已处理 / ignored已忽略")
    alert_time = Column(DateTime, default=datetime.now, comment="告警发生时间")
    processed_at = Column(DateTime, comment="处理时间")
    processed_by = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True, comment="处理人ID")

    received_at = Column(DateTime, default=datetime.now, server_default=text("CURRENT_TIMESTAMP"), comment="接收入库时间")
    is_deleted = Column(Boolean, default=False, comment="软删除标记")


