import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { api, type VworldStatus, type Alignment, type AppConfig, type CadFile, type Photo, type Project, type StationResult, type Survey } from './api'
import { BASE_MAPS, MapController, type BaseMapId, type Pick } from './mapController'
import { toProjected } from './crs'

type Tab = 'project' | 'cad' | 'photo' | 'survey'
interface LayerState { visible: boolean; opacity: number; color: string; width: number }
interface Gps { lon: number; lat: number; accuracy: number; time: number }

const fmt = (v: number | null | undefined, d = 3) => (v == null ? '-' : v.toFixed(d))
const fmtDate = (s: string | null) => (s ? s.replace('T', ' ').slice(0, 19) : '촬영일시 없음')

export default function App() {
  const mapDiv = useRef<HTMLDivElement>(null)
  const mc = useRef<MapController | null>(null)
  const [cfg, setCfg] = useState<AppConfig | null>(null)
  const [vw, setVw] = useState<VworldStatus | null>(null)
  const [projects, setProjects] = useState<Project[]>([])
  const [project, setProject] = useState<Project | null>(null)
  const [cadFiles, setCadFiles] = useState<CadFile[]>([])
  const [layerState, setLayerState] = useState<Record<number, LayerState>>({})
  const [alignments, setAlignments] = useState<Alignment[]>([])
  const [activeAlign, setActiveAlign] = useState<number | null>(null)
  const [photos, setPhotos] = useState<Photo[]>([])
  const [surveys, setSurveys] = useState<Survey[]>([])
  const [tab, setTab] = useState<Tab>('project')
  const [panelOpen, setPanelOpen] = useState(window.innerWidth > 900)
  const [base, setBase] = useState<BaseMapId>('osm')
  const [pick, setPick] = useState<Pick | null>(null)
  const [viewer, setViewer] = useState<{ ids: number[]; idx: number } | null>(null)
  const [pointer, setPointer] = useState<[number, number] | null>(null)
  const [measure, setMeasure] = useState<{ mode: 'LineString' | 'Polygon' | null; text: string }>({ mode: null, text: '' })
  const [msg, setMsg] = useState<{ text: string; err?: boolean } | null>(null)
  const [busy, setBusy] = useState('')
  const [gpsOn, setGpsOn] = useState(false)
  const [follow, setFollow] = useState(true)
  const [gps, setGps] = useState<Gps | null>(null)
  const [gpsErr, setGpsErr] = useState('')
  const [station, setStation] = useState<StationResult | null>(null)
  const [surveyForm, setSurveyForm] = useState<{ lon: number; lat: number; accuracy: number | null } | null>(null)
  const [placing, setPlacing] = useState<number | null>(null)

  const notify = useCallback((text: string, err = false) => { setMsg({ text, err }); window.setTimeout(() => setMsg(null), err ? 7000 : 3500) }, [])

  // ------------------------------------------------------------ 지도 초기화
  useEffect(() => {
    const c = new MapController(mapDiv.current!)
    mc.current = c
    if (new URLSearchParams(location.search).has('debug')) (window as unknown as { __map: MapController }).__map = c  // 자동 검증용
    c.onPointer = setPointer
    c.onMeasure = (text) => setMeasure((m) => ({ ...m, text }))
    c.onClick((p) => {
      setPick(p)
      if (p.kind === 'photos') { c.selectPhoto(p.ids[0]); if (p.ids.length === 1) setViewer({ ids: p.ids, idx: 0 }) }
      if (p.kind !== 'empty') setPanelOpen(true)
    })
    return () => { c.map.setTarget(undefined); mc.current = null }
  }, [])

  useEffect(() => {
    api.config().then((c) => {
      setCfg(c)
      if (!c.vworld) { setVw({ configured: false, ok: false, message: '브이월드 인증키 미설정 – settings.env 확인', layers: {} }); return }
      api.vworldStatus().then((st) => {
        setVw(st)
        if (st.ok) setBase('vworld_satellite')
        else notify(`브이월드 위성지도 연결 오류: ${st.message}`, true)
      }).catch(() => {})
    }).catch((e) => notify(`서버 연결 실패: ${e.message}`, true))
    api.projects().then(setProjects).catch(() => {})
  }, [notify])

  useEffect(() => { mc.current?.setBaseMap(base) }, [base])
  useEffect(() => { if (mc.current) mc.current.measureCrs = project?.crs ?? null }, [project])

  // ------------------------------------------------------------ 프로젝트 데이터 로드
  const loadCad = useCallback(async (p: Project, fit = false) => {
    const list = await api.cadFiles(p.id)
    setCadFiles(list)
    const c = mc.current!
    setLayerState((prev) => {
      const next = { ...prev }
      for (const f of list) for (const l of f.layers) {
        if (!next[l.id]) next[l.id] = { visible: f === list[0], opacity: 1, color: l.color, width: 2 }
        c.addCadLayer(f, l.id, l.url, next[l.id].color)
        c.setCadLayerVisible(l.id, next[l.id].visible)
      }
      return next
    })
    if (fit && list[0]?.bbox_wgs84) c.fitLonLatExtent(list[0].bbox_wgs84)
    return list
  }, [])
  const loadAlign = useCallback(async (p: Project) => {
    const list = await api.alignments(p.id)
    setAlignments(list)
    setActiveAlign((cur) => (cur && list.some((a) => a.id === cur) ? cur : list[0]?.id ?? null))
  }, [])
  const loadPhotos = useCallback(async (p: Project) => { const l = await api.photos(p.id); setPhotos(l); mc.current?.setPhotos(l) }, [])
  const loadSurveys = useCallback(async (p: Project) => { setSurveys(await api.surveys(p.id)) }, [])

  useEffect(() => {
    const c = mc.current
    if (!c) return
    c.clearCad(); setLayerState({}); setCadFiles([]); setAlignments([]); setPhotos([]); setSurveys([]); setPick(null); setStation(null)
    if (!project) return
    localStorage.setItem('fieldgis.project', String(project.id))
    Promise.all([loadCad(project, true), loadAlign(project), loadPhotos(project), loadSurveys(project)])
      .then(([cads]) => { if (!cads.length) mc.current?.fitPhotos() })  // 도면 없으면 사진 범위로
      .catch((e) => notify(e.message, true))
  }, [project, loadCad, loadAlign, loadPhotos, loadSurveys, notify])

  useEffect(() => {
    if (project || !projects.length) return
    const saved = Number(localStorage.getItem('fieldgis.project'))
    const p = projects.find((x) => x.id === saved)
    if (p) setProject(p)
  }, [projects, project])

  useEffect(() => { mc.current?.setAlignments(alignments, activeAlign) }, [alignments, activeAlign])
  useEffect(() => { mc.current?.setPhotos(photos) }, [photos])
  useEffect(() => { mc.current?.setSurveys(surveys) }, [surveys])

  // ------------------------------------------------------------ GPS
  useEffect(() => {
    if (!gpsOn) { setGps(null); setStation(null); mc.current?.setGps(null); return }
    if (!('geolocation' in navigator)) { setGpsErr('이 브라우저는 위치정보를 지원하지 않습니다.'); setGpsOn(false); return }
    if (!window.isSecureContext) setGpsErr('HTTPS가 아니면 모바일 브라우저가 위치정보를 차단할 수 있습니다.')
    const id = navigator.geolocation.watchPosition(
      (p) => { setGpsErr(''); setGps({ lon: p.coords.longitude, lat: p.coords.latitude, accuracy: p.coords.accuracy, time: p.timestamp }) },
      (e) => setGpsErr(e.code === 1 ? '위치 권한이 거부되었습니다. 브라우저 설정에서 허용하십시오.' : `위치 수신 실패: ${e.message}`),
      { enableHighAccuracy: true, maximumAge: 1000, timeout: 20000 })
    return () => navigator.geolocation.clearWatch(id)
  }, [gpsOn])

  const lastStationReq = useRef(0)
  useEffect(() => {
    if (!gps) return
    if (follow) mc.current?.goTo(gps.lon, gps.lat)
    const now = Date.now()
    if (!activeAlign) { setStation(null); mc.current?.setGps(gps, null); return }
    if (now - lastStationReq.current < 800) { mc.current?.setGps(gps, station?.nearest_wgs84); return }
    lastStationReq.current = now
    api.station(activeAlign, gps.lon, gps.lat)
      .then((s) => { setStation(s); mc.current?.setGps(gps, s.nearest_wgs84) })
      .catch(() => mc.current?.setGps(gps, null))
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [gps, activeAlign, follow])

  // ------------------------------------------------------------ 작업
  const run = async (label: string, fn: () => Promise<void>) => {
    setBusy(label)
    try { await fn() } catch (e) { notify((e as Error).message, true) } finally { setBusy('') }
  }

  const photoById = useMemo(() => new Map(photos.map((p) => [p.id, p])), [photos])
  const align = alignments.find((a) => a.id === activeAlign) ?? null

  const startPlacing = (photoId: number) => {
    setPlacing(photoId)
    notify('지도에서 사진 촬영 위치를 클릭하십시오.')
    if (window.innerWidth <= 900) setPanelOpen(false)
    mc.current?.pickOnce(async ([lon, lat]) => {
      setPlacing(null)
      await run('위치 저장', async () => {
        await api.setPhotoLocation(photoId, { lon, lat })
        await loadPhotos(project!)
        notify('사진 위치를 수동 지정했습니다.')
      })
    })
  }

  const openSurvey = () => {
    if (!project) return notify('프로젝트를 먼저 선택하십시오.', true)
    if (gps) return setSurveyForm({ lon: gps.lon, lat: gps.lat, accuracy: gps.accuracy })
    notify('GPS 미수신: 지도에서 조사 위치를 클릭하십시오.')
    mc.current?.pickOnce(([lon, lat]) => setSurveyForm({ lon, lat, accuracy: null }))
  }

  const projXY = pointer && project ? toProjected(project.crs, pointer[0], pointer[1]) : null

  return (
    <div className="app">
      <header className="topbar">
        <button className="icon" onClick={() => setPanelOpen(!panelOpen)} title="패널">☰</button>
        <select className="proj-select" value={project?.id ?? ''} onChange={(e) => setProject(projects.find((p) => p.id === Number(e.target.value)) ?? null)}>
          <option value="">프로젝트 선택</option>
          {projects.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
        </select>
        <select value={base} onChange={(e) => setBase(e.target.value as BaseMapId)} title="배경지도">
          {BASE_MAPS.map((b) => <option key={b.id} value={b.id} disabled={b.vworld && !cfg?.vworld}>{b.name}{b.vworld && !cfg?.vworld ? ' (키 미설정)' : ''}</option>)}
        </select>
        <span className={`vw-state ${vw?.ok ? 'ok' : 'bad'}`} title={vw ? `${vw.message}\n${Object.entries(vw.layers).map(([k, v]) => `${k}: ${v.ok ? '정상' : `${v.status} ${v.detail}`}`).join('\n')}` : '확인 중'}
          onClick={() => vw && notify(`브이월드: ${vw.message}${Object.entries(vw.layers).map(([k, v]) => `\n${k}: ${v.ok ? '정상' : `오류 ${v.status} ${v.detail.slice(0, 120)}`}`).join('')}`, !vw.ok)}>
          위성 {vw ? (vw.ok ? '연결' : vw.configured ? '오류' : '키없음') : '…'}</span>
        <SearchBox onGo={(lon, lat) => mc.current?.goTo(lon, lat, 17)} onError={(m) => notify(m, true)} />
        <div className="tools">
          <button className={measure.mode === 'LineString' ? 'on' : ''} onClick={() => { const m = measure.mode === 'LineString' ? null : 'LineString'; mc.current?.startMeasure(m); setMeasure({ mode: m, text: '' }) }}>거리</button>
          <button className={measure.mode === 'Polygon' ? 'on' : ''} onClick={() => { const m = measure.mode === 'Polygon' ? null : 'Polygon'; mc.current?.startMeasure(m); setMeasure({ mode: m, text: '' }) }}>면적</button>
        </div>
      </header>

      <div className="body">
        <aside className={`panel left ${panelOpen ? 'open' : ''}`}>
          <nav className="tabs">
            {(['project', 'cad', 'photo', 'survey'] as Tab[]).map((t) => (
              <button key={t} className={tab === t ? 'on' : ''} onClick={() => setTab(t)}>{{ project: '프로젝트', cad: '도면·선형', photo: `사진 ${photos.length || ''}`, survey: `조사 ${surveys.length || ''}` }[t]}</button>
            ))}
          </nav>
          <div className="tab-body">
            {tab === 'project' && <ProjectTab cfg={cfg} projects={projects} project={project}
              onSelect={setProject}
              onCreate={(b) => run('프로젝트 생성', async () => { const p = await api.createProject(b); setProjects([p, ...projects]); setProject(p); setTab('cad') })} />}
            {tab === 'cad' && project && <CadTab cfg={cfg!} project={project} cadFiles={cadFiles} layerState={layerState} alignments={alignments} activeAlign={activeAlign}
              onUpload={(file, crs, swap) => run('DXF 변환', async () => {
                const c = await api.uploadCad(project.id, file, crs, swap)
                setLayerState((s) => { const n = { ...s }; cadFiles.forEach((f) => f.layers.forEach((l) => { if (n[l.id]) { n[l.id] = { ...n[l.id], visible: false }; mc.current?.setCadLayerVisible(l.id, false) } })); return n })
                await loadCad(project)
                c.layers.forEach((l) => mc.current?.setCadLayerVisible(l.id, true))
                setLayerState((s) => { const n = { ...s }; c.layers.forEach((l) => { n[l.id] = { ...n[l.id], visible: true } }); return n })
                mc.current?.fitLonLatExtent(c.bbox_wgs84)
                notify(c.warnings.length ? `업로드 완료 (확인 필요 ${c.warnings.length}건)` : `업로드 완료: 레이어 ${c.layers.length}개`, c.warnings.length > 0)
              })}
              onLayer={(id, patch) => {
                setLayerState((s) => ({ ...s, [id]: { ...s[id], ...patch } }))
                const c = mc.current!
                if (patch.visible !== undefined) c.setCadLayerVisible(id, patch.visible)
                if (patch.opacity !== undefined) c.setCadLayerOpacity(id, patch.opacity)
                if (patch.color !== undefined) c.setCadLayerColor(id, patch.color)
                if (patch.width !== undefined) c.setCadLayerWidth(id, patch.width)
              }}
              onFit={(b) => mc.current?.fitLonLatExtent(b)}
              onActiveAlign={setActiveAlign}
              onPatchAlign={(id, b) => run('선형 수정', async () => { await api.patchAlignment(id, b); await loadAlign(project) })} />}
            {tab === 'photo' && project && <PhotoTab project={project} photos={photos}
              onUpload={(all) => run(`사진 ${all.length}장 처리`, async () => {
                // 대량 업로드: 4장씩 나눠 전송, 진행률 표시. 한 묶음 실패가 전체를 멈추지 않게 처리
                const files = all.filter((f) => /\.(jpe?g|heic|heif)$/i.test(f.name))
                const skipped = all.length - files.length
                let ok = 0, noGps = 0, dup = 0
                const errs: string[] = []
                for (let i = 0; i < files.length; i += 4) {
                  const chunk = files.slice(i, i + 4)
                  setBusy(`사진 처리 ${Math.min(i + 4, files.length)} / ${files.length}`)
                  try {
                    const r = await api.uploadPhotos(project.id, chunk)
                    ok += r.ok; noGps += r.no_gps
                    r.results.forEach((x) => { if (x.duplicate_of) dup++; else if (x.error) errs.push(`${x.filename}: ${x.error}`) })
                  } catch (e) { chunk.forEach((f) => errs.push(`${f.name}: ${(e as Error).message}`)) }
                }
                const list = await api.photos(project.id)
                setPhotos(list)
                window.setTimeout(() => mc.current?.fitPhotos(), 100)
                notify(`등록 ${ok}장 (GPS 없음 ${noGps}장)${dup ? ` · 기존 사진 ${dup}장 건너뜀` : ''}${skipped ? ` · 사진 외 파일 ${skipped}개 제외` : ''}${errs.length ? ` · 미등록 ${errs.length}장\n${errs.slice(0, 8).join('\n')}${errs.length > 8 ? '\n…' : ''}` : ''}`, errs.length > 0)
              })}
              onFitAll={() => mc.current?.fitPhotos()}
              onOpen={(id) => { const p = photoById.get(id); if (p?.lon != null) mc.current?.goTo(p.lon, p.lat!, 18); mc.current?.selectPhoto(id); setViewer({ ids: [id], idx: 0 }) }}
              onPlace={startPlacing}
              onFilter={(q, d) => run('검색', async () => setPhotos(await api.photos(project.id, q, d)))} />}
            {tab === 'survey' && project && <SurveyTab surveys={surveys} photoById={photoById}
              onOpen={(s) => { mc.current?.goTo(s.lon, s.lat, 18); setPick({ kind: 'survey', id: s.id }) }}
              onPhoto={(id) => setViewer({ ids: [id], idx: 0 })} />}
            {!project && tab !== 'project' && <p className="hint">프로젝트를 먼저 선택하십시오.</p>}
          </div>
          {pick && pick.kind !== 'empty' && (
            <Detail pick={pick} project={project} photoById={photoById} surveys={surveys} alignments={alignments} cadFiles={cadFiles}
              onClose={() => setPick(null)}
              onViewPhotos={(ids) => setViewer({ ids, idx: 0 })}
              onSetAlignment={(b) => run('중심선 지정', async () => {
                const a = await api.createAlignment(project!.id, b)
                await loadAlign(project!); setActiveAlign(a.id); setPick(null)
                notify(`중심선 지정: ${a.start_sta_text} ~ ${a.end_sta_text} (L=${a.length.toFixed(3)} m)`)
              })} />
          )}
        </aside>

        <main className="map-wrap">
          <div ref={mapDiv} className="map" />
          {placing && <div className="banner">사진 위치 지정 중 – 지도를 클릭하십시오 <button onClick={() => { setPlacing(null); mc.current?.pickOnce(null) }}>취소</button></div>}
          {measure.mode && <div className="banner">{measure.text || '지도를 클릭하여 측정 (더블클릭 종료)'} <button onClick={() => { mc.current?.startMeasure(null); setMeasure({ mode: null, text: '' }) }}>종료</button></div>}
          <div className="coord">
            {pointer && <>경위도 {pointer[1].toFixed(6)}, {pointer[0].toFixed(6)}</>}
            {projXY && <> · {project!.crs.replace('EPSG:', '')} X {projXY[0].toFixed(2)} Y {projXY[1].toFixed(2)}</>}
          </div>
          <div className="fab">
            <button className={gpsOn ? 'on' : ''} onClick={() => setGpsOn(!gpsOn)} title="GPS">◎</button>
            {gpsOn && <button className={follow ? 'on' : ''} onClick={() => { setFollow(!follow); if (gps) mc.current?.goTo(gps.lon, gps.lat) }} title="현재위치 따라가기">⌖</button>}
            <button onClick={openSurvey} title="현장조사 기록">✎</button>
          </div>
          {gpsOn && <GpsHud gps={gps} err={gpsErr} station={station} align={align} alignments={alignments} onAlign={setActiveAlign} crs={project?.crs} />}
        </main>
      </div>

      {viewer && <PhotoViewer ids={viewer.ids} idx={viewer.idx} photoById={photoById} crs={project?.crs}
        onIdx={(i) => { setViewer({ ...viewer, idx: i }); mc.current?.selectPhoto(viewer.ids[i]) }}
        onClose={() => setViewer(null)}
        onPlace={(id) => { setViewer(null); startPlacing(id) }}
        onReset={(id) => run('위치 복원', async () => { await api.setPhotoLocation(id, { reset_to_exif: true }); await loadPhotos(project!) })} />}
      {surveyForm && project && <SurveyForm pos={surveyForm} alignment={align} station={gps ? station : null}
        onCancel={() => setSurveyForm(null)}
        onSave={(d) => run('조사 저장', async () => {
          const r = await api.createSurvey(project.id, { ...surveyForm, ...d, alignment_id: activeAlign })
          setSurveyForm(null); await Promise.all([loadSurveys(project), loadPhotos(project)])
          notify(`조사 기록 저장${r.sta_text ? ` (STA ${r.sta_text})` : ''}${r.photo_errors.length ? ` · 사진 오류 ${r.photo_errors.length}건` : ''}`, r.photo_errors.length > 0)
        })} />}
      {busy && <div className="busy"><div className="spinner" />{busy}…</div>}
      {msg && <div className={`toast ${msg.err ? 'err' : ''}`} onClick={() => setMsg(null)}>{msg.text}</div>}
    </div>
  )
}

// ================================================================ 하위 컴포넌트
function SearchBox({ onGo, onError }: { onGo: (lon: number, lat: number) => void; onError: (m: string) => void }) {
  const [q, setQ] = useState('')
  const [res, setRes] = useState<{ title: string; lon: number; lat: number }[]>([])
  const go = async () => {
    if (!q.trim()) return
    try {
      const r = await api.search(q)
      if (r.length === 1) { onGo(r[0].lon, r[0].lat); setRes([]) } else if (!r.length) onError('검색 결과가 없습니다.'); else setRes(r)
    } catch (e) { onError((e as Error).message) }
  }
  return (
    <div className="search">
      <input value={q} placeholder="주소·장소 또는 위도,경도" onChange={(e) => setQ(e.target.value)} onKeyDown={(e) => e.key === 'Enter' && go()} />
      {res.length > 0 && <ul className="search-res">{res.map((r, i) => <li key={i} onClick={() => { onGo(r.lon, r.lat); setRes([]) }}>{r.title}</li>)}</ul>}
    </div>
  )
}

function ProjectTab({ cfg, projects, project, onSelect, onCreate }: {
  cfg: AppConfig | null; projects: Project[]; project: Project | null; onSelect: (p: Project) => void; onCreate: (b: Partial<Project>) => void
}) {
  const [f, setF] = useState({ name: '', business_name: '', location: '', crs: 'EPSG:5186' })
  return (
    <div>
      <h3>프로젝트 목록</h3>
      <ul className="list">
        {projects.map((p) => (
          <li key={p.id} className={p.id === project?.id ? 'sel' : ''} onClick={() => onSelect(p)}>
            <b>{p.name}</b><small>{p.business_name} · {p.crs}</small>
          </li>
        ))}
        {!projects.length && <li className="hint">등록된 프로젝트가 없습니다.</li>}
      </ul>
      <h3>새 프로젝트</h3>
      <form className="form" onSubmit={(e) => { e.preventDefault(); if (f.name.trim()) onCreate(f) }}>
        <label>프로젝트명<input required value={f.name} onChange={(e) => setF({ ...f, name: e.target.value })} /></label>
        <label>사업명<input value={f.business_name} onChange={(e) => setF({ ...f, business_name: e.target.value })} /></label>
        <label>사업 위치<input value={f.location} onChange={(e) => setF({ ...f, location: e.target.value })} /></label>
        <label>프로젝트 좌표계 (STA·거리 계산 기준)
          <select value={f.crs} onChange={(e) => setF({ ...f, crs: e.target.value })}>
            {cfg?.crs.filter((c) => !['EPSG:4326', 'EPSG:3857'].includes(c.code)).map((c) => <option key={c.code} value={c.code}>{c.code} {c.name}</option>)}
          </select>
        </label>
        <button type="submit" className="primary">생성</button>
      </form>
      <h3>접속</h3>
      <button className="block" onClick={() => api.logout().finally(() => window.dispatchEvent(new Event('fieldgis:logout')))}>로그아웃</button>
    </div>
  )
}

function CadTab({ cfg, project, cadFiles, layerState, alignments, activeAlign, onUpload, onLayer, onFit, onActiveAlign, onPatchAlign }: {
  cfg: AppConfig; project: Project; cadFiles: CadFile[]; layerState: Record<number, LayerState>; alignments: Alignment[]; activeAlign: number | null
  onUpload: (f: File, crs: string, swap: boolean) => void; onLayer: (id: number, p: Partial<LayerState>) => void
  onFit: (b: number[]) => void; onActiveAlign: (id: number) => void; onPatchAlign: (id: number, b: { start_sta?: number; name?: string }) => void
}) {
  const [crs, setCrs] = useState(project.crs)
  const [swap, setSwap] = useState(false)
  const [open, setOpen] = useState<number | null>(cadFiles[0]?.id ?? null)
  const fileRef = useRef<HTMLInputElement>(null)
  useEffect(() => setCrs(project.crs), [project])
  return (
    <div>
      <h3>설계 선형 (STA 기준)</h3>
      {!alignments.length && <p className="hint">지도에서 중심선 객체를 클릭한 뒤 [중심선으로 지정]을 누르십시오.</p>}
      <ul className="list">
        {alignments.map((a) => (
          <li key={a.id} className={a.id === activeAlign ? 'sel' : ''} onClick={() => onActiveAlign(a.id)}>
            <b>{a.name}</b>
            <small>{a.start_sta_text} ~ {a.end_sta_text} · L={a.length.toFixed(3)} m · {a.layer}</small>
            {a.id === activeAlign && (
              <span className="row" onClick={(e) => e.stopPropagation()}>
                시점 STA(m)
                <input type="number" step="0.001" defaultValue={a.start_sta} key={a.start_sta}
                  onBlur={(e) => { const v = Number(e.target.value); if (!Number.isNaN(v) && v !== a.start_sta) onPatchAlign(a.id, { start_sta: v }) }} />
              </span>
            )}
          </li>
        ))}
      </ul>

      <h3>DXF 업로드</h3>
      <div className="form">
        <label>도면 좌표계
          <select value={crs} onChange={(e) => setCrs(e.target.value)}>
            {cfg.crs.map((c) => <option key={c.code} value={c.code}>{c.code} {c.name}</option>)}
          </select>
        </label>
        <label className="check"><input type="checkbox" checked={swap} onChange={(e) => setSwap(e.target.checked)} /> X/Y 교환 (측량 좌표 X=북향 도면)</label>
        <input ref={fileRef} type="file" accept=".dxf" hidden onChange={(e) => { const f = e.target.files?.[0]; if (f) onUpload(f, crs, swap); e.target.value = '' }} />
        <button className="primary" onClick={() => fileRef.current?.click()}>DXF 파일 선택</button>
        <p className="hint">DWG는 Civil 3D/AutoCAD에서 DXF로 저장 후 업로드. 원본 파일은 변경 없이 보관됩니다.</p>
      </div>

      <h3>도면 목록</h3>
      {cadFiles.map((c) => (
        <div key={c.id} className="cad">
          <div className="cad-head" onClick={() => setOpen(open === c.id ? null : c.id)}>
            <b>{c.filename}</b> <small>v{c.version} · {c.source_crs}{c.swap_xy ? ' · XY교환' : ''}</small>
            <button onClick={(e) => { e.stopPropagation(); onFit(c.bbox_wgs84) }}>범위</button>
          </div>
          {c.warnings.map((w, i) => <p key={i} className="warn">⚠ {w}</p>)}
          {open === c.id && (
            <div className="layers">
              <div className="row">
                <button onClick={() => c.layers.forEach((l) => onLayer(l.id, { visible: true }))}>전체 표시</button>
                <button onClick={() => c.layers.forEach((l) => onLayer(l.id, { visible: false }))}>전체 숨김</button>
              </div>
              {c.layers.map((l) => {
                const s = layerState[l.id]
                if (!s) return null
                return (
                  <div key={l.id} className="layer">
                    <input type="checkbox" checked={s.visible} onChange={(e) => onLayer(l.id, { visible: e.target.checked })} />
                    <input type="color" value={s.color} onChange={(e) => onLayer(l.id, { color: e.target.value })} />
                    <span className="lname" title={l.name}>{l.name} <small>({l.feature_count})</small></span>
                    <select value={s.width} onChange={(e) => onLayer(l.id, { width: Number(e.target.value) })} title="선 굵기">
                      {[1, 2, 3, 4, 6].map((w) => <option key={w} value={w}>{w}px</option>)}
                    </select>
                    <input type="range" min={0.1} max={1} step={0.1} value={s.opacity} onChange={(e) => onLayer(l.id, { opacity: Number(e.target.value) })} title="투명도" />
                  </div>
                )
              })}
            </div>
          )}
        </div>
      ))}
    </div>
  )
}

function PhotoTab({ project, photos, onUpload, onOpen, onPlace, onFilter, onFitAll }: {
  project: Project; photos: Photo[]; onUpload: (f: File[]) => void; onOpen: (id: number) => void; onPlace: (id: number) => void
  onFilter: (q: string, d: string) => void; onFitAll: () => void
}) {
  const ref = useRef<HTMLInputElement>(null)
  const dirRef = useRef<HTMLInputElement>(null)
  useEffect(() => { dirRef.current?.setAttribute('webkitdirectory', '') }, [])
  const [q, setQ] = useState('')
  const [d, setD] = useState('')
  const noGps = photos.filter((p) => p.lon == null)
  void project
  return (
    <div>
      <input ref={ref} type="file" multiple accept=".jpg,.jpeg,.heic,.heif,image/jpeg,image/heic" hidden
        onChange={(e) => { const f = [...(e.target.files ?? [])]; if (f.length) onUpload(f); e.target.value = '' }} />
      <input ref={dirRef} type="file" multiple hidden
        onChange={(e) => { const f = [...(e.target.files ?? [])]; if (f.length) onUpload(f); e.target.value = '' }} />
      <div className="row">
        <button className="primary" style={{ flex: 1 }} onClick={() => ref.current?.click()}>사진 파일 선택</button>
        <button className="primary" style={{ flex: 1 }} onClick={() => dirRef.current?.click()}>사진 폴더 선택</button>
      </div>
      <p className="hint">JPG·HEIC, 하위 폴더 포함. 이미 등록된 사진은 자동으로 건너뜁니다.</p>
      {photos.some((p) => p.lon != null) && <button className="block" onClick={onFitAll}>전체 사진 위치로 이동</button>}
      <div className="row filter">
        <input placeholder="파일명" value={q} onChange={(e) => setQ(e.target.value)} />
        <input type="date" value={d} onChange={(e) => setD(e.target.value)} />
        <button onClick={() => onFilter(q, d)}>검색</button>
      </div>
      {noGps.length > 0 && <>
        <h3>GPS 없는 사진 {noGps.length}장 – 위치 지정 필요</h3>
        <ul className="thumbs">{noGps.map((p) => (
          <li key={p.id}><img src={p.thumb_url} onClick={() => onOpen(p.id)} /><small>{p.filename}</small><button onClick={() => onPlace(p.id)}>위치 지정</button></li>
        ))}</ul>
      </>}
      <h3>위치 등록 사진 {photos.length - noGps.length}장</h3>
      <ul className="thumbs">{photos.filter((p) => p.lon != null).map((p) => (
        <li key={p.id} onClick={() => onOpen(p.id)}><img src={p.thumb_url} loading="lazy" /><small>{p.filename}<br />{fmtDate(p.taken_at)}{p.location_source !== 'exif' ? ` · ${p.location_source === 'manual' ? '수동' : '기기GPS'}` : ''}</small></li>
      ))}</ul>
    </div>
  )
}

function SurveyTab({ surveys, photoById, onOpen, onPhoto }: { surveys: Survey[]; photoById: Map<number, Photo>; onOpen: (s: Survey) => void; onPhoto: (id: number) => void }) {
  return (
    <ul className="list">
      {!surveys.length && <li className="hint">조사 기록이 없습니다. 지도 우측 ✎ 버튼으로 기록합니다.</li>}
      {surveys.map((s) => (
        <li key={s.id} onClick={() => onOpen(s)}>
          <b>[{s.category}] {s.sta_text ? `STA ${s.sta_text} ${s.side === 'L' ? '좌' : s.side === 'R' ? '우' : ''} ${fmt(s.offset, 2)} m` : ''}</b>
          <small>{fmtDate(s.surveyed_at)}{s.accuracy != null ? ` · GPS ±${s.accuracy.toFixed(0)} m` : ''}</small>
          {s.memo && <span>{s.memo}</span>}
          {s.note && <span className="warn">특이사항: {s.note}</span>}
          <span className="mini-thumbs">{s.photo_ids.map((id) => photoById.get(id) && <img key={id} src={photoById.get(id)!.thumb_url} onClick={(e) => { e.stopPropagation(); onPhoto(id) }} />)}</span>
        </li>
      ))}
    </ul>
  )
}

function Detail({ pick, project, photoById, surveys, alignments, cadFiles, onClose, onViewPhotos, onSetAlignment }: {
  pick: Pick; project: Project | null; photoById: Map<number, Photo>; surveys: Survey[]; alignments: Alignment[]; cadFiles: CadFile[]
  onClose: () => void; onViewPhotos: (ids: number[]) => void
  onSetAlignment: (b: { cad_file_id: number; handle: string; name: string; start_sta: number; reversed: boolean }) => void
}) {
  const [name, setName] = useState('중심선')
  const [sta, setSta] = useState(0)
  const [rev, setRev] = useState(false)
  let body: React.ReactNode = null
  if (pick.kind === 'cad') {
    const p = pick.props
    const cad = cadFiles.find((c) => c.id === pick.cadFileId)
    const canAlign = pick.geomType === 'LineString' && !!p.handle && project
    body = (<>
      <h4>도면 객체</h4>
      <table className="kv"><tbody>
        <tr><th>레이어</th><td>{String(p.layer)}</td></tr>
        <tr><th>종류</th><td>{String(p.type)}</td></tr>
        {p.handle != null && <tr><th>핸들</th><td>{String(p.handle)}</td></tr>}
        {p.text != null && <tr><th>문자</th><td>{String(p.text)}</td></tr>}
        <tr><th>도면</th><td>{cad?.filename} v{cad?.version}</td></tr>
      </tbody></table>
      {canAlign ? (
        <div className="form">
          <h4>중심선으로 지정</h4>
          <label>선형 이름<input value={name} onChange={(e) => setName(e.target.value)} /></label>
          <label>시점 STA (m) <input type="number" step="0.001" value={sta} onChange={(e) => setSta(Number(e.target.value))} /></label>
          <label className="check"><input type="checkbox" checked={rev} onChange={(e) => setRev(e.target.checked)} /> 진행방향 반대 (도면 작도 방향의 역순)</label>
          <button className="primary" onClick={() => onSetAlignment({ cad_file_id: pick.cadFileId, handle: String(p.handle), name, start_sta: sta, reversed: rev })}>중심선으로 지정</button>
          <p className="hint">좌/우는 지정한 진행방향 기준입니다. 측점방정식은 후속 지원.</p>
        </div>
      ) : pick.geomType === 'LineString' && !p.handle ? <p className="hint">블록 내부 객체는 중심선으로 지정할 수 없습니다.</p> : null}
    </>)
  } else if (pick.kind === 'photos') {
    body = (<>
      <h4>사진 {pick.ids.length}장</h4>
      <ul className="thumbs">{pick.ids.map((id, i) => { const p = photoById.get(id); return p && (
        <li key={id} onClick={() => onViewPhotos(pick.ids.slice(i).concat(pick.ids.slice(0, i)))}><img src={p.thumb_url} /><small>{p.filename}<br />{fmtDate(p.taken_at)}</small></li>) })}</ul>
    </>)
  } else if (pick.kind === 'survey') {
    const s = surveys.find((x) => x.id === pick.id)
    body = s && (<>
      <h4>현장조사 [{s.category}]</h4>
      <table className="kv"><tbody>
        <tr><th>일시</th><td>{fmtDate(s.surveyed_at)}</td></tr>
        <tr><th>STA</th><td>{s.sta_text ?? '-'} {s.side ? `${s.side === 'L' ? '좌' : s.side === 'R' ? '우' : '중심'} ${fmt(s.offset, 2)} m` : ''}</td></tr>
        <tr><th>좌표</th><td>{s.lat.toFixed(7)}, {s.lon.toFixed(7)}</td></tr>
        <tr><th>GPS 정확도</th><td>{s.accuracy != null ? `±${s.accuracy.toFixed(1)} m` : '지도 지정'}</td></tr>
        <tr><th>내용</th><td className="pre">{s.memo}</td></tr>
        <tr><th>특이사항</th><td className="pre">{s.note}</td></tr>
      </tbody></table>
      {s.photo_ids.length > 0 && <button onClick={() => onViewPhotos(s.photo_ids)}>사진 {s.photo_ids.length}장 보기</button>}
    </>)
  } else if (pick.kind === 'alignment') {
    const a = alignments.find((x) => x.id === pick.id)
    body = a && (<><h4>선형: {a.name}</h4><table className="kv"><tbody>
      <tr><th>구간</th><td>{a.start_sta_text} ~ {a.end_sta_text}</td></tr>
      <tr><th>연장</th><td>{a.length.toFixed(3)} m</td></tr>
      <tr><th>원본</th><td>{a.layer} / 핸들 {a.handle}</td></tr>
    </tbody></table></>)
  }
  return <section className="detail"><button className="close" onClick={onClose}>✕</button>{body}</section>
}

function GpsHud({ gps, err, station, align, alignments, onAlign, crs }: {
  gps: Gps | null; err: string; station: StationResult | null; align: Alignment | null; alignments: Alignment[]; onAlign: (id: number) => void; crs?: string
}) {
  const xy = gps && crs ? toProjected(crs, gps.lon, gps.lat) : null
  const accClass = !gps ? '' : gps.accuracy <= 5 ? 'good' : gps.accuracy <= 15 ? 'mid' : 'bad'
  return (
    <div className="hud">
      {err && <div className="warn">{err}</div>}
      {!gps && !err && <div>GPS 수신 대기 중…</div>}
      {gps && <>
        <div className="hud-main">
          {station ? <>
            <span className="sta">STA {station.sta_text}</span>
            <span className={`side ${station.side}`}>{station.side === 'C' ? '중심' : `${station.side_text} ${station.offset.toFixed(2)} m`}</span>
            {station.status !== 'within' && <span className="warn">{station.status === 'before_start' ? '시점 이전(연장선 기준)' : '종점 이후(연장선 기준)'}</span>}
          </> : <span className="hint">{align ? '계산 중…' : '설계 선형 미지정'}</span>}
        </div>
        <div className="hud-sub">
          <span className={`acc ${accClass}`}>GPS ±{gps.accuracy.toFixed(1)} m</span>
          {xy && <span>X {xy[0].toFixed(2)} Y {xy[1].toFixed(2)}</span>}
          <span>{gps.lat.toFixed(7)}, {gps.lon.toFixed(7)}</span>
          {alignments.length > 1 && <select value={align?.id ?? ''} onChange={(e) => onAlign(Number(e.target.value))}>{alignments.map((a) => <option key={a.id} value={a.id}>{a.name}</option>)}</select>}
        </div>
        <div className="hud-note">일반 GPS 참고값 · 측량 성과 아님</div>
      </>}
    </div>
  )
}

function PhotoViewer({ ids, idx, photoById, crs, onIdx, onClose, onPlace, onReset }: {
  ids: number[]; idx: number; photoById: Map<number, Photo>; crs?: string
  onIdx: (i: number) => void; onClose: () => void; onPlace: (id: number) => void; onReset: (id: number) => void
}) {
  const p = photoById.get(ids[idx])
  useEffect(() => {
    const h = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onClose()
      if (e.key === 'ArrowRight' && idx < ids.length - 1) onIdx(idx + 1)
      if (e.key === 'ArrowLeft' && idx > 0) onIdx(idx - 1)
    }
    window.addEventListener('keydown', h); return () => window.removeEventListener('keydown', h)
  }, [idx, ids, onClose, onIdx])
  if (!p) return null
  const xy = p.lon != null && crs ? toProjected(crs, p.lon, p.lat!) : null
  return (
    <div className="viewer" onClick={onClose}>
      <div className="viewer-box" onClick={(e) => e.stopPropagation()}>
        <img src={p.preview_url} alt={p.filename} />
        <div className="viewer-meta">
          <b>{p.filename}</b> {ids.length > 1 && <span>({idx + 1}/{ids.length})</span>}
          <div>촬영 {fmtDate(p.taken_at)} {p.camera && `· ${p.camera}`}</div>
          <div>위치 {p.lon != null ? `${p.lat!.toFixed(7)}, ${p.lon.toFixed(7)}` : '없음'} ({{ exif: 'EXIF GPS', manual: '수동 지정', gps: '기기 GPS', none: '-' }[p.location_source]})
            {xy && ` · X ${xy[0].toFixed(2)} Y ${xy[1].toFixed(2)}`}</div>
          {p.gps_error != null && <div>GPS 위치오차 ±{p.gps_error.toFixed(1)} m (기기 기록값)</div>}
          {p.direction != null && <div>촬영방향 {p.direction_true != null ? `진북 ${p.direction_true.toFixed(1)}°` : '진북 환산 불가'}
            {p.direction_ref === 'M' && ` (자북 ${p.direction.toFixed(1)}°${p.declination != null ? `, 자기편각 ${p.declination.toFixed(1)}° WMM2025` : ''})`}</div>}
          <div className="row">
            {idx > 0 && <button onClick={() => onIdx(idx - 1)}>◀ 이전</button>}
            {idx < ids.length - 1 && <button onClick={() => onIdx(idx + 1)}>다음 ▶</button>}
            <button onClick={() => onPlace(p.id)}>위치 수동 지정</button>
            {p.location_source === 'manual' && p.exif_lon != null && <button onClick={() => onReset(p.id)}>EXIF 위치로 복원</button>}
            <a href={p.original_url} target="_blank" rel="noreferrer"><button>원본</button></a>
            <button onClick={onClose}>닫기</button>
          </div>
        </div>
      </div>
    </div>
  )
}

const CATEGORIES = ['일반', '배수시설', '구조물', '도로·포장', '토공·사면', '지장물', '용지·경계', '기타']

function SurveyForm({ pos, alignment, station, onCancel, onSave }: {
  pos: { lon: number; lat: number; accuracy: number | null }; alignment: Alignment | null; station: StationResult | null
  onCancel: () => void; onSave: (d: { category: string; memo: string; note: string; photos: File[] }) => void
}) {
  const [category, setCategory] = useState('일반')
  const [memo, setMemo] = useState('')
  const [note, setNote] = useState('')
  const [files, setFiles] = useState<File[]>([])
  return (
    <div className="viewer" onClick={onCancel}>
      <form className="modal form" onClick={(e) => e.stopPropagation()} onSubmit={(e) => { e.preventDefault(); onSave({ category, memo, note, photos: files }) }}>
        <h3>현장조사 기록</h3>
        <p className="hint">위치 {pos.lat.toFixed(7)}, {pos.lon.toFixed(7)} {pos.accuracy != null ? `(GPS ±${pos.accuracy.toFixed(1)} m)` : '(지도 지정)'}
          {alignment && <><br />기준 선형 {alignment.name}{station ? ` · STA ${station.sta_text} ${station.side_text} ${station.offset.toFixed(2)} m` : ' · STA는 저장 시 계산'}</>}</p>
        <label>분류<select value={category} onChange={(e) => setCategory(e.target.value)}>{CATEGORIES.map((c) => <option key={c}>{c}</option>)}</select></label>
        <label>조사내용<textarea rows={3} value={memo} onChange={(e) => setMemo(e.target.value)} /></label>
        <label>특이사항<textarea rows={2} value={note} onChange={(e) => setNote(e.target.value)} /></label>
        <label>사진 (촬영 또는 선택)
          <input type="file" accept="image/jpeg,image/heic,.jpg,.jpeg,.heic" multiple capture="environment" onChange={(e) => setFiles([...(e.target.files ?? [])])} />
        </label>
        {files.length > 0 && <p className="hint">{files.length}장 선택</p>}
        <div className="row"><button type="button" onClick={onCancel}>취소</button><button type="submit" className="primary">저장</button></div>
      </form>
    </div>
  )
}
