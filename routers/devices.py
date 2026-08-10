"""
设备（AI盒子）管理接口
GET    /api/devices                      — 盒子列表（支持搜索）
POST   /api/devices                      — 手动创建盒子（管理后台，也可等盒子自动推送创建）
PUT    /api/devices/{id}                 — 修改盒子配置
DELETE /api/devices/{id}                 — 删除盒子
POST   /api/devices/{id}/regenerate-token  — 重置盒子Token
POST   /api/devices/generate-verification-code — 根据SN生成盒子校验码（管理员配到盒子上）
"""
from datetime import datetime
import hashlib
import hmac
import requests
from typing import List
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session
from sqlalchemy import or_, func

from database import get_db
from queries import active_devices, active_cameras, active_alerts
from models.device import Device
from models.camera import Camera
from models.alert import Alert
from models.user import User
from auth import get_current_user, get_user_visible_device_ids, get_user_visible_camera_ids
from config import SECRET_KEY
from schemas.schemas import (
    DeviceCreate, DeviceUpdate, DeviceResponse,
    DeviceChannelItem, GenerateVerificationCodeRequest,
    BoxSsoResponse,
)

router = APIRouter(prefix="/api/devices", tags=["设备管理"])


# ==========================================
# 1. 盒子列表
# ==========================================
@router.get("", response_model=List[DeviceResponse])
def list_devices(
    search: str = Query(default="", description="搜索关键字（名称/SN/IP）"),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """
    获取盒子列表
    支持按设备名称、SN序列号、IP地址搜索
    盒子的 boxToken 由盒子自动上报，前端通过此接口拿到后拼接预览链接
    """
    query = active_devices(db)

    # 数据权限过滤：非超管只看自己可见摄像头所属的盒子
    visible_device_ids = get_user_visible_device_ids(current_user, db)
    if visible_device_ids is not None:
        query = query.filter(Device.id.in_(visible_device_ids))

    if search:
        keyword = f"%{search}%"
        query = query.filter(
            or_(
                Device.name.like(keyword),
                Device.sn.like(keyword),
                Device.ip.like(keyword),
            )
        )

    devices = query.order_by(Device.id.desc()).all()

    # 为每个设备附加通道在线/离线统计
    result = []
    for d in devices:
        online = db.query(func.count(Camera.id)).filter(
            Camera.device_id == d.id,
            Camera.status == "在线",
            Camera.is_deleted == False
        ).scalar() or 0
        offline = db.query(func.count(Camera.id)).filter(
            Camera.device_id == d.id,
            Camera.status == "离线",
            Camera.is_deleted == False
        ).scalar() or 0
        result.append({
            "id": d.id,
            "name": d.name,
            "sn": d.sn,
            "ip": d.ip,
            "port": d.port,
            "status": d.status,
            "memory": d.memory or 0,
            "firmwareVersion": d.firmware_version or "",
            "lastHeartbeat": d.last_heartbeat.strftime("%Y-%m-%dT%H:%M:%S") if d.last_heartbeat else None,
            "boxToken": d.box_token or None,
            "channels": {"online": online, "offline": offline},
            "createdAt": d.created_at.strftime("%Y-%m-%dT%H:%M:%S") if d.created_at else "",
        })

    return result


# ==========================================
# 2. 设备集群管理 — 盒子+通道打平列表
# ==========================================
@router.get("/channels", response_model=List[DeviceChannelItem])
def list_device_channels(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """
    设备集群管理：返回盒子+通道的平铺列表
    每条记录 = 一个设备的通道，包含设备信息和通道信息
    """
    visible_device_ids = get_user_visible_device_ids(current_user, db)
    visible_camera_ids = get_user_visible_camera_ids(current_user, db)

    query = active_devices(db)
    if visible_device_ids is not None:
        query = query.filter(Device.id.in_(visible_device_ids))

    devices = query.order_by(Device.id).all()

    result = []
    for d in devices:
        cameras_query = active_cameras(db).filter(Camera.device_id == d.id)
        if visible_camera_ids is not None:
            cameras_query = cameras_query.filter(Camera.id.in_(visible_camera_ids))
        cameras = cameras_query.order_by(Camera.id).all()
        for c in cameras:
            result.append({
                "deviceId": d.id,
                "deviceName": d.name,
                "deviceIp": d.ip,
                "sn": d.sn,
                "deviceStatus": d.status,
                "channelKey": c.channel_key or "",
                "channelName": c.name,
                "channelStatus": c.status,
                "hasAlert": c.has_alert if c.has_alert is not None else False,
            })

    return result


# ==========================================
# 3. 手动创建盒子（管理后台）
# ==========================================
@router.post("", response_model=DeviceResponse)
def create_device(
    data: DeviceCreate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """
    手动创建AI盒子（管理后台）
    boxToken 无需手动填写，盒子推送数据时会自动上报
    """
    sn = data.sn.strip()
    # 拒绝以 "DELETED-" 开头的 SN（不能手动创建已删除过的设备）
    if sn.startswith("DELETED-"):
        raise HTTPException(status_code=400, detail="SN 不能以 'DELETED-' 开头，请使用正常的设备序列号")

    # 1. 查存活设备
    existing = active_devices(db).filter(Device.sn == sn).first()
    if existing:
        raise HTTPException(status_code=400, detail=f"SN序列号 {sn} 已存在")

    # 2. 查已软删除的设备（格式：DELETED-{id}-{原SN}）
    deleted = db.query(Device).filter(
        Device.is_deleted == True,
        Device.sn.like(f"DELETED-%-{sn}")
    ).first()
    if deleted:
        raise HTTPException(
            status_code=400,
            detail=f"SN {sn} 已被软删除（设备ID:{deleted.id}），"
                   f"请使用 PUT /api/devices/{deleted.id}/restore 恢复，或等待盒子下次发来数据时自动恢复",
        )

    device = Device(
        name=data.name,
        sn=data.sn,
        ip=data.ip,
        port=data.port,
        status="离线",
    )
    db.add(device)
    db.commit()
    db.refresh(device)
    return device


# ==========================================
# 3. 修改盒子配置
# ==========================================
@router.put("/{device_id}", response_model=DeviceResponse)
def update_device(
    device_id: int,
    data: DeviceUpdate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """
    修改盒子配置（IP、端口、名称等）
    """
    device = active_devices(db).filter(Device.id == device_id).first()
    if not device:
        raise HTTPException(status_code=404, detail="设备不存在")

    update_data = data.model_dump(exclude_unset=True)
    for field, value in update_data.items():
        setattr(device, field, value)

    db.commit()
    db.refresh(device)
    return device


# ==========================================
# 4. 删除盒子
# ==========================================
@router.delete("/{device_id}")
def delete_device(
    device_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """
    软删除盒子及其关联的摄像头和告警。
    数据不会真正从数据库移除，可通过 PUT /{id}/restore 恢复。
    """


    device = active_devices(db).filter(Device.id == device_id).first()
    if not device:
        raise HTTPException(status_code=404, detail="设备不存在或已被删除")

    # 1. 软删除该设备下所有告警
    db.query(Alert).filter(Alert.device_id == device_id).update(
        {"is_deleted": True}, synchronize_session=False
    )

    # 2. 软删除该设备下所有摄像头
    db.query(Camera).filter(Camera.device_id == device_id).update(
        {"is_deleted": True}, synchronize_session=False
    )



    # 3. 软删除设备本身，修改 SN 释放唯一约束，清除校验码
    device.is_deleted = True
    device.sn = f"DELETED-{device.id}-{device.sn}"
    device.box_token = None  # 清除校验码，防止盒子继续推送时自动恢复设备

    db.commit()
    return {"message": "删除成功（可恢复）"}


# ==========================================
# 4b. 恢复已删除的盒子
# ==========================================
@router.put("/{device_id}/restore")
def restore_device(
    device_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """
    恢复已软删除的盒子及其关联的摄像头和告警。
    同时恢复原始 SN（前提是该 SN 未被其他设备占用）。
    """
    from sqlalchemy.exc import IntegrityError

    device = db.query(Device).filter(
        Device.id == device_id,
        Device.is_deleted == True,
    ).first()
    if not device:
        raise HTTPException(status_code=404, detail="未找到已删除的设备")

    # 恢复设备 SN（去掉 DELETED-{id}- 前缀）
    prefix = f"DELETED-{device_id}-"
    original_sn = device.sn
    if device.sn.startswith(prefix):
        original_sn = device.sn[len(prefix):]

    # 检查原 SN 是否已被占用
    conflicting = db.query(Device).filter(
        Device.id != device_id,
        Device.sn == original_sn,
        Device.is_deleted == False,
    ).first()
    if conflicting:
        raise HTTPException(
            status_code=409,
            detail=f"SN {original_sn} 已被设备「{conflicting.name}」占用，无法恢复。请先删除或重命名占用该 SN 的设备。",
        )

    # 恢复设备
    device.sn = original_sn
    device.is_deleted = False

    # 级联恢复摄像头
    db.query(Camera).filter(
        Camera.device_id == device_id,
        Camera.is_deleted == True,
    ).update({"is_deleted": False}, synchronize_session=False)

    # 级联恢复告警
    db.query(Alert).filter(
        Alert.device_id == device_id,
        Alert.is_deleted == True,
    ).update({"is_deleted": False}, synchronize_session=False)

    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=409,
            detail=f"SN {original_sn} 已被占用，无法恢复。",
        )

    return {"message": "设备及关联数据已恢复", "deviceId": device_id, "sn": original_sn}


# ==========================================
# 5. 生成盒子校验码（管理员在前端点"生成校验码"）
# ==========================================
def _generate_verification_code(sn: str) -> str:
    """
    根据 SN 生成校验码（HMAC-SHA256）
    同一 SN 始终生成同一校验码（确定性，基于服务端密钥）
    """
    return hmac.new(
        SECRET_KEY.encode("utf-8"),
        sn.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()[:32]  # 取前32位，方便管理员手动复制


@router.post("/generate-verification-code")
def generate_verification_code(
    data: GenerateVerificationCodeRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """
    管理员输入盒子 SN，后端生成校验码
    - 设备已存在 → 更新 box_token
    - 设备已软删除 → 自动恢复设备并在旧记录上补写校验码（不新建重复记录）
    - 设备不存在 → 自动创建（只填 SN，其他信息等盒子首次推送时补全）

    管理员复制校验码 → 配置到盒子上 → 盒子推送时带上校验码 → 平台验证
    """
    # Step 1: 查找存活设备
    device = active_devices(db).filter(Device.sn == data.sn).first()

    # Step 2: 未找到存活设备 → 查找已软删除的设备（补旧记录而非新建）
    if device is None:
        deleted = db.query(Device).filter(
            Device.is_deleted == True,
            Device.sn.like(f"DELETED-%-{data.sn}"),
        ).first()
        if deleted:
            # 提取原始 SN 并检查冲突
            prefix = f"DELETED-{deleted.id}-"
            if deleted.sn.startswith(prefix):
                original_sn = deleted.sn[len(prefix):]
            else:
                original_sn = data.sn

            conflict = active_devices(db).filter(
                Device.sn == original_sn, Device.id != deleted.id,
            ).first()
            if conflict:
                raise HTTPException(
                    status_code=409,
                    detail=(
                        f"SN {original_sn} 已被设备「{conflict.name}」(ID:{conflict.id}) 占用，"
                        f"无法恢复已删除设备(ID:{deleted.id})。请先处理冲突。"
                    ),
                )

            # 恢复设备 SN 和软删除标记，级联恢复摄像头和告警
            deleted.sn = original_sn
            deleted.is_deleted = False
            db.query(Camera).filter(
                Camera.device_id == deleted.id, Camera.is_deleted == True,
            ).update({"is_deleted": False}, synchronize_session=False)
            db.query(Alert).filter(
                Alert.device_id == deleted.id, Alert.is_deleted == True,
            ).update({"is_deleted": False}, synchronize_session=False)
            db.flush()
            device = deleted

    # Step 3: 仍然未找到 → 创建占位记录
    if device is None:
        device = Device(
            name=data.sn,       # 暂用 SN 作为名称，后续盒子推送时会更新
            sn=data.sn,
            ip="",              # 等盒子推送时更新
            port=5000,
            status="离线",
            memory=0,
        )
        db.add(device)
        db.flush()  # 拿到 device.id

    code = _generate_verification_code(data.sn)
    device.box_token = code
    db.commit()
    db.refresh(device)

    return {
        "ok": True,
        "message": f"校验码已生成，请复制并配置到盒子 SN:{data.sn} 上",
        "deviceId": device.id,
        "sn": data.sn,
        "verificationCode": code,
    }


# ==========================================
# 6. 重置Token（管理后台）
# ==========================================
@router.post("/{device_id}/regenerate-token")
def regenerate_token(
    device_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """
    重置盒子Token（Token泄露时使用）
    清空当前Token，盒子下次推送时自动补录新Token
    """
    device = active_devices(db).filter(Device.id == device_id).first()
    if not device:
        raise HTTPException(status_code=404, detail="设备不存在")

    old_token = device.box_token
    device.box_token = None

    db.commit()

    return {
        "ok": True,
        "message": "Token已重置，等待盒子上报新Token",
        "device_id": device.id,
        "old_token_cleared": old_token is not None,
    }




# ==========================================
# 8. SSO 免密登录 — 平台调盒子拿一次性 token，拼跳转链接
# ==========================================
@router.get("/{device_id}/sso-link", response_model=BoxSsoResponse)
def get_sso_link(
    device_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """
    平台调盒子 SSO 接口取一次性 JWT token，拼成免密登录链接。

    调用链：
      前端 POST /api/devices/{id}/sso-link
        → 平台调盒子 POST http://{ip}:{port}/api/auth/sso/token  (body 为空)
        → 盒子返回 {token: "JWT..."}
        → 平台拼链接 http://{ip}:{port}/api/auth/sso?token={JWT}&redirect=/
        → 前端拿到 sso_url，window.open 跳过去
        → 浏览器访问盒子，token 在 URL 里走一趟
        → 盒子验证 JWT，下发 session cookie，重定向到 redirect 页面
        → 之后全靠 cookie
    """
    device = active_devices(db).filter(Device.id == device_id).first()
    if not device:
        raise HTTPException(status_code=404, detail="设备不存在")

    if not device.ip:
        raise HTTPException(status_code=400, detail="设备 IP 未知，请等待盒子上报")

    box_port = device.port or 5000

    # 调盒子 SSO 接口，请求头带盒子的 auth_token
    headers = {}
    if device.box_auth_token:
        headers["Authorization"] = f"Bearer {device.box_auth_token}"



    try:
        resp = requests.post(
            f"http://{device.ip}:{box_port}/api/auth/sso/token",
            json={},
            headers=headers,
            timeout=5,
        )
        if resp.status_code != 200:
            raise HTTPException(
                status_code=502,
                detail=f"盒子 SSO 返回 HTTP {resp.status_code}",
            )
        sso_token = resp.json().get("token")
        if not sso_token:
            raise HTTPException(
                status_code=502,
                detail=f"盒子未返回 token: {resp.text[:200]}",
            )
    except requests.exceptions.ConnectionError:
        raise HTTPException(status_code=502, detail=f"无法连接盒子 {device.ip}:{box_port}")
    except requests.exceptions.Timeout:
        raise HTTPException(status_code=502, detail=f"盒子 {device.ip}:{box_port} 响应超时")

    return BoxSsoResponse(
        sso_token=sso_token,
        expires_in=30,
    )
