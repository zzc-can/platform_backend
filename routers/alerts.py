"""
告警管理接口
GET  /api/alerts                — 告警列表（支持筛选、分页）
GET  /api/alerts/export         — 导出告警为 CSV 文件
GET  /api/alerts/{id}           — 告警详情
PUT  /api/alerts/{id}/process   — 处理告警（标记为已处理）
"""
import csv
import io
from datetime import datetime, timedelta, date
from urllib.parse import quote

from fastapi import APIRouter, Depends, Query, HTTPException, Request
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session
from sqlalchemy import desc, or_

from database import get_db
from queries import active_devices, active_cameras, active_alerts
from models.alert import Alert
from models.device import Device
from models.camera import Camera
from models.user import User
from models.violation_type import ViolationType
from auth import get_current_user, get_user_visible_camera_ids, require_permission
from schemas.schemas import AlertResponse, AlertProcessRequest, AlertBatchDeleteRequest
from urllib.parse import urljoin, quote
from config import SERVER_PORT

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
            # 拆出来的如果跟 type 一样，说明是英文兜底值，别急着返回，试试查库
            if extracted != alert_type:
                return extracted
    cn = VIOLATION_TYPE_MAP.get(alert_type, "")
    if cn:
        return cn
    if db is not None:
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


router = APIRouter(prefix="/api/alerts", tags=["告警管理"])


@router.get("/types")
def list_alert_types(
    search: str = Query(default="", max_length=500, description="模糊搜索关键字"),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """
    获取违规类型列表（从 violation_type_dict 表中读取）
    支持模糊搜索中文名或英文键
    前端用来渲染筛选下拉框
    """
    query = db.query(ViolationType).order_by(ViolationType.name)
    if search:
        keyword = f"%{search}%"
        query = query.filter(
            ViolationType.name.like(keyword) | ViolationType.code.like(keyword)
        )
    types = query.all()
    return {t.code: t.name for t in types}


@router.get("")
def list_alerts(
    page: int = Query(default=1, ge=1, alias="page", description="页码"),
    page_size: int = Query(default=10, ge=1, le=100, alias="pageSize", description="每页条数"),
    level: str = Query(default="", alias="level", description="告警等级筛选"),
    type: str = Query(default="", alias="type", description="告警类型筛选，多选用逗号分隔", example="smoking,fireDetection"),
    status: str = Query(default="", description="处理状态筛选：pending/processed"),
    device_ids: str = Query(default="", alias="deviceIds", description="盒子ID筛选，多选用逗号分隔"),
    device_search: str = Query(default="", alias="deviceSearch", description="盒子名称/ID模糊搜索（同一筛选框）"),
    camera_ids: str = Query(default="", alias="cameraIds", description="摄像头ID筛选，多选用逗号分隔"),
    start_date: str = Query(default="", alias="startDate", description="开始日期 YYYY-MM-DD"),
    end_date: str = Query(default="", alias="endDate", description="结束日期 YYYY-MM-DD"),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """
    获取告警列表（分页 + 多条件筛选）
    前端用这个接口展示告警卡片列表
    """
    query = active_alerts(db)

    # 数据权限过滤：非超管只看自己可见摄像头的告警
    visible_camera_ids = get_user_visible_camera_ids(current_user, db)
    if visible_camera_ids is not None:
        if not visible_camera_ids:
            # 没有可见摄像头 → 返回空
            return {"total": 0, "page": page, "pageSize": page_size, "items": []}
        query = query.filter(
            Alert.camera_id.in_(visible_camera_ids) | Alert.camera_id.is_(None)
        )

    # 筛选条件
    if level:
        # 前端传中文（"三级"）→ 翻译回数据库存的值（"3"）
        db_level = {v: k for k, v in ALERT_LEVEL_MAP.items()}.get(level, level)
        query = query.filter(Alert.level == db_level)
    if type:
        type_list = [t.strip() for t in type.split(",") if t.strip()]
        if type_list:
            # 中文名 → code 反查（如 "抽烟（新）" → "smoke-new"），走索引精确匹配
            _reverse_map = {v: k for k, v in VIOLATION_TYPE_MAP.items()}
            code_list = [_reverse_map.get(t, t) for t in type_list]
            conditions = [
                (Alert.type == c) | (Alert.message.like(f"%{t}%"))
                for c, t in zip(code_list, type_list)
            ]
            query = query.filter(or_(*conditions))
    if device_ids:
        did_list = [int(x.strip()) for x in device_ids.split(",") if x.strip().isdigit()]
        if did_list:
            query = query.filter(Alert.device_id.in_(did_list))
    if device_search:
        if device_search.strip().isdigit():
            query = query.filter(Alert.device_id == int(device_search.strip()))
        else:
            matching_devices = active_devices(db).filter(
                Device.name.like(f"%{device_search.strip()}%")
            ).all()
            did_list = [d.id for d in matching_devices]
            if did_list:
                query = query.filter(Alert.device_id.in_(did_list))
            else:
                return {"total": 0, "page": page, "pageSize": page_size, "items": []}
    if camera_ids:
        cid_list = [int(x.strip()) for x in camera_ids.split(",") if x.strip().isdigit()]
        if cid_list:
            query = query.filter(Alert.camera_id.in_(cid_list))
    if status:
        query = query.filter(Alert.status == status)
    if start_date:
        query = query.filter(Alert.alert_time >= datetime.strptime(start_date[:10], "%Y-%m-%d"))
    if end_date:
        end_dt = datetime.strptime(end_date[:10], "%Y-%m-%d") + timedelta(days=1)

        # 注意：这里建议用 < (小于)，配合加一天后的时间
        query = query.filter(Alert.alert_time < end_dt)

    # 总数
    total = query.count()

    # 分页
    alerts = (
        query.order_by(desc(Alert.alert_time))
        .offset((page - 1) * page_size)
        .limit(page_size)
        .all()
    )

    # 组装返回数据（附带设备名称和通道名称）
    items = []
    for a in alerts:
        device = active_devices(db).filter(Device.id == a.device_id).first()
        channel_key = ""
        channel_name = ""
        if a.camera_id:
            cam = db.query(Camera).filter(Camera.id == a.camera_id).first()
            if cam:
                channel_key = cam.channel_key
                channel_name = cam.name
        items.append({
            "id": a.id,
            "level": ALERT_LEVEL_MAP.get(a.level, a.level),

            # 2. 类型翻译：利用你之前定义的字典，把英文代码转成中文
            # 注意：这里假设你的字典变量名是 VIOLATION_TYPE_MAP
            "type": _get_type_cn(a.type, a.message, db),
            "message": a.message or _get_type_cn(a.type, a.message, db),
            "deviceName": device.name if device else "未知设备",
            "deviceId": a.device_id,
            "channelId": channel_key,
            "channelName": channel_name,
            "time": a.alert_time.strftime("%Y-%m-%d %H:%M:%S") if a.alert_time else "",
            "date": a.alert_time.strftime("%Y-%m-%d") if a.alert_time else "",
            "confidence": float(a.confidence) if a.confidence else None,
            "status": a.status,
            "markImageUrl": a.marked_image_url or "",
            "originalImageUrl": a.original_image_url or "",
            "videoUrl": a.video_url or "",
        })

    return {
        "total": total,
        "page": page,
        "pageSize": page_size,
        "items": items,
    }





@router.get("/export")
def export_alerts(
    level: str = Query(default="", description="告警等级筛选"),
    type: str = Query(default="", alias="type", description="告警类型筛选，多选用逗号分隔", example="smoking,fireDetection"),
    status: str = Query(default="", description="处理状态筛选：pending/processed/ignored"),
    device_ids: str = Query(default="", alias="deviceIds", description="盒子ID筛选，多选用逗号分隔"),
    device_search: str = Query(default="", alias="deviceSearch", description="盒子名称/ID模糊搜索（同一筛选框）"),
    camera_ids: str = Query(default="", alias="cameraIds", description="摄像头ID筛选，多选用逗号分隔"),
    start_date: str = Query(default="", alias="startDate", description="开始日期 YYYY-MM-DD"),
    end_date: str = Query(default="", alias="endDate", description="结束日期 YYYY-MM-DD"),
    current_user: User = Depends(require_permission("alert:exportAlert")),
    db: Session = Depends(get_db),
    request: Request = None
):
    """
    导出告警为 CSV 文件
    1. 修复了 pretends 未定义报错
    2. 优化了 URL 拼接逻辑
    3. 强制 Excel 正确显示链接（防止 %2F 转码）
    """

    # --- 1. 基础查询与 JOIN ---
    query = (
        active_alerts(db)
        .with_entities(
            Alert.alert_time,
            Alert.level,
            Alert.type,
            Alert.message,
            Device.name.label("device_name"),
            Camera.name.label("camera_name"),

            Alert.status,
            Alert.processed_at,
            User.username.label("handler_name"),
        )
        .outerjoin(Device, Alert.device_id == Device.id)
        .outerjoin(Camera, Alert.camera_id == Camera.id)
        .outerjoin(User, Alert.processed_by == User.id)
    )

    # --- 2. 数据权限控制 ---
    visible_camera_ids = get_user_visible_camera_ids(current_user, db)

    if visible_camera_ids is not None:
        if not visible_camera_ids:
            # 【修复】这里之前写了 pretends 导致报错
            # 改为过滤一个不存在的 ID，确保返回空结果且不报错
            query = query.filter(Alert.id == -1)
        else:
            query = query.filter(
                Alert.camera_id.in_(visible_camera_ids) | Alert.camera_id.is_(None)
            )

    # --- 3. 筛选条件 ---
    if level:
        query = query.filter(Alert.level == level)
    if type:
        type_list = [t.strip() for t in type.split(",") if t.strip()]
        if type_list:
            # 中文名 → code 反查（如 "抽烟（新）" → "smoke-new"），走索引精确匹配
            _reverse_map = {v: k for k, v in VIOLATION_TYPE_MAP.items()}
            code_list = [_reverse_map.get(t, t) for t in type_list]
            conditions = [
                (Alert.type == c) | (Alert.message.like(f"%{t}%"))
                for c, t in zip(code_list, type_list)
            ]
            query = query.filter(or_(*conditions))
    if device_ids:
        did_list = [int(x.strip()) for x in device_ids.split(",") if x.strip().isdigit()]
        if did_list:
            query = query.filter(Alert.device_id.in_(did_list))
    if device_search:
        if device_search.strip().isdigit():
            query = query.filter(Alert.device_id == int(device_search.strip()))
        else:
            matching_devices = active_devices(db).filter(
                Device.name.like(f"%{device_search.strip()}%")
            ).all()
            did_list = [d.id for d in matching_devices]
            if did_list:
                query = query.filter(Alert.device_id.in_(did_list))
            else:
                return {"total": 0, "page": page, "pageSize": page_size, "items": []}
    if camera_ids:
        cid_list = [int(x.strip()) for x in camera_ids.split(",") if x.strip().isdigit()]
        if cid_list:
            query = query.filter(Alert.camera_id.in_(cid_list))
    if status:
        query = query.filter(Alert.status == status)
    if start_date:
        try:
            query = query.filter(Alert.alert_time >= datetime.strptime(start_date[:10], "%Y-%m-%d"))
        except ValueError:
            pass
    if end_date:
        try:
            end_dt = datetime.strptime(end_date[:10], "%Y-%m-%d") + timedelta(days=1)
            query = query.filter(Alert.alert_time < end_dt)
        except ValueError:
            pass

    # 排序并获取数据
    query = query.order_by(desc(Alert.alert_time))
    results = query.all()

    # --- 4. 映射表 ---
    LEVEL_MAP = {"1": "一级", "2": "二级", "3": "三级"}
    STATUS_MAP = {"pending": "待处理", "processed": "已处理", "ignored": "已忽略"}


    # --- 6. CSV 表头 ---
    headers = [
        "告警时间", "告警等级", "告警类型",
        "所属设备", "通道名称",
        "处理状态", "处理时间", "处理人",
    ]

    # --- 7. 流式生成 CSV ---
    def row_generator():
        output = io.StringIO()
        # 【关键】quoting=csv.QUOTE_ALL 会给所有字段加双引号，防止 Excel 自动转义 URL
        writer = csv.writer(output, quoting=csv.QUOTE_ALL)

        # 写入表头
        writer.writerow(headers)
        yield output.getvalue()

        for row in results:
            output.truncate(0)
            output.seek(0)


            # 组装行数据
            writer.writerow([
                row.alert_time.strftime("%Y-%m-%d %H:%M:%S") if row.alert_time else "",
                LEVEL_MAP.get(row.level, row.level),
                _get_type_cn(row.type, getattr(row, 'message', ''), db),
                row.device_name or "未知设备",
                row.camera_name or "",
                STATUS_MAP.get(row.status, row.status),
                row.processed_at.strftime("%Y-%m-%d %H:%M:%S") if row.processed_at else "",
                row.handler_name or "",
            ])
            yield output.getvalue()

    # --- 8. 返回响应 ---
    # Content-Disposition 文件名编码（RFC 5987 + 兼容降级）：
    #   filename*=UTF-8''xxx  → 现代浏览器标准方式（HTML5 download）
    #   同时提供 filename=xxx   → 老旧浏览器/下载工具降级
    #   safe='' 确保所有特殊字符都被编码
    filename = f"告警记录_{date.today().strftime('%Y-%m-%d')}.csv"
    encoded_filename = quote(filename, safe='')
    return StreamingResponse(
        row_generator(),
        media_type="text/csv; charset=utf-8-sig",  # utf-8-sig 防止 Excel 中文乱码
        headers={
            "Content-Disposition": (
                f"attachment; "
                f"filename=\"{encoded_filename}\"; "
                f"filename*=UTF-8''{encoded_filename}"
            ),
        },
    )








@router.get("/{alert_id}")
def get_alert_detail(
    alert_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """
    获取单条告警详情
    """
    alert = active_alerts(db).filter(Alert.id == alert_id).first()
    if not alert:
        raise HTTPException(status_code=404, detail="告警不存在")

    device = active_devices(db).filter(Device.id == alert.device_id).first()
    channel_key = ""
    channel_name = ""
    if alert.camera_id:
        cam =  db.query(Camera).filter(Camera.id == alert.camera_id).first()
        if cam:
            channel_key = cam.channel_key
            channel_name = cam.name
    return {
        "id": alert.id,
        "level": ALERT_LEVEL_MAP.get(alert.level, alert.level),
        "type": _get_type_cn(alert.type, alert.message, db),
        "message": alert.message,
        "markImage": alert.marked_image_url,
        "originalImageUrl":alert.original_image_url,
        "videoUrl": alert.video_url or "",
        "confidence": float(alert.confidence) if alert.confidence else None,
        "deviceId": alert.device_id,
        "deviceName": device.name if device else "未知设备",
        "channelId": channel_key,
        "channelName": channel_name,
        "status": alert.status,
        "time": alert.alert_time.strftime("%Y-%m-%d %H:%M:%S") if alert.alert_time else "",
        "processedAt": alert.processed_at.strftime("%Y-%m-%d %H:%M:%S") if alert.processed_at else None,
    }


@router.put("/{alert_id}/process")
def process_alert(
    alert_id: int,
    req: AlertProcessRequest = None,
    current_user: User = Depends(require_permission("alert:processAlert")),
    db: Session = Depends(get_db),
):
    """
    处理告警 — 将告警标记为"已处理"
    前端点击"已处理"按钮时调用这个接口
    """
    alert = active_alerts(db).filter(Alert.id == alert_id).first()
    if not alert:
        raise HTTPException(status_code=404, detail="告警不存在")

    if alert.status == "processed":
        raise HTTPException(status_code=400, detail="该告警已经被处理过了")

    alert.status = "processed"
    alert.processed_at = datetime.now()
    alert.processed_by = current_user.id

    db.commit()
    return {"message": "告警已处理"}


@router.put("/{alert_id}/ignore")
def ignore_alert(
    alert_id: int,
    current_user: User = Depends(require_permission("alert:processAlert")),
    db: Session = Depends(get_db),
):
    """
    忽略告警 — 将告警标记为"已忽略"
    前端点击"忽略"按钮时调用这个接口
    """
    alert = active_alerts(db).filter(Alert.id == alert_id).first()
    if not alert:
        raise HTTPException(status_code=404, detail="告警不存在")

    if alert.status == "ignored":
        raise HTTPException(status_code=400, detail="该告警已经被忽略过了")

    alert.status = "ignored"
    alert.processed_at = datetime.now()
    alert.processed_by = current_user.id

    db.commit()
    return {"message": "告警已忽略"}


@router.post("/delete")
def delete_alerts(
    body: AlertBatchDeleteRequest,
    current_user: User = Depends(require_permission("alert:deleteAlert")),
    db: Session = Depends(get_db),
):
    """
    批量删除告警（删1个或多个都用这一个接口）
    请求体: {"ids": [1, 2, 3]}
    """
    ids = [int(x) for x in body.ids]
    deleted = db.query(Alert).filter(Alert.id.in_(ids)).delete(synchronize_session=False)
    db.commit()
    return {"ok": True, "deleted": deleted}

