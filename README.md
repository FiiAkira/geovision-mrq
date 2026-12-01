# GeoVision MRQ

Aplikasi web **GeoAI** untuk deteksi dan pemetaan kerusakan jalan di Kota Merauke menggunakan **YOLOv8**, **Django**, dan **MySQL**.

---

## Latar Belakang

Pemantauan kondisi infrastruktur jalan di Kota Merauke membutuhkan pencatatan yang cepat, terstruktur, dan berbasis lokasi geografis. **GeoVision MRQ** menggabungkan pelaporan partisipatif masyarakat dengan deteksi objek otomatis berbasis *computer vision* (YOLOv8) serta pemetaan Sistem Informasi Geografis (SIG) agar kerusakan jalan dapat dipetakan, divalidasi, dan diprioritaskan penanganannya secara efektif.

---

## Fitur Utama

Berdasarkan implementasi pada kode aplikasi:

- **Pelaporan & Deteksi Otomatis YOLOv8** (`/laporkan/`, `POST /api/laporan/buat/`)
  Unggah foto kerusakan jalan beserta koordinat GPS; sistem menjalankan inferensi YOLOv8 (*tiled inference* dengan *fallback*) untuk mengklasifikasikan jenis kerusakan (`Retak`, `Lubang`, `Degradasi Permukaan`) dan tingkat keparahan (`Ringan`, `Sedang`, `Berat`), sekaligus menyimpan gambar beranotasi *bounding box*.
- **Peta Interaktif & Heatmap Kerusakan** (`/peta/`, `GET /api/peta/heatmap/`)
  Visualisasi sebaran titik kerusakan jalan di Kota Merauke menggunakan **Leaflet.js** dan **OpenStreetMap**, lengkap dengan *layer heatmap* intensitas kerusakan.
- **Deteksi Duplikat Geospasial**
  Menggunakan perhitungan jarak **Haversine** (radius 10 meter) untuk mendeteksi laporan pada titik yang berdekatan dan menggabungkan jumlah pelapor (`report_count`).
- **Deteksi Real-Time Kamera & Layar** (`POST /api/deteksi-realtime/`, `POST /api/deteksi-layar/`)
  Analisis *frame* langsung dari kamera atau tangkapan layar (*screen share*) tanpa menyimpan laporan ke database.
- **Pelacakan Status Publik** (`/cek-status/`, `GET /api/laporan/cek-status/`)
  Setiap laporan memperoleh kode pelacakan unik berformat `GVM-YYYY-XXXXXX` beserta riwayat perubahan status (`RiwayatStatus`).
- **Dashboard Admin Terproteksi** (`/admin-panel/`, `/admin-panel/dashboard/`)
  - Pembaruan status penanganan (`MENUNGGU`, `DIVERIFIKASI`, `DALAM_PERBAIKAN`, `SELESAI`) dan penghapusan laporan.
  - Validasi hasil deteksi AI oleh admin (`BENAR`, `SALAH`, `KOREKSI`) beserta statistik akurasi.
  - Peringkat prioritas penanganan menggunakan metode **SAW (*Simple Additive Weighting*)** (`/api/admin/prioritas/`).
  - Grafik tren laporan 12 bulan terakhir (`/api/admin/tren/`).
  - Pengelolaan laporan masalah/bantuan pengguna (`/api/bantuan/`).
- **Ekspor Dataset Retraining YOLOv8** (`GET /api/admin/export-dataset/`, `python manage.py export_dataset`)
  Mengekspor laporan yang telah divalidasi menjadi arsip ZIP berisi `images/`, `labels/` (format YOLO ternormalisasi), dan `data.yaml`.

---

## Tech Stack

| Layer | Teknologi |
|---|---|
| Backend & Web Framework | Python, Django 4.2.13, Django REST Framework 3.15.1 |
| Computer Vision / AI | Ultralytics YOLOv8, OpenCV, Pillow, NumPy |
| Database | MySQL (`mysqlclient`) |
| Peta & Geospasial | Leaflet.js, OpenStreetMap, HTML5 Geolocation API, Haversine |
| Konfigurasi & Keamanan | `python-decouple`, `django-cors-headers`, `django-sslserver` |

---

## Screenshot

Simpan tangkapan layar aplikasi pada folder `docs/screenshots/`:

| Halaman | Lokasi File |
|---|---|
| Beranda & Ringkasan | `docs/screenshots/beranda.png` |
| Peta Interaktif & Heatmap | `docs/screenshots/peta.png` |
| Form Pelaporan & Deteksi AI | `docs/screenshots/laporan.png` |
| Dashboard Admin | `docs/screenshots/admin_dashboard.png` |

---

## Panduan Instalasi Lokal

### 1. Clone Repositori & Buat Virtual Environment

```bash
git clone https://github.com/<username>/geovision-mrq.git
cd geovision-mrq

python -m venv venv

# Windows
venv\Scripts\activate

# Linux / macOS
source venv/bin/activate
```

### 2. Install Dependencies

```bash
pip install -r requirements.txt
```

### 3. Setup Database MySQL

Jalankan perintah SQL berikut pada MySQL client:

```sql
CREATE DATABASE geoai_merauke_db
  CHARACTER SET utf8mb4
  COLLATE utf8mb4_unicode_ci;

CREATE USER 'geoai_user'@'localhost' IDENTIFIED BY 'ganti_password_aman';
GRANT ALL PRIVILEGES ON geoai_merauke_db.* TO 'geoai_user'@'localhost';
FLUSH PRIVILEGES;
```

### 4. Konfigurasi `.env`

Salin `.env.example` menjadi `.env`, lalu sesuaikan nilainya (terutama `SECRET_KEY` dan kredensial database):

```bash
cp .env.example .env
```

### 5. Menaruh File Model YOLOv8

Letakkan file bobot model YOLOv8 ke direktori `ai_models/` dengan nama yang sesuai dengan default `YOLO_MODEL_PATH` pada [`geoai_project/settings.py`](geoai_project/settings.py):

```text
ai_models/kerusakan_jalan.pt
```

Lihat [`ai_models/README.md`](ai_models/README.md) untuk informasi kelas deteksi dan tautan unduh model. Jika ingin menjalankan aplikasi tanpa file model terlebih dahulu, atur `YOLO_USE_DUMMY=True` di `.env`.

### 6. Migrasi, Superuser, Data Demo, dan Jalankan Server

```bash
# Terapkan migrasi database
python manage.py migrate

# Buat akun admin
python manage.py createsuperuser

# (Opsional) Isi data laporan dummy di sekitar Kota Merauke
python manage.py seed_demo --count 15

# Jalankan server development
python manage.py runserver
```

Akses aplikasi di `http://127.0.0.1:8000/`.

---

## Struktur Folder

```text
geoai_damageroad/
├── ai_models/                  # Bobot model YOLOv8 (kerusakan_jalan.pt, tidak di-commit)
│   └── README.md
├── docs/
│   └── screenshots/            # Slot screenshot aplikasi
├── geoai_app/                  # Aplikasi utama Django
│   ├── management/
│   │   └── commands/
│   │       ├── export_dataset.py
│   │       └── seed_demo.py
│   ├── migrations/             # File migrasi database
│   ├── templates/              # Template HTML
│   ├── admin.py
│   ├── admin_views.py
│   ├── api_urls.py
│   ├── html_views.py
│   ├── models.py
│   ├── urls.py
│   └── views.py
├── geoai_project/              # Konfigurasi proyek Django
│   ├── settings.py
│   ├── urls.py
│   └── wsgi.py
├── logs/                       # File log aplikasi (dibuat otomatis saat startup)
├── media/                      # Upload pengguna & hasil anotasi (tidak di-commit)
├── static/                     # Aset statis
├── .env.example                # Template variabel environment
├── .gitignore
├── manage.py
└── requirements.txt
```

---

## Catatan Keamanan & Mode Demo

- Pada [`geoai_project/settings.py`](geoai_project/settings.py), `REST_FRAMEWORK['DEFAULT_PERMISSION_CLASSES']` saat ini menggunakan `rest_framework.permissions.AllowAny` untuk memudahkan pengujian/mode demo. Untuk penggunaan produksi (*production*), ubah menjadi `rest_framework.permissions.IsAuthenticated` dan pastikan seluruh endpoint sensitif terlindungi autentikasi.
- Pastikan `DEBUG=False` serta `SECRET_KEY` yang kuat dan unik diatur di `.env` sebelum deployment.

---

## Pengembang

**Lutfi Ardiananto**
Program Studi Sistem Informasi — Universitas Musamus
