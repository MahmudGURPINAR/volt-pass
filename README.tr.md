> **Dil:** [English](README.md) | Türkçe

# VOLT PASS

[![CI](https://github.com/MahmudGURPINAR/volt-pass/actions/workflows/ci.yml/badge.svg)](https://github.com/MahmudGURPINAR/volt-pass/actions/workflows/ci.yml)
[![Lisans: MIT](https://img.shields.io/badge/Lisans-MIT-171717.svg)](LICENSE)
[![Python 3.12+](https://img.shields.io/badge/Python-3.12%2B-3776AB.svg)](pyproject.toml)
[![React 19 + TypeScript](https://img.shields.io/badge/React-19%20%2B%20TypeScript-0A0A0A.svg)](frontend/package.json)

**VOLT PASS**; **FastAPI**, **SQLite (WAL + `BEGIN IMMEDIATE`)**, **Server-Sent Events (SSE)** ve **React + TypeScript + Tailwind CSS** ile geliştirilmiş gerçek zamanlı etkinlik biletleme, atomik koltuk kilitleme ve kriptografik QR kapı doğrulama uygulamasıdır.

Canlı bilet satışındaki kritik mühendislik problemlerine odaklanır: eşzamanlı isteklerde sıfır çifte satış, `Idempotency-Key` korumalı ödeme akışı, HMAC-SHA256 imzalı vektör SVG QR biletler, anti-replay kapı girişi ve sayfa yenilemeden çoklu sekme senkronizasyonu.

---

## Ekran Görüntüleri

### 1. Etkinlikler ve İnteraktif Salon Haritası (Koyu Tema)
Tek sepette en fazla 4 koltuk atomik kilitleme, sunucu UTC saatine bağlı canlı geri sayım, `120 sn / 15 sn` kilit süresi seçici, yeni etkinlik oluşturma ve 4 senaryolu ödeme çekmecesi.

![VOLT PASS Etkinlikler ve Salon Haritası](docs/images/events-seat-map.png)

### 2. Dijital Geçiş Kartları ve Taranabilir SVG QR
Koyu zemin üzerinde yüksek kontrastlı, sol kenarı kalın `#DDFC1A` şeritli beyaz dijital geçiş kartları, gerçek `segno` SVG QR kodları, tek tıkla SVG indirme, kapı terminaline aktarım ve koltuğu anında satışa açan bilet iptal/iade akışı.

![VOLT PASS Biletlerim](docs/images/digital-tickets.png)

### 3. Kapı Kontrol Terminali (4 Senaryolu Doğrulama)
Kamera veya izin yoksa sessiz pasif kalan `jsQR` kamera tarayıcı, masaüstü hızlı doğrulama araçları (`Kayıtlı Biletten Seç`, `QR Metni Yapıştır`, `Sahte İmzalı QR Dene`), net sonuç kartı ve canlı giriş denetim günlüğü.

![VOLT PASS Kapı Kontrol Terminali](docs/images/gate-terminal.png)

### 4. Operasyon Metrikleri ve 20 Paralel İstek Yarış Testi
Canlı doluluk, gelir (TL) ve kapı giriş metrikleri, durum geçiş günlüğü, Demo Sıfırlama ve tek bir boş koltuğa aynı anda 20 gerçek HTTP isteği gönderip **tam `1 × 201 Created` + `19 × 409 Conflict`** sonucunu kanıtlayan yarış laboratuvarı.

![VOLT PASS Operasyon ve Yarış Testi](docs/images/operations-concurrency-lab.png)

### 5. Tek Tıkla Geçişli Açık Tema
Keskin 1px kenarlıklar, 60/30/10 monokrom yüzey mimarisi ve yüksek okunabilirlikli açık/koyu tema geçişi.

![VOLT PASS Açık Tema](docs/images/events-light-theme.png)

---

## Temel Mühendislik Özellikleri

- **Atomik Çoklu Koltuk Kilidi (`SQLite WAL + BEGIN IMMEDIATE`):** Tek sepette en fazla 4 koltuk sunucu UTC saatine bağlı olarak atomik kilitlenir. Aynı boş koltuğa aynı milisaniyede gelen 20 paralel istekten yalnızca biri `201 Created`, diğer 19'u `409 Conflict` alır; kısmi çakışmada işlem tamamen geri alınır.
- **Çift Mekanizmalı Süre Dolumu Temizleyici:** Kilit süresi (`120 sn` Normal veya `15 sn` Hızlı Test) dolduğunda koltuklar hem her okuma/kilitleme isteğinde atomik olarak hem de arka plan temizleme göreviyle otomatik boşa düşer.
- **İdempotent 4 Senaryolu Ödeme (`Idempotency-Key`):** `SUCCESS`, `INSUFFICIENT_FUNDS`, `TIMEOUT` ve `USER_CANCELLED` senaryolarını destekler. Aynı `Idempotency-Key` ile tekrarlanan isteklerde çift bilet kesilmez, ilk sonucun aynısı döner; başarısız veya iptal edilen ödemelerde kilitli koltuklar anında serbest bırakılır.
- **HMAC-SHA256 İmzalı SVG QR ve Anti-Replay Kapı Kontrolü:** Satılan her koltuk için benzersiz bilet kodu (örn. `QR-4664-TR`), sabit zamanlı doğrulanan HMAC-SHA256 imzalı metin (`VP1|<kod>|<etkinlik>|<koltuk>|<imza>`) ve saf Python vektör SVG QR (`segno`) üretilir. Kapı doğrulama ucu `VALID`, `ALREADY_USED` (önceki giriş saatiyle), `INVALID_SIGNATURE` ve `CANCELLED` durumlarını atomik ayırt eder ve her denemeyi günlüğe yazar.
- **Canlı Çoklu Sekme Senkronizasyonu (SSE):** Kilit, süre dolumu, satış, iptal, giriş, etkinlik ekleme/silme, süre ayarı ve demo sıfırlama olayları `GET /api/stream` üzerinden açık tüm sekmelere anında yansır.
- **Sıfır Sahte Satışlı İlk Açılış:** Uygulama 0 bilet/sipariş ile yalnızca tamamen boş 3 örnek salonla açılır (Konser 70 koltuk, Teknoloji Zirvesi 60 koltuk, Tiyatro 80 koltuk; VIP, Standart ve Balkon TL fiyatlı).

---

## Teknoloji Yığını ve Klasör Yapısı

| Katman | Teknoloji | Varsayılan Port |
|---|---|---|
| **Backend** | Python 3.12+, FastAPI, Uvicorn, SQLite (`WAL` + `BEGIN IMMEDIATE`), Pydantic v2, `segno` | `8020` |
| **Frontend** | React 19, Vite 6, TypeScript 5, Tailwind CSS v4, `lucide-react`, `jsqr` | `5175` |
| **Kalite & CI** | Pytest (izole `tmp_path` + eşzamanlılık), Ruff, Bandit, `tsc --noEmit`, Vite build | GitHub Actions |

```text
volt-pass/
├── backend/
│   ├── config.py          # Göreceli yollar, portlar, TTL sabitleri, imza anahtarı
│   ├── database.py        # SQLite WAL + BEGIN IMMEDIATE şeması, 3 boş örnek etkinlik, sıfırlama
│   ├── schemas.py         # Pydantic v2 istek/yanıt modelleri
│   ├── main.py            # FastAPI uygulama fabrikası, CORS, lifespan temizleyici ve SSE kapanışı
│   ├── routes/            # events, locks, checkout, gate, stream (SSE)
│   └── services/          # locks, qr (HMAC + segno SVG), checkout, gate, sse yayıncısı
├── frontend/
│   ├── public/favicon.svg # Koyu/açık tema uyumlu VOLT PASS vektör ikonu
│   └── src/
│       ├── api.ts         # Tipli REST istemcisi, SSE aboneliği, 20 paralel yarış testi
│       ├── types.ts       # Ortak TypeScript API sözleşmeleri
│       ├── components/    # Header, SeatGrid, CartDrawer, CreateEventModal, TicketCard, WebcamQrScanner
│       └── pages/         # EventsPage, TicketsPage, GatePage, OpsPage
├── tests/                 # İzole veritabanı, etkinlik, kilit/eşzamanlılık, ödeme ve kapı/SSE testleri
├── docs/images/           # Uygulamanın gerçek ekran görüntüleri
├── Dockerfile             # Çok aşamalı, non-root (appuser) Node + Python 3.12 imajı
├── docker-compose.yml     # Tek origin (8020) ve kalıcı /app/data hacimli konteyner kurulumu
├── .dockerignore          # Temiz konteyner derleme bağlamı
├── Baslat.bat             # Windows tek tıkla taşınabilir başlatıcı
├── requirements.txt       # Çalışma zamanı Python bağımlılıkları
├── pyproject.toml         # Ruff ve Pytest yapılandırması
└── .github/workflows/ci.yml
```

---

## API Özeti

| Uç Nokta | Görev |
|---|---|
| `GET /api/health` | Sağlık durumu, SQLite günlük modu, etkinlik sayısı ve aktif kilit süresi |
| `GET /api/settings` · `PATCH /api/settings/lock-ttl` | Kilit süresini (`120` veya `15` sn) okuma ve değiştirme |
| `GET / POST / DELETE /api/events` · `GET /api/events/{id}` | Etkinlik yönetimi ve canlı koltuk haritası |
| `POST /api/locks` · `DELETE /api/locks/{lock_token}` | En fazla 4 koltuğu atomik kilitleme (`201` / `409`) veya bırakma |
| `POST /api/checkout` | `Idempotency-Key` zorunlu 4 senaryolu ödeme simülasyonu |
| `GET /api/tickets` · `GET /api/tickets/{code}/qr.svg` · `POST /api/tickets/{code}/cancel` | Bilet listeleme, SVG QR indirme, iptal/iade ile koltuğu satışa açma |
| `POST /api/gate/verify` · `GET /api/gate/logs` | 4 senaryolu atomik kapı doğrulama ve giriş denetim günlüğü |
| `GET /api/operations/metrics` · `GET /api/operations/transitions` · `POST /api/demo/reset` | Canlı metrikler, durum geçiş geçmişi ve tam demo sıfırlama |
| `GET /api/stream` | Gerçek zamanlı SSE olay akışı |

---

## Hızlı Başlangıç

### Yöntem 1 — Docker Compose (Önerilen Çoklu Platform)
Derlenmiş React arayüzünü ve FastAPI sunucusunu tek origin üzerinde (`http://localhost:8020`), kalıcı `/app/data` hacmi ve non-root `appuser` kullanıcısıyla başlatır ([Dockerfile](Dockerfile), [docker-compose.yml](docker-compose.yml)):

```bash
docker compose up --build
```

### Yöntem 2 — Windows Tek Tıkla Başlatıcı
Kök dizindeki [Baslat.bat](Baslat.bat) dosyasına çift tıklayın (veya terminalde `.\Baslat.bat` çalıştırın). Yalnızca göreceli yol kullanır; eksikse `.venv` ve `frontend/node_modules` kurulumunu yapar, Backend (`8020`) ile Frontend (`5175`) servislerini başlatır ve `http://127.0.0.1:5175` adresini tarayıcıda açar.

### Yöntem 3 — Manuel Kurulum (Geliştirme)

**Backend (`http://127.0.0.1:8020`):**
```bash
python -m venv .venv
# Windows: .venv\Scripts\activate  |  Linux/macOS: source .venv/bin/activate
pip install -r requirements.txt
uvicorn backend.main:app --host 127.0.0.1 --port 8020
```

**Frontend (`http://127.0.0.1:5175`):**
```bash
cd frontend
npm install
npm run dev
```

**Ortam Değişkenleri:**
- `VOLT_PASS_SIGNING_KEY` — QR bilet imzalama ve doğrulama için HMAC-SHA256 gizli anahtarı
- `VOLT_PASS_ENV` — Çalışma modu (varsayılan `development`; `production` iken `VOLT_PASS_SIGNING_KEY` eksikse fail-closed `RuntimeError` fırlatılır)
- `VOLT_PASS_ADMIN_KEY` — `DELETE /api/events/{id}` ve `POST /api/demo/reset` uçlarını `X-Admin-Key` başlığıyla koruyan isteğe bağlı yönetici anahtarı
- `VOLT_PASS_DB_PATH` — Özel SQLite veritabanı yolu (varsayılan: `data/volt_pass.db`)
- `VOLT_PASS_SIGNING_KEY_PATH` — Yerel geliştirme imza anahtarı dosya yolu (varsayılan: `data/.signing_key`)
- `VOLT_PASS_STATIC_DIR` — FastAPI üzerinden sunulacak derlenmiş frontend klasörü (varsayılanda `static/` veya `frontend/dist/` otomatik algılanır)
- `VITE_API_BASE` — Frontend istekleri için özel backend adresi (Vite dev modunda `http://127.0.0.1:8020`, üretim/Docker derlemesinde tek-origin `""`)

---

## Yerel Demo Kapsamı ve Güvenlik Sınırı

VOLT PASS; atomik SQLite eşzamanlılığını, idempotent ödeme akışını ve HMAC imzalı QR doğrulamasını sergileyen tek düğümlü bir yerel/konteyner mühendislik demosudur. Son kullanıcı hesap yönetimi, gerçek ödeme sağlayıcısı veya çok düğümlü replikasyon içermez.

- **QR İmza Anahtarı (`VOLT_PASS_SIGNING_KEY` ve `VOLT_PASS_ENV`):** `VOLT_PASS_SIGNING_KEY` verilmişse doğrudan kullanılır. `VOLT_PASS_ENV=production` modunda anahtar boş/tanımsızsa uygulama fail-closed `RuntimeError` ile reddeder. Yerel `development` modunda ise rastgele 256-bit anahtar üretilip `data/.signing_key` dosyasına (POSIX ortamında `0600` izinle) kaydedilir ve uyarı günlüğü yazılır.
- **Opsiyonel Yönetici Koruması (`VOLT_PASS_ADMIN_KEY`):** Yerel demo kolaylığı için `VOLT_PASS_ADMIN_KEY` boşken `DELETE /api/events/{id}` ve `POST /api/demo/reset` uçları açıktır. Değişken tanımlandığında isteklerde `X-Admin-Key` başlığı sabit zamanlı (`secrets.compare_digest`) doğrulanır; eksik veya hatalıysa `403 Forbidden` döner.
- **Sertleştirilmiş Sınırlar:** Açık CORS beyaz listesi (`GET, POST, PATCH, DELETE, OPTIONS` ve `Content-Type, Idempotency-Key, X-Admin-Key`), `Idempotency-Key` SHA-256 gövde eşleştirme kontrolü (uyuşmazlıkta `409 Conflict`), sonsuz koltuk tutmayı önleyen oturum kilit üst sınırı ve non-root (`appuser`) konteyner çalıştırma desteği uygulanmıştır. İnternete açık üretim kurulumları için TLS sonlandırma, kimlik doğrulama ve istemci-sunucu veritabanı/pub-sub mimarisi gerekir.

---

## Doğrulama ve Kalite Kontrolleri

```bash
# Backend lint, güvenlik taraması ve izole test paketi
ruff check .
bandit -r backend
pytest -v

# Frontend tip kontrolü ve üretim derlemesi
cd frontend
npm run typecheck
npm run build
```

Tüm kontroller her push ve pull request üzerinde [ci.yml](.github/workflows/ci.yml) aracılığıyla otomatik çalışır.

---

## Lisans

[MIT Lisansı](LICENSE) ile lisanslanmıştır — Telif Hakkı (c) 2026 Mahmud Gürpınar.
