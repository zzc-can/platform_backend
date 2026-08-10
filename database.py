"""
数据库连接管理
创建引擎、会话工厂、以及所有表的基类
"""
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker, DeclarativeBase
from config import DATABASE_URL

# 创建数据库引擎
engine = create_engine(
    DATABASE_URL,
    pool_size=30,        # 连接池大小：10 → 30
    max_overflow=40,     # 允许超出的连接数：默认10 → 40
    pool_recycle=3600,
    pool_pre_ping=True,
    echo=False,
)

# 创建会话工厂（每个请求用一个会话）
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)


# 所有模型的基类
class Base(DeclarativeBase):
    pass


def get_db():
    """
    获取数据库会话（FastAPI依赖注入用）
    每次API请求自动获取一个会话，请求结束后自动关闭
    """
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def init_db():
    """
    初始化数据库：创建所有表
    程序启动时自动调用
    """
    Base.metadata.create_all(bind=engine)
