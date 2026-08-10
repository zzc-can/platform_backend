"""
配置盒子外发目标脚本
用法：python configure_box_uplink.py <盒子IP> <平台IP>

示例：python configure_box_uplink.py 10.10.10.100 10.10.10.232

这个脚本调用盒子的 REST API，往盒子的上发目标表里插入一条外发目标配置。
之后盒子就会自动把违规告警推送到平台的 /api/edge/violations。

盒子默认端口 5000，可用第三个参数指定：
  python configure_box_uplink.py 10.10.10.100 10.10.10.232 8080
"""
import json
import urllib.request
import urllib.error
import http.cookiejar
import sys


def configure_box_uplink(box_ip: str, platform_ip: str, box_port: int = 5000):
    box_admin_url = f"http://{box_ip}:{box_port}"

    # 1. 先尝试无需认证直接调（盒子默认 AUTH_ENABLED=0）
    headers = {"Content-Type": "application/json"}
    cookies = None

    # 2. 查询已有外发目标
    list_req = urllib.request.Request(
        f"{box_admin_url}/api/uplink/targets",
        headers=headers,
        method="GET",
    )

    need_login = False
    try:
        with urllib.request.urlopen(list_req, timeout=5) as resp:
            targets = json.loads(resp.read().decode("utf-8"))
            if isinstance(targets, dict):
                targets = targets.get("data", targets.get("targets", []))
            count = len(targets) if isinstance(targets, list) else 0
            print(f"[INFO] 当前外发目标数量: {count}")

            for t in (targets if isinstance(targets, list) else []):
                if t.get("host", "") == platform_ip:
                    print(f"[INFO] 已有指向 {platform_ip} 的目标(id={t.get('id')})，跳过")
                    return
    except urllib.error.HTTPError as e:
        if e.code in (401, 403):
            need_login = True
            print("[INFO] 盒子需要登录认证，正在登录...")
        elif e.code == 404:
            print("[ERROR] 盒子没有 /api/uplink/targets 接口，可能是旧版本")
            return
        else:
            print(f"[ERROR] 查询失败: HTTP {e.code}")
            return
    except urllib.error.URLError as e:
        print(f"[ERROR] 无法连接盒子 {box_admin_url}")
        print(f"       请确认盒子IP和端口是否正确（默认端口 5000）")
        print(f"       尝试: python configure_box_uplink.py {box_ip} {platform_ip} <端口>")
        return

    # 3. 如果需要登录，用默认账号登录
    if need_login:
        cj = http.cookiejar.CookieJar()
        opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(cj))

        login_body = json.dumps({
            "username": "admin",
            "password": "Admin1234"
        }).encode("utf-8")

        login_req = urllib.request.Request(
            f"{box_admin_url}/api/auth/login",
            data=login_body,
            headers={"Content-Type": "application/json"},
            method="POST",
        )

        try:
            with opener.open(login_req, timeout=5) as resp:
                login_result = json.loads(resp.read().decode("utf-8"))
                print(f"[INFO] 登录成功: {login_result.get('message', '')}")
        except urllib.error.HTTPError as e:
            print(f"[ERROR] 登录失败: HTTP {e.code} - {e.read().decode()}")
            return
        except Exception as e:
            print(f"[ERROR] 登录异常: {e}")
            return

        # 登录后再查一次（用同一个 session）
        list_req2 = urllib.request.Request(
            f"{box_admin_url}/api/uplink/targets",
            headers=headers,
            method="GET",
        )
        try:
            with opener.open(list_req2, timeout=5) as resp:
                targets = json.loads(resp.read().decode("utf-8"))
                if isinstance(targets, dict):
                    targets = targets.get("data", targets.get("targets", []))
                for t in (targets if isinstance(targets, list) else []):
                    if t.get("host", "") == platform_ip:
                        print(f"[INFO] 已有指向 {platform_ip} 的目标，跳过")
                        return
        except Exception as e:
            print(f"[ERROR] 登录后查询失败: {e}")
            return

        # 用 opener 发后续请求
        sender = opener
    else:
        sender = urllib.request

    # 4. 新增外发目标
    uplink_target = {
        "name": "AI边缘计算平台",
        "enabled": True,
        "protocol": "http",
        "host": platform_ip,
        "port": 8000,
        "event_endpoint": "/api/edge/violations",
        "snapshot_endpoint": "/api/edge/snapshot",
        "auth_token": "",
        "device_code": "",
        "push_mode": "realtime",
        "push_interval_seconds": 60,
        "realtime_delay_seconds": 5,
        "push_ai_events": True,
        "push_camera_info": True,
        "push_capture_time": True,
        "push_ai_event_time": True,
        "push_violation_image": True,
        "push_violation_video": True,
        "push_staff_info": False,
        "push_company_info": False,
        "remark": "推送到AI边缘计算管理平台",
    }

    body = json.dumps(uplink_target).encode("utf-8")
    create_req = urllib.request.Request(
        f"{box_admin_url}/api/uplink/targets",
        data=body,
        headers=headers,
        method="POST",
    )

    try:
        resp = sender.open(create_req, timeout=5) if isinstance(sender, urllib.request.OpenerDirector) else urllib.request.urlopen(create_req, timeout=5)
        result = json.loads(resp.read().decode("utf-8"))
        print(f"\n[SUCCESS] 外发目标创建成功!")
        print(f"  盒子 → {platform_ip}:8000/api/edge/violations  (违规事件)")
        print(f"  盒子 → {platform_ip}:8000/api/edge/snapshot  (设备快照)")
        print(f"  返回: {json.dumps(result, ensure_ascii=False)}")
    except urllib.error.HTTPError as e:
        body_err = e.read().decode()
        print(f"[ERROR] 创建失败: HTTP {e.code}")
        print(f"[ERROR] 详情: {body_err}")
    except urllib.error.URLError as e:
        print(f"[ERROR] 请求失败: {e}")


if __name__ == "__main__":
    if len(sys.argv) < 3:
        print("用法：python configure_box_uplink.py <盒子IP> <平台IP> [盒子端口]")
        print("示例：python configure_box_uplink.py 10.10.10.100 10.10.10.232")
        print("      python configure_box_uplink.py 10.10.10.100 10.10.10.232 8080")
        sys.exit(1)

    box_ip = sys.argv[1]
    platform_ip = sys.argv[2]
    box_port = int(sys.argv[3]) if len(sys.argv) > 3 else 5000

    print(f"盒子地址: http://{box_ip}:{box_port}")
    print(f"平台地址: http://{platform_ip}:8000")
    print("-" * 40)
    configure_box_uplink(box_ip, platform_ip, box_port)


