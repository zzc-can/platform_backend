"""设备表（AI边缘计算盒子）"""
from datetime import datetime
from sqlalchemy import Column, Integer, Float, Boolean, String, DateTime, Index
from database import Base


class Device(Base):
    __tablename__ = "devices"
    __table_args__ = (
        Index("idx_devices_offline_scan", "is_deleted", "status", "last_heartbeat"),
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    name = Column(String(100), nullable=False, comment="设备名称（位置-区域-编号）")
    sn = Column(String(50), unique=True, nullable=False, comment="SN序列号")
    ip = Column(String(45), nullable=False, comment="IP地址")
    port = Column(Integer, default=5000, comment="通信端口")
    status = Column(String(20), default="离线", comment="状态：在线/离线")
    memory = Column(Integer, default=0, comment="内存使用率（百分比）")
    npu_usage = Column(Float, default=0.0, comment="NPU使用率（百分比）")
    firmware_version = Column(String(20), default="v1.0.0", comment="固件版本")
    last_heartbeat = Column(DateTime, comment="最后心跳时间")
    box_token = Column(String(64), nullable=True, default=None, comment="校验码（平台HMAC生成，用于盒子register时验证身份）")
    box_auth_token = Column(String(255), nullable=True, default=None, comment="盒子上报的认证Token（盒子自己生成的，用于平台调盒子接口时认证，如SSO免密登录）")
    is_deleted = Column(Boolean, default=False, comment="软删除标记")
    created_at = Column(DateTime, default=datetime.now, comment="创建时间")

