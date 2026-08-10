"""
从业人员接口
"""
import os
import uuid
import time
from datetime import datetime
from fastapi import APIRouter, Depends, HTTPException, UploadFile, Query, Request
from sqlalchemy.orm import Session
from sqlalchemy import desc

from database import get_db
from models.staff import Staff
from models.user import User
from auth import get_current_user
from config import STAFF_UPLOAD_DIR

router = APIRouter(prefix="/api/staff", tags=["从业人员"])


def _remove_file(upload_dir: str, relative_path: str):
    if not relative_path:
        return
    p = os.path.join(upload_dir, os.path.basename(relative_path))
    if os.path.isfile(p):
        os.remove(p)


def _save_photo_bytes(data: bytes, orig_filename: str, prefix: str) -> str:
    if not data:
        return ""
    os.makedirs(STAFF_UPLOAD_DIR, exist_ok=True)
    ext = os.path.splitext(orig_filename or ".jpg")[1].lower()
    if ext not in (".jpg", ".jpeg", ".png"):
        ext = ".jpg"
    name = f"{prefix}_{int(time.time() * 1000)}_{uuid.uuid4().hex[:8]}{ext}"
    with open(os.path.join(STAFF_UPLOAD_DIR, name), "wb") as f:
        f.write(data)
    return f"staff/{name}"


def _pf(form, key):
    v = form.get(key)
    if v is not None and hasattr(v, "filename") and v.filename and v.filename != "undefined":
        return v
    return None


def _sf(form, key, default=""):
    """从 form 取字符串"""
    v = form.get(key)
    if v is None or hasattr(v, "filename"):
        return default
    return str(v) or default


def _serialize(s: Staff) -> dict:
    return {
        "id": s.id,
        "name": s.name,
        "gender": s.gender or "男",
        "idCardNo": s.id_card_no or "",
        "certificateNo": s.worker_no or "",
        "validStart": s.valid_start or "",
        "validUntil": s.valid_until or "",
        "sequenceNo": s.sequence_no,
        "status": 1 if s.status == "正常" else 0,
        "certificatePhoto": s.certificate_photo or "",
        "certificatePhotoUrl": f"/api/uploads/{s.certificate_photo}?t={int(time.time())}" if s.certificate_photo else "",
        "facePhoto": s.face_photo or "",
        "facePhotoUrl": f"/api/uploads/{s.face_photo}?t={int(time.time())}" if s.face_photo else "",
        "createdAt": s.created_at.strftime("%Y-%m-%d %H:%M:%S") if s.created_at else "",
        "updatedAt": s.updated_at.strftime("%Y-%m-%d %H:%M:%S") if s.updated_at else "",
    }


@router.get("")
def list_staff(
    status: str = Query(default=""),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    q = db.query(Staff).order_by(desc(Staff.id))
    if status:
        if status in ("1", "0"):
            q = q.filter(Staff.status == ("正常" if status == "1" else "离职"))
        else:
            q = q.filter(Staff.status == status)
    items = [_serialize(s) for s in q.all()]
    return {"ok": True, "count": len(items), "items": items}


@router.post("")
async def create_staff(
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    form = await request.form()

    name = _sf(form, "name")
    gender = _sf(form, "gender") or "男"
    idCardNo = _sf(form, "idCardNo")
    certificateNo = _sf(form, "certificateNo")
    validStart = _sf(form, "validStart")
    validUntil = _sf(form, "validUntil")
    sequenceNo = _sf(form, "sequenceNo")
    status = _sf(form, "status") or "1"

    cert_file = _pf(form, "certificatePhoto")
    face_file = _pf(form, "facePhoto")

    cert_path = ""
    face_path = ""
    if cert_file:
        content = await cert_file.read()
        if content:
            cert_path = _save_photo_bytes(content, cert_file.filename, "cert")
    if face_file:
        content = await face_file.read()
        if content:
            face_path = _save_photo_bytes(content, face_file.filename, "face")

    seq_no = int(sequenceNo) if sequenceNo.strip() else None
    if status in ("1", "0"):
        status_cn = "正常" if status == "1" else "离职"
    else:
        status_cn = status or "正常"
    s = Staff(
        name=name, gender=gender or "男", id_card_no=idCardNo, worker_no=certificateNo,
        valid_start=validStart, valid_until=validUntil, sequence_no=seq_no,
        status=status_cn, certificate_photo=cert_path, face_photo=face_path,
    )
    db.add(s)
    db.commit()
    db.refresh(s)
    return {"ok": True, "item": _serialize(s)}


@router.get("/{staff_id}")
def get_staff_detail(
    staff_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    s = db.query(Staff).filter(Staff.id == staff_id).first()
    if not s:
        raise HTTPException(status_code=404, detail="人员不存在")
    return {"ok": True, "item": _serialize(s)}


@router.put("/{staff_id}")
async def update_staff(
    staff_id: int,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    form = await request.form()

    name = _sf(form, "name")
    gender = _sf(form, "gender") or "男"
    idCardNo = _sf(form, "idCardNo")
    certificateNo = _sf(form, "certificateNo")
    validStart = _sf(form, "validStart")
    validUntil = _sf(form, "validUntil")
    sequenceNo = _sf(form, "sequenceNo")
    status = _sf(form, "status") or "1"
    clearCert = _sf(form, "clearCertificate") in ("true", "1", "True")
    clearFaceVal = _sf(form, "clearFace") in ("true", "1", "True")

    cert_file = _pf(form, "certificatePhoto")
    face_file = _pf(form, "facePhoto")

    s = db.query(Staff).filter(Staff.id == staff_id).first()
    if not s:
        raise HTTPException(status_code=404, detail="人员不存在")
    s.name = name
    s.gender = gender or "男"
    s.id_card_no = idCardNo
    s.worker_no = certificateNo
    s.valid_start = validStart
    s.valid_until = validUntil
    s.sequence_no = int(sequenceNo) if sequenceNo.strip() else None
    if status in ("1", "0"):
        s.status = "正常" if status == "1" else "离职"
    else:
        s.status = status or "正常"

    # 三种删除方式：1) clearCertificate=true  2) 传文件覆盖  3) 传空字符串
    if clearCert:
        if s.certificate_photo:
            _remove_file(STAFF_UPLOAD_DIR, s.certificate_photo)
        s.certificate_photo = ""
    elif cert_file:
        content = await cert_file.read()
        if content:
            if s.certificate_photo:
                _remove_file(STAFF_UPLOAD_DIR, s.certificate_photo)
            s.certificate_photo = _save_photo_bytes(content, cert_file.filename, "cert")
    elif s.certificate_photo and form.get("certificatePhoto") is not None:
        # 前端不发 clearCertificate，而是发 certificatePhoto=空字符串 表示删除
        raw = form.get("certificatePhoto")
        if not hasattr(raw, "filename") and str(raw).strip() == "":
            _remove_file(STAFF_UPLOAD_DIR, s.certificate_photo)
            s.certificate_photo = ""

    if clearFaceVal:
        if s.face_photo:
            _remove_file(STAFF_UPLOAD_DIR, s.face_photo)
        s.face_photo = ""
    elif face_file:
        content = await face_file.read()
        if content:
            if s.face_photo:
                _remove_file(STAFF_UPLOAD_DIR, s.face_photo)
            s.face_photo = _save_photo_bytes(content, face_file.filename, "face")
    elif s.face_photo and form.get("facePhoto") is not None:
        raw = form.get("facePhoto")
        if not hasattr(raw, "filename") and str(raw).strip() == "":
            _remove_file(STAFF_UPLOAD_DIR, s.face_photo)
            s.face_photo = ""

    s.updated_at = datetime.now()
    db.commit()
    return {"ok": True, "item": _serialize(s)}


@router.delete("/{staff_id}")
def delete_staff(
    staff_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    s = db.query(Staff).filter(Staff.id == staff_id).first()
    if not s:
        raise HTTPException(status_code=404, detail="人员不存在")
    for photo in (s.certificate_photo, s.face_photo):
        if photo:
            p = os.path.join(STAFF_UPLOAD_DIR, os.path.basename(photo))
            if os.path.isfile(p):
                os.remove(p)
    db.delete(s)
    db.commit()
    return {"ok": True, "message": "删除成功"}
