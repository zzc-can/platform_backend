"""
认证模块：JWT令牌生成/验证、密码加密/校验、获取当前用户
"""
from datetime import datetime, timedelta
from typing import Optional

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from jose import JWTError, jwt
from passlib.context import CryptContext
from sqlalchemy.orm import Session

from config import SECRET_KEY, ALGORITHM, ACCESS_TOKEN_EXPIRE_MINUTES
from database import get_db
from queries import active_cameras

# 密码加密工具（使用bcrypt算法）
pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")

# HTTP Bearer 认证方案（前端在请求头里带 Authorization: Bearer <token>）
security = HTTPBearer()


def hash_password(password: str) -> str:
    """将明文密码加密成密文（存入数据库）"""
    return pwd_context.hash(password)


def verify_password(plain_password: str, hashed_password: str) -> bool:
    """校验明文密码是否和数据库中的密文匹配"""
    return pwd_context.verify(plain_password, hashed_password)


def create_access_token(data: dict) -> str:
    """
    生成JWT令牌
    data里放用户信息，比如 {"user_id": 1, "username": "admin"}
    """
    to_encode = data.copy()
    expire = datetime.utcnow() + timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES)
    to_encode.update({"exp": expire})
    return jwt.encode(to_encode, SECRET_KEY, algorithm=ALGORITHM)



def decode_access_token(token: str) -> Optional[dict]:
    """解析JWT令牌，返回里面的数据（如果过期或无效则返回None）"""
    try:
        payload = jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
        return payload
    except JWTError:
        return None


def get_current_user(
    credentials: HTTPAuthorizationCredentials = Depends(security),
    db: Session = Depends(get_db),
):
    """
    获取当前登录用户（FastAPI依赖注入）
    每个需要登录的接口，加上这个依赖就能拿到当前用户信息

    用法：
        @router.get("/xxx")
        def some_api(current_user = Depends(get_current_user)):
            print(current_user.id, current_user.username)
    """
    from models.user import User  # 延迟导入避免循环引用

    token = credentials.credentials
    payload = decode_access_token(token)
    if payload is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="登录已过期，请重新登录",
        )

    user_id = payload.get("user_id")
    if user_id is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Token无效")

    user = db.query(User).filter(User.id == user_id).first()
    if user is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="用户不存在")

    return user


def require_permission(permission_code: str):
    """
    权限校验依赖工厂 — 检查当前用户是否拥有指定功能权限
    用法：
        @router.post("/delete")
        def delete_alerts(
            ...,
            current_user = Depends(require_permission("alert:deleteAlert")),
        ):

    - 超级管理员（is_admin=True）：直接放行
    - 普通用户：查 user_permissions 表，有对应 function_id 则放行，否则 403
    """
    from models.user_permission import UserPermission
    from models.function import Function

    def checker(
        current_user = Depends(get_current_user),
        db: Session = Depends(get_db),
    ):
        if current_user.is_admin:
            return current_user

        func = db.query(Function).filter(Function.code == permission_code).first()
        if not func:
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail=f"权限配置缺失：功能代码 {permission_code} 未在系统中注册",
            )

        has_perm = db.query(UserPermission).filter(
            UserPermission.user_id == current_user.id,
            UserPermission.function_id == func.id,
        ).first()

        if not has_perm:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"没有操作权限：{func.label}",
            )

        return current_user

    return checker


def get_user_visible_camera_ids(user: "User", db: Session) -> set:
    """
    获取某个用户能看到的摄像头ID集合
    - 超级管理员（is_admin=True）：返回 None，表示"看所有"
    - 其他用户：返回 camera_id 的 set，没配置则返回空 set（什么也看不到）
    """
    from models.user_camera_visibility import UserCameraVisibility

    if user.is_admin:
        return None  # None 表示"不限制"

    records = db.query(UserCameraVisibility.camera_id).filter(
        UserCameraVisibility.user_id == user.id
    ).all()
    return {r[0] for r in records}


def get_user_visible_device_ids(user: "User", db: Session) -> set:
    """
    获取某个用户能看到的盒子ID集合
    根据用户可见的摄像头反推所属盒子 + 用户盒子级别权限
    - 超级管理员：返回 None（不限制）
    - 其他用户：返回 device_id 的 set
    """
    from models.camera import Camera
    from models.user_camera_visibility import UserCameraVisibility
    from models.user_device_visibility import UserDeviceVisibility

    if user.is_admin:
        return None

    # 从摄像头反推所属盒子
    cam_device_records = (
        active_cameras(db).with_entities(Camera.device_id)
        .join(UserCameraVisibility, UserCameraVisibility.camera_id == Camera.id)
        .filter(UserCameraVisibility.user_id == user.id)
        .distinct()
        .all()
    )
    cam_device_ids = {r[0] for r in cam_device_records}

    # 用户盒子级别权限
    dev_records = (
        db.query(UserDeviceVisibility.device_id)
        .filter(UserDeviceVisibility.user_id == user.id)
        .all()
    )
    dev_device_ids = {r[0] for r in dev_records}

    return cam_device_ids | dev_device_ids
