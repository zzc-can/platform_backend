"""
AI边缘计算综合管理平台 — 后端入口
启动命令：python main.py
API文档自动生成：启动后访问 http://localhost:8000/docs
"""
import time
import socket
import threading
from datetime import datetime, timedelta
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from config import SERVER_HOST, SERVER_PORT
from database import init_db
from logger import setup_logging, get_logger

# ⚠️ 必须在 app 创建前初始化日志，否则 uvicorn 会沿用旧配置
setup_logging()
logger = get_logger(__name__)


# =============================================
# 应用启动时的初始化
# =============================================
@asynccontextmanager
async def lifespan(app: FastAPI):
    """程序启动时自动执行：创建数据库表 + 插入初始数据"""
    logger.info("=" * 60)
    logger.info("正在初始化数据库...")
    init_db()
    logger.info("数据库表创建完成")

    # 插入默认数据（角色、权限、管理员账号等）
    from database import SessionLocal
    db = SessionLocal()
    try:
        init_seed_data(db)
    finally:
        db.close()

        # 获取并显示主要访问地址
        hostname = socket.gethostname()
        try:
            addr_info = socket.getaddrinfo(hostname, None, socket.AF_INET)
            unique_ips = list(set([addr[4][0] for addr in addr_info]))

            # 过滤规则：排除回环地址和特殊用途地址
            exclude_prefixes = (
                '127.',  # 回环地址
                '169.254.',  # APIPA自动配置地址（链路本地）
            )

            lan_ips = [ip for ip in unique_ips
                       if not ip.startswith(exclude_prefixes)]

            # 智能排序：优先选择真实的物理网卡IP
            def ip_priority(ip):
                """给IP地址排序优先级，返回元组(优先级, IP字符串)"""
                # 优先级：1=最高, 99=最低

                # 排除已知的虚拟网卡段（降低优先级）
                virtual_prefixes = (
                    '192.168.137.',  # VMware/热点共享虚拟网卡
                    '192.168.56.',  # VirtualBox虚拟网卡
                    '172.17.', '172.18.', '172.19.', '172.20.',
                    '172.21.', '172.22.', '172.23.', '172.24.',
                    '172.25.', '172.26.', '172.27.', '172.28.',
                    '172.29.', '172.30.', '172.31.',  # Docker/WSL/Hyper-V
                )

                is_virtual = any(ip.startswith(prefix) for prefix in virtual_prefixes)

                if is_virtual:
                    return (99, ip)  # 虚拟网卡最低优先级

                # 真实局域网IP的优先级
                if ip.startswith('10.'):
                    return (1, ip)  # 企业网络（优先级最高）
                elif ip.startswith('192.168.'):
                    return (2, ip)  # 家庭/办公网络
                elif ip.startswith('172.'):
                    return (3, ip)  # 其他172.x段
                else:
                    return (4, ip)  # 其他情况

            # 按优先级排序，取第一个
            sorted_ips = sorted(lan_ips, key=ip_priority)

            if sorted_ips:
                main_ip = sorted_ips[0]
                # --- 【新增】把 IP 地址存入 app.state，供其他模块使用 ---
                app.state.MAIN_IP = main_ip
                # --- END ---
                logger.info(f"服务已启动:")
                logger.info(f" * 本地访问: http://localhost:{SERVER_PORT}")
                logger.info(f" * 局域网访问: http://{main_ip}:{SERVER_PORT}")
                logger.info(f" * API文档: http://localhost:{SERVER_PORT}/docs")
            else:
                logger.info(f"服务已启动: http://localhost:{SERVER_PORT}")
                logger.info(f" * API文档: http://localhost:{SERVER_PORT}/docs")
        except Exception as e:
            logger.warning(f"无法获取IP信息: {e}")
            logger.info(f"服务已启动: http://localhost:{SERVER_PORT}")
            logger.info(f" * API文档: http://localhost:{SERVER_PORT}/docs")
    # ... existing code ...

    logger.info("=" * 60)

    # 启动离线检测后台线程
    stop_scanner = threading.Event()
    scanner_thread = threading.Thread(
        target=_offline_scanner_loop,
        args=(stop_scanner,),
        daemon=True,
    )



    scanner_thread.start()
    logger.info("离线检测扫描器已启动（每分钟扫描一次，超时3分钟判离线）")
    # 启动历史图片补下载定时任务（每5分钟补一批）
    from routers.box_report import _start_backfill_scheduler
    _start_backfill_scheduler()
    logger.info("历史图片补下载定时任务已启动（每5分钟补一批）")
    yield

    # 停止离线检测线程
    stop_scanner.set()
    scanner_thread.join(timeout=5)
    logger.info("服务已关闭")


def _offline_scanner_loop(stop_event: threading.Event):
    """后台线程：每分钟扫描一次，last_heartbeat 超过 3 分钟的判为离线"""
    from database import SessionLocal
    from models.device import Device
    from models.camera import Camera

    SCAN_INTERVAL = 60       # 扫描间隔（秒）
    OFFLINE_TIMEOUT = 180    # 离线超时（秒），即 3 分钟

    while not stop_event.is_set():
        try:
            db = SessionLocal()
            try:
                cutoff = datetime.now() - timedelta(seconds=OFFLINE_TIMEOUT)
                # 扫描1：心跳超时的设备（含 last_heartbeat 为空的）
                offline_ids = [
                    row[0] for row in db.query(Device.id).filter(
                        Device.is_deleted == False,
                        Device.status == "在线",
                        (Device.last_heartbeat.is_(None)) | (Device.last_heartbeat < cutoff),
                    ).all()
                ]
                if offline_ids:
                    db.query(Device).filter(Device.id.in_(offline_ids)).update(
                        {"status": "离线"}, synchronize_session=False
                    )
                    cam_count = db.query(Camera).filter(
                        Camera.device_id.in_(offline_ids),
                        Camera.is_deleted == False,
                        Camera.status == "在线",
                    ).update({"status": "离线"}, synchronize_session=False)
                    db.commit()
                    logger.info("离线扫描：已将 %d 台设备、%d 个摄像头标为离线",
                                len(offline_ids), cam_count)
                else:
                    db.commit()

                # 扫描2：设备已离线但摄像头还挂着的（兜底修复）
                db2 = SessionLocal()
                try:
                    orphan_cams = db2.query(Camera).filter(
                        Camera.is_deleted == False,
                        Camera.status == "在线",
                    ).with_entities(Camera.id, Camera.device_id).all()
                    fixed_ids = []
                    for cam_id, dev_id in orphan_cams:
                        dev = db2.query(Device).filter(
                            Device.id == dev_id, Device.is_deleted == False,
                            Device.status == "离线"
                        ).first()
                        if dev:
                            fixed_ids.append(cam_id)
                    if fixed_ids:
                        db2.query(Camera).filter(Camera.id.in_(fixed_ids)).update(
                            {"status": "离线"}, synchronize_session=False
                        )
                        db2.commit()
                        logger.info("离线扫描（兜底）：已将 %d 个摄像头标为离线（设备已离线）", len(fixed_ids))
                    else:
                        db2.commit()
                finally:
                    db2.close()

            finally:
                db.close()
        except Exception as e:
            logger.warning("离线扫描异常: %s", e)

        stop_event.wait(SCAN_INTERVAL)


# ... existing code ...

# =============================================
# 创建 FastAPI 应用
# =============================================
app = FastAPI(
    title="AI边缘计算综合管理平台",
    description="管理AI盒子设备、摄像头、告警的后端API",
    version="1.0.0",
    lifespan=lifespan,
)

# =============================================
# CORS 跨域配置（允许前端访问后端）
# =============================================
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],       # 允许所有来源（生产环境建议限制具体IP）
    allow_credentials=True,
    allow_methods=["*"],       # 允许所有HTTP方法
    allow_headers=["*"],       # 允许所有请求头
    expose_headers=["Content-Disposition"],  # 允许前端 JS 读取文件名
)

# 全局捕获 422 校验错误，打印具体原因
@app.exception_handler(RequestValidationError)
async def validation_exception_handler(request: Request, exc: RequestValidationError):
    logger.warning("=== 422 请求校验失败 ===")
    logger.warning("请求路径: %s %s", request.method, request.url.path)
    try:
        body = await request.body()
        logger.warning("请求体: %s", body.decode("utf-8", errors="replace")[:2000])
    except Exception:
        pass
    logger.warning("校验错误: %s", exc.errors())

    # 清理不可序列化的错误对象（如 ValueError）
    def _sanitize_errors(errors):
        clean = []
        for err in errors:
            item = {}
            for k, v in err.items():
                if k == "ctx":
                    item[k] = {kk: str(vv) for kk, vv in (v or {}).items()}
                else:
                    item[k] = str(v) if not isinstance(v, (str, int, float, bool, list, dict)) else v
            clean.append(item)
        return clean

    return JSONResponse(status_code=422, content={"detail": _sanitize_errors(exc.errors())})

# =============================================
# 静态文件服务 — 本地保存的告警图片/视频
# =============================================
import os
from config import UPLOAD_DIR, COMPANY_UPLOAD_DIR, STAFF_UPLOAD_DIR
os.makedirs(UPLOAD_DIR, exist_ok=True)
os.makedirs(COMPANY_UPLOAD_DIR, exist_ok=True)
os.makedirs(STAFF_UPLOAD_DIR, exist_ok=True)
app.mount("/api/uploads", StaticFiles(directory=UPLOAD_DIR), name="uploads")


# =============================================
# 请求日志中间件（记录每个 API 调用的方法、路径、状态码、耗时）
# =============================================
@app.middleware("http")
async def log_requests(request: Request, call_next):
    start = time.monotonic()
    response = await call_next(request)
    elapsed_ms = round((time.monotonic() - start) * 1000, 1)
    # 拼接查询参数便于排查
    url = str(request.url)
    logger.info(
        "%s %s → %d  |  %sms  |  %s",
        request.method,
        url,
        response.status_code,
        elapsed_ms,
        request.client.host if request.client else "-",
    )
    return response

# =============================================
# 全局异常兜底：客户端断连不崩进程
# =============================================
from starlette.requests import ClientDisconnect


@app.exception_handler(ClientDisconnect)
async def handle_client_disconnect(request: Request, exc):
    logger.warning("客户端 %s 请求中断（ClientDisconnect）: %s", request.client.host if request.client else "?", request.url.path)
    return JSONResponse(status_code=200, content={"ok": False, "message": "请求中断"})


# =============================================
# 注册所有路由
# =============================================
from routers import auth, dashboard, devices, cameras, alerts
from routers import users, permissions, algorithms, box_report, websocket, image_proxy
from routers import display_config as display_config_router
from routers import staff as staff_router
from routers import cockpit as cockpit_router
from models import user_camera_visibility, user_device_visibility, UserMenuPermission  # 确保新表被创建
from models.app_logo import AppLogo
from models import user_menu_permission  # 确保菜单权限表被创建
from models.display_config import DisplayConfig  # 用于种子数据

app.include_router(auth.router)
app.include_router(dashboard.router)
app.include_router(devices.router)
app.include_router(cameras.router)
app.include_router(alerts.router)
app.include_router(users.router)
app.include_router(permissions.router)
app.include_router(algorithms.router)
app.include_router(box_report.router)
app.include_router(websocket.router)
app.include_router(image_proxy.router)
app.include_router(display_config_router.router)
app.include_router(staff_router.router)
app.include_router(cockpit_router.router)


# =============================================
# 初始化种子数据
# =============================================
def init_seed_data(db):
    """
    首次启动时，自动插入默认数据
    """
    from models.menu import Menu
    from models.function import Function
    from models.user import User
    from models.user_permission import UserPermission
    from models.algorithm import Algorithm
    from models.device import Device
    from auth import hash_password

    # --- 1. 插入/更新默认菜单（get-or-create 方式）---
    from sqlalchemy import text as sa_text
    # 尝试给 menus 表加 parent_id 列（表已存在时不会自动加）
    try:
        db.execute(sa_text("ALTER TABLE menus ADD COLUMN parent_id VARCHAR(50) DEFAULT NULL"))
        db.commit()
    except Exception:
        db.rollback()  # 列已存在会报错，忽略

    # 尝试给 display_config 加 home_title 列
    try:
        db.execute(sa_text("ALTER TABLE display_config ADD COLUMN home_title VARCHAR(100) DEFAULT 'AI智能监控平台'"))
        db.commit()
    except Exception:
        db.rollback()

    # 尝试给 staff 表加新增的列
    for col_sql in [
        "ADD COLUMN id_card_no VARCHAR(20) DEFAULT ''",
        "ADD COLUMN worker_no VARCHAR(50) DEFAULT ''",
        "ADD COLUMN valid_start VARCHAR(20) DEFAULT ''",
        "ADD COLUMN valid_until VARCHAR(20) DEFAULT ''",
        "ADD COLUMN sequence_no BIGINT",
    ]:
        try:
            db.execute(sa_text("ALTER TABLE staff " + col_sql))
            db.commit()
        except Exception:
            db.rollback()
    # 把已有的 sequence_no 列从 INTEGER 改为 BIGINT
    try:
        db.execute(sa_text("ALTER TABLE staff MODIFY COLUMN sequence_no BIGINT"))
        db.commit()
    except Exception:
        db.rollback()

    OLD_IDS = {"display-config", "scene-layout", "header-name", "company-profile", "staff-manage"}
    db.query(Function).filter(Function.menu_id.in_(OLD_IDS)).delete(synchronize_session=False)
    db.query(Menu).filter(Menu.id.in_(OLD_IDS)).delete(synchronize_session=False)
    db.commit()

    DEFAULT_MENUS = [
        Menu(id="dashboard",        label="总览面板",       icon="fas fa-chart-pie",      sort=1),
        Menu(id="cockpit",          label="AI检测驾驶舱",    icon="fas fa-satellite-dish", sort=2),
        Menu(id="devices",          label="设备集群管理",    icon="fas fa-server",         sort=3),
        Menu(id="realtime-monitor", label="实时监控中心",    icon="fas fa-video",          sort=4),
        Menu(id="alerts",           label="全局告警中心",    icon="fas fa-bell",           sort=5),
        Menu(id="users",            label="用户权限管理",    icon="fas fa-shield-alt",     sort=6),
        Menu(id="displayConfig",   label="展示配置",        icon="fas fa-palette",       sort=7),
        Menu(id="sceneLayout",     label="场景布局配置",    icon="fas fa-th",            sort=1,  parent_id="displayConfig"),
        Menu(id="headerName",      label="头部名称配置",    icon="fas fa-heading",       sort=2,  parent_id="displayConfig"),
        Menu(id="companyProfile",  label="企业介绍配置",    icon="fas fa-building",      sort=3,  parent_id="displayConfig"),
        Menu(id="staffManage",     label="从业人员配置",    icon="fas fa-users",         sort=4,  parent_id="displayConfig"),
        Menu(id="logoConfig", label="logo配置", icon="fas fa-image", sort=5, parent_id="displayConfig"),
    ]
    for menu in DEFAULT_MENUS:
        existing = db.query(Menu).filter(Menu.id == menu.id).first()
        if not existing:
            db.add(menu)
    db.commit()

    # --- 2. 插入/更新默认功能按钮 ---
    # 按菜单 label 查实际 ID（库里的菜单 ID 已经是正确的）
    menu_dev   = db.query(Menu).filter(Menu.label == "设备集群管理").first()
    menu_alert = db.query(Menu).filter(Menu.label == "全局告警中心").first()
    menu_perm  = db.query(Menu).filter(Menu.label == "用户权限管理").first()

    if not all([menu_dev, menu_alert, menu_perm]):
        logger.warning("部分菜单缺失，跳过功能按钮初始化")
    else:
        NEW_FUNCTIONS = [
            # 设备集群管理
            {"id": "verificationCode", "label": "生成校验码", "code": "device:verificationCode", "menu_id": menu_dev.id},
            {"id": "deleteDevice",     "label": "删除设备", "code": "device:deleteDevice",     "menu_id": menu_dev.id},
            # 全局告警中心
            {"id": "processAlert",     "label": "处理告警", "code": "alert:processAlert",      "menu_id": menu_alert.id},
            {"id": "exportAlert",      "label": "导出告警", "code": "alert:exportAlert",       "menu_id": menu_alert.id},
            {"id": "deleteAlert",      "label": "删除告警", "code": "alert:deleteAlert",        "menu_id": menu_alert.id},
            # 用户权限管理
            {"id": "addUser",          "label": "新增用户", "code": "user:addUser",            "menu_id": menu_perm.id},
            {"id": "editUser",         "label": "编辑用户", "code": "user:editUser",           "menu_id": menu_perm.id},
            {"id": "resetPassword",    "label": "重置密码", "code": "user:resetPassword",      "menu_id": menu_perm.id},
            {"id": "disableUser",      "label": "禁用用户", "code": "user:disableUser",        "menu_id": menu_perm.id},
            {"id": "deleteUser",       "label": "删除用户", "code": "user:deleteUser",         "menu_id": menu_perm.id},

        ]

        # 旧功能迁移：有 perm:user 这个老 code 就说明需要更新
        old_func = db.query(Function).filter(Function.code == "perm:user").first()
        if old_func:
            logger.info("检测到旧版功能权限，正在迁移...")
            db.query(UserPermission).delete()
            db.query(Function).delete()
            db.commit()

            for f in NEW_FUNCTIONS:
                db.add(Function(**f))
            db.commit()

            # 给所有管理员重新分配全部功能权限
            admins = db.query(User).filter(User.is_admin == True).all()
            all_funcs = db.query(Function).all()
            for admin in admins:
                for func in all_funcs:
                    db.add(UserPermission(user_id=admin.id, function_id=func.id))
            db.commit()
            logger.info("功能权限迁移完成")

        # 全新安装
        if db.query(Function).count() == 0:
            for f in NEW_FUNCTIONS:
                db.add(Function(**f))
            db.commit()

        # 增量补充缺失的功能按钮（已有数据的库不会走上面的逻辑）
        for f in NEW_FUNCTIONS:
            existing = db.query(Function).filter(Function.id == f["id"]).first()
            if not existing:
                db.add(Function(**f))
        db.commit()

    # --- 2b. 增量补权限：给所有管理员分配他们缺少的新功能按钮 ---
    admins = db.query(User).filter(User.is_admin == True).all()
    all_funcs = db.query(Function).all()
    for admin in admins:
        existing_ids = {r.function_id for r in db.query(UserPermission).filter(UserPermission.user_id == admin.id).all()}
        for func in all_funcs:
            if func.id not in existing_ids:
                db.add(UserPermission(user_id=admin.id, function_id=func.id))
    if admins:
        db.commit()
        logger.info("增量权限补充完成")

    # --- 3. 插入默认管理员账号 ---
    if db.query(User).count() == 0:
        admin = User(
            username="admin",
            phone="13800000001",
            password=hash_password("123456"),
            role_name="超级管理员",
            org_name="集团总部",
            is_admin=True,
            status="启用",
        )
        db.add(admin)
        db.commit()

        # 给超级管理员分配所有功能权限
        all_funcs = db.query(Function).all()
        for func in all_funcs:
            db.add(UserPermission(user_id=admin.id, function_id=func.id))

        # 给超级管理员分配所有菜单权限
        all_menus = db.query(Menu).all()
        for menu in all_menus:
            db.add(UserMenuPermission(user_id=admin.id, menu_id=menu.id))

        db.commit()

    # --- 4. 插入默认算法包 ---
    if db.query(Algorithm).count() == 0:
        algorithms = [
            Algorithm(name="安全帽检测", version="v3.1.0", scene="工地 / 厂区安全生产", status="运行中"),
            Algorithm(name="烟火识别", version="v2.8.2", scene="厨房 / 仓库消防预警", status="运行中"),
            Algorithm(name="区域入侵检测", version="v4.0.1", scene="禁区 / 周界安防", status="运行中"),
            Algorithm(name="反光衣检测", version="v2.5.0", scene="夜间作业 / 停车场", status="运行中"),
            Algorithm(name="人员聚集预警", version="v1.9.3", scene="大厅 / 公共区域", status="运行中"),
            Algorithm(name="通道占用检测", version="v3.3.1", scene="消防通道 / 物流通道", status="运行中"),
        ]
        db.add_all(algorithms)
        db.commit()

    # --- 5. 插入默认违规类型字典（与盒子上报的 catalog value 对齐）---
    from models.violation_type import ViolationType

    if db.query(ViolationType).count() == 0:
        default_types = [
            # 人/行为（value 与盒子 catalog 一致）
            ViolationType(code="maskOn", name="戴口罩"),
            ViolationType(code="maskOff", name="未戴口罩"),
            ViolationType(code="hatOn", name="戴帽子"),
            ViolationType(code="hatOff", name="未戴帽子"),
            ViolationType(code="wearingGloves", name="戴手套"),
            ViolationType(code="notWearingGloves", name="未戴手套"),
            ViolationType(code="smoking", name="抽烟"),
            ViolationType(code="smokeNew", name="抽烟（新）"),
            ViolationType(code="phoneUse", name="玩手机"),
            ViolationType(code="phoneUseNew", name="玩手机"),
            ViolationType(code="calling", name="打电话"),
            # 着装
            ViolationType(code="whiteWorkClothes", name="白色工装"),
            ViolationType(code="blackWorkClothes", name="黑色工装"),
            # 环境
            ViolationType(code="groundTrash", name="地面垃圾"),
            ViolationType(code="waterOnGround", name="地面积水"),
            ViolationType(code="surfaceDamage", name="地面或墙面破损"),
            ViolationType(code="trashClose", name="垃圾桶盖盖"),
            ViolationType(code="trashOpen", name="垃圾桶未盖盖"),
            ViolationType(code="garbageBag", name="垃圾袋"),
            # 消防
            ViolationType(code="fireDetection", name="烟火检测"),
            ViolationType(code="fireNew", name="火焰（新）"),
            ViolationType(code="smokeDetection", name="烟雾监测"),
            ViolationType(code="smokeDetectionNew", name="烟雾（新）"),
            # 区域/周界
            ViolationType(code="regionalInvasion", name="区域入侵"),
            # 动物/车辆
            ViolationType(code="catDog", name="猫、狗"),
            ViolationType(code="rat", name="老鼠"),
            ViolationType(code="cockroach", name="蟑螂"),
            ViolationType(code="electricBike", name="电动车"),
            ViolationType(code="bicycle", name="自行车"),
            ViolationType(code="tricycle", name="三轮车"),
        ]
        db.add_all(default_types)
        db.commit()

    # --- 6. 插入默认设备（盒子）---
    if db.query(Device).count() == 0:
        devices = [
            Device(
                name="RK3576 Edge Box - 厂区A",
                sn="BOX-001",
                ip="10.10.10.212",
                port=5000,
                status="在线",
                firmware_version="v1.0.0",
            ),
        ]
        db.add_all(devices)
        db.commit()

    # --- 7. 初始化展示配置（单行数据）---
    from models.display_config import DisplayConfig as DisplayConfigModel
    from models.home_header_name import HomeHeaderName as HomeHeaderNameModel
    from models.company_profile import CompanyProfile as CompanyProfileModel

    if db.query(DisplayConfigModel).count() == 0:
        db.add(DisplayConfigModel(id=1, home_title="AI智能监控平台", page_preview_layout=1, marquee_text=""))
        db.commit()
    if db.query(HomeHeaderNameModel).count() == 0:
        db.add(HomeHeaderNameModel(header_name="AI智能监控平台", is_home_selected=True))
        db.commit()

    logger.info("默认数据初始化完成")


# =============================================
# 启动入口
# =============================================
if __name__ == "__main__":
    import uvicorn
    uvicorn.run(
        "main:app",
        host=SERVER_HOST,
        port=SERVER_PORT,
        reload=True,              # 代码修改后自动重启（开发时用）
        log_level="info",         # 设置日志级别为 INFO
        access_log=True,          # 启用访问日志记录
    )




