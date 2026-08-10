"""
登录认证接口
POST /api/auth/login  — 用户登录
GET  /api/auth/me    — 获取当前用户信息
"""
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from database import get_db
from logger import get_logger
from models.user import User
from schemas.schemas import LoginRequest, LoginResponse
from auth import verify_password, create_access_token, get_current_user

logger = get_logger(__name__)

router = APIRouter(prefix="/api/auth", tags=["登录认证"])


@router.post("/login", response_model=LoginResponse)
def login(req: LoginRequest, db: Session = Depends(get_db)):
    """
    用户登录（支持用户名或手机号）
    前端发来账号和密码，后端验证后返回JWT令牌
    前端拿到token后，后续所有请求都要在请求头里带上：
        Authorization: Bearer <token>
    """
    # 1. 根据用户名或手机号查找用户
    from sqlalchemy import or_

    user = db.query(User).filter(
        or_(User.username == req.username, User.phone == req.username)
    ).first()
    if not user:
        logger.warning("登录失败 — 用户不存在: %s", req.username)
        raise HTTPException(status_code=401, detail="用户名或密码错误")

    # 2. 验证密码
    if not verify_password(req.password, user.password):
        logger.warning("登录失败 — 密码错误: %s", req.username)
        raise HTTPException(status_code=401, detail="用户名或密码错误")

    # 3. 检查账号状态
    if user.status == "禁用":
        logger.warning("登录失败 — 账号已禁用: %s", req.username)
        raise HTTPException(status_code=403, detail="账号已被禁用，请联系管理员")

    # 4. 生成JWT令牌
    token = create_access_token(data={
        "user_id": user.id,
        "username": user.username,
    })

    logger.info("登录成功: %s (user_id=%s, is_admin=%s)", req.username, user.id, user.is_admin)
    return LoginResponse(
        token=token,
        user_id=user.id,
        username=user.username,
        phone=user.phone,
        is_admin=user.is_admin,
    )


@router.get("/me")
def get_me(current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """
    获取当前登录用户信息 + 功能权限列表 + 数据权限
    前端用这个接口来：校验登录态、控制菜单可见性、控制按钮显隐
    """
    from models.menu import Menu
    from models.function import Function
    from models.user_permission import UserPermission
    from auth import get_user_visible_camera_ids

    # 超管拥有所有功能权限，普通用户查 user_permissions 表
    if current_user.is_admin:
        permissions = (
            db.query(Function.code, Function.label, Function.menu_id)
            .all()
        )
    else:
        permissions = (
            db.query(Function.code, Function.label, Function.menu_id)
            .join(UserPermission, UserPermission.function_id == Function.id)
            .filter(UserPermission.user_id == current_user.id)
            .all()
        )

    # 返回菜单列表供前端渲染
    # 超管看全部菜单，普通用户：取「function 反推的菜单」∪「直接分配的菜单权限」
    if current_user.is_admin:
        menus = db.query(Menu).order_by(Menu.sort).all()
    else:
        from models.user_menu_permission import UserMenuPermission

        permitted_menu_ids = set()

        # 方式1：通过 function 反向推导（有功能按钮的菜单）
        func_menu_ids = (
            db.query(Function.menu_id)
            .join(UserPermission, UserPermission.function_id == Function.id)
            .filter(UserPermission.user_id == current_user.id)
            .distinct()
            .all()
        )
        permitted_menu_ids.update(row[0] for row in func_menu_ids)

        # 方式2：直接分配的菜单权限（没有按钮的纯展示菜单，如"视频监控""报警查看"）
        direct_menu_ids = (
            db.query(UserMenuPermission.menu_id)
            .filter(UserMenuPermission.user_id == current_user.id)
            .all()
        )
        permitted_menu_ids.update(row[0] for row in direct_menu_ids)

        # 方式3：如果子菜单有权限，父菜单也自动可见
        if permitted_menu_ids:
            parent_ids = (
                db.query(Menu.parent_id)
                .filter(Menu.id.in_(permitted_menu_ids), Menu.parent_id.isnot(None))
                .distinct()
                .all()
            )
            permitted_menu_ids.update(row[0] for row in parent_ids if row[0])

        if permitted_menu_ids:
            menus = (
                db.query(Menu)
                .filter(Menu.id.in_(permitted_menu_ids))
                .order_by(Menu.sort)
                .all()
            )
        else:
            menus = []

    menu_list = [
        {
            "id": m.id,
            "label": m.label,
            "icon": m.icon or "",
            "sort": m.sort or 0,
            "parentId": m.parent_id,
            "children": [],
        }
        for m in menus
    ]

    # 构建树形结构：一级菜单的 children 里放子菜单
    menu_map = {m["id"]: m for m in menu_list}
    for m in menu_list:
        if m["parentId"] and m["parentId"] in menu_map:
            menu_map[m["parentId"]]["children"].append(m)
    tree_menus = [m for m in menu_list if not m["parentId"]]
    # 清理内部字段
    for m in tree_menus:
        del m["parentId"]
        for child in m.get("children", []):
            del child["parentId"]

    # 查该用户可见的摄像头ID列表
    # 超管返回 null（前端判断为"全部可见"），普通用户返回列表（空列表=啥也看不到）
    visible_camera_ids = get_user_visible_camera_ids(current_user, db)
    visible_camera_ids_result = None if visible_camera_ids is None else list(visible_camera_ids)

    return {
        "id": current_user.id,
        "username": current_user.username,
        "phone": current_user.phone,
        "roleName": current_user.role_name or "",
        "orgName": current_user.org_name or "",
        "isAdmin": current_user.is_admin,
        "status": current_user.status,
        "menus": tree_menus,
        "permissions": [
            {
                "code": p[0],
                "name": p[1],
                "menuId": p[2],
            }
            for p in permissions
        ],
        "visibleCameraIds": visible_camera_ids_result,
    }
