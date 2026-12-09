"""데이터 모델. 초기 버전은 SQLite, 공간객체는 GeoJSON 파일/JSON 컬럼으로 저장한다.
PostGIS 전환 시 geometry 컬럼으로 교체할 수 있도록 테이블 구조는 명세서 8장 명칭을 따른다."""
from datetime import datetime, timezone

from sqlalchemy import (JSON, Boolean, DateTime, Float, ForeignKey, Integer, String, Text,
                        create_engine)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, sessionmaker

from .config import DB_URL


def now() -> datetime:
    return datetime.now(timezone.utc)


class Base(DeclarativeBase):
    pass


class Project(Base):
    __tablename__ = "project"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(200))
    business_name: Mapped[str] = mapped_column(String(300), default="")
    location: Mapped[str] = mapped_column(String(300), default="")
    crs: Mapped[str] = mapped_column(String(20), default="EPSG:5186")
    base_map: Mapped[str] = mapped_column(String(50), default="osm")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class CadFile(Base):
    __tablename__ = "cad_file"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("project.id"), index=True)
    filename: Mapped[str] = mapped_column(String(300))
    version: Mapped[int] = mapped_column(Integer, default=1)
    stored_path: Mapped[str] = mapped_column(String(500))  # 원본(수정 금지)
    source_crs: Mapped[str] = mapped_column(String(20))
    swap_xy: Mapped[bool] = mapped_column(Boolean, default=False)
    bbox_wgs84: Mapped[list | None] = mapped_column(JSON, nullable=True)
    bbox_source: Mapped[list | None] = mapped_column(JSON, nullable=True)
    stats: Mapped[dict] = mapped_column(JSON, default=dict)
    warnings: Mapped[list] = mapped_column(JSON, default=list)
    uploaded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class CadLayer(Base):
    __tablename__ = "map_layer"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    cad_file_id: Mapped[int] = mapped_column(ForeignKey("cad_file.id"), index=True)
    name: Mapped[str] = mapped_column(String(300))
    color: Mapped[str] = mapped_column(String(10), default="#ff0000")
    feature_count: Mapped[int] = mapped_column(Integer, default=0)
    geojson_path: Mapped[str] = mapped_column(String(500))  # 변환된 지도용 데이터(EPSG:4326)


class StationProfile(Base):
    """측점 기준 선형(중심선). 좌표는 프로젝트 좌표계(평면직각) 값으로 보관한다."""
    __tablename__ = "station_profile"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("project.id"), index=True)
    name: Mapped[str] = mapped_column(String(200))
    cad_file_id: Mapped[int] = mapped_column(ForeignKey("cad_file.id"))
    entity_handle: Mapped[str] = mapped_column(String(40))
    layer: Mapped[str] = mapped_column(String(300), default="")
    crs: Mapped[str] = mapped_column(String(20))
    start_sta: Mapped[float] = mapped_column(Float, default=0.0)
    reversed: Mapped[bool] = mapped_column(Boolean, default=False)
    coords: Mapped[list] = mapped_column(JSON)          # 프로젝트 좌표계 [[x,y],...]
    coords_wgs84: Mapped[list] = mapped_column(JSON)    # 표시용 [[lon,lat],...]
    length: Mapped[float] = mapped_column(Float)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class Photo(Base):
    __tablename__ = "photo"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("project.id"), index=True)
    filename: Mapped[str] = mapped_column(String(300))
    sha256: Mapped[str] = mapped_column(String(64), index=True)
    original_path: Mapped[str] = mapped_column(String(500))
    preview_path: Mapped[str] = mapped_column(String(500))
    thumb_path: Mapped[str] = mapped_column(String(500))
    lon: Mapped[float | None] = mapped_column(Float, nullable=True)
    lat: Mapped[float | None] = mapped_column(Float, nullable=True)
    altitude: Mapped[float | None] = mapped_column(Float, nullable=True)
    location_source: Mapped[str] = mapped_column(String(20), default="none")  # exif|manual|gps|none
    exif_lon: Mapped[float | None] = mapped_column(Float, nullable=True)  # EXIF 원값 보존
    exif_lat: Mapped[float | None] = mapped_column(Float, nullable=True)
    taken_at: Mapped[str | None] = mapped_column(String(40), nullable=True)
    direction: Mapped[float | None] = mapped_column(Float, nullable=True)
    direction_ref: Mapped[str | None] = mapped_column(String(4), nullable=True)  # T(진북)|M(자북)
    direction_true: Mapped[float | None] = mapped_column(Float, nullable=True)  # 진북 기준 방위각
    declination: Mapped[float | None] = mapped_column(Float, nullable=True)     # 적용 자기편각(동편 +)
    gps_error: Mapped[float | None] = mapped_column(Float, nullable=True)       # EXIF 수평 위치오차(m)
    width: Mapped[int] = mapped_column(Integer, default=0)
    height: Mapped[int] = mapped_column(Integer, default=0)
    camera: Mapped[str] = mapped_column(String(200), default="")
    uploaded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class SurveyRecord(Base):
    __tablename__ = "survey_record"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("project.id"), index=True)
    lon: Mapped[float] = mapped_column(Float)
    lat: Mapped[float] = mapped_column(Float)
    accuracy: Mapped[float | None] = mapped_column(Float, nullable=True)
    category: Mapped[str] = mapped_column(String(50), default="일반")
    memo: Mapped[str] = mapped_column(Text, default="")
    note: Mapped[str] = mapped_column(Text, default="")  # 특이사항
    station_profile_id: Mapped[int | None] = mapped_column(ForeignKey("station_profile.id"), nullable=True)
    sta: Mapped[float | None] = mapped_column(Float, nullable=True)
    offset: Mapped[float | None] = mapped_column(Float, nullable=True)
    side: Mapped[str | None] = mapped_column(String(4), nullable=True)
    photo_ids: Mapped[list] = mapped_column(JSON, default=list)
    surveyed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class EditLog(Base):
    """도면·사진 수정 이력."""
    __tablename__ = "edit_log"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    entity: Mapped[str] = mapped_column(String(40))
    entity_id: Mapped[int] = mapped_column(Integer)
    action: Mapped[str] = mapped_column(String(40))
    before: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    after: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


engine = create_engine(DB_URL, connect_args={"check_same_thread": False} if DB_URL.startswith("sqlite") else {})
SessionLocal = sessionmaker(engine, expire_on_commit=False)


def init_db() -> None:
    Base.metadata.create_all(engine)
    _add_missing_columns()


def _add_missing_columns() -> None:
    """기존 SQLite DB에 새 컬럼만 추가(데이터 보존). 정식 마이그레이션 도구는 PostGIS 전환 시 도입."""
    if not DB_URL.startswith("sqlite"):
        return
    from sqlalchemy import inspect, text
    insp = inspect(engine)
    with engine.begin() as conn:
        for table in Base.metadata.sorted_tables:
            if not insp.has_table(table.name):
                continue
            have = {c["name"] for c in insp.get_columns(table.name)}
            for col in table.columns:
                if col.name not in have:
                    conn.execute(text(f'ALTER TABLE {table.name} ADD COLUMN {col.name} {col.type.compile(engine.dialect)}'))


def get_session():
    with SessionLocal() as s:
        yield s
