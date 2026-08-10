import socket
import json
import logging

# 获取日志记录器
logger = logging.getLogger(__name__)

# ================= 配置区域 =================
# ⚠️ 请在这里修改设备的实际 IP 和端口
DEVICE_IP = "192.168.1.100"
DEVICE_PORT = 8080


# ===========================================

class VoiceDeviceClient:
    def __init__(self, ip=DEVICE_IP, port=DEVICE_PORT):
        self.ip = ip
        self.port = port

    def send_command(self, data_dict: dict) -> bool:
        """
        向语音设备发送指令
        :param data_dict: 要发送的字典数据，例如 {"cmd": "GETALLINFO", "sskey": "..."}
        :return: True 表示发送成功，False 表示失败
        """
        # 1. 将字典转换为 JSON 字符串
        try:
            json_str = json.dumps(data_dict, ensure_ascii=False)
        except Exception as e:
            logger.error(f"数据转 JSON 失败: {e}")
            return False

        # 2. 按照文档协议拼接数据：长度 + \n + 内容
        # 注意：这里计算的是 JSON 字符串的长度
        payload = f"{len(json_str)}\n{json_str}"

        # 3. 创建 TCP Socket 并发送
        sock = None
        try:
            # 创建 IPv4 TCP Socket
            sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            # 设置超时时间，防止设备不在线时程序卡死 (5秒)
            sock.settimeout(5)

            logger.info(f"正在连接设备 {self.ip}:{self.port}...")
            sock.connect((self.ip, self.port))

            # 发送数据 (必须编码为 bytes)
            sock.sendall(payload.encode('utf-8'))
            logger.info(f"指令发送成功: {json_str}")

            # 可选：如果你需要接收设备的回复，可以在这里添加 sock.recv(1024)
            # 但根据通常的报警广播逻辑，发完即走即可
            response = sock.recv(1024)
            if response:
                # 把喇叭回复的二进制数据，解码成字符串并打印到日志
                logger.info(f"收到喇叭回复: {response.decode('utf-8')}")
            else:
                logger.info("喇叭没有回复任何内容")

            return True

        except socket.timeout:
            logger.error(f"连接设备超时: {self.ip}:{self.port}")
            return False
        except ConnectionRefusedError:
            logger.error(f"连接被拒绝，请检查设备是否开机或IP是否正确: {self.ip}:{self.port}")
            return False
        except Exception as e:
            logger.error(f"发送指令发生未知错误: {e}")
            return False
        finally:
            # 无论成功失败，都要关闭连接，释放资源
            if sock:
                sock.close()


# ================= 测试代码 =================
if __name__ == "__main__":
    # 实例化客户端
    client = VoiceDeviceClient()

    # 构造一个测试指令 (根据你的文档要求构造)
    test_data = {
        "cmd": "GETALLINFO",  # 假设这是一个查询指令
        "sskey": "your_secret_key_here"  # 如果有秘钥请填写
    }

    # 执行发送
    success = client.send_command(test_data)

    if success:
        print("✅ 测试通过：指令已发送")
    else:
        print("❌ 测试失败：请检查网络或配置")


#
# # 1. 获取设备信息
# get_info_data = {
#     "cmd": "GETALLINFO",
#     "sskey": "你的秘钥"
# }
#
# # 2. 播放语音
# play_data = {
#     "cmd": "PLAYOFF",
#     "filelist": ["http://你的服务器/alarm.mp3"],
#     "snlist": ["你的设备序列号"]
# }
#
# # 3. 停止播放（先试这个，不行再问厂家）
# stop_data = {
#     "cmd": "FORCESTOP",
#     "snlist": ["你的设备序列号"]
# }
#
# # 4. 设置音量
# set_vol_data = {
#     "mode": 1009,
#     "vol": 50,
#     "vols": 50,
#     "snlist": ["你的设备序列号"]
# }