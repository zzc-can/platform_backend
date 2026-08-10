"""
查询辅助模块 — 统一软删除过滤

所有查询 Device / Camera / Alert 的地方都必须通过这里，
确保已软删除（is_deleted=True）的记录被自动排除。

用法：
    from queries import active_devices, active_cameras, active_alerts

    # 替代 db.query(Device)
    active_devices(db).filter(Device.id == 1).first()

    # 聚合查询仍需手写 filter：
    db.query(func.count(Device.id)).filter(Device.is_deleted == False)
"""

from sqlalchemy.orm import Session, Query
from models.device import Device
from models.camera import Camera
from models.alert import Alert


def active_devices(db: Session) -> Query:
    """返回已过滤软删除的 Device 查询"""
    return db.query(Device).filter(Device.is_deleted == False)


def active_cameras(db: Session) -> Query:
    """返回已过滤软删除的 Camera 查询"""
    return db.query(Camera).filter(Camera.is_deleted == False)


def active_alerts(db: Session) -> Query:
    """返回已过滤软删除的 Alert 查询"""
    return db.query(Alert).filter(Alert.is_deleted == False)
