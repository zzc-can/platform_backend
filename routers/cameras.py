"""
摄像头管理接口
GET /api/cameras  — 摄像头列表
"""
from typing import List
from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from database import get_db
from queries import active_cameras
from models.camera import Camera
from models.user import User
from auth import get_current_user, get_user_visible_camera_ids
from schemas.schemas import CameraResponse

router = APIRouter(prefix="/api/cameras", tags=["摄像头管理"])


@router.get("", response_model=List[CameraResponse])
def list_cameras(
    device_id: int = Query(default=None, description="按盒子ID筛选"),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """
    获取摄像头列表
    可选择按盒子ID筛选某个盒子下的所有摄像头
    """
    query = active_cameras(db)

    # 数据权限过滤：非超管只看自己可见的摄像头
    visible_camera_ids = get_user_visible_camera_ids(current_user, db)
    if visible_camera_ids is not None:
        if not visible_camera_ids:
            return []  # 没有可见摄像头，返回空列表
        query = query.filter(Camera.id.in_(visible_camera_ids))

    if device_id is not None:
        query = query.filter(Camera.device_id == device_id)

    cameras = query.order_by(Camera.id).all()
    return cameras
