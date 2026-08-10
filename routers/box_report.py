"""
盒子主动上报接口（盒子 → 平台）
这些接口对应盒子上"外发目标"功能推送过来的数据

盒子端配置（在盒子后台 → 外发目标里填）：
  - 服务器地址：http://<你的IP>:8000
  - 事件上报路径：/api/edge/violations
  - 快照上报路径：/api/edge/snapshot

流程：
  盒子推送数据（请求头带 Authorization: Bearer {Token}，body 带 SN）
  → 后端根据 SN 查数据库
    → 没查到：自动创建盒子，Token 一并存进去
    → 查到了：校验 Token，匹配才接收，不匹配返回 401
  → 前端 GET /api/devices 拿到 boxToken，拼预览链接
"""
import os
import uuid
import hmac
import time
import threading
import requests
from datetime import datetime, date, timedelta
from urllib.parse import quote,urlparse, parse_qs
from fastapi import APIRouter, Request, HTTPException
from sqlalchemy.orm import Session
from sqlalchemy.exc import OperationalError
from typing import Optional, Dict, Tuple
from concurrent.futures import ThreadPoolExecutor
from config import UPLOAD_DIR
from database import SessionLocal
from logger import get_logger
from models.device import Device
from models.camera import Camera
from models.alert import Alert
from schemas.schemas import BoxViolationsPayload, BoxSnapshotPayload, HeartbeatRequest
from queries import active_devices, active_cameras, active_alerts
from urllib.parse import urlparse, parse_qs
from schemas.schemas import CameraStatusRequest
from routers.devices import _generate_verification_code


logger = get_logger(__name__)

router = APIRouter(tags=["盒子上报"])


def _commit_with_retry(db: Session, max_retries: int = 3, delay: float = 0.3):
    """
    带死锁重试的 commit
    MySQL 1213 死锁时自动重试，最多重试 max_retries 次
    """
    for attempt in range(max_retries):
        try:
            db.commit()
            return
        except OperationalError as e:
            if "1213" in str(e.orig) and attempt < max_retries - 1:
                db.rollback()  # 死锁后必须回滚
                logger.warning("死锁重试 %d/%d", attempt + 1, max_retries)
                time.sleep(delay * (attempt + 1))  # 递增等待
            else:
                raise

# ==========================================
# 违规类型编码 → 中文名称 + 告警等级
# ==========================================
VIOLATION_TYPE_MAP = {
    # 盒子 catalog value → 中文（与盒子上报一致）
    "maskOn": "戴口罩",
    "maskOff": "未戴口罩",
    "hatOn": "戴帽子",
    "hatOff": "未戴帽子",
    "wearingGloves": "戴手套",
    "notWearingGloves": "未戴手套",
    "smoking": "抽烟",
    "smokeNew": "抽烟（新）",
    "phoneUse": "玩手机",
    "phoneUseNew": "玩手机",
    "calling": "打电话",
    "whiteWorkClothes": "白色工装",
    "blackWorkClothes": "黑色工装",
    "groundTrash": "地面垃圾",
    "waterOnGround": "地面积水",
    "surfaceDamage": "地面或墙面破损",
    "trashClose": "垃圾桶盖盖",
    "trashOpen": "垃圾桶未盖盖",
    "garbageBag": "垃圾袋",
    "fireDetection": "烟火检测",
    "fireNew": "火焰（新）",
    "smokeDetection": "烟雾监测",
    "smokeDetectionNew": "烟雾（新）",
    "regionalInvasion": "区域入侵",
    "catDog": "猫、狗",
    "rat": "老鼠",
    "cockroach": "蟑螂",
    "electricBike": "电动车",
    "bicycle": "自行车",
    "tricycle": "三轮车",
    # 盒子 catalog en 值 → 中文（入库的 alert.type 实际存的是 en）
    "mask-on": "戴口罩",
    "mask-off": "未戴口罩",
    "hat-on": "戴帽子",
    "hat-off": "未戴帽子",
    "wearing-gloves": "戴手套",
    "not-wearing-gloves": "未戴手套",
    "smoke-new": "抽烟（新）",
    "phone-use": "玩手机",
    "phone-use-new": "玩手机",
    "white-work-clothes": "白色工装",
    "black-work-clothes": "黑色工装",
    "ground-trash": "地面垃圾",
    "water-on-ground": "地面积水",
    "surface-damage": "地面或墙面破损",
    "trash-close": "垃圾桶盖盖",
    "trash-open": "垃圾桶未盖盖",
    "garbage-bag": "垃圾袋",
    "fire-detection": "烟火检测",
    "fire-new": "火焰（新）",
    "smoke-detection": "烟雾监测",
    "smoke-detection-new": "烟雾（新）",
    "regional-invasion": "区域入侵",
    "cat-dog": "猫、狗",
    "electric-bike": "电动车",
    # 兼容旧数据（老盒子的 value 和之前代码的旧 key）
    "person": "人",
    "wearingMask": "戴口罩",
    "notWearingMask": "未戴口罩",
    "wearingHat": "戴帽子",
    "notWearingHat": "未戴帽子",
    "usingPhone": "玩手机",
    "whiteUniform": "白色工装",
    "blackUniform": "黑色工装",
    "groundWater": "地面积水",
    "trashBinCovered": "垃圾桶盖盖",
    "trashBinUncovered": "垃圾桶未盖盖",
    "mouseRat": "老鼠",
}


# ... 上面的 VIOLATION_TYPE_MAP 字典 ...

# 等级翻译字典（数据库存的是字符串 "1"/"2"/"3"）
ALERT_LEVEL_MAP = {
    "1": "一级",
    "2": "二级",
    "3": "三级"
}


def get_alert_level_name(level_code):
    """
    将盒子传来的数字等级转换为中文名称
    :param level_code: 盒子传来的等级 (1, 2, 3...)
    :return: 中文等级 ("一级", "二级"...)
    """
    if level_code is None:
        return "未知"
    try:
        # 统一转为整数去匹配，防止类型不一致
        return ALERT_LEVEL_MAP.get(str(level_code), "其他")
    except ValueError:
        return "格式错误"

# ... 下面的路由代码 ...

# ==========================================
# 工具：从请求头提取 Token
# ==========================================
def _extract_token(request: Request) -> Optional[str]:
    auth_header = request.headers.get("Authorization", "")
    if auth_header.startswith("Bearer "):
        token = auth_header.replace("Bearer ", "").strip()
        return token or None
    return None


# ==========================================
# 工具：从盒子 payload 提取设备编码（兼容盒子多种字段名）
# ==========================================
def _extract_device_code(payload) -> str:
    """
    从盒子 payload 中提取设备 SN
    优先 device_code（对应盒子 JSON 的 deviceCode，即硬件序列号）
    兜底 identifier_code（对应盒子 JSON 的 identifierCode）
    """
    return (
        getattr(payload, "device_code", None) or
        getattr(payload, "identifier_code", None) or
        ""
    )


def _extract_device_name(payload) -> str:
    """
    从盒子 payload 中提取设备名称
    对应盒子 JSON 的 deviceName，Python 侧字段名为 device_name
    """
    return getattr(payload, "device_name", None) or ""


def _extract_video_url(item) -> str:
    """
    盒子发送的视频字段是 capture_video_url，平台原名是 video_url
    """
    return (
        getattr(item, "capture_video_url", None) or
        getattr(item, "video_url", None) or
        ""
    )


# ==========================================
# 工具：从盒子下载媒体文件并保存到本地
# ==========================================
def _guess_extension(path: str, content_type: str) -> str:
    """根据路径或 Content-Type 推测文件扩展名"""
    _, ext = os.path.splitext(path)
    if ext and len(ext) <= 5:
        return ext.lower()
    ctype_map = {
        "image/jpeg": ".jpg",
        "image/png": ".png",
        "image/gif": ".gif",
        "image/webp": ".webp",
        "video/mp4": ".mp4",
    }
    return ctype_map.get(content_type, ".jpg")


def _download_media(device, relative_path: str, media_type: str, timeout: int = 10) -> Optional[str]:
    """
    从盒子下载图片/视频到本地，返回静态文件URL
    失败则返回 None，调用方回退到代理URL
    （保留兼容，内部转调到 _download_media_from_box）
    """
    if not relative_path or not device.ip:
        return None
    return _download_media_from_box(device.ip, device.port, relative_path, media_type, timeout)


def _download_media_from_box(ip: str, port: int, relative_path: str, media_type: str, timeout: int = 10, box_auth_token: Optional[str] = None) -> Optional[str]:
    """
    从盒子下载图片/视频到本地，返回静态文件URL
    【不依赖数据库连接】只需盒子的 IP 和端口即可下载

    失败则返回 None，调用方回退到代理URL

    """
    if not relative_path or not ip:
        return None

    if not relative_path.startswith("/"):
        relative_path = "/" + relative_path

    box_url = f"http://{ip}:{port}{relative_path}"

    headers = {}
    if box_auth_token:
        headers["Authorization"] = f"Bearer {box_auth_token}"

    try:
        resp = requests.get(box_url, timeout=timeout, headers=headers)
        if resp.status_code != 200:
            logger.warning("盒子返回 %d → %s", resp.status_code, box_url)
            return None

        # 保存目录：uploads/{images|videos}/YYYYMMDD/
        today = date.today().strftime("%Y%m%d")
        save_dir = os.path.join(UPLOAD_DIR, media_type, today)
        os.makedirs(save_dir, exist_ok=True)

        ext = _guess_extension(relative_path, resp.headers.get("Content-Type", ""))
        filename = f"{uuid.uuid4().hex}{ext}"
        filepath = os.path.join(save_dir, filename)

        with open(filepath, "wb") as f:
            f.write(resp.content)

        return f"/api/uploads/{media_type}/{today}/{filename}"
    except (requests.exceptions.ConnectTimeout, requests.exceptions.ConnectionError,
            requests.exceptions.Timeout, requests.exceptions.RequestException) as e:
        logger.warning("从盒子下载失败 → %s: %s", box_url, e)
        return None


# ==========================================
# 工具：校验码验证（统一入口，心跳/违规/快照共用）
# ==========================================
def _verify_box_identity(device: Device, verification_code: Optional[str]) -> None:
    """
    校验码身份验证（共享函数，心跳/违规/快照三个接口统一使用）

    规则（需求4：box_token 为空时拒绝而非放行）：
      - device.box_token 有值 → 必验，缺少校验码 401，不匹配 403
      - device.box_token 为空   → 一律拒绝 401（无法验证身份，等管理员生成校验码）

    Raises:
        HTTPException(401): 缺少校验码 或 设备未绑定校验码
        HTTPException(403): 校验码不匹配
    """
    if device.box_token:
        if not verification_code:
            logger.warning("设备 %s 已配置校验码但盒子未发送校验码", device.sn)
            raise HTTPException(status_code=401, detail="缺少校验码，请将管理后台生成的校验码配置到盒子上")
        if not hmac.compare_digest(verification_code, device.box_token):
            logger.warning(
                "设备 %s 校验码不匹配！收到: %s, 存储: %s",
                device.sn, verification_code, device.box_token,
            )
            raise HTTPException(status_code=403, detail="校验码不匹配，设备验证失败")
    else:
        # box_token 为空 = 无法校验，拒绝（等管理员重新生成校验码后才可以入库）
        logger.warning("设备 %s 尚未绑定校验码，拒绝请求", device.sn)
        raise HTTPException(
            status_code=401,
            detail="设备未绑定校验码，请在管理后台生成校验码并配置到盒子上",
        )


# 工具：获取或自动创建设备 + Token 处理
# ==========================================
def _get_or_create_device(sn: str, device_name: str, verification_code: Optional[str], request: Request, db: Session) -> Device:
    """
    根据 SN 查找设备 + 双层鉴权：

    第一层 —— 校验码（box_token）：管理员在后台生成的 HMAC 码，绑定设备身份。
       有校验码的设备必须验证，不匹配 → 403 拒绝。
    第二层 —— 认证 Token（box_auth_token）：盒子自带的 Bearer token，防伪造请求。

    规则：
      - 设备不存在 → 必须有校验码才能自动创建，否则 401
      - 设备已存在且有 box_token → 必验校验码，不匹配 403
      - 设备已存在但无 box_token → 拒绝 401（无法验证身份，等管理员生成校验码）
    """
    incoming_token = _extract_token(request)
    # 先找存活设备，再找已删除设备（支持自动恢复）
    device = active_devices(db).filter(Device.sn == sn).first()
    if device is None:
        # 检查是否被软删除过（SN 格式：DELETED-{id}-{原SN}）
        # 这里用 startswith 匹配更精确：SN 前缀 "DELETED-{数字}-" 后面接原SN
        from sqlalchemy import cast, Integer
        deleted = db.query(Device).filter(
            Device.is_deleted == True,
            Device.sn.like(f"DELETED-%-{sn}")
        ).first()
        if deleted:
            # 先确认原 SN 没有被新设备占用（管理员可能已用相同SN添加了新盒子）
            conflict = active_devices(db).filter(Device.sn == sn, Device.id != deleted.id).first()
            if conflict:
                logger.warning(
                    "设备 SN:%s 已被新设备(ID:%d)占用，无法自动恢复旧设备(ID:%d)，"
                    "请删除冲突后重试",
                    sn, conflict.id, deleted.id,
                )
            else:
                # 恢复原始 SN 和所有级联数据
                deleted.sn = sn
                deleted.is_deleted = False
                db.query(Camera).filter(Camera.device_id == deleted.id, Camera.is_deleted == True).update(
                    {"is_deleted": False}, synchronize_session=False
                )
                db.query(Alert).filter(Alert.device_id == deleted.id, Alert.is_deleted == True).update(
                    {"is_deleted": False}, synchronize_session=False
                )
                db.flush()
                logger.info("设备 SN:%s 曾软删除，自动恢复（ID:%d）", sn, deleted.id)
                device = deleted

    if device is None:
        # 盒子第一次推送 → 必须有校验码
        if not verification_code:
            raise HTTPException(
                status_code=401,
                detail=f"设备 SN:{sn} 未在平台注册，请先在管理后台生成校验码并配置到盒子上",
            )

        # 校验码必须是通过官方算法生成的（否则拒绝，防乱写校验码注册设备）
        expected_code = _generate_verification_code(sn)
        if not hmac.compare_digest(verification_code, expected_code):
            logger.warning("设备 SN:%s 校验码无效（非官方生成），拒绝自动创建: 收到=%s 期望=%s",
                           sn, verification_code, expected_code)
            raise HTTPException(status_code=403, detail="校验码无效，请使用管理后台生成的校验码")
        device = Device(
            name=device_name or sn,
            sn=sn,
            ip=request.client.host if request.client else "",
            port=5000,
            status="在线",
            memory=0,
            box_auth_token=incoming_token,
            box_token=verification_code,
            last_heartbeat=datetime.now(),
        )
        db.add(device)
        db.flush()
        logger.info("新设备自动创建: SN=%s, 校验码已记录", sn)
        return device

    # ==================== 设备已存在 ====================

    # 校验码验证（统一入口，box_token 为空时拒绝而非放行）
    _verify_box_identity(device, verification_code)

    # 记录/更新 auth_token（用于平台→盒子 SSO 免密登录，不做鉴权）
    if incoming_token and incoming_token != device.box_auth_token:
        old = device.box_auth_token or "(空)"
        device.box_auth_token = incoming_token
        logger.info("设备 %s 已更新 box_auth_token: %s → %s（用于SSO免密登录）", sn, old, incoming_token[:16] + "..." if len(incoming_token) > 16 else incoming_token)

    # 更新 IP（盒子插拔网线后 IP 可能变化）
    client_ip = request.client.host if request.client else ""
    if client_ip and client_ip != device.ip:
        device.ip = client_ip

    # 强制更新盒子端口为 5000（盒子文件服务端口）
    if device.port != 5000:
        device.port = 5000

    # 更新设备名称（盒子快照里带的真实名称，非空且在管理后台没改过才更新）
    if device_name and device_name not in (device.sn, "未知设备", "") and device_name != device.name:
        device.name = device_name

    return device


# ==========================================
# WebSocket 推送（Dashboard 实时更新）
# ==========================================
def _push_dashboard_async():
    """盒子数据变更后，重新计算 Dashboard 并通过 WebSocket 推送给前端"""
    db2 = SessionLocal()
    try:
        from routers.dashboard import compute_dashboard_stats
        from routers.websocket import manager
        import asyncio

        stats = compute_dashboard_stats(db2)
        loop = asyncio.new_event_loop()
        loop.run_until_complete(manager.broadcast(stats.model_dump(by_alias=True)))
        loop.close()
    except Exception as e:
        logger.warning("WebSocket 推送异常（非致命）: %s", e)
    finally:
        db2.close()


def _push_cockpit_violation_async(events):
    """
    盒子违规入库后，推送单条违规事件到驾驶舱 WebSocket
    数据结构对齐盒子端 SSE /api/violations/stream，
    前端盒子已有的告警组件可直接复用
    """
    if not events:
        return
    try:
        db2 = SessionLocal()
        try:
            from routers.cockpit import get_today_violation_counts
            from routers.websocket import cockpit_manager
            import asyncio

            counts = get_today_violation_counts(db2)
            payload = {
                "ok": True,
                "count": counts,
                "event_count": len(events),
                "items": events,
            }
            loop = asyncio.new_event_loop()
            loop.run_until_complete(cockpit_manager.broadcast(payload))
            loop.close()
        finally:
            db2.close()
    except Exception as e:
        logger.warning("驾驶舱 WebSocket 推送异常（非致命）: %s", e)

def _download_alerts_async(device_id):
    def  _do_download():
        # 先建一个连接查出设备信息和待下载的告警
        db=SessionLocal()
        try:
            device=db.query(Device).filter(Device.id==device_id).first()
            if not device:
               logger.warning(f"Device{device_id} not found,download abored")
               return
            alerts = db.query(Alert).filter(
                Alert.device_id == device_id,
                Alert.marked_image_url.contains("/api/image-proxy/"),
                Alert.alert_time >= datetime.now() - timedelta(hours=2),   # 只下最近2小时
            ).all()
            if not alerts:
                return

            # 第一步：关掉查完用的连接（下载不占连接池）
            db.close()
            db = None

            # 第二步：纯下载，不碰DB，收集每个alert的成功更新
            # 用字典：alert_id -> {field: local_url}
            results = {}
            with ThreadPoolExecutor(max_workers=5) as executor:
                future_map = {
                    executor.submit(_download_one_alert, device, alert): alert
                    for alert in alerts
                }
                for future in future_map:
                    try:
                        alert = future_map[future]
                        updates = future.result()
                        if updates:
                            results[alert.id] = updates
                    except Exception as e:
                        logger.warning(f"Download failed for an alert: {e}")

            # 第三步：下载全部结束后，开一个连接批量更新
            if results:
                db2 = SessionLocal()
                try:
                    for alert_id, updates in results.items():
                        db2.query(Alert).filter(Alert.id == alert_id).update(updates, synchronize_session=False)
                    db2.commit()
                    logger.info(f"Download tasks for device {device_id} completed, updated {len(results)} alerts.")
                finally:
                    db2.close()
        except Exception as e:
            logger.warning(f"Error during async download for device {device_id}: {e}")
        finally:
            if db is not None:
                db.close()

    t = threading.Thread(target=_do_download, daemon=True)
    t.start()

def _backfill_history_downloads():
    """
    历史积压图片补下载：分批限速，避免一次性打崩盒子
    每批最多100条，5线程下载，全部补完为止
    """
    def _do_backfill():
        try:
            db = SessionLocal()
            try:
                # 查所有还没下载（含代理URL）的告警，最早的优先，一次100条
                alerts = db.query(Alert).filter(
                    Alert.marked_image_url.contains("/api/image-proxy/")
                ).order_by(Alert.alert_time.asc()).limit(100).all()
                if not alerts:
                    return

                # 查出设备信息
                device_ids = {a.device_id for a in alerts}
                devices = db.query(Device).filter(
                    Device.id.in_(device_ids),
                    Device.is_deleted == False,      # 没被软删
                    Device.status == "在线",          # 当前在线
                ).all()
                device_map = {d.id: d for d in devices}

                # 关掉查询连接，下载不占连接池
                db.close()
                db = None

                # 分批下载
                results = {}
                with ThreadPoolExecutor(max_workers=5) as executor:
                    future_map = {}
                    for alert in alerts:
                        device = device_map.get(alert.device_id)
                        if not device:
                            continue
                        future_map[executor.submit(_download_one_alert, device, alert)] = alert
                    for future in future_map:
                        try:
                            alert = future_map[future]
                            updates = future.result()
                            if updates:
                                results[alert.id] = updates
                        except Exception as e:
                            logger.warning(f"Backfill download failed for alert: {e}")

                # 批量更新
                if results:
                    db2 = SessionLocal()
                    try:
                        for alert_id, updates in results.items():
                            db2.query(Alert).filter(Alert.id == alert_id).update(updates, synchronize_session=False)
                        db2.commit()
                        logger.info(f"历史补下载完成一批: {len(results)} 条")
                    finally:
                        db2.close()
            finally:
                if db is not None:
                    db.close()
        except Exception as e:
            logger.warning(f"历史补下载任务异常: {e}")

    threading.Thread(target=_do_backfill, daemon=True).start()

def _start_backfill_scheduler():
    """启动补下载定时器：先等60秒，再开始第一批"""
    threading.Timer(60, _do_scheduled_backfill).start()  # 启动后60秒跑第一批


def _do_scheduled_backfill():
    """执行一批补下载，并排下一批（每5分钟一批）"""
    try:
        _backfill_history_downloads()
    except Exception as e:
        logger.warning(f"历史补下载调度异常: {e}")
    threading.Timer(300, _do_scheduled_backfill).start()  # 5分钟后再跑

def _download_one_alert(device, alert):
    """
    下载单条告警的媒体文件到本地
    不碰数据库，只返回成功下载的字段→本地URL映射
    返回: {field: local_url, ...}，无则返回 {}
    """
    updates = {}
    url_fields = ["marked_image_url", "original_image_url", "video_url"]
    for field in url_fields:
        current_url = getattr(alert, field, None)
        if not current_url or "/api/image-proxy/" not in current_url:
            continue
        try:
            parsed = urlparse(current_url)
            params = parse_qs(parsed.query)
            box_path = params.get("path", [None])[0]
            if not box_path:
                continue
            media_type = "videos" if "video" in field else "images"
            local_url = _download_media_from_box(
                ip=device.ip,
                port=device.port or 5000,
                relative_path=box_path,
                media_type=media_type,
                box_auth_token=device.box_auth_token
            )
            if local_url:
                updates[field] = local_url   # ← 只记到字典，不碰DB
        except Exception as e:
            logger.warning(f"Failed to download {field} for alert {alert.id}: {e}")
    return updates






# ==========================================
# 1. 盒子上报违规事件（盒子外发 → 平台）
# ==========================================
@router.post("/api/edge/violations")
async def receive_box_violations(
    request: Request,
):
    """
    接收盒子推送的违规告警事件

    【优化流程】先下载 → 再入库，达成秒级入库：
      阶段1（无DB连接）：从盒子下载所有图片/视频到本地
      阶段2（短暂DB连接）：查设备、创建告警、提交（毫秒级）

    盒子第一次推送 → 自动创建盒子，存下 Token
    后续推送 → 校验 Token 匹配后才接收
    """
    import json as _json
    try:
        raw_body = await request.body()
    except Exception:
        logger.warning("盒子 %s 传输中断（数据量过大或网络波动），跳过本条", request.client.host if request.client else "unknown")
        return {"ok": False, "message": "数据传输中断，建议减少批量条数后重试"}
    raw_text = raw_body.decode("utf-8", errors="replace")[:8000]
    try:
        pretty = _json.dumps(_json.loads(raw_text), indent=2, ensure_ascii=False)
    except Exception:
        pretty = raw_text
    logger.info("=== 收到盒子违规数据 ===\nAuthorization: %s\n%s",
                request.headers.get("Authorization", "(无)"), pretty)

    if not raw_body:
        raise HTTPException(status_code=400, detail="违规上报 body 为空")
    payload = BoxViolationsPayload.model_validate_json(raw_body)

    device_code = _extract_device_code(payload)
    device_name = _extract_device_name(payload) or "未知设备"

    # 盒子的 IP、端口和认证 Token（用于·
    # （下载媒体文件，不依赖DB）
    box_ip = request.client.host if request.client else ""
    box_port = 5000
    box_auth_token = _extract_token(request)  # 盒子请求头的 Bearer token，用于下载文件鉴权

    # ==========================================
    # 阶段1：下载所有媒体文件（不占用DB连接）
    # ==========================================
    # 结构：[(item, marked_url, original_url, video_url, marked_failed_path, original_failed_path, video_failed_path), ...]
    preprocessed = []

    for item in payload.items:
        preprocessed.append((
            item,
            "", "", "",  # 本地 URL 暂空
            item.capture_image_url or "",  # 交给阶段 2 构造代理 URL
            _extract_original_image_url(item) or "",
            _extract_video_url(item) or "",
        ))

    # ==========================================
    # 阶段2：数据库操作（秒级完成，DB连接只持有几十毫秒）
    # ==========================================
    db = SessionLocal()
    try:
        # 1. 获取或自动创建设备
        device = _get_or_create_device(device_code, device_name, payload.verification_code, request, db)

        # 2. 更新在线状态
        device.status = "在线"
        device.last_heartbeat = datetime.now()

        # 2.5 更新 NPU 使用率（盒子在 violations 里也带了这个字段，float 类型如 6.0）
        if payload.npu_usage is not None:
            device.npu_usage = float(payload.npu_usage)

        # 2.6 构建违规类型翻译表（优先用盒子自己的 catalog，不用硬编码 map）
        type_catalog: Dict[str, Dict[str, str]] = {}
        catalog = payload.violation_type_catalog or []
        for entry in catalog:
            val = entry.get("value", "")
            if val:
                type_catalog[val] = {
                    "en": entry.get("en", val),
                    "cn": entry.get("cn", val),
                }
        if type_catalog:
            logger.info("盒子 %s 上报了 %d 条违规类型翻译", device.name, len(type_catalog))
            # 同步写入 violation_type_dict（Upsert：已有则更新中文名，没有则新增）
            from models.violation_type import ViolationType
            for val, trans in type_catalog.items():
                existing = db.query(ViolationType).filter(ViolationType.code == val).first()
                if existing:
                    if existing.name != trans["cn"]:
                        existing.name = trans["cn"]
                else:
                    db.add(ViolationType(code=val, name=trans["cn"]))

        # 本次请求新发现的、字典表里没有的违规类型，事后自动补齐
        _missing_types = set()

        def _translate_type(raw_type: str) -> Tuple[str, str]:
            """
            用盒子 catalog 翻译违规类型
            返回 (en_type, cn_type)
            - en_type: 英文键，入库 alert.type（如 "smoke-new"）
            - cn_type: 中文名，前端展示和导出用（如 "抽烟（新）"）
            """
            cat = type_catalog.get(raw_type)
            if cat:
                return cat["en"], cat["cn"]
            # 回退到硬编码 map（兼容旧盒子没发 catalog 的情况）
            cn = VIOLATION_TYPE_MAP.get(raw_type, raw_type)
            if cn == raw_type:
                # 硬编码也找不到 → 记录到缺失集合，事后补入类型表
                _missing_types.add(raw_type)
            return raw_type, cn

        # 3. 逐条处理告警
        created_count = 0
        # 内存去重：同一 batch 内相同 (device_id, camera_id, type) 只入一条
        # （因为事务未提交查 DB 互相看不见，必须靠内存集合去重）
        # 收集违规事件，推送到驾驶舱 WebSocket
        cockpit_events = []
        for (item, marked_url, original_url, video_url,
             marked_failed, original_failed, video_failed) in preprocessed:

            # 下载失败的 → 用代理URL兜底（此时已有 device.id）
            if not marked_url and marked_failed:
                marked_url = f"/api/image-proxy/{device.id}?path={quote(marked_failed, safe='')}"
            if not original_url and original_failed:
                original_url = f"/api/image-proxy/{device.id}?path={quote(original_failed, safe='')}"
            if not video_url and video_failed:
                video_url = f"/api/image-proxy/{device.id}?path={quote(video_failed, safe='')}"

            violation_type = item.violation_type or "unknown"
            en_type, cn_type = _translate_type(violation_type)

            # 查找或创建摄像头
            camera = None
            if item.channel_key:
                camera = active_cameras(db).filter(
                    Camera.device_id == device.id,
                    Camera.channel_key == item.channel_key
                ).first()
                if not camera:
                    camera = Camera(
                        name=item.channel_name or f"摄像头-{item.channel_key}",
                        channel_key=item.channel_key or "",
                        device_id=device.id,
                        stream_url="",
                        status="在线",
                        has_alert=True,
                    )
                    db.add(camera)
                    db.flush()

            # 盒子端已做去重，平台端直接入库 + 推送，不再重复过滤
            cam_id = camera.id if camera else None
            alert_time = _parse_captured_at(item.captured_at) if item.captured_at else datetime.now()
            alert = Alert(
                level=item.level,
                type=en_type,
                message=f"{device.name} - {cn_type}",
                marked_image_url=marked_url,
                original_image_url=original_url,
                video_url=video_url,
                confidence=None,
                device_id=device.id,
                camera_id=camera.id if camera else None,
                status="pending",
                alert_time=alert_time,
            )
            db.add(alert)
            created_count += 1
            # 收集违规事件推送到驾驶舱
            capture_id = item.capture_id
            cockpit_events.append({
                "capture_id": capture_id,
                "event_id": str(capture_id) if capture_id else f"{device.id}_{cam_id or 0}_{en_type}_{alert_time.strftime('%Y%m%d%H%M%S')}",
                "camera_no": cam_id or 0,
                "channel_key": item.channel_key or "",
                "channel_name": item.channel_name or camera.name if camera else "",
                "captured_at": alert_time.strftime("%Y-%m-%d %H:%M:%S"),
                "violation_type": en_type,
                "violation_typecn": cn_type,
                "violation_types": [en_type],
                "violation_typescn": [{"type": en_type, "typecn": cn_type}],
                "level": item.level or 3,
                "filename": marked_url.rsplit("/", 1)[-1] if marked_url else "",
                "capture_image_url": marked_url,
                "original_image_url": original_url,
                "capture_video_url": video_url,
                "device_name": device.name,
                "device_ip": device.ip,
            })

            if camera:
                camera.has_alert = True

        # 补齐缺失的违规类型（盒子 catalog 里没发但实际上报了的新类型）
        if _missing_types:
            from models.violation_type import ViolationType
            # 从 item 的 violationTypesCn 里收集中文名
            _cn_map = {}
            for item in payload.items:
                for entry in (item.violation_types_cn or []):
                    if isinstance(entry, dict) and entry.get("value") and entry.get("cn"):
                        _cn_map[entry["value"]] = entry["cn"]
            for code in _missing_types:
                vt = db.query(ViolationType).filter(ViolationType.code == code).first()
                if not vt:
                    db.add(ViolationType(code=code, name=_cn_map.get(code, code)))
                    logger.info("自动补齐违规类型字典: %s → %s", code, _cn_map.get(code, code))

        _commit_with_retry(db)
        device_id = device.id
        threading.Thread(target=_download_alerts_async, args=(device_id,), daemon=True).start()
    finally:
        db.close()  # 无论如何都要关闭DB连接

    # Dashboard 推送（用自己的短生命周期DB会话）
    threading.Thread(target=_push_dashboard_async, daemon=True).start()
    # 驾驶舱实时告警推送（数据结构对齐盒子 SSE）
    if cockpit_events:
        threading.Thread(target=_push_cockpit_violation_async, args=(cockpit_events,), daemon=True).start()

    return {
        "ok": True,
        "message": f"已接收 {created_count} 条告警",
        "received_count": len(payload.items),
        "new_count": created_count,
    }

def _extract_original_image_url(item) -> str:
    """
    专门提取原图链接
    兼容盒子可能发送的两种格式：originalImageUrl (驼峰) 或 original_image_url (下划线)
    """
    return (
        getattr(item, "originalImageUrl", None) or
        getattr(item, "original_image_url", None) or
        ""
    )


def _parse_captured_at(captured_at: str) -> datetime:
    """
    解析盒子传过来的 captured_at，兼容带毫秒和不带毫秒两种格式
    """
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M:%S.%f"):
        try:
            return datetime.strptime(captured_at, fmt)
        except ValueError:
            continue
    logger.warning("无法解析 captured_at: %s，使用当前时间", captured_at)
    return datetime.now()
# ==========================================
# 2. 盒子上报全量快照（盒子外发 → 平台）
# ==========================================
@router.post("/api/edge/snapshot")
async def receive_box_snapshot(
    request: Request,
):
    """
    接收盒子推送的全量快照数据
    包含系统状态、摄像头列表、配置信息等
    首次推送 → 自动创建盒子 + 存 Token

    【优化】手动管理DB会话，不在请求处理期间长期占用连接
    """
    import json as _json
    raw_body = await request.body()
    if not raw_body:
        raise HTTPException(status_code=400, detail="快照请求 body 为空")
    raw_text = raw_body.decode("utf-8", errors="replace")[:8000]
    try:
        pretty = _json.dumps(_json.loads(raw_text), indent=2, ensure_ascii=False)
    except Exception:
        pretty = raw_text
    logger.info("=== 收到盒子快照数据 ===\nAuthorization: %s\n%s",
                request.headers.get("Authorization", "(无)"), pretty)

    payload = BoxSnapshotPayload.model_validate_json(raw_body)

    device_code = _extract_device_code(payload)
    device_name = _extract_device_name(payload) or "未知设备"
    system = payload.system or {}

    db = SessionLocal()
    try:
        # 1. 获取或自动创建设备
        device = _get_or_create_device(device_code, device_name, payload.verification_code, request, db)

        # 2. 更新盒子状态
        device.status = "在线"
        device.last_heartbeat = datetime.now()

        if system:
            memory_data = system.get("memory", {})
            if isinstance(memory_data, dict):
                device.memory = int(memory_data.get("percent", 0))
            elif isinstance(memory_data, int):
                device.memory = memory_data

            # NPU 使用率
            npu_data = system.get("npu", {})
            if isinstance(npu_data, dict):
                raw_load = npu_data.get("load", "")
                try:
                    device.npu_usage = float(str(raw_load).replace("%", ""))
                except (ValueError, TypeError):
                    pass

            sys_device_name = system.get("deviceName", "")
            if sys_device_name:
                device.name = sys_device_name

        # 3. 同步摄像头列表（创建或更新）
        cameras_data = payload.cameras or []
        for cam_data in cameras_data:
            channel_key = cam_data.get("channelKey", "")
            channel_name = cam_data.get("channelName", "")
            rtsp_url = cam_data.get("rtspUrl", "")
            if channel_key:
                existing = active_cameras(db).filter(
                    Camera.device_id == device.id,
                    Camera.channel_key == channel_key,
                ).first()
                if existing:
                    # 更新已有摄像头状态
                    new_status = "在线" if cam_data.get("status") == 1 else "离线"
                    if existing.status != new_status:
                        existing.status = new_status
                    if channel_name and channel_name != existing.name:
                        existing.name = channel_name
                    if rtsp_url and rtsp_url != (existing.stream_url or ""):
                        existing.stream_url = rtsp_url
                else:
                    camera = Camera(
                        name=channel_name or channel_key,
                        channel_key=channel_key or "",
                        device_id=device.id,
                        stream_url=rtsp_url or "",
                        status="在线" if cam_data.get("status") == 1 else "离线",
                        has_alert=False,
                    )
                    db.add(camera)

        # 快照里没带的通道 → 盒子已移除配置，软删除
        reported_keys = {c.get("channelKey", "") for c in cameras_data if c.get("channelKey")}
        if reported_keys:
            stale_count = db.query(Camera).filter(
                Camera.device_id == device.id,
                Camera.is_deleted == False,
                Camera.channel_key.not_in(reported_keys),
            ).update({"is_deleted": True}, synchronize_session=False)
            if stale_count:
                logger.info("设备 %s 快照中未包含 %d 个通道，已标记为未配置", device.name, stale_count)

        _commit_with_retry(db)
        device_id = device.id
    finally:
        db.close()

    threading.Thread(target=_push_dashboard_async, daemon=True).start()

    return {
        "ok": True,
        "message": "快照已接收",
        "device_id": device_id,
        "server_time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
    }


# ==========================================
# 3. 盒子上报心跳（盒子定时调用）
# ==========================================
@router.post("/api/edge/heartbeat")
async def receive_box_heartbeat(
    request: Request,
):
    """
    盒子定时上报心跳（建议每 30 秒调用一次）
    平台据此判断设备在线/离线状态，并同步摄像头在线状态

    校验码验证规则与 violations / snapshot 接口一致
    """
    import json as _json
    raw_body = await request.body()
    if not raw_body:
        raise HTTPException(status_code=400, detail="心跳请求 body 为空")
    raw_text = raw_body.decode("utf-8", errors="replace")
    try:
        pretty = _json.dumps(_json.loads(raw_text), indent=2, ensure_ascii=False)
    except Exception:
        pretty = raw_text
    logger.info("=== 收到盒子心跳 ===\n%s", pretty)

    payload = HeartbeatRequest.model_validate_json(raw_body)

    db = SessionLocal()
    try:
        # 兼容：优先用 sn，如果 sn 不匹配则尝试用 device_code
        sn = payload.sn
        device = active_devices(db).filter(Device.sn == sn).first()
        if not device and payload.device_code and payload.device_code != sn:
            device = active_devices(db).filter(Device.sn == payload.device_code).first()
            if device:
                sn = payload.device_code

        # 设备不存在 → 尝试从软删除中恢复
        if not device:
            deleted = db.query(Device).filter(
                Device.is_deleted == True,
                Device.sn.like(f"DELETED-%-{sn}")
            ).first()
            if deleted:
                # 恢复原始 SN 和级联数据
                deleted.sn = sn
                deleted.is_deleted = False
                db.query(Camera).filter(Camera.device_id == deleted.id, Camera.is_deleted == True).update(
                    {"is_deleted": False}, synchronize_session=False
                )
                db.query(Alert).filter(Alert.device_id == deleted.id, Alert.is_deleted == True).update(
                    {"is_deleted": False}, synchronize_session=False
                )
                db.flush()
                logger.info("设备 SN:%s 曾软删除，心跳触发自动恢复（ID:%d）", sn, deleted.id)
                device = deleted

        if not device:
            # 设备不存在但有校验码 → 自动创建（与 violations/snapshot 一致）
            if payload.verification_code:
                # 校验码必须是通过官方算法生成的（否则拒绝，防乱写校验码注册）
                expected_code = _generate_verification_code(sn)
                if not hmac.compare_digest(payload.verification_code, expected_code):
                    raise HTTPException(status_code=403, detail="校验码无效，请使用管理后台生成的校验码")
                # 校验通过，继续自动创建
                device_name = payload.device_name or sn
                client_ip = request.client.host if request.client else ""
                device = Device(
                    name=device_name,
                    sn=sn,
                    ip=client_ip,
                    port=5000,
                    status="在线",
                    memory=0,
                    box_token=payload.verification_code,
                    last_heartbeat=datetime.now(),
                )
                db.add(device)
                db.flush()
                logger.info("心跳来自新设备 SN:%s，校验码有效，自动创建", sn)
            else:
                logger.warning("心跳来自未注册设备 SN:%s且无校验码，跳过", sn)
                return {"ok": False, "message": f"设备 SN:{sn} 未在平台注册，请先在管理后台生成校验码并配置到盒子上"}

        # 校验码验证（统一入口，与 violations / snapshot 一致）
        _verify_box_identity(device, payload.verification_code)

        # 更新设备基本信息
        device.status = "在线"
        device.last_heartbeat = datetime.now()
        if payload.memory:
            device.memory = int(float(payload.memory))
        if payload.firmware_version:
            device.firmware_version = payload.firmware_version

        # 更新 IP（盒子 IP 或请求来源 IP）
        if payload.box_ip:
            if payload.box_ip != device.ip:
                device.ip = payload.box_ip
        else:
            client_ip = request.client.host if request.client else ""
            if client_ip and client_ip != device.ip:
                device.ip = client_ip

        # 更新设备名称
        if payload.device_name and payload.device_name not in (device.sn, "未知设备", "") and payload.device_name != device.name:
            device.name = payload.device_name


        # 更新 NPU 使用率（盒子新版心跳：npu.loadPercent）
        npu_data = payload.npu or {}
        if isinstance(npu_data, dict):
            load_pct = npu_data.get("loadPercent")
            if load_pct is not None:
                try:
                    device.npu_usage = float(load_pct)
                except (ValueError, TypeError):
                    pass



        _commit_with_retry(db)
        device_id = device.id
    finally:
        db.close()

    # Dashboard 推送（包含摄像头状态变更）
    threading.Thread(target=_push_dashboard_async, daemon=True).start()

    return {"ok": True, "server_time": datetime.now().strftime("%Y-%m-%d %H:%M:%S")}



# ==========================================
# 4. 盒子摄像头状态变化上报（盒子外发 → 平台）
#    event=camera-list-changed  整体替换摄像头配置
#    event=camera-status-changed 单路状态更新
# ==========================================
@router.post("/api/edge/camera-status")
async def receive_box_camera_status(
    request: Request,
):
    """
    接收盒子推送的摄像头状态变化
    """
    import json as _json
    try:
        raw_body = await request.body()
    except Exception:
        raise HTTPException(status_code=400, detail="请求中断")


    if not raw_body:
        raise HTTPException(status_code=400, detail="摄像头状态 body 为空")
    try:
        payload = CameraStatusRequest.model_validate_json(raw_body)
    except Exception:
        raise HTTPException(status_code=400, detail="摄像头状态数据格式错误")

    device_code = payload.device_code or ""
    if not device_code:
        raise HTTPException(status_code=400, detail="deviceCode 不能为空")

    db = SessionLocal()
    try:
        # 1. 获取设备（device_code 即 SN）
        device = _get_or_create_device(device_code, "", payload.verification_code, request, db)
        if not device:
            raise HTTPException(status_code=404, detail="设备不存在")

        # 2. 校验码验证
        _verify_box_identity(device, payload.verification_code)

        # 3. 更新设备在线状态
        device.status = "在线"
        device.last_heartbeat = datetime.now()

        cameras_data = payload.cameras or []

        if payload.event == "camera-list-changed":
            # 场景A：整体替换摄像头配置
            reported_keys = set()
            for cam_data in cameras_data:
                channel_key = cam_data.get("channelKey", "")
                if not channel_key:
                    continue
                reported_keys.add(channel_key)

                existing = active_cameras(db).filter(
                    Camera.device_id == device.id,
                    Camera.channel_key == channel_key,
                ).first()
                if existing:
                    # 更新已有摄像头
                    new_status = "在线" if cam_data.get("status", 1) == 1 else "离线"
                    if existing.status != new_status:
                        existing.status = new_status
                    channel_name = cam_data.get("channelName", "")
                    if channel_name and channel_name != existing.name:
                        existing.name = channel_name
                else:
                    # 创建新摄像头
                    db.add(Camera(
                        name=cam_data.get("channelName", "") or channel_key,
                        channel_key=channel_key,
                        device_id=device.id,
                        stream_url="",
                        status="在线" if cam_data.get("status", 1) == 1 else "离线",
                        has_alert=False,
                    ))

            # 没在列表里的通道 → 盒子已移除配置，软删除
            if reported_keys:
                db.query(Camera).filter(
                    Camera.device_id == device.id,
                    Camera.is_deleted == False,
                    Camera.channel_key.not_in(reported_keys),
                ).update({"is_deleted": True}, synchronize_session=False)

        elif payload.event == "camera-status-changed":
            # 场景B：单路状态更新
            for cam_data in cameras_data:
                channel_key = cam_data.get("channelKey", "")
                if not channel_key:
                    continue
                existing = active_cameras(db).filter(
                    Camera.device_id == device.id,
                    Camera.channel_key == channel_key,
                ).first()
                if existing:
                    new_status = "在线" if cam_data.get("status", 1) == 1 else "离线"
                    existing.status = new_status
        else:
            logger.warning("未知摄像头状态事件: %s", payload.event)

        _commit_with_retry(db)
        device_id = device.id
    finally:
        db.close()

    # Dashboard 推送
    threading.Thread(target=_push_dashboard_async, daemon=True).start()

    return {"ok": True, "message": "摄像头状态已更新"}