"""
用户管理接口
GET    /api/users                              — 用户列表
POST   /api/users                              — 新增用户
PUT    /api/users/{id}                         — 编辑用户
DELETE /api/users/{id}                         — 删除用户
PUT    /api/users/{id}/reset-pwd               — 重置密码
GET    /api/users/{id}/permissions             — 查看用户权限（菜单可见性 + 功能操作权限，合并返回）
PUT    /api/users/{id}/permissions             — 设置用户权限（菜单可见性 + 功能操作权限，一次提交）
GET    /api/users/{id}/camera-visibility       — 查看用户数据权限
PUT    /api/users/{id}/camera-visibility       — 设置用户数据权限
"""
from typing import List
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from database import get_db
from models.user import User
from models.camera import Camera
from models.device import Device
from models.user_camera_visibility import UserCameraVisibility
from models.user_device_visibility import UserDeviceVisibility
from models.user_permission import UserPermission
from models.user_menu_permission import UserMenuPermission
from models.menu import Menu
from models.function import Function
from auth import get_current_user, hash_password
from queries import active_devices, active_cameras
from schemas.schemas import (
    UserCreate, UserUpdate, UserResponse, ResetPasswordRequest,
    UserCameraVisibilitySet, UserCameraVisibilityResponse,
    UserCameraVisibilityTreeGet, CameraVisibilityNode, DeviceVisibilityNode,
    UserPermissionsTreeGet, PermissionMenuNode, PermissionFunctionNode,
    UserPermissionsSet,
)

router = APIRouter(prefix="/api/users", tags=["用户管理"])


@router.get("", response_model=List[UserResponse])
def list_users(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """获取所有用户列表"""
    users = db.query(User).order_by(User.id).all()
    return users


@router.post("", response_model=UserResponse)
def create_user(
    data: UserCreate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """
    新增用户
    密码会在后端自动加密后存入数据库
    """
    # 检查用户名是否已存在
    existing = db.query(User).filter(User.username == data.username).first()
    if existing:
        raise HTTPException(status_code=400, detail=f"用户名 {data.username} 已存在")

    # 检查手机号是否已存在
    if data.phone:
        phone_exists = db.query(User).filter(User.phone == data.phone).first()
        if phone_exists:
            raise HTTPException(status_code=400, detail=f"手机号 {data.phone} 已被注册")

    user = User(
        username=data.username,
        phone=data.phone,
        password=hash_password(data.password),
        role_name=data.role_name or "",
        org_name=data.org_name or "",
        is_admin=data.is_admin,
        status="启用",
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    return user


@router.put("/{user_id}", response_model=UserResponse)
def update_user(
    user_id: int,
    data: UserUpdate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """
    编辑用户信息
    注意：不包含改密码，改密码用专门的密码重置接口
    """
    user = db.query(User).filter(User.id == user_id).first()
    if not user:
        raise HTTPException(status_code=404, detail="用户不存在")

    update_data = data.model_dump(exclude_unset=True)

    # 如果改了手机号，检查是否已被其他用户注册
    if update_data.get("phone"):
        phone_exists = db.query(User).filter(
            User.phone == update_data["phone"],
            User.id != user_id
        ).first()
        if phone_exists:
            raise HTTPException(status_code=400, detail=f"手机号 {update_data['phone']} 已被其他用户注册")

    for field, value in update_data.items():
        setattr(user, field, value)

    db.commit()
    db.refresh(user)
    return user


@router.delete("/{user_id}")
def delete_user(
    user_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """
    删除用户
    同时删除该用户的功能权限和数据权限配置
    """
    user = db.query(User).filter(User.id == user_id).first()
    if not user:
        raise HTTPException(status_code=404, detail="用户不存在")

    # 删除功能权限
    db.query(UserPermission).filter(UserPermission.user_id == user_id).delete()
    # 删除菜单权限
    db.query(UserMenuPermission).filter(UserMenuPermission.user_id == user_id).delete()
    # 删除数据权限（摄像头级别）
    db.query(UserCameraVisibility).filter(UserCameraVisibility.user_id == user_id).delete()
    # 删除数据权限（盒子级别）
    db.query(UserDeviceVisibility).filter(UserDeviceVisibility.user_id == user_id).delete()
    # 删除用户
    db.delete(user)
    db.commit()
    return {"message": f"用户 {user.username} 已删除"}


@router.put("/{user_id}/reset-pwd")
def reset_password(
    user_id: int,
    data: ResetPasswordRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """
    重置用户密码
    管理员可以用这个功能给某个用户重置密码
    """
    user = db.query(User).filter(User.id == user_id).first()
    if not user:
        raise HTTPException(status_code=404, detail="用户不存在")

    user.password = hash_password(data.new_password)
    db.commit()
    return {"message": "密码重置成功"}


# ==========================================
# 权限（菜单可见性 + 功能操作权限，合并为一个接口）
# ==========================================
@router.get("/{user_id}/permissions", response_model=UserPermissionsTreeGet)
def get_user_permissions(
    user_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """
    获取某个用户的完整权限 — 树形结构
    返回全量菜单树，每个菜单带 granted（是否可见），每个功能带 granted（是否可操作）
    前端一次调用即可渲染完整的权限配置勾选框树
    """
    target_user = db.query(User).filter(User.id == user_id).first()
    if not target_user:
        raise HTTPException(status_code=404, detail="用户不存在")

    # 超级管理员直接拥有所有权限，无需查表
    if target_user.is_admin:
        menus = db.query(Menu).order_by(Menu.sort).all()
        all_funcs = db.query(Function).order_by(Function.id).all()
        func_map = {}
        for f in all_funcs:
            func_map.setdefault(f.menu_id, []).append(f)

        node_map = {}
        for menu in menus:
            node_map[menu.id] = PermissionMenuNode(
                id=menu.id, label=menu.label, icon=menu.icon, sort=menu.sort,
                granted=True,
                functions=[
                    PermissionFunctionNode(id=f.id, label=f.label, code=f.code, granted=True)
                    for f in func_map.get(menu.id, [])
                ],
            )
        tree = []
        for menu in menus:
            node = node_map[menu.id]
            if menu.parent_id and menu.parent_id in node_map:
                node_map[menu.parent_id].children.append(node)
            else:
                tree.append(node)
        return UserPermissionsTreeGet(user_id=user_id, menus=tree)

    # 1. 查全量菜单（按 sort 排序）
    menus = db.query(Menu).order_by(Menu.sort).all()

    # 2. 查该用户已被授权的菜单ID集合（菜单可见性）
    granted_menu_ids = {
        r.menu_id
        for r in db.query(UserMenuPermission).filter(
            UserMenuPermission.user_id == user_id
        ).all()
    }

    # 3. 查该用户已被授权的功能ID集合（功能操作权限）
    granted_func_ids = {
        r.function_id
        for r in db.query(UserPermission).filter(
            UserPermission.user_id == user_id
        ).all()
    }

    # 4. 查全量功能
    all_funcs = db.query(Function).order_by(Function.id).all()
    func_map = {}
    for f in all_funcs:
        func_map.setdefault(f.menu_id, []).append(f)

    # 5. 构建节点map
    node_map = {}
    for menu in menus:
        node_map[menu.id] = PermissionMenuNode(
            id=menu.id, label=menu.label, icon=menu.icon, sort=menu.sort,
            granted=(menu.id in granted_menu_ids),
            functions=[
                PermissionFunctionNode(id=f.id, label=f.label, code=f.code, granted=(f.id in granted_func_ids))
                for f in func_map.get(menu.id, [])
            ],
        )

    # 6. 组装树
    tree = []
    for menu in menus:
        node = node_map[menu.id]
        if menu.parent_id and menu.parent_id in node_map:
            node_map[menu.parent_id].children.append(node)
        else:
            tree.append(node)
    return UserPermissionsTreeGet(user_id=user_id, menus=tree)


@router.put("/{user_id}/permissions")
def set_user_permissions(
    user_id: int,
    data: UserPermissionsSet,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """
    设置用户的完整权限（覆盖式更新）
    前端传树形结构（和 GET 返回格式一致），后端提取 granted=true 的节点存入平表
    """
    target_user = db.query(User).filter(User.id == user_id).first()
    if not target_user:
        raise HTTPException(status_code=404, detail="用户不存在")

    # 从树形结构中提取 granted=true 的 ID（递归遍历子菜单）
    def _collect_menu_ids(nodes):
        ids = []
        for m in nodes:
            if m.granted:
                ids.append(m.id)
            ids.extend(_collect_menu_ids(m.children))
        return ids

    def _collect_func_ids(nodes):
        ids = []
        for m in nodes:
            ids.extend(f.id for f in m.functions if f.granted)
            ids.extend(_collect_func_ids(m.children))
        return ids

    menu_ids = _collect_menu_ids(data.menus)
    function_ids = _collect_func_ids(data.menus)

    # 菜单权限（可见性）
    db.query(UserMenuPermission).filter(
        UserMenuPermission.user_id == user_id
    ).delete()

    for menu_id in menu_ids:
        db.add(UserMenuPermission(user_id=user_id, menu_id=menu_id))

    # 功能权限（操作按钮）
    db.query(UserPermission).filter(
        UserPermission.user_id == user_id
    ).delete()

    for func_id in function_ids:
        db.add(UserPermission(user_id=user_id, function_id=func_id))

    db.commit()
    return {
        "ok": True,
        "message": f"已设置用户 {user_id} 的权限：{len(menu_ids)} 个菜单 + {len(function_ids)} 个功能",
    }


# ==========================================
# 数据权限 — 摄像头可见性
# ==========================================
@router.get("/{user_id}/camera-visibility", response_model=UserCameraVisibilityTreeGet)
def get_user_camera_visibility(
    user_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """
    获取某个用户的摄像头可见性 — 树形结构
    返回全量盒子+摄像头树，每个摄像头带 granted 标记
    前端可以直接渲染成按盒子分组的勾选框树
    """
    target_user = db.query(User).filter(User.id == user_id).first()
    if not target_user:
        raise HTTPException(status_code=404, detail="用户不存在")

    # 超管直接拥有所有数据权限
    if target_user.is_admin:
        devices = active_devices(db).order_by(Device.id).all()
        device_nodes = []
        for d in devices:
            cameras = (
                active_cameras(db)
                .filter(Camera.device_id == d.id)
                .order_by(Camera.id)
                .all()
            )
            device_nodes.append(
                DeviceVisibilityNode(
                    device_id=d.id,
                    device_name=d.name,
                    sn=d.sn,
                    device_status=d.status,
                    granted=True,
                    cameras=[
                        CameraVisibilityNode(
                            camera_id=c.id,
                            channel_key=c.channel_key or "",
                            channel_name=c.name,
                            channel_status=c.status,
                            granted=True,
                        )
                        for c in cameras
                    ],
                )
            )
        return UserCameraVisibilityTreeGet(user_id=user_id, devices=device_nodes)

    # 1. 查全量盒子
    devices = active_devices(db).order_by(Device.id).all()

    # 2. 查该用户已被授权的盒子ID集合（盒子级别权限）
    granted_device_ids = {
        r.device_id
        for r in db.query(UserDeviceVisibility).filter(
            UserDeviceVisibility.user_id == user_id
        ).all()
    }

    # 3. 查该用户已被授权的摄像头ID集合（摄像头级别权限）
    granted_cam_ids = {
        r.camera_id
        for r in db.query(UserCameraVisibility).filter(
            UserCameraVisibility.user_id == user_id
        ).all()
    }

    # 4. 组装树 — 盒子 granted 表示用户被授予了该盒子级别的权限
    device_nodes = []
    for d in devices:
        cameras = (
            active_cameras(db)
            .filter(Camera.device_id == d.id)
            .order_by(Camera.id)
            .all()
        )
        device_nodes.append(
            DeviceVisibilityNode(
                device_id=d.id,
                device_name=d.name,
                sn=d.sn,
                device_status=d.status,
                granted=(d.id in granted_device_ids) or any(c.id in granted_cam_ids for c in cameras),
                cameras=[
                    CameraVisibilityNode(
                        camera_id=c.id,
                        channel_key=c.channel_key or "",
                        channel_name=c.name,
                        channel_status=c.status,
                        granted=(c.id in granted_cam_ids),
                    )
                    for c in cameras
                ],
            )
        )

    return UserCameraVisibilityTreeGet(user_id=user_id, devices=device_nodes)


@router.put("/{user_id}/camera-visibility")
def set_user_camera_visibility(
    user_id: int,
    data: UserCameraVisibilitySet,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """
    设置用户可见的摄像头（覆盖式更新）
    前端传树形结构（和 GET 返回格式一致），后端提取 granted=true 的节点存入平表
    盒子 granted=true → 自动将该盒子下所有摄像头加入授权
    """
    target_user = db.query(User).filter(User.id == user_id).first()
    if not target_user:
        raise HTTPException(status_code=404, detail="用户不存在")

    # 1. 从树形结构中提取 granted=true 的盒子 ID 和摄像头 ID
    granted_device_ids = [d.device_id for d in data.devices if d.granted]
    explicit_camera_ids = [
        c.camera_id
        for d in data.devices
        for c in d.cameras
        if c.granted
    ]

    # 2. 对于 granted=true 的盒子，自动将其下所有摄像头加入授权列表
    auto_camera_ids = set()
    if granted_device_ids:
        auto_cameras = active_cameras(db).with_entities(Camera.id).filter(
            Camera.device_id.in_(granted_device_ids)
        ).all()
        auto_camera_ids = {c[0] for c in auto_cameras}

    all_camera_ids = set(explicit_camera_ids) | auto_camera_ids

    # 3. 校验传入的 camera_ids 是否都存在
    if all_camera_ids:
        existing_cams = active_cameras(db).with_entities(Camera.id).filter(
            Camera.id.in_(all_camera_ids)
        ).all()
        existing_ids = {c[0] for c in existing_cams}
        invalid_ids = all_camera_ids - existing_ids
        if invalid_ids:
            raise HTTPException(
                status_code=400,
                detail=f"以下摄像头ID不存在: {list(invalid_ids)}",
            )

    # 4. 先清空盒子权限 + 摄像头权限
    db.query(UserDeviceVisibility).filter(
        UserDeviceVisibility.user_id == user_id
    ).delete()
    db.query(UserCameraVisibility).filter(
        UserCameraVisibility.user_id == user_id
    ).delete()

    # 5. 写入盒子级别权限
    for dev_id in granted_device_ids:
        db.add(UserDeviceVisibility(user_id=user_id, device_id=dev_id))

    # 6. 写入摄像头级别权限
    for cam_id in all_camera_ids:
        db.add(UserCameraVisibility(user_id=user_id, camera_id=cam_id))

    db.commit()
    return {
        "ok": True,
        "message": f"已设置用户 {user_id} 的数据权限：{len(granted_device_ids)} 个盒子 + {len(all_camera_ids)} 个摄像头",
    }
