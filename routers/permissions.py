"""
权限管理接口
GET /api/permissions/menus       — 获取菜单树（含功能按钮）
GET /api/permissions/camera-tree — 获取盒子+摄像头树（数据权限配置用）
"""
from typing import List
from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from database import get_db
from models.menu import Menu
from models.function import Function
from models.device import Device
from models.camera import Camera
from queries import active_devices, active_cameras
from models.user import User
from auth import get_current_user, get_user_visible_device_ids
from schemas.schemas import MenuTreeItem, FunctionItem, DeviceTreeItem, CameraTreeNode

router = APIRouter(prefix="/api/permissions", tags=["权限管理"])


@router.get("/menus", response_model=List[MenuTreeItem])
def list_menu_tree(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """
    获取完整菜单树（菜单 + 每个菜单下的功能按钮 + 子菜单）
    前端用来渲染功能权限配置弹窗（支持二级树形结构）
    """
    menus = db.query(Menu).order_by(Menu.sort).all()
    funcs = db.query(Function).order_by(Function.id).all()
    func_map = {}
    for f in funcs:
        func_map.setdefault(f.menu_id, []).append(
            FunctionItem(id=f.id, label=f.label, code=f.code, menu_id=f.menu_id)
        )

    # 先构建所有菜单节点
    node_map = {}
    for menu in menus:
        node = MenuTreeItem(
            id=menu.id,
            label=menu.label,
            icon=menu.icon,
            sort=menu.sort or 0,
            functions=func_map.get(menu.id, []),
        )
        node_map[menu.id] = node

    # 组装树：有 parent_id 的挂到父节点下，没有的为一级
    result = []
    for menu in menus:
        node = node_map[menu.id]
        if menu.parent_id and menu.parent_id in node_map:
            node_map[menu.parent_id].children.append(node)
        else:
            result.append(node)
    return result


@router.get("/camera-tree", response_model=List[DeviceTreeItem])
def list_camera_tree(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """
    获取所有盒子+摄像头树形结构
    前端用来渲染数据权限配置弹窗（管理员给用户分配可观看的摄像头）
    """
    query = active_devices(db)

    # 数据权限过滤：非超管只能看到自己被分配的盒子
    visible_device_ids = get_user_visible_device_ids(current_user, db)
    if visible_device_ids is not None:
        query = query.filter(Device.id.in_(visible_device_ids))

    devices = query.order_by(Device.id).all()

    result = []
    for d in devices:
        cameras = active_cameras(db).filter(Camera.device_id == d.id).order_by(Camera.id).all()
        result.append(
            DeviceTreeItem(
                device_ip=d.ip,
                device_id=d.id,
                device_name=d.name,
                sn=d.sn,
                device_status=d.status,
                cameras=[
                    CameraTreeNode(
                        camera_id=c.id,
                        channel_key=c.channel_key or "",
                        channel_name=c.name,
                        channel_status=c.status,
                    )
                    for c in cameras
                ],
            )
        )
    return result





