"""
Pydantic 数据校验模型
前端发来的请求数据，经过这些模型校验后才进入业务逻辑
"""
from datetime import datetime
from typing import Optional, List, Literal
from pydantic import BaseModel, Field
from pydantic.alias_generators import to_camel


# 平台接口公共配置：Python 代码用 snake_case，JSON 输出自动转 camelCase
# 盒子接口（BoxViolationItem / BoxViolationsPayload / BoxSnapshotPayload
#          HeartbeatRequest / AlertReportRequest）不使用此配置，
#         必须和盒子 API 文档（API.md）的字段名保持一致。
PLATFORM_CONFIG = {
    "alias_generator": to_camel,
    "populate_by_name": True,
}

# ==================== 登录相关 ====================
class LoginRequest(BaseModel):
    """登录请求"""
    model_config = PLATFORM_CONFIG

    username: str = Field(..., min_length=1, max_length=50, description="用户名或手机号")
    password: str = Field(..., min_length=1, max_length=100, description="密码")



class LoginResponse(BaseModel):
    """登录响应"""
    model_config = PLATFORM_CONFIG

    token: str = Field(..., description="JWT 令牌，后续请求放 Authorization 头")
    user_id: int = Field(..., description="用户 ID")
    username: str = Field(..., description="用户名")
    phone: Optional[str] = Field(None, description="手机号")
    is_admin: bool = Field(False, description="是否超级管理员")


# ==================== 设备（AI盒子）相关 ====================
class DeviceCreate(BaseModel):
    """接入新盒子"""
    model_config = PLATFORM_CONFIG

    name: str = Field(..., min_length=1, max_length=100, description="设备名称")
    sn: str = Field(..., min_length=1, max_length=50, description="SN序列号，全局唯一")
    ip: str = Field(..., max_length=45, description="盒子 IP 地址")
    port: int = Field(default=5000, description="通信端口，默认 8080")


class DeviceUpdate(BaseModel):
    """修改盒子配置（所有字段可选，不传的保持不变）"""
    model_config = PLATFORM_CONFIG

    name: Optional[str] = Field(None, max_length=100, description="设备名称")
    ip: Optional[str] = Field(None, max_length=45, description="IP 地址")
    port: Optional[int] = Field(None, description="通信端口")


class DeviceResponse(BaseModel):
    """返回给前端的盒子数据"""
    model_config = {**PLATFORM_CONFIG, "from_attributes": True}

    id: int = Field(..., description="设备 ID")
    name: str = Field(..., description="设备名称")
    sn: str = Field(..., description="SN 序列号")
    ip: str = Field(..., description="IP 地址")
    port: int = Field(..., description="通信端口")
    status: str = Field(..., description="在线状态：在线 / 离线")
    memory: int = Field(..., description="内存使用率（百分比 0-100）")
    firmware_version: str = Field(..., description="固件版本号")
    last_heartbeat: Optional[datetime] = Field(None, description="最后心跳时间")
    box_token: Optional[str] = Field(None, description="校验码（平台HMAC生成，盒子register时用）")
    channels: dict = Field(default_factory=lambda: {"online": 0, "offline": 0}, description="该设备下通道在线/离线统计")
    created_at: datetime = Field(..., description="接入时间")


# ==================== 摄像头相关 ====================
class CameraResponse(BaseModel):
    """返回给前端的摄像头数据"""
    model_config = {**PLATFORM_CONFIG, "from_attributes": True}

    id: int = Field(..., description="摄像头 ID")
    name: str = Field(..., description="摄像头名称")
    device_id: int = Field(..., description="所属盒子 ID")
    stream_url: Optional[str] = Field(None, description="视频流地址（rtsp/http）")
    status: str = Field(..., description="在线状态：在线 / 离线")
    has_alert: bool = Field(..., description="是否有未处理告警")


# ==================== 告警相关 ====================
class AlertBatchDeleteRequest(BaseModel):
    """批量删除告警请求"""
    model_config = PLATFORM_CONFIG

    ids: List[int] = Field(..., description="要删除的告警ID列表，如 [1, 2, 3]")


class AlertProcessRequest(BaseModel):
    """处理告警请求"""
    model_config = PLATFORM_CONFIG

    processed_by: Optional[int] = Field(None, description="处理人用户 ID（可不传）")


class AlertResponse(BaseModel):
    """返回给前端的告警数据"""
    model_config = {**PLATFORM_CONFIG, "from_attributes": True}

    id: int = Field(..., description="告警 ID")
    level: str = Field(..., description="告警等级：严重 / 警告 / 提示")
    type: str = Field(..., description="告警类型（中文），如 未佩戴安全帽、烟火识别")
    message: Optional[str] = Field(None, description="告警描述信息")
    marked_image_url: Optional[str] = Field(None, description="告警截图 URL")
    video_url: Optional[str] = Field(None, description="告警视频 URL（盒子推送的违规片段）")
    confidence: Optional[float] = Field(None, description="AI 置信度（0-100），如 98.5")
    device_id: int = Field(..., description="所属盒子 ID")
    camera_id: Optional[int] = Field(None, description="所属摄像头 ID")
    status: str = Field(..., description="处理状态：pending=待处理 / processed=已处理 / ignored=已忽略")
    alert_time: datetime = Field(..., description="告警发生时间")
    processed_at: Optional[datetime] = Field(None, description="处理时间（未处理时为 null）")
    processed_by: Optional[int] = Field(None, description="处理人用户 ID（未处理时为 null）")


# ==================== 用户管理相关 ====================
class UserCreate(BaseModel):
    """新增用户"""
    model_config = PLATFORM_CONFIG

    username: str = Field(..., min_length=1, max_length=50, description="用户名，全局唯一")
    phone: Optional[str] = Field(None, max_length=20, description="手机号（账号），全局唯一")
    password: str = Field(..., min_length=1, max_length=100, description="明文密码，后端自动加密存储")
    role_name: Optional[str] = Field(None, max_length=50, description="角色名称（纯文本，展示用）")
    org_name: Optional[str] = Field(None, max_length=100, description="所属组织（纯文本，展示用）")
    is_admin: bool = Field(False, description="是否超级管理员")


class UserUpdate(BaseModel):
    """编辑用户（所有字段可选，不传的保持不变，不含改密码）"""
    model_config = PLATFORM_CONFIG

    username: Optional[str] = Field(None, max_length=50, description="新用户名")
    phone: Optional[str] = Field(None, max_length=20, description="新手机号")
    role_name: Optional[str] = Field(None, max_length=50, description="角色名称")
    org_name: Optional[str] = Field(None, max_length=100, description="所属组织")
    status: Optional[Literal["启用", "禁用"]] = Field(None, description="账号状态")


class UserResponse(BaseModel):
    """返回给前端的用户数据（不包含密码）"""
    model_config = {**PLATFORM_CONFIG, "from_attributes": True}

    id: int = Field(..., description="用户 ID")
    username: str = Field(..., description="用户名")
    phone: Optional[str] = Field(None, description="手机号")
    role_name: Optional[str] = Field(None, description="角色名称")
    org_name: Optional[str] = Field(None, description="所属组织")
    is_admin: bool = Field(False, description="是否超级管理员")
    status: str = Field(..., description="账号状态：启用 / 禁用")
    created_at: datetime = Field(..., description="创建时间")


class ResetPasswordRequest(BaseModel):
    """重置密码"""
    model_config = PLATFORM_CONFIG

    new_password: str = Field(..., min_length=1, max_length=100, description="新密码（明文，后端自动加密）")


# ==================== 权限管理相关 ====================
class FunctionItem(BaseModel):
    """菜单下的功能按钮"""
    model_config = PLATFORM_CONFIG

    id: str = Field(..., description="功能ID")
    label: str = Field(..., description="功能名称")
    code: str = Field(..., description="功能标识，如 device:add")
    menu_id: str = Field(..., description="所属菜单ID")


class MenuTreeItem(BaseModel):
    """菜单树节点（含功能按钮子节点 + 子菜单）"""
    model_config = PLATFORM_CONFIG

    id: str = Field(..., description="菜单ID")
    label: str = Field(..., description="菜单名称")
    icon: Optional[str] = Field(None, description="图标类名")
    sort: int = Field(0, description="排序号")
    functions: List[FunctionItem] = Field(default_factory=list, description="该菜单下的功能按钮")
    children: List["MenuTreeItem"] = Field(default_factory=list, description="子菜单")


# ---- 功能权限（树形，带 granted 标记） ----
class PermissionFunctionNode(BaseModel):
    """功能权限树 — 功能节点（带授权标记）"""
    model_config = PLATFORM_CONFIG

    id: str = Field(..., description="功能ID")
    label: str = Field(..., description="功能名称")
    code: str = Field(..., description="功能标识，如 device:add")
    granted: bool = Field(False, description="该用户是否拥有此功能权限")


class PermissionMenuNode(BaseModel):
    """权限树 — 菜单节点（含功能子节点 + 子菜单，菜单自身带可见性标记）"""
    model_config = PLATFORM_CONFIG

    id: str = Field(..., description="菜单ID")
    label: str = Field(..., description="菜单名称")
    icon: Optional[str] = Field(None, description="图标类名")
    sort: int = Field(0, description="排序号")
    granted: bool = Field(False, description="该用户是否拥有此菜单的可见权限")
    functions: List[PermissionFunctionNode] = Field(
        default_factory=list, description="该菜单下的功能（含授权标记）"
    )
    children: List["PermissionMenuNode"] = Field(
        default_factory=list, description="子菜单（含授权标记）"
    )


class UserPermissionsTreeGet(BaseModel):
    """查看用户功能权限 — 树形结构（全量菜单+功能，带granted标记）"""
    model_config = PLATFORM_CONFIG

    user_id: int = Field(..., description="用户ID")
    menus: List[PermissionMenuNode] = Field(
        default_factory=list, description="全量菜单树，每个功能带 granted 标记"
    )


class UserPermissionsSet(BaseModel):
    """设置用户权限（树形结构，前端直接传和 GET 一样格式的树，后端提取 granted=true 的节点入库）"""
    model_config = PLATFORM_CONFIG

    menus: List[PermissionMenuNode] = Field(
        default_factory=list, description="完整菜单树，每个菜单和功能带 granted 标记"
    )


# ==================== 数据权限树 ====================
class CameraTreeNode(BaseModel):
    """数据权限树 — 摄像头节点"""
    model_config = PLATFORM_CONFIG

    camera_id: int = Field(..., description="摄像头ID")
    channel_key: str = Field(..., description="通道标识")
    channel_name: str = Field(..., description="通道名称")
    channel_status: str = Field(..., description="通道状态")


class DeviceTreeItem(BaseModel):
    """数据权限树 — 盒子节点（含摄像头子节点）"""
    model_config = PLATFORM_CONFIG

    device_id: int = Field(..., description="盒子ID")
    device_name: str = Field(..., description="盒子名称")
    device_ip: str = Field("", description="盒子IP地址")
    sn: str = Field(..., description="盒子SN")
    device_status: str = Field(..., description="盒子状态")
    cameras: List[CameraTreeNode] = Field(default_factory=list, description="该盒子下的摄像头")


# ==================== 算法相关 ====================
class AlgorithmResponse(BaseModel):
    """返回给前端的算法数据"""
    model_config = {**PLATFORM_CONFIG, "from_attributes": True}

    id: int = Field(..., description="算法 ID")
    name: str = Field(..., description="算法名称")
    version: str = Field(..., description="算法版本号")
    scene: Optional[str] = Field(None, description="适用场景描述")
    status: str = Field(..., description="运行状态：运行中 / 已停止 / 更新中")


# ==================== 盒子主动上报相关 ====================
class BoxRegisterRequest(BaseModel):
    """盒子注册上报Token（盒子通电启动时自动调用）"""
    sn: str = Field(..., description="盒子SN序列号")
    token: str = Field(..., max_length=64, description="盒子自带的认证Token（盒端自行生成/烧录，平台只存储）")
    name: Optional[str] = Field(None, max_length=100, description="设备名称（可选，不上报则沿用预注册时的名称）")
    ip: Optional[str] = Field(None, max_length=45, description="盒子IP地址（可选，不上报则沿用预注册时的IP）")
    port: Optional[int] = Field(None, description="通信端口（可选，默认8080）")


class GenerateVerificationCodeRequest(BaseModel):
    """生成盒子验证码 — 前端传入SN，后端加密生成校验码"""
    model_config = PLATFORM_CONFIG

    sn: str = Field(..., min_length=1, max_length=50, description="盒子SN序列号")


class HeartbeatRequest(BaseModel):
    """盒子上报心跳（兼容盒子实际发送的camelCase字段名）"""
    model_config = {"populate_by_name": True}

    sn: str = Field(default="", description="盒子SN序列号")
    verification_code: Optional[str] = Field(default=None, alias="verificationCode")
    status: str = Field(default="在线", description="在线状态")
    memory: float = Field(default=0, description="内存使用率")
    firmware_version: Optional[str] = Field(default=None, alias="firmwareVersion")
    device_code: Optional[str] = Field(default=None, alias="deviceCode")
    device_name: Optional[str] = Field(default=None, alias="deviceName")
    identifier_code: Optional[str] = Field(default=None, alias="identifierCode")
    box_ip: Optional[str] = Field(default=None, alias="boxIp")
    system: Optional[dict] = None
    system_config: Optional[dict] = Field(default=None, alias="systemConfig")
    cameras: Optional[list] = None
    npu: Optional[dict] = Field(default=None, alias="npu")
    camera_count: Optional[int] = Field(default=None, alias="cameraCount")

class CameraStatusRequest(BaseModel):
    """盒子摄像头状态变化推送"""
    model_config = {"populate_by_name": True}

    device_code: Optional[str] = Field(default=None, alias="deviceCode")
    verification_code: Optional[str] = Field(default=None, alias="verificationCode")
    event: str = Field(..., description="事件类型：camera-list-changed / camera-status-changed")
    cameras: list = Field(default_factory=list, description="摄像头列表")


class AlertReportRequest(BaseModel):
    """盒子上报告警"""
    sn: str = Field(..., description="盒子SN序列号（用于识别哪个盒子）")
    level: str = Field(..., description="告警等级：严重/警告/提示")
    type: str = Field(..., description="告警类型")
    message: Optional[str] = Field(None, max_length=500)
    marked_image_url: Optional[str] = Field(None, max_length=255)
    original_image_url: Optional[str] = Field(None, max_length=255)
    confidence: Optional[float] = Field(None, description="置信度")
    camera_id: Optional[int] = Field(None, description="摄像头ID")


# ==================== 盒子外发推送相关（盒子 → 平台） ====================
# 这些是盒子通过"外发目标"功能推送过来的数据格式
# 字段名和盒子API文档（API.md）保持一致

class BoxViolationItem(BaseModel):
    """盒子推送的单条违规记录（兼容盒子实际发送的字段名）
    盒子发送的字段：capture_id(snake_case) + 其余均为camelCase
    这里用 Field(alias=...) 显式映射，不用 PLATFORM_CONFIG 避免别名冲突
    """
    model_config = {"populate_by_name": True}

    capture_id: Optional[int] = Field(default=None, alias="capture_id")
    channel_key: Optional[str] = Field(default=None, alias="channelKey")
    channel_name: Optional[str] = Field(default=None, alias="channelName")
    violation_type: Optional[str] = Field(default=None, alias="violationType")
    captured_at: Optional[str] = Field(default=None, alias="capturedAt")
    ai_event_time: Optional[str] = Field(default=None, alias="aiEventTime")
    capture_image_url: Optional[str] = Field(default=None, alias="captureImageUrl")

    original_image_url: Optional[str] = Field(default=None, alias="originalImageUrl")
    video_url: Optional[str] = Field(default=None, alias="videoUrl")
    capture_video_url: Optional[str] = Field(default=None, alias="captureVideoUrl")
    level: Optional[int] = Field(default=2, alias="level")
    violation_types_cn: Optional[list] = Field(default=None, alias="violationTypesCn")

class BoxViolationsPayload(BaseModel):
    """盒子推送的违规事件完整包（直接匹配盒子发送的camelCase字段名）
    不用 PLATFORM_CONFIG（to_camel 会导致 device_name/deviceName 别名冲突）
    改用 Field(alias=...) 显式映射，Python 侧保持 snake_case 不变
    """
    model_config = {"populate_by_name": True}

    target_id: Optional[int] = Field(default=None, alias="targetId")
    target_name: Optional[str] = Field(default=None, alias="targetName")
    device_code: Optional[str] = Field(default=None, alias="deviceCode")
    device_name: Optional[str] = Field(default=None, alias="deviceName")
    identifier_code: Optional[str] = Field(default=None, alias="identifierCode")
    verification_code: Optional[str] = Field(default=None, alias="verificationCode")
    npu_usage: Optional[float] = Field(default=None, alias="npuUsage")
    push_mode: Optional[str] = Field(default=None, alias="pushMode")
    push_config: Optional[dict] = Field(default=None, alias="pushConfig")
    sent_at: Optional[str] = Field(default=None, alias="sentAt")
    count: int = Field(default=0)
    items: List[BoxViolationItem] = Field(default_factory=list)
    violation_type_catalog: Optional[list] = Field(default=None, alias="violationTypeCatalog")
    npu: Optional[dict] = None


class BoxSnapshotPayload(BaseModel):
    """盒子推送的全量快照（直接匹配盒子发送的camelCase字段名）
    不用 PLATFORM_CONFIG（to_camel 会导致 device_name/deviceName 别名冲突）
    改用 Field(alias=...) 显式映射，Python 侧保持 snake_case 不变
    """
    model_config = {"populate_by_name": True}

    device_code: Optional[str] = Field(default=None, alias="deviceCode")
    device_name: Optional[str] = Field(default=None, alias="deviceName")
    identifier_code: Optional[str] = Field(default=None, alias="identifierCode")
    verification_code: Optional[str] = Field(default=None, alias="verificationCode")
    system: Optional[dict] = None
    system_config: Optional[dict] = Field(default=None, alias="systemConfig")
    cameras: Optional[list] = None
    latest_captures: Optional[list] = Field(default=None, alias="latestCaptures")


# ==================== 总览面板相关 ====================
class OverviewDayStats(BaseModel):
    """某一天的概览统计"""
    model_config = PLATFORM_CONFIG

    total_boxes: int = Field(0)
    online_cameras: int = Field(0)
    offline_cameras: int = Field(0)
    alerts: int = Field(0)


class OverviewStats(BaseModel):
    """今日 vs 昨日对比数据"""
    model_config = PLATFORM_CONFIG

    today: OverviewDayStats = Field(default_factory=OverviewDayStats)
    yesterday: OverviewDayStats = Field(default_factory=OverviewDayStats)


class DashboardStatsResponse(BaseModel):
    """总览统计数据（新版）"""
    model_config = PLATFORM_CONFIG

    overview: OverviewStats = Field(default_factory=OverviewStats)
    device_metrics: List[dict] = Field(default_factory=list)
    latest_alerts: List[dict] = Field(default_factory=list)


# ---- 摄像头可见性（树形，带 granted 标记） ----
class CameraVisibilityNode(BaseModel):
    """摄像头可见性树 — 摄像头节点（带授权标记）"""
    model_config = PLATFORM_CONFIG

    camera_id: int = Field(..., description="摄像头ID")
    channel_key: str = Field(..., description="通道标识")
    channel_name: str = Field(..., description="通道名称")
    channel_status: str = Field(..., description="通道状态")
    granted: bool = Field(False, description="该用户是否可见此摄像头")


class DeviceVisibilityNode(BaseModel):
    """摄像头可见性树 — 盒子节点（含摄像头子节点，盒子自身带授权标记）"""
    model_config = PLATFORM_CONFIG

    device_id: int = Field(..., description="盒子ID")
    device_name: str = Field(..., description="盒子名称")
    sn: str = Field(..., description="盒子SN")
    device_status: str = Field(..., description="盒子状态")
    granted: bool = Field(False, description="该用户是否可见此盒子（全选=所有子摄像头均可见；半选中时前端根据子节点判断）")
    cameras: List[CameraVisibilityNode] = Field(
        default_factory=list, description="该盒子下的摄像头（含授权标记）"
    )


# ==================== 用户数据权限相关 ====================
class UserCameraVisibilitySet(BaseModel):
    """设置用户可见的摄像头（树形结构，前端直接传和 GET 一样格式的树，后端提取 granted=true 的摄像头入库）"""
    model_config = PLATFORM_CONFIG

    devices: List[DeviceVisibilityNode] = Field(
        default_factory=list, description="完整盒子+摄像头树，每个摄像头带 granted 标记"
    )


class UserCameraVisibilityResponse(BaseModel):
    """返回用户的摄像头可见性配置（扁平结构，保留兼容）"""
    model_config = PLATFORM_CONFIG

    user_id: int = Field(..., description="用户ID")
    camera_ids: List[int] = Field(default_factory=list, description="可见的摄像头ID列表")


class UserCameraVisibilityTreeGet(BaseModel):
    """查看用户摄像头可见性 — 树形结构（全量盒子+摄像头，带 granted 标记）"""
    model_config = PLATFORM_CONFIG

    user_id: int = Field(..., description="用户ID")
    devices: List[DeviceVisibilityNode] = Field(
        default_factory=list, description="全量盒子树，每个摄像头带 granted 标记"
    )


# ==================== 设备集群管理 ====================
class DeviceChannelItem(BaseModel):
    """设备集群管理 — 盒子+通道打平列表"""
    model_config = PLATFORM_CONFIG

    device_id: int = Field(..., description="盒子ID")
    device_name: str = Field(..., description="盒子名称")
    device_ip: str = Field(..., description="盒子IP")
    sn: str = Field(..., description="盒子SN")
    device_status: str = Field(..., description="盒子状态：在线/离线")
    channel_key: str = Field(..., description="通道标识，如 ch1")
    channel_name: str = Field(..., description="通道名称")
    channel_status: str = Field(..., description="通道状态：在线/离线")
    has_alert: bool = Field(..., description="当前是否有告警")


# ==================== SSO 免密登录盒子 ====================
class BoxSsoResponse(BaseModel):
    """SSO 免密登录"""
    model_config = PLATFORM_CONFIG

    sso_token: str = Field(..., description="盒子签发的 JWT，前端自行拼链接访问盒子")
    expires_in: int = Field(default=30, description="token 有效期（秒）")
