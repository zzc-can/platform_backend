"""
项目配置文件
修改数据库连接信息，只需改这个文件即可
"""
import os
from urllib.parse import quote_plus

# =============================================
# 数据库配置（MySQL）
# =============================================
DB_HOST = "localhost"
DB_PORT = 3306
DB_USER = "root"
DB_PASSWORD = "123456"
DB_NAME = "ai_edge_platform"

DATABASE_URL = f"mysql+pymysql://{DB_USER}:{quote_plus(DB_PASSWORD)}@{DB_HOST}:{DB_PORT}/{DB_NAME}?charset=utf8mb4"

# =============================================
# JWT 认证配置
# =============================================
SECRET_KEY = "ai-edge-platform-secret-key-change-in-production"
ALGORITHM = "HS256"
ACCESS_TOKEN_EXPIRE_MINUTES = 480

# =============================================
# 服务配置
# =============================================
SERVER_HOST = "0.0.0.0"
SERVER_PORT = 8000

# =============================================
# 媒体文件上传目录
# =============================================
# 盒子推送的图片/视频下载后保存在此目录
UPLOAD_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "uploads")
COMPANY_UPLOAD_DIR = os.path.join(UPLOAD_DIR, "company")
STAFF_UPLOAD_DIR = os.path.join(UPLOAD_DIR, "staff")

# =============================================
# 日志配置
# =============================================
# 日志文件存放目录（项目根目录下的 logs/）
LOG_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "logs")
# 日志级别：DEBUG / INFO / WARNING / ERROR
LOG_LEVEL = os.getenv("LOG_LEVEL", "INFO")
# 日志保留天数
LOG_MAX_DAYS = int(os.getenv("LOG_MAX_DAYS", "30"))
