// 화면 좌표 표시용 proj4 정의 (EPSG 공식 정의값). 실제 STA·도면 변환은 서버(pyproj)에서 수행한다.
import proj4 from 'proj4'

const GRS80_TM = (lon0: number) =>
  `+proj=tmerc +lat_0=38 +lon_0=${lon0} +k=1 +x_0=200000 +y_0=600000 +ellps=GRS80 +towgs84=0,0,0,0,0,0,0 +units=m +no_defs`

proj4.defs('EPSG:5185', GRS80_TM(125))
proj4.defs('EPSG:5186', GRS80_TM(127))
proj4.defs('EPSG:5187', GRS80_TM(129))
proj4.defs('EPSG:5188', GRS80_TM(131))
proj4.defs('EPSG:5179', '+proj=tmerc +lat_0=38 +lon_0=127.5 +k=0.9996 +x_0=1000000 +y_0=2000000 +ellps=GRS80 +towgs84=0,0,0,0,0,0,0 +units=m +no_defs')

export function toProjected(crs: string, lon: number, lat: number): [number, number] | null {
  try { return proj4('EPSG:4326', crs, [lon, lat]) as [number, number] } catch { return null }
}
