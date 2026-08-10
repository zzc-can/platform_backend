"""用户表"""
from datetime import datetime
from sqlalchemy import Column, Integer, String, DateTime, Boolean
from database import Base


class User(Base):
    __tablename__ = "users"

    id = Column(Integer, primary_key=True, autoincrement=True)
    username = Column(String(50), unique=True, nullable=False, comment="用户名")
    phone = Column(String(20), unique=True, nullable=True, comment="手机号（账号），全局唯一")
    password = Column(String(255), nullable=False, comment="密码（加密存储）")
    role_name = Column(String(50), default="", comment="角色名称（纯文本，展示用）")
    org_name = Column(String(100), default="", comment="所属组织（纯文本，展示用）")
    is_admin = Column(Boolean, default=False, comment="是否超级管理员")
    status = Column(String(20), default="启用", comment="状态：启用/禁用")
    created_at = Column(DateTime, default=datetime.now, comment="创建时间")
