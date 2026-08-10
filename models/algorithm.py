"""算法包表"""
from sqlalchemy import Column, Integer, String
from database import Base


class Algorithm(Base):
    __tablename__ = "algorithms"

    id = Column(Integer, primary_key=True, autoincrement=True)
    name = Column(String(100), nullable=False, comment="算法名称")
    version = Column(String(20), nullable=False, comment="版本号")
    scene = Column(String(200), comment="适用场景描述")
    status = Column(String(20), default="运行中", comment="运行状态")



