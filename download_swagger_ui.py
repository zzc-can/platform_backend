"""
一次性下载 Swagger UI 静态文件到本地
在有外网的网络环境下运行一次即可：python download_swagger_ui.py
"""
import os
import urllib.request

STATIC_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static")

FILES = {
    "swagger-ui.css": "https://cdn.jsdelivr.net/npm/swagger-ui-dist@5/swagger-ui.css",
    "swagger-ui-bundle.js": "https://cdn.jsdelivr.net/npm/swagger-ui-dist@5/swagger-ui-bundle.js",
}

os.makedirs(STATIC_DIR, exist_ok=True)

for filename, url in FILES.items():
    filepath = os.path.join(STATIC_DIR, filename)
    print(f"下载中: {url}")
    urllib.request.urlretrieve(url, filepath)
    size_kb = round(os.path.getsize(filepath) / 1024, 1)
    print(f"  已保存: {filepath} ({size_kb} KB)")

print("\n✅ 完成！Swagger UI 文件已下载，重启后端即可离线使用 /docs。")
