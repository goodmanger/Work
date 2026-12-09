import os
import tempfile
from pathlib import Path

import pytest

TMP = Path(tempfile.mkdtemp(prefix="fieldgis_test_"))
os.environ["FIELDGIS_DATA_DIR"] = str(TMP / "data")
os.environ["VWORLD_API_KEY"] = ""

from fastapi.testclient import TestClient  # noqa: E402

from app import crs as crsmod  # noqa: E402
from app.main import app  # noqa: E402
from tests import sample_data  # noqa: E402

client = TestClient(app)
SAMPLES = TMP / "samples"
INFO = sample_data.make_all(SAMPLES)


def test_crs_definition_origin():
    # 중부원점 정의값 검증: 경도 127°, 위도 38° → X 200000, Y 600000 (EPSG:5186)
    x, y = crsmod.from_wgs84("EPSG:5186", 127.0, 38.0)
    assert x == pytest.approx(200000, abs=1e-3) and y == pytest.approx(600000, abs=1e-3)


@pytest.fixture(scope="module")
def project():
    r = client.post("/api/projects", json={"name": "테스트 도로", "crs": "EPSG:5186"})
    assert r.status_code == 200, r.text
    return r.json()


def _upload_dxf(pid, name, **form):
    with open(SAMPLES / name, "rb") as f:
        return client.post(f"/api/projects/{pid}/cad", files={"file": (name, f, "application/dxf")}, data=form)


def test_project_rejects_geographic_crs():
    r = client.post("/api/projects", json={"name": "x", "crs": "EPSG:4326"})
    assert r.status_code == 400


def test_dxf_upload_and_alignment(project):
    pid = project["id"]
    r = _upload_dxf(pid, "sample_centerline_5186.dxf")
    assert r.status_code == 200, r.text
    cad = r.json()
    names = {l["name"] for l in cad["layers"]}
    assert {"C-ALIGN", "C-ROAD-EDGE", "C-STRUC", "C-TEXT"} <= names
    assert cad["warnings"] == [] or all("국내 범위" not in w for w in cad["warnings"])
    # 시점 좌표가 경도127/위도38 이어야 함
    align_layer = next(l for l in cad["layers"] if l["name"] == "C-ALIGN")
    pt = next(f for f in client.get(align_layer["url"]).json()["features"] if f["geometry"]["type"] == "Point")
    lon0, lat0 = pt["geometry"]["coordinates"]
    assert lon0 == pytest.approx(127.0, abs=1e-8) and lat0 == pytest.approx(38.0, abs=1e-8)
    # 블록 내부 레이어0 → C-STRUC 상속
    struc = next(l for l in cad["layers"] if l["name"] == "C-STRUC")
    gj = client.get(struc["url"]).json()
    assert gj["features"][0]["geometry"]["type"] == "LineString"
    text = client.get(next(l for l in cad["layers"] if l["name"] == "C-TEXT")["url"]).json()
    assert text["features"][0]["properties"]["text"] == "계획도로 중심선"

    r = client.post(f"/api/projects/{pid}/alignments",
                    json={"cad_file_id": cad["id"], "handle": INFO["centerline_handle"], "start_sta": 1000})
    assert r.status_code == 200, r.text
    a = r.json()
    import math
    assert a["length"] == pytest.approx(200 + math.pi * 50 + 100, abs=0.001)

    lon, lat = sample_data.point_5186(50, 5)
    st = client.get(f"/api/alignments/{a['id']}/station", params={"lon": lon, "lat": lat}).json()
    assert st["sta"] == pytest.approx(1050, abs=0.001)
    assert st["offset"] == pytest.approx(5, abs=0.001) and st["side"] == "L"
    assert st["sta_text"] == "1+050.00"

    # 곡선 후 직선 구간(남향 진행): 국부 (296,-150)은 중심선 서쪽 4 m = 우측
    lon, lat = sample_data.point_5186(296, -150)
    st = client.get(f"/api/alignments/{a['id']}/station", params={"lon": lon, "lat": lat}).json()
    assert st["sta"] == pytest.approx(1000 + 200 + math.pi * 50 + 50, abs=0.001)
    assert st["side"] == "R" and st["offset"] == pytest.approx(4, abs=0.001)


def test_swap_xy(project):
    pid = project["id"]
    r = _upload_dxf(pid, "sample_swapxy_5186.dxf")
    assert any("국내 범위" in w for w in r.json()["warnings"])  # 교환 없이 올리면 경고
    r = _upload_dxf(pid, "sample_swapxy_5186.dxf", swap_xy="true")
    cad = r.json()
    assert not any("국내 범위" in w for w in cad["warnings"])
    assert cad["version"] == 2
    assert cad["bbox_wgs84"][0] == pytest.approx(127.0, abs=1e-6)
    # 교환 업로드 도면으로 만든 중심선도 동일 결과
    from tests.sample_data import make_dxf
    import ezdxf
    doc = ezdxf.readfile(SAMPLES / "sample_swapxy_5186.dxf")
    h = next(e.dxf.handle for e in doc.modelspace() if e.dxftype() == "LWPOLYLINE" and e.dxf.layer == "C-ALIGN")
    a = client.post(f"/api/projects/{pid}/alignments", json={"cad_file_id": cad["id"], "handle": h}).json()
    lon, lat = sample_data.point_5186(50, 5)
    st = client.get(f"/api/alignments/{a['id']}/station", params={"lon": lon, "lat": lat}).json()
    assert st["sta"] == pytest.approx(50, abs=0.001) and st["side"] == "L"


def test_photos(project):
    pid = project["id"]
    files = [("files", (n, open(SAMPLES / n, "rb"))) for n in
             ("photo_sta050_L5.jpg", "photo_sta150_R3.heic", "photo_nogps.jpg", "photo_sta050_L5.jpg")]
    r = client.post(f"/api/projects/{pid}/photos", files=files)
    body = r.json()
    assert body["ok"] == 3 and body["no_gps"] == 1 and body["failed"] == 1  # 마지막은 중복
    photos = {p["filename"]: p for p in client.get(f"/api/projects/{pid}/photos").json()}
    lon, lat = sample_data.point_5186(50, 5)
    jpg = photos["photo_sta050_L5.jpg"]
    # EXIF DMS(초 1e-4) 반올림 허용: 1e-4″ ≈ 3 mm
    assert jpg["lon"] == pytest.approx(lon, abs=1e-7) and jpg["lat"] == pytest.approx(lat, abs=1e-7)
    assert jpg["taken_at"] == "2026-11-20T10:30:00+09:00" and jpg["direction"] == pytest.approx(45)
    heic = photos["photo_sta150_R3.heic"]
    assert heic["location_source"] == "exif" and heic["direction"] == pytest.approx(180)
    assert client.get(heic["preview_url"]).headers["content-type"] == "image/jpeg"
    nog = photos["photo_nogps.jpg"]
    assert nog["lon"] is None and nog["location_source"] == "none"
    r = client.patch(f"/api/photos/{nog['id']}/location", json={"lon": 127.001, "lat": 38.0})
    assert r.json()["location_source"] == "manual"
    assert len(client.get(f"/api/projects/{pid}/photos", params={"date": "2026-11-20"}).json()) == 3


def test_survey(project):
    pid = project["id"]
    a = client.get(f"/api/projects/{pid}/alignments").json()[0]
    lon, lat = sample_data.point_5186(120, -2)
    r = client.post(f"/api/projects/{pid}/surveys",
                    data={"lon": lon, "lat": lat, "accuracy": 5, "memo": "측구 퇴적", "category": "배수",
                          "alignment_id": a["id"]})
    s = r.json()
    assert s["sta"] == pytest.approx(1120, abs=0.001) and s["side"] == "R"


def test_coord_search():
    r = client.get("/api/search", params={"q": "127.1, 37.5"}).json()
    assert r[0]["lat"] == 37.5 and r[0]["lon"] == 127.1


def test_magnetic_to_true_north(project):
    """자북 기록 사진 → WMM2025 편각 보정. 제천(37.15N,128.19E) 2026-12 편각 약 −9.0° (서편)."""
    pid = project["id"]
    with open(SAMPLES / "photo_jecheon_mag.jpg", "rb") as f:
        r = client.post(f"/api/projects/{pid}/photos", files=[("files", ("photo_jecheon_mag.jpg", f))]).json()
    ph = next(p for p in client.get(f"/api/projects/{pid}/photos").json() if p["id"] == r["results"][0]["id"])
    assert ph["direction_ref"] == "M"
    assert ph["declination"] == pytest.approx(-9.0, abs=0.1)
    assert ph["direction_true"] == pytest.approx(ph["direction"] + ph["declination"], abs=1e-9)
    assert ph["direction_true"] == pytest.approx(259.7, abs=0.1)
    assert ph["gps_error"] == pytest.approx(3.139, abs=0.001)
    # 진북 기록 사진은 그대로
    jpg = next(p for p in client.get(f"/api/projects/{pid}/photos").json() if p["filename"] == "photo_sta050_L5.jpg")
    assert jpg["direction_true"] == pytest.approx(45) and jpg["declination"] is None


def test_vworld_status_without_key():
    r = client.get("/api/vworld/status").json()
    assert r["configured"] is False and r["ok"] is False
