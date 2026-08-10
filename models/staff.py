"""从业人员表"""
from datetime import datetime
from sqlalchemy import Column, Integer, String, DateTime, BigInteger
from database import Base


class Staff(Base):
    __tablename__ = "staff"

    id = Column(Integer, primary_key=True, autoincrement=True)
    name = Column(String(50), nullable=False, comment="姓名")
    gender = Column(String(10), default="男", comment="性别：男/女")
    id_card_no = Column(String(20), default="", comment="身份证号")
    worker_no = Column(String(50), default="", comment="工号/证件号")
    valid_start = Column(String(20), default="", comment="有效期起 YYYY-MM-DD")
    valid_until = Column(String(20), default="", comment="有效期止 YYYY-MM-DD")
    sequence_no = Column(BigInteger, comment="序号")
    certificate_photo = Column(String(255), default="", comment="证件照路径")
    face_photo = Column(String(255), default="", comment="头像照/人脸照路径")
    status = Column(String(20), default="正常", comment="状态：正常/离职")
    created_at = Column(DateTime, default=datetime.now, comment="创建时间")
    updated_at = Column(DateTime, default=datetime.now, onupdate=datetime.now, comment="更新时间")
