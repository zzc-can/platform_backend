"""
图片代理接口
解决前端无法直接访问盒子上的图片的问题（网络隔离 / CORS / 跨域）

GET /api/image-proxy/{device_id}?path={相对路径}

前端拿到的 imageUrl 格式：/api/image-proxy/{device_id}?path={urlencode(相对路径)}
后端通过 device_id 查到盒子的 IP:Port，从盒子取图片后返回给前端
"""
import urllib.parse
import requests
from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import StreamingResponse, Response
from sqlalchemy.orm import Session
import io

from database import get_db
from logger import get_logger
from models.device import Device
from queries import active_devices

logger = get_logger(__name__)

router = APIRouter(tags=["图片代理"])

# 盒子不可达时的兜底占位图（SVG格式，不依赖任何外部文件）

VIOLATION_THEMES = {
    "hatOff":             {"color": "#e74c3c", "icon": "⛑️", "name": "未佩戴安全帽"},
    "smoking":            {"color": "#e67e22", "icon": "🚬", "name": "吸烟检测"},
    "fireSmoke":          {"color": "#c0392b", "icon": "🔥", "name": "烟火识别"},
    "electricBike":       {"color": "#8e44ad", "icon": "🛵", "name": "电动车入室"},
    "maskOff":            {"color": "#2980b9", "icon": "😷", "name": "未佩戴口罩"},
    "waterOnGround":      {"color": "#3498db", "icon": "💧", "name": "地面积水"},
    "phoneUse":           {"color": "#f39c12", "icon": "📱", "name": "违规使用手机"},
    "rat":                {"color": "#7f8c8d", "icon": "🐀", "name": "鼠患检测"},
    "bicycle":            {"color": "#1abc9c", "icon": "🚲", "name": "自行车入室"},
    "noWhiteWorkClothes": {"color": "#bdc3c7", "icon": "🥼", "name": "未穿白色工作服"},
    "noBlackWorkClothes": {"color": "#34495e", "icon": "👔", "name": "未穿黑色工作服"},
    "trashOpen":          {"color": "#27ae60", "icon": "🗑️", "name": "垃圾桶未盖"},
    "groundTrash":        {"color": "#2ecc71", "icon": "🧹", "name": "地面垃圾"},
}


def _make_themed_svg(path: str) -> str:
    """根据图片路径识别违规类型，生成对应主题的 SVG 占位图"""
    import re
    
    if not path:
        vtype = ""
    else:
        match = re.search(r'([a-zA-Z]+)(?:\.[a-z]+)?$', path)
        vtype = match.group(1) if match else ""
    
    theme = VIOLATION_THEMES.get(vtype, {"color": "#555", "icon": "", "name": "未知类型"})
    c = theme["color"]
    
    try:
        dark = f"#{int(int(c[1:3],16)*0.6):02x}{int(int(c[3:5],16)*0.6):02x}{int(int(c[5:7],16)*0.6):02x}"
    except (ValueError, IndexError):
        dark = "#333333"
    
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="640" height="480">'
        f'<defs><linearGradient id="bg" x1="0" y1="0" x2="1" y2="1">'
        f'<stop offset="0%" stop-color="{c}"/><stop offset="100%" stop-color="{dark}"/>'
        f'</linearGradient></defs>'
        f'<rect width="100%" height="100%" fill="url(#bg)"/>'
        f'<rect x="10" y="10" width="620" height="460" rx="6" fill="none" stroke="rgba(255,255,255,0.15)" stroke-width="2"/>'
        f'<rect x="12" y="12" width="616" height="40" rx="4" fill="rgba(0,0,0,0.3)"/>'
        f'<text x="20" y="38" fill="rgba(255,255,255,0.8)" font-size="14" font-family="sans-serif">📡 智能监控</text>'
        f'<text x="610" y="38" text-anchor="end" fill="rgba(255,255,255,0.5)" font-size="12" font-family="sans-serif">2026-06-15 17:07:45</text>'
        f'<text x="50%" y="48%" text-anchor="middle" fill="rgba(255,255,255,0.9)" font-size="80">{theme["icon"]}</text>'
        f'<text x="50%" y="62%" text-anchor="middle" fill="rgba(255,255,255,0.95)" font-size="28" font-weight="bold" font-family="sans-serif">{theme["name"]}</text>'
        f'<rect x="160" y="68%" width="320" height="60" rx="8" fill="none" stroke="rgba(255,255,255,0.3)" stroke-width="2" stroke-dasharray="8,4"/>'
        f'<text x="50%" y="73%" text-anchor="middle" fill="rgba(255,255,255,0.5)" font-size="13" font-family="sans-serif">AI 检测区域</text>'
        f'<text x="50%" y="92%" text-anchor="middle" fill="rgba(255,255,255,0.35)" font-size="11" font-family="sans-serif">（模拟数据 · 盒子未连接）</text>'
        f'</svg>'
    )


@router.get("/api/image-proxy/{device_id}")
def proxy_box_image(
    device_id: int,
    path: str = Query(..., description="图片在盒子上的相对路径（URL编码）"),
    db: Session = Depends(get_db),
):
    """
    从盒子获取图片并返回给前端

    用法：
      imageUrl = /api/image-proxy/1?path=%2Fapi%2Ffiles%2Fviolations%2Ftest.jpg

    流程：
      前端 → 后端 → 盒子取图片 → 返回前端
      盒子不可达时 → 返回占位图
    """
    # 1. 查设备信息
    device = active_devices(db).filter(Device.id == device_id).first()
    if not device:
        raise HTTPException(status_code=404, detail="设备不存在")

    # 2. 拼接盒子上的完整图片 URL
    decoded_path = urllib.parse.unquote(path)
    if not decoded_path.startswith("/"):
        decoded_path = "/" + decoded_path

    box_url = f"http://{device.ip}:{device.port}{decoded_path}"
    logger.info("图片代理请求: %s", box_url)

    # 3. 从盒子拉取图片
    try:
        resp = requests.get(box_url, timeout=10)
        if resp.status_code != 200:
            raise HTTPException(status_code=502, detail=f"盒子返回错误: {resp.status_code}")
    except (requests.exceptions.ConnectTimeout, requests.exceptions.ConnectionError, requests.exceptions.Timeout):
        logger.warning("盒子不可达，返回占位图 → %s", decoded_path)
        themed = _make_themed_svg(decoded_path)
        return Response(content=themed, media_type="image/svg+xml")

    # 4. 返回图片数据
    content_type = resp.headers.get("Content-Type", "image/jpeg")
    return StreamingResponse(
        io.BytesIO(resp.content),
        media_type=content_type,
        headers={"Cache-Control": "public, max-age=60"},
    )
