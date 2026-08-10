"""
算法管理接口
GET /api/algorithms  — 算法包列表
"""
from typing import List
from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from database import get_db
from models.algorithm import Algorithm
from models.user import User
from auth import get_current_user
from schemas.schemas import AlgorithmResponse

router = APIRouter(prefix="/api/algorithms", tags=["算法管理"])


@router.get("", response_model=List[AlgorithmResponse])
def list_algorithms(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """获取所有算法包列表"""
    return db.query(Algorithm).all()
