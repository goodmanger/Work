/**
 * 공통 지도 관리 모듈.
 * 배경지도는 동일 Map/View 위에서 타일 레이어만 교체하므로 중심·축척·중첩 레이어가 그대로 유지된다(명세 3-2).
 */
import Map from 'ol/Map'
import View from 'ol/View'
import Feature, { type FeatureLike } from 'ol/Feature'
import TileLayer from 'ol/layer/Tile'
import VectorLayer from 'ol/layer/Vector'
import VectorSource from 'ol/source/Vector'
import Cluster from 'ol/source/Cluster'
import OSM from 'ol/source/OSM'
import XYZ from 'ol/source/XYZ'
import GeoJSON from 'ol/format/GeoJSON'
import { Point, LineString, Circle as CircleGeom, Polygon, type Geometry } from 'ol/geom'
import { Style, Stroke, Fill, Circle as CircleStyle, Text, RegularShape } from 'ol/style'
import { fromLonLat, toLonLat } from 'ol/proj'
import { getLength, getArea } from 'ol/sphere'
import { toProjected } from './crs'
import { boundingExtent } from 'ol/extent'
import Draw from 'ol/interaction/Draw'
import { ScaleLine, defaults as defaultControls } from 'ol/control'
import type { Alignment, CadFile, Photo, Survey } from './api'

export type BaseMapId = 'osm' | 'vworld_base' | 'vworld_satellite' | 'vworld_hybrid' | 'vworld_white'

export const BASE_MAPS: { id: BaseMapId; name: string; vworld: boolean }[] = [
  { id: 'vworld_satellite', name: '브이월드 항공사진', vworld: true },
  { id: 'vworld_hybrid', name: '브이월드 하이브리드', vworld: true },
  { id: 'vworld_base', name: '브이월드 일반지도', vworld: true },
  { id: 'vworld_white', name: '브이월드 백지도', vworld: true },
  { id: 'osm', name: 'OpenStreetMap', vworld: false },
]

const VW_ATTR = '© 국토교통부 브이월드'
const vworld = (layer: string) => new XYZ({
  url: `/api/tiles/vworld/${layer}/{z}/{y}/{x}`, maxZoom: 19, minZoom: 6, attributions: VW_ATTR, crossOrigin: 'anonymous',
})

export type Pick =
  | { kind: 'cad'; props: Record<string, unknown>; cadFileId: number; geomType: string; lonlat: [number, number] }
  | { kind: 'photos'; ids: number[] }
  | { kind: 'survey'; id: number }
  | { kind: 'alignment'; id: number }
  | { kind: 'empty'; lonlat: [number, number] }

export class MapController {
  map: Map
  private bases: Record<BaseMapId, TileLayer[]>
  private cadLayers = new globalThis.Map<number, VectorLayer>() // key: cad layer id
  private cadLayerFile = new globalThis.Map<number, number>()
  private alignSrc = new VectorSource()
  private photoSrc = new VectorSource()
  private photoLayer: VectorLayer
  private surveySrc = new VectorSource()
  private gpsSrc = new VectorSource()
  private measureSrc = new VectorSource()
  private draw: Draw | null = null
  private clickHandler: ((p: Pick) => void) | null = null
  private oneShotClick: ((lonlat: [number, number]) => void) | null = null
  private selectedPhotoId: number | null = null
  private activeAlignmentId: number | null = null
  onPointer: ((lonlat: [number, number]) => void) | null = null
  onMeasure: ((text: string) => void) | null = null
  /** 측정 기준 좌표계(프로젝트 TM). 없으면 구면 계산 */
  measureCrs: string | null = null

  constructor(target: HTMLElement) {
    this.bases = {
      osm: [new TileLayer({ source: new OSM() })],
      vworld_base: [new TileLayer({ source: vworld('Base') })],
      vworld_satellite: [new TileLayer({ source: vworld('Satellite') })],
      vworld_hybrid: [new TileLayer({ source: vworld('Satellite') }), new TileLayer({ source: vworld('Hybrid') })],
      vworld_white: [new TileLayer({ source: vworld('white') })],
    }
    const baseLayers = Object.values(this.bases).flat()
    baseLayers.forEach((l) => { l.setVisible(false); l.setZIndex(0) })

    this.photoLayer = new VectorLayer({
      source: new Cluster({ distance: 36, minDistance: 12, source: this.photoSrc }),
      style: (f) => this.photoStyle(f), zIndex: 50,
    })
    this.map = new Map({
      target,
      layers: [
        ...baseLayers,
        new VectorLayer({ source: this.alignSrc, style: (f) => this.alignStyle(f), zIndex: 40 }),
        this.photoLayer,
        new VectorLayer({ source: this.surveySrc, style: (f) => surveyStyle(f), zIndex: 55 }),
        new VectorLayer({ source: this.measureSrc, style: measureStyle, zIndex: 60 }),
        new VectorLayer({ source: this.gpsSrc, style: gpsStyle, zIndex: 70 }),
      ],
      view: new View({ center: fromLonLat([127.0, 37.5]), zoom: 8, maxZoom: 21, enableRotation: false }),
      controls: defaultControls({ zoom: false, rotate: false }).extend([new ScaleLine({ units: 'metric' })]),
    })
    this.map.on('singleclick', (e) => this.handleClick(e.pixel, e.coordinate))
    this.map.on('pointermove', (e) => {
      if (e.dragging) return
      this.onPointer?.(toLonLat(e.coordinate) as [number, number])
      const hit = this.map.hasFeatureAtPixel(e.pixel, { hitTolerance: 4 })
      const el = this.map.getTargetElement()
      if (el) el.style.cursor = hit ? 'pointer' : ''
    })
  }

  setBaseMap(id: BaseMapId) {
    for (const [k, ls] of Object.entries(this.bases)) ls.forEach((l) => l.setVisible(k === id))
  }

  onClick(fn: (p: Pick) => void) { this.clickHandler = fn }
  /** 다음 지도 클릭 1회의 좌표를 받는다(사진 수동 위치 지정 등). */
  pickOnce(fn: ((lonlat: [number, number]) => void) | null) {
    this.oneShotClick = fn
    this.map.getTargetElement()?.classList.toggle('picking', !!fn)
  }

  private handleClick(pixel: number[], coord: number[]) {
    const lonlat = toLonLat(coord) as [number, number]
    if (this.oneShotClick) { const f = this.oneShotClick; this.pickOnce(null); f(lonlat); return }
    if (this.draw) return
    let result: Pick | null = null
    this.map.forEachFeatureAtPixel(pixel, (f, layer) => {
      if (layer === this.photoLayer) {
        const members = (f.get('features') as Feature[]) || []
        result = { kind: 'photos', ids: members.map((m) => m.get('id') as number) }
        return true
      }
      const k = f.get('_kind')
      if (k === 'survey') { result = { kind: 'survey', id: f.get('id') }; return true }
      if (k === 'alignment') { result = { kind: 'alignment', id: f.get('id') }; return true }
      if (k === 'gps' || k === 'measure') return false
      const props = { ...f.getProperties() }
      delete props.geometry
      const g = f.getGeometry()
      result = { kind: 'cad', props, cadFileId: f.get('_cad_file') as number, geomType: g?.getType() ?? '', lonlat }
      return true
    }, { hitTolerance: 5 })
    this.clickHandler?.(result ?? { kind: 'empty', lonlat })
  }

  // ------------------------------------------------------------ CAD
  addCadLayer(cad: CadFile, layerId: number, url: string, color: string) {
    if (this.cadLayers.has(layerId)) return
    const src = new VectorSource({ url, format: new GeoJSON({ featureProjection: 'EPSG:3857' }) })
    src.on('featuresloadend', (e) => e.features?.forEach((f) => (f as Feature).set('_cad_file', cad.id)))
    const layer = new VectorLayer({ source: src, zIndex: 20, declutter: false })
    layer.set('color', color)
    layer.set('width', 2)
    layer.setStyle((f, res) => cadStyle(f, res, layer.get('color'), layer.get('width')))
    this.cadLayers.set(layerId, layer)
    this.cadLayerFile.set(layerId, cad.id)
    this.map.addLayer(layer)
  }
  removeCadLayer(layerId: number) {
    const l = this.cadLayers.get(layerId)
    if (l) { this.map.removeLayer(l); this.cadLayers.delete(layerId); this.cadLayerFile.delete(layerId) }
  }
  clearCad() { [...this.cadLayers.keys()].forEach((k) => this.removeCadLayer(k)) }
  setCadLayerVisible(layerId: number, v: boolean) { this.cadLayers.get(layerId)?.setVisible(v) }
  setCadLayerOpacity(layerId: number, o: number) { this.cadLayers.get(layerId)?.setOpacity(o) }
  setCadLayerColor(layerId: number, c: string) {
    const l = this.cadLayers.get(layerId); if (l) { l.set('color', c); l.changed() }
  }
  setCadLayerWidth(layerId: number, w: number) {
    const l = this.cadLayers.get(layerId); if (l) { l.set('width', w); l.changed() }
  }

  // ------------------------------------------------------------ 선형
  setAlignments(list: Alignment[], activeId: number | null) {
    this.activeAlignmentId = activeId
    this.alignSrc.clear()
    const fmt = new GeoJSON({ featureProjection: 'EPSG:3857' })
    for (const a of list) {
      const f = fmt.readFeature({ type: 'Feature', geometry: a.geometry, properties: { _kind: 'alignment', id: a.id, name: a.name } }) as Feature
      this.alignSrc.addFeature(f)
      const c = a.geometry.coordinates
      this.alignSrc.addFeature(new Feature({ geometry: new Point(fromLonLat(c[0])), _kind: 'alignment', id: a.id, label: `BP ${a.start_sta_text}` }))
      this.alignSrc.addFeature(new Feature({ geometry: new Point(fromLonLat(c[c.length - 1])), _kind: 'alignment', id: a.id, label: `EP ${a.end_sta_text}` }))
    }
  }
  private alignStyle(f: FeatureLike) {
    const active = f.get('id') === this.activeAlignmentId
    if (f.getGeometry()?.getType() === 'Point') {
      return new Style({
        image: new CircleStyle({ radius: 5, fill: new Fill({ color: '#ffd400' }), stroke: new Stroke({ color: '#000', width: 1.5 }) }),
        text: new Text({ text: f.get('label'), offsetY: -14, font: 'bold 12px sans-serif', fill: new Fill({ color: '#000' }), stroke: new Stroke({ color: '#ffd400', width: 3 }) }),
      })
    }
    return [
      new Style({ stroke: new Stroke({ color: 'rgba(0,0,0,0.6)', width: active ? 7 : 5 }) }),
      new Style({ stroke: new Stroke({ color: active ? '#ffd400' : '#ffa000', width: active ? 4 : 2.5 }) }),
    ]
  }

  // ------------------------------------------------------------ 사진
  setPhotos(list: Photo[]) {
    this.photoSrc.clear()
    this.photoSrc.addFeatures(list.filter((p) => p.lon != null && p.lat != null).map((p) =>
      new Feature({ geometry: new Point(fromLonLat([p.lon!, p.lat!])), id: p.id, direction: p.direction_true, source: p.location_source })))
  }
  selectPhoto(id: number | null) { this.selectedPhotoId = id; this.photoLayer.changed() }
  private photoStyle(f: FeatureLike) {
    const members = f.get('features') as Feature[]
    if (members.length > 1) {
      return new Style({
        image: new CircleStyle({ radius: 13, fill: new Fill({ color: '#e53935' }), stroke: new Stroke({ color: '#fff', width: 2 }) }),
        text: new Text({ text: String(members.length), font: 'bold 12px sans-serif', fill: new Fill({ color: '#fff' }) }),
      })
    }
    const m = members[0]
    const sel = m.get('id') === this.selectedPhotoId
    const manual = m.get('source') !== 'exif'
    const styles = [new Style({
      image: new CircleStyle({ radius: sel ? 9 : 7, fill: new Fill({ color: manual ? '#8e24aa' : '#e53935' }), stroke: new Stroke({ color: sel ? '#ffeb3b' : '#fff', width: sel ? 3 : 2 }) }),
    })]
    const dir = m.get('direction')
    if (dir != null) {
      // 촬영방향(진북 기준 시계방향 각도) 삼각형 표시
      styles.unshift(new Style({
        image: new RegularShape({ points: 3, radius: 8, displacement: [0, 14], rotation: (dir * Math.PI) / 180, rotateWithView: true, fill: new Fill({ color: '#e53935' }), stroke: new Stroke({ color: '#fff', width: 1 }) }),
      }))
    }
    return styles
  }

  // ------------------------------------------------------------ 조사기록
  setSurveys(list: Survey[]) {
    this.surveySrc.clear()
    this.surveySrc.addFeatures(list.map((s) => new Feature({ geometry: new Point(fromLonLat([s.lon, s.lat])), _kind: 'survey', id: s.id, label: s.category })))
  }

  // ------------------------------------------------------------ GPS
  setGps(pos: { lon: number; lat: number; accuracy: number } | null, nearest?: [number, number] | null) {
    this.gpsSrc.clear()
    if (!pos) return
    const c = fromLonLat([pos.lon, pos.lat])
    // 정확도 원: EPSG:3857 축척계수(1/cosφ) 보정
    const r = pos.accuracy / Math.cos((pos.lat * Math.PI) / 180)
    this.gpsSrc.addFeature(new Feature({ geometry: new CircleGeom(c, r), _kind: 'gps', part: 'acc' }))
    if (nearest) this.gpsSrc.addFeature(new Feature({ geometry: new LineString([c, fromLonLat(nearest)]), _kind: 'gps', part: 'perp' }))
    this.gpsSrc.addFeature(new Feature({ geometry: new Point(c), _kind: 'gps', part: 'pos' }))
  }

  // ------------------------------------------------------------ 이동
  goTo(lon: number, lat: number, zoom?: number) {
    const v = this.map.getView()
    v.animate({ center: fromLonLat([lon, lat]), zoom: zoom ?? Math.max(v.getZoom() ?? 16, 16), duration: 300 })
  }
  /** 위치가 있는 사진 전체 범위로 이동 */
  fitPhotos() {
    const ext = this.photoSrc.getExtent()
    if (ext && this.photoSrc.getFeatures().length && Number.isFinite(ext[0]))
      this.map.getView().fit(ext, { padding: [60, 60, 60, 60], maxZoom: 18, duration: 300 })
  }
  fitLonLatExtent(b: number[]) {
    const ext = boundingExtent([fromLonLat([b[0], b[1]]), fromLonLat([b[2], b[3]])])
    this.map.getView().fit(ext, { padding: [40, 40, 40, 40], maxZoom: 19, duration: 300 })
  }

  // ------------------------------------------------------------ 측정
  startMeasure(type: 'LineString' | 'Polygon' | null) {
    if (this.draw) { this.map.removeInteraction(this.draw); this.draw = null }
    if (!type) { this.measureSrc.clear(); this.onMeasure?.(''); return }
    this.draw = new Draw({ source: this.measureSrc, type, style: measureStyle })
    this.draw.on('drawstart', (e) => {
      this.measureSrc.clear()
      e.feature.getGeometry()?.on('change', (ev) => this.onMeasure?.(measureText(ev.target as Geometry, this.measureCrs)))
    })
    this.draw.on('drawend', (e) => { e.feature.set('_kind', 'measure'); this.onMeasure?.(measureText(e.feature.getGeometry()!, this.measureCrs)) })
    this.map.addInteraction(this.draw)
  }
}

// ------------------------------------------------------------ 스타일
const textStyleCache: Record<string, Style> = {}
function cadStyle(f: FeatureLike, res: number, layerColor: string, width: number) {
  const color = (f.get('color') as string) || layerColor
  const g = f.getGeometry()
  if (g?.getType() === 'Point') {
    const text = f.get('text') as string | undefined
    if (text) {
      // 도면 문자높이(m)를 화면 픽셀로 환산, 너무 작으면 숨김
      const h = Number(f.get('height') || 2.5) / res
      if (h < 6) return undefined
      return new Style({
        text: new Text({
          text, font: `${Math.min(h, 40).toFixed(0)}px sans-serif`, fill: new Fill({ color }), stroke: new Stroke({ color: 'rgba(0,0,0,0.7)', width: 2 }),
          rotation: (-(Number(f.get('rotation')) || 0) * Math.PI) / 180, textAlign: 'left', textBaseline: 'bottom',
        }),
      })
    }
    const key = color
    return (textStyleCache[key] ??= new Style({ image: new CircleStyle({ radius: 3, fill: new Fill({ color }) }) }))
  }
  return new Style({ stroke: new Stroke({ color, width }) })
}

function surveyStyle(f: FeatureLike) {
  return new Style({
    image: new RegularShape({ points: 4, radius: 9, angle: Math.PI / 4, fill: new Fill({ color: '#00897b' }), stroke: new Stroke({ color: '#fff', width: 2 }) }),
    text: new Text({ text: f.get('label'), offsetY: -16, font: '11px sans-serif', fill: new Fill({ color: '#fff' }), stroke: new Stroke({ color: '#00695c', width: 3 }) }),
  })
}

function gpsStyle(f: FeatureLike) {
  const part = f.get('part')
  if (part === 'acc') return new Style({ fill: new Fill({ color: 'rgba(33,150,243,0.15)' }), stroke: new Stroke({ color: 'rgba(33,150,243,0.6)', width: 1 }) })
  if (part === 'perp') return new Style({ stroke: new Stroke({ color: '#00e5ff', width: 2, lineDash: [6, 4] }) })
  return new Style({ image: new CircleStyle({ radius: 8, fill: new Fill({ color: '#2196f3' }), stroke: new Stroke({ color: '#fff', width: 3 }) }) })
}

function measureStyle() {
  return new Style({
    stroke: new Stroke({ color: '#ff3d00', width: 2.5, lineDash: [8, 4] }),
    fill: new Fill({ color: 'rgba(255,61,0,0.15)' }),
    image: new CircleStyle({ radius: 4, fill: new Fill({ color: '#ff3d00' }) }),
  })
}

/**
 * 거리·면적 측정. 프로젝트 좌표계(TM)가 있으면 평면직각좌표로 환산한 평면거리·면적(설계도면과 동일 기준),
 * 없으면 ol/sphere 구면 계산. Web Mercator 평면값은 사용하지 않는다(위도 37°에서 약 1.25배 과대).
 */
function measureText(g: Geometry, crs: string | null): string {
  let len: number | null = null, area: number | null = null, basis = '구면'
  const ring = g instanceof Polygon ? g.getCoordinates()[0] : g instanceof LineString ? g.getCoordinates() : null
  if (crs && ring) {
    const pts = ring.map((c) => { const ll = toLonLat(c); return toProjected(crs, ll[0], ll[1]) })
    if (pts.every((p) => p)) {
      const P = pts as [number, number][]
      basis = crs
      if (g instanceof Polygon) {
        let s = 0
        for (let i = 0; i < P.length - 1; i++) s += P[i][0] * P[i + 1][1] - P[i + 1][0] * P[i][1]
        area = Math.abs(s) / 2  // 신발끈(사선) 공식
      } else {
        len = 0
        for (let i = 0; i < P.length - 1; i++) len += Math.hypot(P[i + 1][0] - P[i][0], P[i + 1][1] - P[i][1])
      }
    }
  }
  if (g instanceof Polygon) {
    const a = area ?? getArea(g)
    return `면적 ${a.toFixed(2)} m²${a > 10000 ? ` (${(a / 10000).toFixed(4)} ha)` : ''} · ${basis}`
  }
  const l = len ?? getLength(g)
  return `거리 ${l.toFixed(2)} m · ${basis}`
}
