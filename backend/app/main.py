"""토목설계 현장조사 통합 GIS - API 서버."""
import json
import re
import shutil
import uuid
from pathlib import Path

import httpx
from fastapi import Depends, FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from . import alignment as al
from . import auth
from . import crs as crsmod
from . import dxf_service, photo_service
from .config import DATA_DIR, FRONTEND_DIST, SUPPORTED_CRS, VWORLD_API_KEY, VWORLD_DOMAIN
from .db import (CadFile, CadLayer, EditLog, Photo, Project, StationProfile, SurveyRecord,
                 get_session, init_db)

app = FastAPI(title="토목설계 현장조사 통합 GIS", version="0.2.0")
init_db()


# ---------------------------------------------------------------- 접속 인증
@app.middleware("http")
async def require_login(request: Request, call_next):
    path = request.url.path
    if auth.enabled() and path.startswith("/api/") and path not in auth.PUBLIC_API:
        if not auth.verify_token(request.cookies.get(auth.COOKIE)):
            return JSONResponse({"detail": "로그인이 필요합니다.", "auth": "required"}, status_code=401)
    return await call_next(request)


class LoginIn(BaseModel):
    password: str = Field(max_length=200)
    remember: bool = True


@app.get("/api/auth/status")
def auth_status(request: Request):
    return {"required": auth.enabled(),
            "authenticated": auth.verify_token(request.cookies.get(auth.COOKIE))}


@app.post("/api/auth/login")
def auth_login(body: LoginIn, request: Request):
    ip = request.client.host if request.client else "?"
    if not auth.enabled():
        return {"ok": True, "required": False}
    wait = auth.locked_seconds(ip)
    if wait:
        raise HTTPException(429, f"로그인 실패가 반복되어 잠시 차단되었습니다. {wait // 60 + 1}분 후 다시 시도하십시오.")
    if not auth.check_password(body.password):
        auth.record_fail(ip)
        raise HTTPException(401, "비밀번호가 올바르지 않습니다.")
    auth.clear_fails(ip)
    resp = JSONResponse({"ok": True})
    resp.set_cookie(auth.COOKIE, auth.issue_token(), max_age=auth.MAX_AGE if body.remember else None,
                    httponly=True, samesite="lax", secure=request.url.scheme == "https", path="/")
    return resp


@app.post("/api/auth/logout")
def auth_logout():
    resp = JSONResponse({"ok": True})
    resp.delete_cookie(auth.COOKIE, path="/")
    return resp

MAX_DXF_MB = 300
MAX_PHOTO_MB = 60


# ---------------------------------------------------------------- 공통
def _project(s: Session, pid: int) -> Project:
    p = s.get(Project, pid)
    if not p:
        raise HTTPException(404, "프로젝트가 없습니다.")
    return p


def _pdir(pid: int, *parts: str) -> Path:
    d = DATA_DIR / "projects" / str(pid)
    for p in parts:
        d = d / p
    d.mkdir(parents=True, exist_ok=True)
    return d


def _safe_name(name: str) -> str:
    name = Path(name or "file").name
    return re.sub(r'[\\/:*?"<>|\x00-\x1f]', "_", name)[:150] or "file"


def _save_upload(up: UploadFile, dest: Path, max_mb: int) -> None:
    size = 0
    with open(dest, "wb") as f:
        while chunk := up.file.read(1 << 20):
            size += len(chunk)
            if size > max_mb * 1024 * 1024:
                f.close()
                dest.unlink(missing_ok=True)
                raise HTTPException(413, f"파일 용량 초과(최대 {max_mb} MB): {up.filename}")
            f.write(chunk)


def _log(s: Session, entity: str, eid: int, action: str, before=None, after=None):
    s.add(EditLog(entity=entity, entity_id=eid, action=action, before=before, after=after))


# ---------------------------------------------------------------- 설정
@app.get("/api/config")
def config():
    return {
        "crs": [{"code": k, "name": v} for k, v in SUPPORTED_CRS.items()],
        "vworld": bool(VWORLD_API_KEY),
        "version": app.version,
    }


# ---------------------------------------------------------------- 프로젝트
class ProjectIn(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    business_name: str = ""
    location: str = ""
    crs: str = "EPSG:5186"
    base_map: str = "osm"


def _project_out(p: Project) -> dict:
    return {"id": p.id, "name": p.name, "business_name": p.business_name, "location": p.location,
            "crs": p.crs, "base_map": p.base_map, "created_at": p.created_at.isoformat()}


@app.get("/api/projects")
def list_projects(s: Session = Depends(get_session)):
    return [_project_out(p) for p in s.scalars(select(Project).order_by(Project.id.desc()))]


@app.post("/api/projects")
def create_project(body: ProjectIn, s: Session = Depends(get_session)):
    try:
        crsmod.check_crs(body.crs)
    except crsmod.CRSError as e:
        raise HTTPException(400, str(e))
    if body.crs in ("EPSG:4326", "EPSG:3857"):
        raise HTTPException(400, "프로젝트 좌표계는 STA·거리 계산을 위해 평면직각좌표계(5185~5188, 5179)를 사용해야 합니다.")
    p = Project(**body.model_dump())
    s.add(p)
    s.commit()
    return _project_out(p)


@app.get("/api/projects/{pid}")
def get_project(pid: int, s: Session = Depends(get_session)):
    return _project_out(_project(s, pid))


# ---------------------------------------------------------------- DXF
def _cad_out(s: Session, c: CadFile) -> dict:
    layers = s.scalars(select(CadLayer).where(CadLayer.cad_file_id == c.id).order_by(CadLayer.name)).all()
    return {
        "id": c.id, "project_id": c.project_id, "filename": c.filename, "version": c.version,
        "source_crs": c.source_crs, "swap_xy": c.swap_xy, "bbox_wgs84": c.bbox_wgs84,
        "bbox_source": c.bbox_source, "stats": c.stats, "warnings": c.warnings,
        "uploaded_at": c.uploaded_at.isoformat(),
        "layers": [{"id": l.id, "name": l.name, "color": l.color, "feature_count": l.feature_count,
                    "url": f"/api/cad/{c.id}/layers/{l.id}.geojson"} for l in layers],
    }


@app.post("/api/projects/{pid}/cad")
def upload_cad(pid: int, file: UploadFile = File(...), source_crs: str = Form(""),
               swap_xy: bool = Form(False), s: Session = Depends(get_session)):
    p = _project(s, pid)
    name = _safe_name(file.filename)
    if not name.lower().endswith(".dxf"):
        raise HTTPException(400, "DXF 파일만 업로드할 수 있습니다. DWG는 Civil 3D에서 DXF로 저장 후 업로드하십시오.")
    try:
        source_crs = crsmod.check_crs(source_crs or p.crs)
    except crsmod.CRSError as e:
        raise HTTPException(400, str(e))
    prev = s.scalars(select(CadFile).where(CadFile.project_id == pid, CadFile.filename == name)).all()
    version = max((c.version for c in prev), default=0) + 1
    key = uuid.uuid4().hex[:12]
    orig = _pdir(pid, "cad", "original") / f"{key}_{name}"
    _save_upload(file, orig, MAX_DXF_MB)
    out_dir = _pdir(pid, "cad", "derived", key)
    try:
        res = dxf_service.convert(orig, out_dir, source_crs, swap_xy)
    except (dxf_service.DxfError, crsmod.CRSError) as e:
        orig.unlink(missing_ok=True)
        shutil.rmtree(out_dir, ignore_errors=True)
        raise HTTPException(400, str(e))
    except Exception as e:  # 진단용: 원인을 화면에 표시하고 서버 창에 상세 기록
        import logging
        logging.getLogger("fieldgis").exception("DXF 변환 실패: %s", name)
        orig.unlink(missing_ok=True)
        shutil.rmtree(out_dir, ignore_errors=True)
        raise HTTPException(500, f"DXF 처리 중 오류({e.__class__.__name__}): {e}")
    c = CadFile(project_id=pid, filename=name, version=version, stored_path=str(orig),
                source_crs=source_crs, swap_xy=swap_xy, bbox_wgs84=res["bbox_wgs84"],
                bbox_source=res["bbox_source"], stats=res["stats"], warnings=res["warnings"])
    s.add(c)
    s.flush()
    for l in res["layers"]:
        s.add(CadLayer(cad_file_id=c.id, **l))
    _log(s, "cad_file", c.id, "upload", after={"filename": name, "version": version, "crs": source_crs})
    s.commit()
    return _cad_out(s, c)


@app.get("/api/projects/{pid}/cad")
def list_cad(pid: int, s: Session = Depends(get_session)):
    _project(s, pid)
    cs = s.scalars(select(CadFile).where(CadFile.project_id == pid).order_by(CadFile.id.desc())).all()
    return [_cad_out(s, c) for c in cs]


@app.get("/api/cad/{cid}/layers/{lid}.geojson")
def cad_layer_geojson(cid: int, lid: int, s: Session = Depends(get_session)):
    l = s.get(CadLayer, lid)
    if not l or l.cad_file_id != cid:
        raise HTTPException(404, "레이어가 없습니다.")
    return FileResponse(l.geojson_path, media_type="application/geo+json")


@app.get("/api/cad/{cid}/original")
def cad_original(cid: int, s: Session = Depends(get_session)):
    c = s.get(CadFile, cid)
    if not c:
        raise HTTPException(404)
    return FileResponse(c.stored_path, filename=c.filename)


# ---------------------------------------------------------------- 중심선(STA)
class AlignmentIn(BaseModel):
    cad_file_id: int
    handle: str
    name: str = "중심선"
    start_sta: float = 0.0
    reversed: bool = False


def _alignment_out(a: StationProfile) -> dict:
    return {"id": a.id, "project_id": a.project_id, "name": a.name, "cad_file_id": a.cad_file_id,
            "handle": a.entity_handle, "layer": a.layer, "crs": a.crs, "start_sta": a.start_sta,
            "end_sta": a.start_sta + a.length, "length": a.length, "reversed": a.reversed,
            "start_sta_text": al.format_sta(a.start_sta),
            "end_sta_text": al.format_sta(a.start_sta + a.length),
            "geometry": {"type": "LineString", "coordinates": a.coords_wgs84}}


@app.post("/api/projects/{pid}/alignments")
def create_alignment(pid: int, body: AlignmentIn, s: Session = Depends(get_session)):
    p = _project(s, pid)
    c = s.get(CadFile, body.cad_file_id)
    if not c or c.project_id != pid:
        raise HTTPException(404, "도면이 없습니다.")
    try:
        doc, _ = dxf_service.read_doc(c.stored_path)  # 원본 DXF에서 재추출(원본 좌표 기준)
        pts, layer = dxf_service.flatten_entity_by_handle(doc, body.handle)
    except dxf_service.DxfError as e:
        raise HTTPException(400, str(e))
    if c.swap_xy:
        pts = [[q[1], q[0]] for q in pts]
    if c.source_crs != p.crs:
        tr = crsmod.transformer(c.source_crs, p.crs)
        xs, ys = tr.transform([q[0] for q in pts], [q[1] for q in pts])
        pts = [[a, b] for a, b in zip(xs, ys)]
    if body.reversed:
        pts = pts[::-1]
    try:
        pts = [list(q) for q in al.clean_coords(pts)]
    except ValueError as e:
        raise HTTPException(400, str(e))
    tr84 = crsmod.transformer(p.crs, "EPSG:4326")
    lons, lats = tr84.transform([q[0] for q in pts], [q[1] for q in pts])
    a = StationProfile(project_id=pid, name=body.name, cad_file_id=c.id, entity_handle=body.handle,
                       layer=layer, crs=p.crs, start_sta=body.start_sta, reversed=body.reversed,
                       coords=pts, coords_wgs84=[[x, y] for x, y in zip(lons, lats)],
                       length=al.polyline_length(pts))
    s.add(a)
    s.flush()
    _log(s, "station_profile", a.id, "create", after=body.model_dump())
    s.commit()
    return _alignment_out(a)


@app.get("/api/projects/{pid}/alignments")
def list_alignments(pid: int, s: Session = Depends(get_session)):
    _project(s, pid)
    return [_alignment_out(a) for a in
            s.scalars(select(StationProfile).where(StationProfile.project_id == pid).order_by(StationProfile.id))]


class AlignmentPatch(BaseModel):
    name: str | None = None
    start_sta: float | None = None


@app.patch("/api/alignments/{aid}")
def patch_alignment(aid: int, body: AlignmentPatch, s: Session = Depends(get_session)):
    a = s.get(StationProfile, aid)
    if not a:
        raise HTTPException(404)
    before = {"name": a.name, "start_sta": a.start_sta}
    if body.name is not None:
        a.name = body.name
    if body.start_sta is not None:
        a.start_sta = body.start_sta
    _log(s, "station_profile", a.id, "update", before, {"name": a.name, "start_sta": a.start_sta})
    s.commit()
    return _alignment_out(a)


def _station(a: StationProfile, lon: float, lat: float) -> dict:
    x, y = crsmod.from_wgs84(a.crs, lon, lat)
    r = al.station_of(a.coords, x, y, a.start_sta).as_dict()
    r["x"], r["y"] = round(x, 3), round(y, 3)
    nlon, nlat = crsmod.to_wgs84(a.crs, *r["nearest"])
    r["nearest_wgs84"] = [nlon, nlat]
    r["alignment_id"] = a.id
    r["crs"] = a.crs
    return r


@app.get("/api/alignments/{aid}/station")
def station(aid: int, lon: float, lat: float, s: Session = Depends(get_session)):
    a = s.get(StationProfile, aid)
    if not a:
        raise HTTPException(404, "선형이 없습니다.")
    if not (-180 <= lon <= 180 and -90 <= lat <= 90):
        raise HTTPException(400, "좌표 범위 오류")
    return _station(a, lon, lat)


# ---------------------------------------------------------------- 사진
def _photo_out(ph: Photo) -> dict:
    return {"id": ph.id, "project_id": ph.project_id, "filename": ph.filename, "lon": ph.lon, "lat": ph.lat,
            "altitude": ph.altitude, "location_source": ph.location_source,
            "exif_lon": ph.exif_lon, "exif_lat": ph.exif_lat, "taken_at": ph.taken_at,
            "direction": ph.direction, "direction_ref": ph.direction_ref,
            "direction_true": ph.direction_true, "declination": ph.declination, "gps_error": ph.gps_error,
            "width": ph.width,
            "height": ph.height, "camera": ph.camera, "uploaded_at": ph.uploaded_at.isoformat(),
            "preview_url": f"/api/photos/{ph.id}/preview", "thumb_url": f"/api/photos/{ph.id}/thumb",
            "original_url": f"/api/photos/{ph.id}/original"}


def _ingest_photo(s: Session, pid: int, up: UploadFile, source: str = "exif") -> tuple[Photo | None, dict]:
    name = _safe_name(up.filename)
    ext = Path(name).suffix.lower()
    if ext not in photo_service.ALLOWED_EXT:
        return None, {"filename": name, "error": "지원하지 않는 형식(JPG, JPEG, HEIC만 가능)"}
    key = uuid.uuid4().hex[:12]
    orig = _pdir(pid, "photos", "original") / f"{key}{ext}"
    prev = _pdir(pid, "photos", "preview") / f"{key}.jpg"
    thumb = _pdir(pid, "photos", "thumb") / f"{key}.jpg"
    try:
        _save_upload(up, orig, MAX_PHOTO_MB)
    except HTTPException as e:
        return None, {"filename": name, "error": e.detail}
    digest = photo_service.sha256_of(orig)
    dup = s.scalars(select(Photo).where(Photo.project_id == pid, Photo.sha256 == digest)).first()
    if dup:
        orig.unlink(missing_ok=True)
        return None, {"filename": name, "error": f"이미 등록된 사진입니다(ID {dup.id}, {dup.filename})", "duplicate_of": dup.id}
    try:
        meta = photo_service.process(orig, prev, thumb)
    except photo_service.PhotoError as e:
        orig.unlink(missing_ok=True)
        return None, {"filename": name, "error": str(e)}
    has_gps = meta["lon"] is not None
    ph = Photo(project_id=pid, filename=name, sha256=digest, original_path=str(orig), preview_path=str(prev),
               thumb_path=str(thumb), lon=meta["lon"], lat=meta["lat"], exif_lon=meta["lon"],
               exif_lat=meta["lat"], altitude=meta["altitude"], location_source=source if has_gps else "none",
               taken_at=meta["taken_at"], direction=meta["direction"], direction_ref=meta["direction_ref"],
               direction_true=meta["direction_true"], declination=meta["declination"], gps_error=meta["gps_error"],
               width=meta["width"], height=meta["height"], camera=meta["camera"])
    s.add(ph)
    s.flush()
    _log(s, "photo", ph.id, "upload", after={"filename": name, "lon": ph.lon, "lat": ph.lat})
    return ph, {"filename": name, "id": ph.id, "has_gps": has_gps}


@app.post("/api/projects/{pid}/photos")
def upload_photos(pid: int, files: list[UploadFile] = File(...), s: Session = Depends(get_session)):
    _project(s, pid)
    results = []
    for up in files:
        _, r = _ingest_photo(s, pid, up)
        results.append(r)
        s.commit()
    return {"results": results,
            "ok": sum(1 for r in results if "id" in r),
            "no_gps": sum(1 for r in results if r.get("has_gps") is False),
            "failed": sum(1 for r in results if "error" in r)}


@app.get("/api/projects/{pid}/photos")
def list_photos(pid: int, q: str = "", date: str = "", s: Session = Depends(get_session)):
    _project(s, pid)
    stmt = select(Photo).where(Photo.project_id == pid)
    if q:
        stmt = stmt.where(Photo.filename.contains(q))
    if date:
        stmt = stmt.where(Photo.taken_at.startswith(date))
    return [_photo_out(p) for p in s.scalars(stmt.order_by(Photo.taken_at, Photo.id))]


def _photo_file(s: Session, phid: int, kind: str):
    ph = s.get(Photo, phid)
    if not ph:
        raise HTTPException(404)
    path = {"preview": ph.preview_path, "thumb": ph.thumb_path, "original": ph.original_path}[kind]
    if kind == "original":
        return FileResponse(path, filename=ph.filename)
    return FileResponse(path, media_type="image/jpeg", headers={"Cache-Control": "max-age=86400"})


@app.get("/api/photos/{phid}/preview")
def photo_preview(phid: int, s: Session = Depends(get_session)):
    return _photo_file(s, phid, "preview")


@app.get("/api/photos/{phid}/thumb")
def photo_thumb(phid: int, s: Session = Depends(get_session)):
    return _photo_file(s, phid, "thumb")


@app.get("/api/photos/{phid}/original")
def photo_original(phid: int, s: Session = Depends(get_session)):
    return _photo_file(s, phid, "original")


class LocationIn(BaseModel):
    lon: float | None = Field(None, ge=-180, le=180)
    lat: float | None = Field(None, ge=-90, le=90)
    reset_to_exif: bool = False


@app.patch("/api/photos/{phid}/location")
def set_photo_location(phid: int, body: LocationIn, s: Session = Depends(get_session)):
    ph = s.get(Photo, phid)
    if not ph:
        raise HTTPException(404)
    before = {"lon": ph.lon, "lat": ph.lat, "source": ph.location_source}
    if body.reset_to_exif:
        ph.lon, ph.lat = ph.exif_lon, ph.exif_lat
        ph.location_source = "exif" if ph.exif_lon is not None else "none"
    else:
        if body.lon is None or body.lat is None:
            raise HTTPException(400, "lon, lat가 필요합니다.")
        ph.lon, ph.lat, ph.location_source = body.lon, body.lat, "manual"
    if ph.direction is not None and ph.direction_ref == "M" and ph.lat is not None:
        m = {"direction": ph.direction, "direction_ref": "M", "lat": ph.lat, "lon": ph.lon,
             "altitude": ph.altitude, "taken_at": ph.taken_at}
        photo_service.apply_true_north(m)
        ph.direction_true, ph.declination = m["direction_true"], m["declination"]
    _log(s, "photo", ph.id, "location", before, {"lon": ph.lon, "lat": ph.lat, "source": ph.location_source})
    s.commit()
    return _photo_out(ph)


# ---------------------------------------------------------------- 현장조사 기록
def _survey_out(r: SurveyRecord) -> dict:
    return {"id": r.id, "project_id": r.project_id, "lon": r.lon, "lat": r.lat, "accuracy": r.accuracy,
            "category": r.category, "memo": r.memo, "note": r.note,
            "station_profile_id": r.station_profile_id, "sta": r.sta,
            "sta_text": al.format_sta(r.sta) if r.sta is not None else None,
            "offset": r.offset, "side": r.side, "photo_ids": r.photo_ids,
            "surveyed_at": r.surveyed_at.isoformat()}


@app.post("/api/projects/{pid}/surveys")
def create_survey(pid: int, lon: float = Form(...), lat: float = Form(...), accuracy: float | None = Form(None),
                  category: str = Form("일반"), memo: str = Form(""), note: str = Form(""),
                  alignment_id: int | None = Form(None), photos: list[UploadFile] | None = File(None),
                  s: Session = Depends(get_session)):
    _project(s, pid)
    rec = SurveyRecord(project_id=pid, lon=lon, lat=lat, accuracy=accuracy, category=category,
                       memo=memo, note=note, photo_ids=[])
    if alignment_id:
        a = s.get(StationProfile, alignment_id)
        if a and a.project_id == pid:
            st = _station(a, lon, lat)
            rec.station_profile_id, rec.sta, rec.offset, rec.side = a.id, st["sta"], st["offset"], st["side"]
    errors = []
    ids = []
    for up in photos or []:
        ph, r = _ingest_photo(s, pid, up)
        if ph is None:
            errors.append(r)
            continue
        if ph.lon is None:  # 촬영 사진에 GPS가 없으면 조사 위치(기기 GPS)를 사진 위치로 사용
            ph.lon, ph.lat, ph.location_source = lon, lat, "gps"
        ids.append(ph.id)
    rec.photo_ids = ids
    s.add(rec)
    s.commit()
    out = _survey_out(rec)
    out["photo_errors"] = errors
    return out


@app.get("/api/projects/{pid}/surveys")
def list_surveys(pid: int, s: Session = Depends(get_session)):
    _project(s, pid)
    return [_survey_out(r) for r in
            s.scalars(select(SurveyRecord).where(SurveyRecord.project_id == pid).order_by(SurveyRecord.id.desc()))]


# ---------------------------------------------------------------- 브이월드 프록시(인증키 서버 보관)
VWORLD_LAYERS = {"Base": "png", "Satellite": "jpeg", "Hybrid": "png", "white": "png", "midnight": "png"}
_http = httpx.Client(timeout=10.0, follow_redirects=True)


def _vworld_headers() -> dict:
    return {"Referer": VWORLD_DOMAIN} if VWORLD_DOMAIN else {}


@app.get("/api/tiles/vworld/{layer}/{z}/{y}/{x}")
def vworld_tile(layer: str, z: int, y: int, x: int):
    if not VWORLD_API_KEY:
        raise HTTPException(503, "VWORLD_API_KEY가 설정되지 않았습니다.")
    ext = VWORLD_LAYERS.get(layer)
    if not ext or not (0 <= z <= 19):
        raise HTTPException(404)
    url = f"https://api.vworld.kr/req/wmts/1.0.0/{VWORLD_API_KEY}/{layer}/{z}/{y}/{x}.{ext}"
    try:
        r = _http.get(url, headers=_vworld_headers())
    except httpx.HTTPError as e:
        raise HTTPException(502, f"브이월드 연결 실패: {e.__class__.__name__}")
    ctype = r.headers.get("content-type", "")
    if r.status_code != 200 or not ctype.startswith("image"):
        return Response(status_code=502, content=r.content[:500], media_type="text/plain")
    return Response(r.content, media_type=ctype, headers={"Cache-Control": "max-age=86400"})


@app.get("/api/vworld/status")
def vworld_status():
    """브이월드 연결 진단: 레이어별 타일 1장(제천 부근 z=12) 시험 요청."""
    if not VWORLD_API_KEY:
        return {"configured": False, "ok": False, "message": "settings.env 에 VWORLD_API_KEY 가 없습니다.", "layers": {}}
    z, y, x = 12, 1592, 3506  # 위도 37.15°, 경도 128.19° 포함 타일
    layers = {}
    for layer, ext in VWORLD_LAYERS.items():
        if layer in ("white", "midnight"):
            continue
        url = f"https://api.vworld.kr/req/wmts/1.0.0/{VWORLD_API_KEY}/{layer}/{z}/{y}/{x}.{ext}"
        try:
            r = _http.get(url, headers=_vworld_headers())
            ok = r.status_code == 200 and r.headers.get("content-type", "").startswith("image")
            layers[layer] = {"ok": ok, "status": r.status_code,
                             "detail": "" if ok else r.text[:300]}
        except httpx.HTTPError as e:
            layers[layer] = {"ok": False, "status": 0, "detail": f"연결 실패: {e.__class__.__name__}"}
    ok = all(v["ok"] for v in layers.values())
    return {"configured": True, "ok": ok, "domain": VWORLD_DOMAIN,
            "message": "정상" if ok else "일부 또는 전체 레이어 응답 오류(인증키·서비스URL 확인)", "layers": layers}


@app.get("/api/search")
def search(q: str):
    """좌표 직접 입력(위도,경도) 또는 브이월드 주소/장소 검색."""
    m = re.match(r"^\s*(-?\d+(?:\.\d+)?)\s*[, ]\s*(-?\d+(?:\.\d+)?)\s*$", q)
    if m:
        a, b = float(m.group(1)), float(m.group(2))
        # 국내 좌표는 위도(33~39) < 경도(124~132) 이므로 작은 값을 위도로 본다(순서 무관 입력 허용)
        lat, lon = (a, b) if a < b else (b, a)
        return [{"title": f"좌표 {lat:.6f}, {lon:.6f}", "lon": lon, "lat": lat, "type": "coord"}]
    if not VWORLD_API_KEY:
        raise HTTPException(503, "주소 검색에는 VWORLD_API_KEY가 필요합니다. 좌표는 '위도,경도'로 입력하십시오.")
    out = []
    for typ, cat in (("address", "parcel"), ("address", "road"), ("place", None)):
        params = {"service": "search", "request": "search", "version": "2.0", "crs": "EPSG:4326",
                  "size": "10", "page": "1", "query": q, "type": typ, "format": "json",
                  "errorformat": "json", "key": VWORLD_API_KEY}
        if cat:
            params["category"] = cat
        try:
            r = _http.get("https://api.vworld.kr/req/search", params=params, headers=_vworld_headers())
            items = r.json().get("response", {}).get("result", {}).get("items", []) or []
        except Exception:
            continue
        for it in items:
            pt = it.get("point", {})
            title = it.get("title") or (it.get("address") or {}).get("parcel") or (it.get("address") or {}).get("road")
            try:
                out.append({"title": title, "lon": float(pt["x"]), "lat": float(pt["y"]), "type": typ})
            except (KeyError, TypeError, ValueError):
                pass
    return out


# ---------------------------------------------------------------- 정적 프론트엔드
@app.exception_handler(HTTPException)
async def http_exc(_, exc: HTTPException):
    return JSONResponse({"detail": exc.detail}, status_code=exc.status_code)


if FRONTEND_DIST.exists():
    app.mount("/", StaticFiles(directory=FRONTEND_DIST, html=True), name="web")
