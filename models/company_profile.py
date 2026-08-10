"""企业介绍表 — 企业信息（含营业执照、公司照片等，仅保留一条）"""
from datetime import datetime
from sqlalchemy import Column, Integer, String, DateTime, Text
from database import Base


class CompanyProfile(Base):
    __tablename__ = "company_profiles"

    id = Column(Integer, primary_key=True, autoincrement=True)
    company_name = Column(String(100), nullable=False, comment="企业名称")
    social_credit_code = Column(String(64), default="", comment="社会信用代码")
    license_no = Column(String(64), default="", comment="许可证编号")
    license_valid_from = Column(String(20), default="", comment="许可证有效期起 YYYY-MM-DD")
    license_valid_to = Column(String(20), default="", comment="许可证有效期止 YYYY-MM-DD")
    license_category = Column(String(100), default="", comment="许可证类别")
    company_description = Column(Text, default="", comment="企业简介")
    company_photo = Column(String(255), default="", comment="企业照片路径")
    created_at = Column(DateTime, default=datetime.now, comment="创建时间")
    updated_at = Column(DateTime, default=datetime.now, onupdate=datetime.now, comment="更新时间")
