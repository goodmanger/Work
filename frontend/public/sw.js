// PWA 설치용 최소 서비스워커. 오프라인 캐시는 후속 단계(명세 13-11)이므로 네트워크 그대로 사용.
self.addEventListener('install', () => self.skipWaiting())
self.addEventListener('activate', (e) => e.waitUntil(self.clients.claim()))
self.addEventListener('fetch', () => {})
