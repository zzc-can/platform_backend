"""
总览面板接口
GET /api/dashboard/stats  — 获取总览统计数据
"""
from datetime import date, timedelta, datetime

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session
from sqlalchemy import func

from database import get_db
from models.device import Device
from models.camera import Camera
from models.alert import Alert
from models.user import User
from auth import get_current_user, get_user_visible_camera_ids, get_user_visible_device_ids
from queries import active_devices, active_cameras, active_alerts
from schemas.schemas import DashboardStatsResponse, OverviewStats, OverviewDayStats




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


def _get_type_cn(alert_type: str, alert_message: str = "", db=None) -> str:
    """
    从告警中提取中文类型名称
    优先 message 中解析 → 硬编码 map → 数据库 violation_type_dict 表
    """
    if alert_message and " - " in alert_message:
        parts = alert_message.rsplit(" - ", 1)
        if len(parts) == 2 and parts[1]:
            extracted = parts[1]
            if extracted != alert_type:
                return extracted
    cn = VIOLATION_TYPE_MAP.get(alert_type, "")
    if cn:
        return cn
    if db is not None:
        from models.violation_type import ViolationType
        row = db.query(ViolationType).filter(ViolationType.code == alert_type).first()
        if row:
            return row.name
    return alert_type


# ... 上面的 VIOLATION_TYPE_MAP 字典 ...

# 等级翻译字典（数据库存的是字符串 "1"/"2"/"3"）
ALERT_LEVEL_MAP = {
    "1": "一级",
    "2": "二级",
    "3": "三级"
}


router = APIRouter(prefix="/api/dashboard", tags=["总览面板"])


def compute_dashboard_stats(db: Session) -> DashboardStatsResponse:
    """
    计算总览统计数据（全量，不过滤用户权限）
    供 HTTP 接口和 WebSocket 推送共同调用
    """
    total_boxes = db.query(func.count(Device.id)).filter(Device.is_deleted == False).scalar() or 0

    online_cameras = db.query(func.count(Camera.id)).filter(
        Camera.is_deleted == False,
        Camera.status == "在线"
    ).scalar() or 0

    offline_cameras = db.query(func.count(Camera.id)).filter(
        Camera.is_deleted == False,
        Camera.status == "离线"
    ).scalar() or 0

    today = date.today()
    today_start = datetime(today.year, today.month, today.day)
    tomorrow_start = today_start + timedelta(days=1)
    today_alerts = db.query(func.count(Alert.id)).filter(
        Alert.is_deleted == False,
        Alert.alert_time >= today_start,
        Alert.alert_time < tomorrow_start,
    ).scalar() or 0

    yesterday = today - timedelta(days=1)
    yesterday_start = datetime(yesterday.year, yesterday.month, yesterday.day)
    yesterday_total_boxes = db.query(func.count(Device.id)).filter(
        Device.is_deleted == False,
        Device.created_at < today_start,
    ).scalar() or 0

    yesterday_alerts = db.query(func.count(Alert.id)).filter(
        Alert.is_deleted == False,
        Alert.alert_time >= yesterday_start,
        Alert.alert_time < today_start,
    ).scalar() or 0

    boxes = active_devices(db).all()
    device_metrics = [
        {"id": b.id, "deviceName": b.name, "npu": b.npu_usage}
        for b in boxes
    ]

    latest = (
        active_alerts(db)
        .order_by(Alert.alert_time.desc())
        .limit(20)
        .all()
    )



    latest_alerts = []
    for a in latest:
        dev = active_devices(db).filter(Device.id == a.device_id).first()
        channel_key = ""
        channel_name = ""
        if a.camera_id:
            cam = db.query(Camera).filter(Camera.id == a.camera_id).first()
            if cam:
                channel_key = cam.channel_key
                channel_name = cam.name
        latest_alerts.append({
            "id": a.id,
            "level": ALERT_LEVEL_MAP.get(a.level, a.level),
            "type": _get_type_cn(a.type, a.message, db),
            "deviceName": dev.name if dev else "未知设备",
            "deviceId": a.device_id,
            "cameraId": a.camera_id,
            "channelId": channel_key,
            "channelName": channel_name,
            "time": a.alert_time.strftime("%Y-%m-%d %H:%M:%S") if a.alert_time else "",
            "status": a.status,
            "markImageUrl": a.marked_image_url or "",
            "originalImageUrl": a.original_image_url or "",
            "videoUrl": a.video_url or "",
        })

    return DashboardStatsResponse(
        overview=OverviewStats(
            today=OverviewDayStats(
                total_boxes=total_boxes,
                online_cameras=online_cameras,
                offline_cameras=offline_cameras,
                alerts=today_alerts,
            ),
            yesterday=OverviewDayStats(
                total_boxes=yesterday_total_boxes,
                online_cameras=online_cameras,
                offline_cameras=offline_cameras,
                alerts=yesterday_alerts,
            ),
        ),
        device_metrics=device_metrics,
        latest_alerts=latest_alerts,
    )


@router.get("/stats", response_model=DashboardStatsResponse)
def get_dashboard_stats(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """
    获取总览面板的统计数据
    非超管用户只看自己可见范围内的数据
    """
    stats = compute_dashboard_stats(db)

    visible_camera_ids = get_user_visible_camera_ids(current_user, db)
    visible_device_ids = get_user_visible_device_ids(current_user, db)

    if visible_device_ids is not None:
        stats.overview.today.total_boxes = len(visible_device_ids)
        stats.overview.yesterday.total_boxes = len(visible_device_ids)
        stats.device_metrics = [
            m for m in stats.device_metrics
            if m["id"] in visible_device_ids
        ]

    if visible_camera_ids is not None:
        online = db.query(func.count(Camera.id)).filter(
            Camera.is_deleted == False,
            Camera.status == "在线",
            Camera.id.in_(visible_camera_ids),
        ).scalar() or 0
        offline = db.query(func.count(Camera.id)).filter(
            Camera.is_deleted == False,
            Camera.status == "离线",
            Camera.id.in_(visible_camera_ids),
        ).scalar() or 0
        stats.overview.today.online_cameras = online
        stats.overview.today.offline_cameras = offline

        today = date.today()
        today_start = datetime(today.year, today.month, today.day)
        tomorrow_start = today_start + timedelta(days=1)
        today_alerts = db.query(func.count(Alert.id)).filter(
            Alert.is_deleted == False,
            Alert.alert_time >= today_start,
            Alert.alert_time < tomorrow_start,
            Alert.camera_id.in_(visible_camera_ids) | Alert.camera_id.is_(None),
        ).scalar() or 0
        stats.overview.today.alerts = today_alerts

        # 修复：yesterday 统计数据同样按用户权限过滤
        yesterday = today - timedelta(days=1)
        yesterday_start = datetime(yesterday.year, yesterday.month, yesterday.day)
        yesterday_online = db.query(func.count(Camera.id)).filter(
            Camera.is_deleted == False,
            Camera.status == "在线",
            Camera.id.in_(visible_camera_ids),
        ).scalar() or 0
        yesterday_offline = db.query(func.count(Camera.id)).filter(
            Camera.is_deleted == False,
            Camera.status == "离线",
            Camera.id.in_(visible_camera_ids),
        ).scalar() or 0
        stats.overview.yesterday.online_cameras = yesterday_online
        stats.overview.yesterday.offline_cameras = yesterday_offline

        yesterday_alerts_filtered = db.query(func.count(Alert.id)).filter(
            Alert.is_deleted == False,
            Alert.alert_time >= yesterday_start,
            Alert.alert_time < today_start,
            Alert.camera_id.in_(visible_camera_ids) | Alert.camera_id.is_(None),
        ).scalar() or 0
        stats.overview.yesterday.alerts = yesterday_alerts_filtered

        # 过滤最新告警
        stats.latest_alerts = [
            {k: v for k, v in a.items() if k != "cameraId"}
            for a in stats.latest_alerts
            if a.get("cameraId") is None or a.get("cameraId") in visible_camera_ids
        ][:5]
    else:
        # 超管：去掉内部字段 cameraId
        stats.latest_alerts = [
            {k: v for k, v in a.items() if k != "cameraId"}
            for a in stats.latest_alerts
        ]

    return stats
