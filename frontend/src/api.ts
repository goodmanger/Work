export interface Project {
  id: number; name: string; business_name: string; location: string; crs: string; base_map: string; created_at: string
}
export interface CadLayerInfo { id: number; name: string; color: string; feature_count: number; url: string }
export interface CadFile {
  id: number; project_id: number; filename: string; version: number; source_crs: string; swap_xy: boolean
  bbox_wgs84: [number, number, number, number]; bbox_source: number[]; stats: Record<string, unknown>
  warnings: string[]; uploaded_at: string; layers: CadLayerInfo[]
}
export interface Alignment {
  id: number; name: string; cad_file_id: number; handle: string; layer: string; crs: string
  start_sta: number; end_sta: number; length: number; start_sta_text: string; end_sta_text: string
  geometry: { type: 'LineString'; coordinates: number[][] }
}
export interface StationResult {
  sta: number; sta_text: string; offset: number; side: 'L' | 'R' | 'C'; side_text: string; chainage: number
  status: 'within' | 'before_start' | 'after_end'; x: number; y: number; crs: string
  nearest_wgs84: [number, number]; alignment_id: number
}
export interface Photo {
  id: number; filename: string; lon: number | null; lat: number | null; altitude: number | null
  location_source: 'exif' | 'manual' | 'gps' | 'none'; exif_lon: number | null; exif_lat: number | null
  taken_at: string | null; direction: number | null; direction_ref: string | null; width: number; height: number
  direction_true: number | null; declination: number | null; gps_error: number | null
  camera: string; preview_url: string; thumb_url: string; original_url: string
}
export interface Survey {
  id: number; lon: number; lat: number; accuracy: number | null; category: string; memo: string; note: string
  station_profile_id: number | null; sta: number | null; sta_text: string | null; offset: number | null
  side: string | null; photo_ids: number[]; surveyed_at: string
}
export interface VworldStatus { configured: boolean; ok: boolean; message: string; domain?: string; layers: Record<string, { ok: boolean; status: number; detail: string }> }
export interface AppConfig { crs: { code: string; name: string }[]; vworld: boolean; version: string }

async function req<T>(url: string, init?: RequestInit): Promise<T> {
  const r = await fetch(url, init)
  if (r.status === 401 && !url.startsWith('/api/auth/')) window.dispatchEvent(new Event('fieldgis:logout'))
  if (!r.ok) {
    let msg = `${r.status} ${r.statusText}`
    try { const j = await r.json(); if (j.detail) msg = typeof j.detail === 'string' ? j.detail : JSON.stringify(j.detail) } catch { /* 본문 없음 */ }
    throw new Error(msg)
  }
  return r.json() as Promise<T>
}
const json = (method: string, body: unknown): RequestInit =>
  ({ method, headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) })

export const api = {
  authStatus: () => req<{ required: boolean; authenticated: boolean }>('/api/auth/status'),
  login: (password: string, remember: boolean) => req<{ ok: boolean }>('/api/auth/login', json('POST', { password, remember })),
  logout: () => req<{ ok: boolean }>('/api/auth/logout', { method: 'POST' }),
  config: () => req<AppConfig>('/api/config'),
  vworldStatus: () => req<VworldStatus>('/api/vworld/status'),
  projects: () => req<Project[]>('/api/projects'),
  createProject: (p: Partial<Project>) => req<Project>('/api/projects', json('POST', p)),
  cadFiles: (pid: number) => req<CadFile[]>(`/api/projects/${pid}/cad`),
  uploadCad: (pid: number, file: File, sourceCrs: string, swapXy: boolean) => {
    const fd = new FormData()
    fd.append('file', file); fd.append('source_crs', sourceCrs); fd.append('swap_xy', String(swapXy))
    return req<CadFile>(`/api/projects/${pid}/cad`, { method: 'POST', body: fd })
  },
  alignments: (pid: number) => req<Alignment[]>(`/api/projects/${pid}/alignments`),
  createAlignment: (pid: number, b: { cad_file_id: number; handle: string; name: string; start_sta: number; reversed: boolean }) =>
    req<Alignment>(`/api/projects/${pid}/alignments`, json('POST', b)),
  patchAlignment: (id: number, b: { name?: string; start_sta?: number }) => req<Alignment>(`/api/alignments/${id}`, json('PATCH', b)),
  station: (aid: number, lon: number, lat: number) =>
    req<StationResult>(`/api/alignments/${aid}/station?lon=${lon}&lat=${lat}`),
  photos: (pid: number, q = '', date = '') =>
    req<Photo[]>(`/api/projects/${pid}/photos?q=${encodeURIComponent(q)}&date=${encodeURIComponent(date)}`),
  uploadPhotos: (pid: number, files: File[]) => {
    const fd = new FormData()
    files.forEach((f) => fd.append('files', f))
    return req<{ results: { filename: string; id?: number; has_gps?: boolean; error?: string; duplicate_of?: number }[]; ok: number; no_gps: number; failed: number }>(
      `/api/projects/${pid}/photos`, { method: 'POST', body: fd })
  },
  setPhotoLocation: (id: number, b: { lon?: number; lat?: number; reset_to_exif?: boolean }) =>
    req<Photo>(`/api/photos/${id}/location`, json('PATCH', b)),
  surveys: (pid: number) => req<Survey[]>(`/api/projects/${pid}/surveys`),
  createSurvey: (pid: number, d: { lon: number; lat: number; accuracy?: number | null; category: string; memo: string; note: string; alignment_id?: number | null; photos: File[] }) => {
    const fd = new FormData()
    fd.append('lon', String(d.lon)); fd.append('lat', String(d.lat))
    if (d.accuracy != null) fd.append('accuracy', String(d.accuracy))
    fd.append('category', d.category); fd.append('memo', d.memo); fd.append('note', d.note)
    if (d.alignment_id) fd.append('alignment_id', String(d.alignment_id))
    d.photos.forEach((f) => fd.append('photos', f))
    return req<Survey & { photo_errors: { filename: string; error: string }[] }>(`/api/projects/${pid}/surveys`, { method: 'POST', body: fd })
  },
  search: (q: string) => req<{ title: string; lon: number; lat: number; type: string }[]>(`/api/search?q=${encodeURIComponent(q)}`),
}
