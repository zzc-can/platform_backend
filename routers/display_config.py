"""
展示配置接口 — 场景布局、头部名称、企业介绍
（与盒子返回格式一致：{ok, item/items, count}，驼峰字段）
"""
import os
import uuid
import time
from datetime import datetime
from fastapi import APIRouter, Depends, HTTPException, UploadFile, Request
from sqlalchemy.orm import Session
from sqlalchemy import desc
from models.app_logo import AppLogo
from database import get_db
from models.display_config import DisplayConfig
from models.home_header_name import HomeHeaderName
from models.company_profile import CompanyProfile
from models.user import User
from auth import get_current_user
from config import COMPANY_UPLOAD_DIR

router = APIRouter(prefix="/api/display-config", tags=["展示配置"])


def _remove_company_file(relative_path: str):
    """删除磁盘上的企业图片"""
    if not relative_path:
        return
    p = os.path.join(COMPANY_UPLOAD_DIR, os.path.basename(relative_path))
    if os.path.isfile(p):
        os.remove(p)


def _pf(form, key):
    v = form.get(key)
    if v is not None and hasattr(v, "filename") and v.filename and v.filename != "undefined":
        return v
    return None


def _sf(form, key, default=""):
    """从 form 取字符串（跳过文件字段）"""
    v = form.get(key)
    if v is None or hasattr(v, "filename"):
        return default
    return str(v) or default


def _save_company_photo_bytes(data: bytes, orig_filename: str) -> str:
    """保存企业图片（接收 bytes，与 staff._save_photo_bytes 一致）"""
    if not data:
        return ""
    os.makedirs(COMPANY_UPLOAD_DIR, exist_ok=True)
    ext = os.path.splitext(orig_filename or ".jpg")[1].lower()
    if ext not in (".jpg", ".jpeg", ".png"):
        ext = ".jpg"
    name = f"company_{int(time.time() * 1000)}_{uuid.uuid4().hex[:8]}{ext}"
    with open(os.path.join(COMPANY_UPLOAD_DIR, name), "wb") as f:
        f.write(data)
    return f"company/{name}"


def _serialize_cp(cp):
    if not cp:
        return None
    return {
        "id": cp.id,
        "companyName": cp.company_name,
        "socialCreditCode": cp.social_credit_code,
        "licenseNo": cp.license_no,
        "licenseValidFrom": cp.license_valid_from,
        "licenseValidTo": cp.license_valid_to,
        "licenseCategory": cp.license_category,
        "companyDescription": cp.company_description,
        "companyPhoto": cp.company_photo or "",
        "companyPhotoUrl": f"/api/uploads/{cp.company_photo}?t={int(time.time())}" if cp.company_photo else "",
        "createdAt": cp.created_at.strftime("%Y-%m-%d %H:%M:%S") if cp.created_at else "",
        "updatedAt": cp.updated_at.strftime("%Y-%m-%d %H:%M:%S") if cp.updated_at else "",
    }


def _serialize_header(h) -> dict:
    return {
        "id": h.id,
        "headerName": h.header_name,
        "isHomeSelected": h.is_home_selected,
        "createdAt": h.created_at.strftime("%Y-%m-%d %H:%M:%S") if h.created_at else "",
        "updatedAt": h.updated_at.strftime("%Y-%m-%d %H:%M:%S") if h.updated_at else "",
    }


# ==========================================
# 1. 展示配置（聚合）
# ==========================================
@router.get("")
def get_display_config(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    dc = db.query(DisplayConfig).filter(DisplayConfig.id == 1).first()
    headers = db.query(HomeHeaderName).order_by(desc(HomeHeaderName.is_home_selected), desc(HomeHeaderName.id)).all()
    selected = next((h for h in headers if h.is_home_selected), None)
    cp = _serialize_cp(db.query(CompanyProfile).order_by(desc(CompanyProfile.id)).first())

    return {
        "ok": True,
        "item": {
            "homeTitle": selected.header_name if selected else (dc.home_title if dc else "AI智能监控平台"),
            "pagePreviewLayout": dc.page_preview_layout if dc else 1,
            "marqueeText": dc.marquee_text if dc else "",
            "selectedHeaderId": selected.id if selected else None,
            "headerNames": [_serialize_header(h) for h in headers],
            "companyProfile": cp,
            "companyProfiles": [cp] if cp else [],
            "selectedCompanyProfileId": cp["id"] if cp else None,
            "companyProfileCount": 1 if cp else 0,
            "orgName": cp["companyName"] if cp else "",
            "orgDescription": cp["companyDescription"] if cp else "",
            "updatedAt": dc.updated_at.strftime("%Y-%m-%d %H:%M:%S") if dc else "",
        },
    }


@router.put("")
async def update_display_config(
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    import json as _json
    raw = await request.body()
    try:
        data = _json.loads(raw) if raw else {}
    except Exception:
        data = {}
    page_preview_layout = data.get("pagePreviewLayout")
    marquee_text = data.get("marqueeText") or data.get("marquee_text") or ""
    selected_header_id = data.get("selectedHeaderId")

    dc = db.query(DisplayConfig).filter(DisplayConfig.id == 1).first()
    if not dc:
        dc = DisplayConfig(id=1)
        db.add(dc)
    if page_preview_layout is not None:
        dc.page_preview_layout = int(page_preview_layout)
    if marquee_text is not None:
        dc.marquee_text = marquee_text
    if selected_header_id is not None:
        sid = int(selected_header_id)
        db.query(HomeHeaderName).update({"is_home_selected": False}, synchronize_session=False)
        db.query(HomeHeaderName).filter(HomeHeaderName.id == sid).update(
            {"is_home_selected": True}, synchronize_session=False
        )
    dc.updated_at = datetime.now()
    db.commit()
    return get_display_config(current_user, db)


# ==========================================
# 2. 头部名称 CRUD
# ==========================================
@router.get("/header-names")
def list_header_names(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    headers = db.query(HomeHeaderName).order_by(desc(HomeHeaderName.is_home_selected), desc(HomeHeaderName.id)).all()
    items = [_serialize_header(h) for h in headers]
    return {"ok": True, "count": len(items), "items": items}


@router.post("/header-names")
async def create_header_name(
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    import json as _json
    raw = await request.body()
    try:
        body = _json.loads(raw) if raw else {}
    except Exception:
        body = {}
    header_name = body.get("headerName") or body.get("header_name")
    is_home_selected = body.get("isHomeSelected", body.get("is_home_selected", False))
    if not header_name:
        raise HTTPException(status_code=422, detail="headerName 不能为空")
    if is_home_selected:
        db.query(HomeHeaderName).update({"is_home_selected": False}, synchronize_session=False)
    h = HomeHeaderName(header_name=header_name, is_home_selected=bool(is_home_selected))
    db.add(h)
    db.commit()
    db.refresh(h)
    return {"ok": True, "item": _serialize_header(h)}


@router.get("/header-names/{header_id}")
def get_header_name(
    header_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    h = db.query(HomeHeaderName).filter(HomeHeaderName.id == header_id).first()
    if not h:
        raise HTTPException(status_code=404, detail="头部名称不存在")
    return {"ok": True, "item": _serialize_header(h)}


@router.put("/header-names/{header_id}")
async def update_header_name(
    header_id: int,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    import json as _json
    raw = await request.body()
    try:
        body = _json.loads(raw) if raw else {}
    except Exception:
        body = {}
    header_name = body.get("headerName") or body.get("header_name")
    is_home_selected = body.get("isHomeSelected", body.get("is_home_selected", False))
    h = db.query(HomeHeaderName).filter(HomeHeaderName.id == header_id).first()
    if not h:
        raise HTTPException(status_code=404, detail="头部名称不存在")
    if not header_name:
        raise HTTPException(status_code=422, detail="headerName 不能为空")
    if is_home_selected:
        db.query(HomeHeaderName).update({"is_home_selected": False}, synchronize_session=False)
    h.header_name = header_name
    h.is_home_selected = bool(is_home_selected)
    h.updated_at = datetime.now()
    db.commit()
    return {"ok": True, "item": _serialize_header(h)}


@router.delete("/header-names/{header_id}")
def delete_header_name(
    header_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    h = db.query(HomeHeaderName).filter(HomeHeaderName.id == header_id).first()
    if not h:
        raise HTTPException(status_code=404, detail="头部名称不存在")
    was_selected = h.is_home_selected
    db.delete(h)
    if was_selected:
        fallback = db.query(HomeHeaderName).order_by(desc(HomeHeaderName.id)).first()
        if fallback:
            fallback.is_home_selected = True
    db.commit()
    return {"ok": True, "message": "删除成功"}


# ==========================================
# 3. 企业介绍
# ==========================================
@router.get("/company-profiles")
def get_company_profile(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    cp = _serialize_cp(db.query(CompanyProfile).order_by(desc(CompanyProfile.id)).first())
    return {"ok": True, "count": 1 if cp else 0, "item": cp}


@router.put("/company-profiles")
async def upsert_company_profile(
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    try:
        form = await request.form()
    except Exception:
        return {"ok": False, "message": "上传中断，请重试"}
    # DEBUG
    print(f"[DEBUG company PUT] form keys: {list(form.keys())}")
    for k in form.keys():
        v = form.get(k)
        tag = "FILE" if hasattr(v, "filename") else "STR"
        val = v.filename if tag == "FILE" else str(v)[:100]
        print(f"  {k} ({tag}) = {val}")

    companyName = _sf(form, "companyName") or _sf(form, "company_name") or ""
    socialCreditCode = _sf(form, "socialCreditCode") or _sf(form, "social_credit_code") or ""
    licenseNo = _sf(form, "licenseNo") or _sf(form, "license_no") or ""
    licenseValidFrom = _sf(form, "licenseValidFrom") or _sf(form, "license_valid_from") or ""
    licenseValidTo = _sf(form, "licenseValidTo") or _sf(form, "license_valid_to") or ""
    licenseCategory = _sf(form, "licenseCategory") or _sf(form, "license_category") or ""
    companyDescription = _sf(form, "companyDescription") or _sf(form, "company_description") or ""
    clear_photo = _sf(form, "clearPhoto") in ("true", "1", "True")

    photo_file = _pf(form, "companyPhoto") or _pf(form, "company_photo")

    if not companyName:
        raise HTTPException(status_code=422, detail="companyName 不能为空")

    existing = db.query(CompanyProfile).order_by(desc(CompanyProfile.id)).first()
    old_photo = existing.company_photo or "" if existing else ""

    company_photo_result = None
    if clear_photo:
        if old_photo:
            _remove_company_file(old_photo)
        company_photo_result = ""
    elif photo_file:
        content = await photo_file.read()
        if content:
            if old_photo:
                _remove_company_file(old_photo)
            company_photo_result = _save_company_photo_bytes(content, photo_file.filename or "photo.jpg")
    elif old_photo and form.get("companyPhoto") is not None:
        raw = form.get("companyPhoto")
        if not hasattr(raw, "filename") and str(raw).strip() == "":
            _remove_company_file(old_photo)
            company_photo_result = ""

    if existing:
        existing.company_name = companyName
        existing.social_credit_code = socialCreditCode
        existing.license_no = licenseNo
        existing.license_valid_from = licenseValidFrom
        existing.license_valid_to = licenseValidTo
        existing.license_category = licenseCategory
        existing.company_description = companyDescription
        if company_photo_result is not None:
            existing.company_photo = company_photo_result
        existing.updated_at = datetime.now()
        db.commit()
        return {"ok": True, "item": _serialize_cp(existing)}
    else:
        cp = CompanyProfile(
            company_name=companyName,
            social_credit_code=socialCreditCode,
            license_no=licenseNo,
            license_valid_from=licenseValidFrom,
            license_valid_to=licenseValidTo,
            license_category=licenseCategory,
            company_description=companyDescription,
            company_photo=company_photo_result or "",
        )
        db.add(cp)
        db.commit()
        db.refresh(cp)
        return {"ok": True, "item": _serialize_cp(cp)}



# ==========================================
# 4. Logo配置
# ==========================================
@router.get("/logo")
def get_logo(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """获取系统logo"""
    logo = db.query(AppLogo).filter(AppLogo.id == 1).first()
    logo_path = logo.logo_path if logo else ""
    return {
        "ok": True,
        "item": {
            "logoUrl": f"/api/uploads/{logo_path}?t={int(time.time())}" if logo_path else "",
            "updatedAt": logo.updated_at.strftime("%Y-%m-%d %H:%M:%S") if logo and logo.updated_at else "",
        },
    }


@router.put("/logo")
async def upsert_logo(
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """上传/替换/删除系统logo"""
    form = await request.form()
    file = form.get("file")
    clear_logo = form.get("clearLogo") in ("true", "1", "True")

    logo = db.query(AppLogo).filter(AppLogo.id == 1).first()
    old_path = logo.logo_path if logo else ""

    new_path = None

    if clear_logo:
        # 清空logo
        if old_path:
            _remove_company_file(old_path)
        new_path = ""

    elif file and hasattr(file, "filename") and file.filename:
        # 上传/替换logo
        content = await file.read()
        if content:
            if old_path:
                _remove_company_file(old_path)
            new_path = _save_company_photo_bytes(content, file.filename or "logo.png")

    if new_path is not None:
        if logo:
            logo.logo_path = new_path
            logo.updated_at = datetime.now()
        else:
            logo = AppLogo(id=1, logo_path=new_path)
            db.add(logo)
        db.commit()

    # 重新读取最新值
    logo = db.query(AppLogo).filter(AppLogo.id == 1).first()
    logo_path = logo.logo_path if logo else ""
    return {
        "ok": True,
        "item": {
            "logoUrl": f"/api/uploads/{logo_path}?t={int(time.time())}" if logo_path else "",
            "updatedAt": logo.updated_at.strftime("%Y-%m-%d %H:%M:%S") if logo and logo.updated_at else "",
        },
    }