from sqlalchemy import create_engine, text
from urllib.parse import quote_plus

DB_HOST = "localhost"
DB_PORT = 3306
DB_USER = "root"
DB_PASSWORD = "123456"
DB_NAME = "ai_edge_platform"

DATABASE_URL = f"mysql+pymysql://{DB_USER}:{quote_plus(DB_PASSWORD)}@{DB_HOST}:{DB_PORT}/{DB_NAME}?charset=utf8mb4"

engine = create_engine(DATABASE_URL)

with engine.connect() as conn:
    print("更新前：")
    result = conn.execute(text("SELECT id, name, ip, port FROM devices"))
    for row in result:
        print(f"  {row}")

    conn.execute(text("UPDATE devices SET port = 5000"))
    conn.commit()

    print("\n更新后：")
    result = conn.execute(text("SELECT id, name, ip, port FROM devices"))
    for row in result:
        print(f"  {row}")

    print("\n✅ 端口已更新为 5000")
