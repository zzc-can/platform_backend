"""
模拟盒子推送测试数据
运行：python test_box_push.py
"""
import requests
import json
from datetime import datetime

BASE_URL = "http://localhost:8000"

# ==========================================
# 1. 模拟推送违规数据（第一次推送会自动创建设备）
# ==========================================
print("\n" + "=" * 50)
print("1. 推送违规数据...")

now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

payload = {
    "target_id": 1,
    "target_name": "测试目标",
    "device_code": "RK3576-TEST-001",
    "device_name": "测试盒子-东门",
    "push_mode": "realtime",
    "push_config": {},
    "sent_at": now,
    "count": 13,
    "items": [
        {"capture_id": 1001, "channel_key": "ch1", "channel_name": "东门主通道", "violation_type": "hatOff",             "captured_at": now, "capture_image_url": "/api/files/violations/ch1_hatOff.jpg",             "video_url": ""},
        {"capture_id": 1002, "channel_key": "ch1", "channel_name": "东门主通道", "violation_type": "smoking",             "captured_at": now, "capture_image_url": "/api/files/violations/ch1_smoking.jpg",             "video_url": ""},
        {"capture_id": 1003, "channel_key": "ch1", "channel_name": "东门主通道", "violation_type": "fireSmoke",           "captured_at": now, "capture_image_url": "/api/files/violations/ch1_fireSmoke.jpg",           "video_url": ""},
        {"capture_id": 1004, "channel_key": "ch1", "channel_name": "东门主通道", "violation_type": "electricBike",        "captured_at": now, "capture_image_url": "/api/files/violations/ch1_electricBike.jpg",        "video_url": ""},
        {"capture_id": 1005, "channel_key": "ch2", "channel_name": "西门通道",   "violation_type": "maskOff",             "captured_at": now, "capture_image_url": "/api/files/violations/ch2_maskOff.jpg",             "video_url": ""},
        {"capture_id": 1006, "channel_key": "ch2", "channel_name": "西门通道",   "violation_type": "waterOnGround",       "captured_at": now, "capture_image_url": "/api/files/violations/ch2_waterOnGround.jpg",       "video_url": ""},
        {"capture_id": 1007, "channel_key": "ch2", "channel_name": "西门通道",   "violation_type": "phoneUse",            "captured_at": now, "capture_image_url": "/api/files/violations/ch2_phoneUse.jpg",            "video_url": ""},
        {"capture_id": 1008, "channel_key": "ch2", "channel_name": "西门通道",   "violation_type": "rat",                 "captured_at": now, "capture_image_url": "/api/files/violations/ch2_rat.jpg",                 "video_url": ""},
        {"capture_id": 1009, "channel_key": "ch3", "channel_name": "后门通道",   "violation_type": "bicycle",             "captured_at": now, "capture_image_url": "/api/files/violations/ch3_bicycle.jpg",             "video_url": ""},
        {"capture_id": 1010, "channel_key": "ch3", "channel_name": "后门通道",   "violation_type": "noWhiteWorkClothes",  "captured_at": now, "capture_image_url": "/api/files/violations/ch3_noWhiteWorkClothes.jpg",  "video_url": ""},
        {"capture_id": 1011, "channel_key": "ch3", "channel_name": "后门通道",   "violation_type": "noBlackWorkClothes",  "captured_at": now, "capture_image_url": "/api/files/violations/ch3_noBlackWorkClothes.jpg",  "video_url": ""},
        {"capture_id": 1012, "channel_key": "ch4", "channel_name": "仓库入口",   "violation_type": "trashOpen",           "captured_at": now, "capture_image_url": "/api/files/violations/ch4_trashOpen.jpg",           "video_url": ""},
        {"capture_id": 1013, "channel_key": "ch4", "channel_name": "仓库入口",   "violation_type": "groundTrash",         "captured_at": now, "capture_image_url": "/api/files/violations/ch4_groundTrash.jpg",         "video_url": ""},
    ]
}

headers = {
    "Authorization": "Bearer tk_test_token_abc123",
    "Content-Type": "application/json"
}

resp = requests.post(
    f"{BASE_URL}/api/edge/violations",
    json=payload,
    headers=headers
)
print(resp.json())

# ==========================================
# 2. 模拟快照（含 NPU 使用率）
# ==========================================
print("\n" + "=" * 50)
print("2. 推送快照...")
snapshot = requests.post(
    f"{BASE_URL}/api/edge/snapshot",
    json={
        "device_code": "RK3576-TEST-001",
        "device_name": "测试盒子-东门",
        "system": {
            "cpu_percent": 35,
            "memory": {"total_bytes": 4096, "used_bytes": 2048, "percent": 50},
            "npu": {"available": True, "load": "62%"},
            "deviceName": "测试盒子-东门"
        },
        "system_config": {},
        "cameras": [
            {"channelKey": "ch1", "channelName": "东门主通道", "status": 1},
            {"channelKey": "ch2", "channelName": "西门通道",   "status": 1},
            {"channelKey": "ch3", "channelName": "后门通道",   "status": 1},
            {"channelKey": "ch4", "channelName": "仓库入口",   "status": 1}
        ]
    },
    headers=headers
)
print(snapshot.json())

# ==========================================
# 3. 模拟心跳
# ==========================================
print("\n" + "=" * 50)
print("3. 发送心跳...")
heartbeat = requests.post(f"{BASE_URL}/api/device/heartbeat", json={
    "sn": "RK3576-TEST-001",
    "status": "在线",
    "memory": 45,
    "firmware_version": "v2.1.3"
})
print(heartbeat.json())

# ==========================================
# 4. 查看总览数据
# ==========================================
print("\n" + "=" * 50)
print("4. 查看总览统计...")
# 先登录拿 token
login = requests.post(f"{BASE_URL}/api/auth/login", json={
    "username": "admin",
    "password": "123456"
})
auth_token = login.json().get("token")

stats = requests.get(
    f"{BASE_URL}/api/dashboard/stats",
    headers={"Authorization": f"Bearer {auth_token}"}
)
print(json.dumps(stats.json(), ensure_ascii=False, indent=2))

# ==========================================
# 5. 查看告警列表
# ==========================================
print("\n" + "=" * 50)
print("5. 查看告警列表...")
alerts = requests.get(
    f"{BASE_URL}/api/alerts?page=1&pageSize=10",
    headers={"Authorization": f"Bearer {auth_token}"}
)
print(json.dumps(alerts.json(), ensure_ascii=False, indent=2))

print("\n" + "=" * 50)
print("✅ 测试完成")
