"""
AI检测驾驶舱接口
GET /api/cockpit/home-summary  — 驾驶舱首页聚合数据（对应盒子 build_home_summary）
"""
from datetime import date, timedelta, datetime
import time
from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session
from sqlalchemy import func, desc

from database import get_db
from queries import active_devices, active_cameras, active_alerts
from models.device import Device
from models.camera import Camera
from models.alert import Alert
from models.staff import Staff
from models.display_config import DisplayConfig
from models.home_header_name import HomeHeaderName
from models.company_profile import CompanyProfile
from models.user import User
from auth import get_current_user

router = APIRouter(prefix="/api/cockpit", tags=["AI检测驾驶舱"])


def get_today_violation_counts(db: Session):
    """
    今日各违规类型告警统计
    数据结构对齐盒子端 get_today_violation_counts()，
    供 WebSocket 推送和 HTTP 接口共用
    """
    from routers.alerts import VIOLATION_TYPE_MAP

    today = date.today()
    today_start = datetime(today.year, today.month, today.day)
    rows = (
        active_alerts(db)
        .with_entities(Alert.type, func.count(Alert.id).label("cnt"))
        .filter(Alert.alert_time >= today_start)
        .group_by(Alert.type)
        .all()
    )

    def _cn(label):
        return VIOLATION_TYPE_MAP.get(label, label)

    total = sum(r.cnt for r in rows)
    items = [
        {"violation_type": r.type, "violation_typecn": _cn(r.type), "count": r.cnt}
        for r in rows if r.type
    ]
    return {"total": total, "items": items}


@router.get("/home-summary")
def get_home_summary(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """驾驶舱首页聚合数据（对应盒子 build_home_summary）"""

    # --- 1. 展示配置 ---
    dc = db.query(DisplayConfig).filter(DisplayConfig.id == 1).first()
    headers = db.query(HomeHeaderName).order_by(desc(HomeHeaderName.is_home_selected), desc(HomeHeaderName.id)).all()
    selected = next((h for h in headers if h.is_home_selected), None)
    cp_row = db.query(CompanyProfile).order_by(desc(CompanyProfile.id)).first()

    cp = None
    if cp_row:
        cp = {
            "id": cp_row.id,
            "companyName": cp_row.company_name,
            "socialCreditCode": cp_row.social_credit_code,
            "licenseNo": cp_row.license_no,
            "licenseValidFrom": cp_row.license_valid_from,
            "licenseValidTo": cp_row.license_valid_to,
            "licenseCategory": cp_row.license_category,
            "companyDescription": cp_row.company_description,
            "companyPhoto": cp_row.company_photo or "",
            "companyPhotoUrl": f"/api/uploads/{cp_row.company_photo}?t={int(time.time())}" if cp_row.company_photo else "",
        }

    display_config = {
        "homeTitle": selected.header_name if selected else (dc.home_title if dc else "AI智能监控平台"),
        "pagePreviewLayout": dc.page_preview_layout if dc else 1,
        "marqueeText": dc.marquee_text if dc else "",
        "selectedHeaderId": selected.id if selected else None,
        "headerNames": [
            {
                "id": h.id,
                "headerName": h.header_name,
                "isHomeSelected": h.is_home_selected,
                "createdAt": h.created_at.strftime("%Y-%m-%d %H:%M:%S") if h.created_at else "",
            }
            for h in headers
        ],
        "companyProfile": cp,
        "companyProfiles": [cp] if cp else [],
        "selectedCompanyProfileId": cp["id"] if cp else None,
        "companyProfileCount": 1 if cp else 0,
        "orgName": cp["companyName"] if cp else "",
        "orgDescription": cp["companyDescription"] if cp else "",
        "updatedAt": dc.updated_at.strftime("%Y-%m-%d %H:%M:%S") if dc else "",
    }

    # --- 2. 设备与摄像头（树形结构：盒子 → 摄像头） ---
    devices = active_devices(db).order_by(Device.id).all()
    all_cameras = active_cameras(db).all()
    # 按 device_id 分组
    camera_map = {}  # device_id → [camera, ...]
    for c in all_cameras:
        camera_map.setdefault(c.device_id, []).append(c)

    device_list = []
    for d in devices:
        cams = camera_map.get(d.id, [])
        device_list.append({
            "id": d.id,
            "name": d.name,
            "sn": d.sn,
            "ip": d.ip,
            "status": d.status,
            "npuUsage": d.npu_usage,
            "memory": d.memory,
            "firmwareVersion": d.firmware_version or "",
            "lastHeartbeat": d.last_heartbeat.strftime("%Y-%m-%d %H:%M:%S") if d.last_heartbeat else "",
            "cameras": [
                {
                    "id": c.id,
                    "name": c.name,
                    "channelKey": c.channel_key or "",
                    "status": c.status,
                    "hasAlert": c.has_alert if c.has_alert is not None else False,
                }
                for c in cams
            ],
        })

    # --- 3. 最新告警（替代盒子的 latest_captures） ---
    today = date.today()
    today_start = datetime(today.year, today.month, today.day)
    latest_alerts = (
        active_alerts(db)

        .order_by(desc(Alert.alert_time))
        .limit(10)
        .all()
    )

    latest_alert_list = []
    for a in latest_alerts:
        dev = active_devices(db).filter(Device.id == a.device_id).first()
        cam = db.query(Camera).filter(Camera.id == a.camera_id).first() if a.camera_id else None

        # 类型中文名：硬编码 → 查库
        from routers.alerts import VIOLATION_TYPE_MAP
        from models.violation_type import ViolationType
        _cn = VIOLATION_TYPE_MAP.get(a.type, "")
        if not _cn:
            _vt = db.query(ViolationType).filter(ViolationType.code == a.type).first()
            _cn = _vt.name if _vt else a.type

        latest_alert_list.append({
            "capture_id": a.id,
            "event_id": str(a.id),
            "camera_no": a.camera_id or 0,
            "channel_key": cam.channel_key if cam else "",
            "channel_name": cam.name if cam else "",
            "captured_at": a.alert_time.strftime("%Y-%m-%d %H:%M:%S") if a.alert_time else "",
            "violation_type": a.type,
            "violation_typecn": _cn,
            "violation_types": [a.type],
            "violation_typescn": [{"type": a.type, "typecn": _cn}],
            "level": a.level,
            "filename": a.marked_image_url.rsplit("/", 1)[-1] if a.marked_image_url else "",
            "capture_image_url": a.marked_image_url or "",
            "annotated_image_url": a.marked_image_url or "",
            "original_image_url": a.original_image_url or "",
            "capture_video_url": a.video_url or "",
            "device_name": dev.name if dev else "",
            "device_ip": dev.ip if dev else "",
        })


    # --- 4. 全部历史各类型告警统计（替代盒子的 today_violation_counts） ---
    rows = (
        active_alerts(db)
        .with_entities(Alert.type, func.count(Alert.id).label("cnt"))
        .filter(Alert.alert_time >= today_start)
        .group_by(Alert.type)
        .all()
    )
    counts = {row.type: row.cnt for row in rows}

    from routers.alerts import VIOLATION_TYPE_MAP
    from models.violation_type import ViolationType

    # 把数据库里的类型也读出来做兜底
    all_types = {t.code: t.name for t in db.query(ViolationType).all()}

    def _type_cn(label):
        return VIOLATION_TYPE_MAP.get(label) or all_types.get(label, label)

    violation_rows = sorted(rows, key=lambda r: r.cnt, reverse=True)
    violation_counts = [
        {"violationType": r.type, "violationTypecn": _type_cn(r.type), "count": r.cnt}
        for r in violation_rows
    ]


    channel_data = (
        active_alerts(db)
        .with_entities(
            Camera.name.label("channel_name"),
            Device.name.label("device_name"),
            Device.ip.label("device_ip"),
            func.count(Alert.id).label("cnt"),
        )
        .join(Camera, Alert.camera_id == Camera.id)
        .join(Device, Alert.device_id == Device.id)
        .group_by(Alert.camera_id, Alert.device_id, Camera.name, Device.name, Device.ip)
        .order_by(desc(func.count(Alert.id)))
        .all()
    )
    channel_counts = [
        {"channelName": r.channel_name, "deviceName": r.device_name or "", "deviceIp": r.device_ip or "", "count": r.cnt}
        for r in channel_data
    ]
    # --- 5. 从业人员 ---
    staff_rows = db.query(Staff).order_by(desc(Staff.id)).all()
    staff_list = [
        {
            "id": s.id,
            "name": s.name,
            "gender": s.gender or "",
            "idCardNo": s.id_card_no or "",
            "certificateNo": s.worker_no or "",
            "status": 1 if s.status == "正常" else 0,
            "certificatePhotoUrl": f"/api/uploads/{s.certificate_photo}?t={int(time.time())}" if s.certificate_photo else "",
            "facePhotoUrl": f"/api/uploads/{s.face_photo}?t={int(time.time())}" if s.face_photo else "",
        }
        for s in staff_rows
    ]

    # --- 6. 在线/离线统计 ---
    online_count = db.query(func.count(Camera.id)).filter(
        Camera.is_deleted == False, Camera.status == "在线"
    ).scalar() or 0
    offline_count = db.query(func.count(Camera.id)).filter(
        Camera.is_deleted == False, Camera.status == "离线"
    ).scalar() or 0

    return {
        "ok": True,
        "item": {
            "displayConfig": display_config,
            "headerNames": display_config["headerNames"],
            "companyProfile": cp,
            "companyProfiles": [cp] if cp else [],
            "devices": device_list,
            "latestAlerts": latest_alert_list,
            "staff": staff_list,
            "counts": counts,
            "violationCounts": violation_counts,
            "channelCounts": channel_counts,
            "onlineCameras": online_count,
            "offlineCameras": offline_count,
        },
    }
