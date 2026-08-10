"""
WebSocket 实时推送
ws://localhost:8000/ws/dashboard  — 总览面板数据实时推送
ws://localhost:8000/ws/cockpit?token=<jwt>  — 驾驶舱实时告警推送
"""
from fastapi import APIRouter, WebSocket, WebSocketDisconnect, Query
from typing import List, Optional

from auth import decode_access_token
from database import SessionLocal
from models.user import User

from logger import get_logger

logger = get_logger(__name__)
router = APIRouter()


def _verify_ws_token(token: Optional[str]) -> bool:
    """校验 WebSocket 连接携带的 JWT token，返回是否有效"""
    if not token:
        logger.warning("WebSocket 连接未带 token")
        return False
    payload = decode_access_token(token)
    if not payload:
        logger.warning("WebSocket token 无效或已过期: %s...", token[:20] if len(token) > 20 else token)
        return False
    user_id = payload.get("user_id")
    if not user_id:
        logger.warning("WebSocket token 缺少 user_id: %s", payload)
        return False
    db = SessionLocal()
    try:
        user = db.query(User).filter(User.id == user_id).first()
        if not user:
            logger.warning("WebSocket token 对应用户不存在: user_id=%s", user_id)
        return user is not None
    finally:
        db.close()


class ConnectionManager:
    """管理所有 WebSocket 连接，支持广播消息"""

    def __init__(self):
        self.active_connections: List[WebSocket] = []

    async def connect(self, ws: WebSocket):
        await ws.accept()
        self.active_connections.append(ws)

    def disconnect(self, ws: WebSocket):
        if ws in self.active_connections:
            self.active_connections.remove(ws)

    async def broadcast(self, data: dict):
        """向所有连接的客户端广播 JSON 消息"""
        disconnected = []
        for ws in self.active_connections:
            try:
                await ws.send_json(data)
            except Exception:
                disconnected.append(ws)
        # 清理已断开的连接
        for ws in disconnected:
            self.disconnect(ws)


manager = ConnectionManager()


# ==========================================
# 驾驶舱 WebSocket — 实时违规事件推送
# 数据结构对齐盒子端 SSE /api/violations/stream，
# 前端盒子已有的告警组件可直接复用
# ==========================================
class CockpitManager:
    """管理驾驶舱 WebSocket 连接，推送实时违规事件"""

    def __init__(self):
        self.active_connections: List[WebSocket] = []

    async def connect(self, ws: WebSocket):
        await ws.accept()
        self.active_connections.append(ws)

    def disconnect(self, ws: WebSocket):
        if ws in self.active_connections:
            self.active_connections.remove(ws)

    async def broadcast(self, data: dict):
        """向所有连接的客户端广播 JSON 消息"""
        disconnected = []
        for ws in self.active_connections:
            try:
                await ws.send_json(data)
            except Exception:
                disconnected.append(ws)
        for ws in disconnected:
            self.disconnect(ws)


cockpit_manager = CockpitManager()


@router.websocket("/ws/cockpit")
async def cockpit_ws(ws: WebSocket, token: str = Query(default="")):
    """
    驾驶舱实时告警推送 WebSocket
    前端连接：ws://host:8000/ws/cockpit?token=<jwt>
    数据结构与盒子 SSE /api/violations/stream 对齐
    """
    if not _verify_ws_token(token):
        await ws.close(code=4001, reason="未登录或 token 已过期")
        return

    await cockpit_manager.connect(ws)
    try:
        while True:
            await ws.receive_text()
    except WebSocketDisconnect:
        cockpit_manager.disconnect(ws)


@router.websocket("/ws/dashboard")
async def dashboard_ws(ws: WebSocket, token: str = Query(default="")):
    """
    总览面板数据实时推送
    前端连接：ws://host:8000/ws/dashboard?token=<jwt>
    """
    if not _verify_ws_token(token):
        await ws.close(code=4001, reason="未登录或 token 已过期")
        return

    await manager.connect(ws)
    try:
        while True:
            await ws.receive_text()
    except WebSocketDisconnect:
        manager.disconnect(ws)
