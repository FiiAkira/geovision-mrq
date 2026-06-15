# GeoAI Merauke
## Sistem Monitoring Deteksi Kerusakan Jalan Menggunakan SIG Berbasis AI
**Kota Merauke — Provinsi Papua Selatan**

---

## Stack Teknologi

| Layer       | Teknologi                                         |
|-------------|---------------------------------------------------|
| Backend     | Django 4.2 (Python)                               |
| Database    | MySQL 8.x                                         |
| Frontend    | HTML5, CSS3, Tailwind CSS (CDN)                   |
| Peta        | Leaflet.js + OpenStreetMap                        |
| Geolokasi   | HTML5 Geolocation API                             |
| AI          | YOLOv8 (Ultralytics) — placeholder mode aktif     |
| API         | Django REST Framework                             |

---

## Struktur Folder

```
geoai_merauke/
├── geoai_project/          # Konfigurasi proyek Django
│   ├── __init__.py
│   ├── settings.py         # Settings utama (DB, CORS, media, AI)
│   ├── urls.py             # URL routing utama
│   └── wsgi.py
│
├── geoai_app/              # Aplikasi utama
│   ├── migrations/         # File migrasi database
│   ├── __init__.py
│   ├── models.py           # Model LaporanJalan
│   ├── admin.py            # Registrasi admin + kustomisasi
│   ├── urls.py             # URL views HTML (akan diisi)
│   └── api_urls.py         # URL REST API (akan diisi)
│
├── static/                 # File statis (CSS, JS, gambar)
│   ├── css/
│   ├── js/
│   └── images/
│
├── media/                  # Upload pengguna (tidak di-commit)
│   ├── uploads/            # Foto asli dari pelapor
│   └── hasil_deteksi/      # Foto hasil anotasi AI
│
├── templates/              # Template HTML Django
├── ai_models/              # Model YOLOv8 terlatih (tidak di-commit)
├── manage.py
├── requirements.txt
├── .env.example            # Contoh konfigurasi environment
└── .gitignore
```

---

## Panduan Setup

### 1. Siapkan virtual environment

```bash
python -m venv venv

# Windows
venv\Scripts\activate

# Linux / macOS
source venv/bin/activate
```

### 2. Install dependencies

```bash
pip install -r requirements.txt
```

### 3. Buat database MySQL

```sql
-- Jalankan di MySQL client / phpMyAdmin / DBeaver
CREATE DATABASE geoai_merauke_db
  CHARACTER SET utf8mb4
  COLLATE utf8mb4_unicode_ci;
```

### 4. Konfigurasi environment

```bash
cp .env.example .env
# Edit .env — isi DB_PASSWORD dan sesuaikan nilai lainnya
```

### 5. Buat folder media & ai_models

```bash
mkdir -p media/uploads media/hasil_deteksi staticfiles ai_models
```

### 6. Jalankan migrasi

```bash
# Buat file migrasi dari models.py
python manage.py makemigrations geoai_app

# Terapkan ke database MySQL
python manage.py migrate
```

### 7. Buat superuser admin

```bash
python manage.py createsuperuser
```

### 8. Jalankan server development

```bash
python manage.py runserver
```

Akses:
- **Aplikasi utama** → http://127.0.0.1:8000/
- **Admin Django**   → http://127.0.0.1:8000/admin/
- **REST API**       → http://127.0.0.1:8000/api/

---

## Model Database — LaporanJalan

| Field               | Tipe                | Keterangan                              |
|---------------------|---------------------|-----------------------------------------|
| `id`                | BigAutoField (PK)   | Primary key otomatis                    |
| `nama_pelapor`      | CharField(150)      | Nama warga pelapor                      |
| `foto`              | ImageField          | Foto asli kerusakan                     |
| `foto_hasil_deteksi`| ImageField          | Foto anotasi YOLOv8 (opsional)          |
| `jenis_kerusakan`   | CharField(choices)  | RETAK / LUBANG / DEGRADASI              |
| `tingkat_keparahan` | CharField(choices)  | RINGAN / SEDANG / BERAT                 |
| `latitude`          | DecimalField(10,7)  | Koordinat lintang                       |
| `longitude`         | DecimalField(10,7)  | Koordinat bujur                         |
| `alamat`            | TextField           | Alamat / keterangan lokasi              |
| `status`            | CharField(choices)  | MENUNGGU / DIVERIFIKASI / DALAM_PERBAIKAN / SELESAI |
| `created_at`        | DateTimeField       | Timestamp laporan dibuat (auto)         |
| `updated_at`        | DateTimeField       | Timestamp terakhir diperbarui (auto)    |

---

## Catatan AI (YOLOv8)

Saat ini `YOLO_USE_DUMMY=True` di `.env`. Sistem akan mengembalikan
**respons placeholder** tanpa memerlukan model terlatih.

Setelah training selesai:
1. Simpan model ke `ai_models/kerusakan_jalan.pt`
2. Set `YOLO_USE_DUMMY=False` di `.env`
3. Set `YOLO_MODEL_PATH=ai_models/kerusakan_jalan.pt`
4. Restart server

---

## Fitur 1 — Ekspor Dataset Retraining (YOLOv8)

Admin dapat mengekspor laporan yang sudah divalidasi menjadi dataset siap-pakai untuk retraining YOLOv8.

### Cara Ekspor via Dashboard Admin

1. Login ke `/admin-panel/dashboard/`
2. Klik tombol **Unduh ZIP** pada panel "Ekspor Dataset Retraining YOLOv8"
3. File ZIP akan terunduh otomatis

### Cara Ekspor via Management Command

```bash
# Tampilkan statistik tanpa menulis file
python manage.py export_dataset --dry-run

# Ekspor ke folder default (BASE_DIR/exports/yolo_dataset/)
python manage.py export_dataset

# Ekspor ke folder kustom + buat ZIP otomatis
python manage.py export_dataset --output /path/ke/folder --zip
```

### Struktur ZIP yang Dihasilkan

```
dataset_yolo/
├── images/
│   ├── 1.jpg       # foto asli laporan id=1
│   ├── 2.jpg
│   └── ...
├── labels/
│   ├── 1.txt       # format YOLOv8: class_id x_center y_center width height
│   ├── 2.txt
│   └── ...
└── data.yaml       # konfigurasi kelas untuk yolo train
```

### Format Label (.txt)

Setiap baris dalam file `.txt` berformat YOLOv8 standar (koordinat ternormalisasi 0–1):

```
<class_id> <x_center> <y_center> <width> <height>
```

| class_id | Jenis Kerusakan |
|----------|-----------------|
| 0        | Retak           |
| 1        | Lubang          |
| 2        | Degradasi Permukaan |

- Laporan dengan `validasi_ai = KOREKSI` → gunakan `jenis_koreksi` sebagai label
- Laporan dengan `validasi_ai = BENAR` → gunakan `jenis_kerusakan` dari AI
- Laporan lama tanpa data bbox → menggunakan fallback full-image box (`0.5 0.5 1.0 1.0`)

### Cara Melatih Ulang Model dengan Dataset Ini

```bash
# Ekstrak ZIP
unzip dataset_yolo_20260615_120000.zip -d ./my_dataset/

# Install ultralytics (jika belum)
pip install ultralytics

# Latih dari model pretrained YOLOv8n/s/m
yolo train \
  model=yolov8n.pt \
  data=my_dataset/dataset_yolo/data.yaml \
  epochs=100 \
  imgsz=640 \
  project=runs/train \
  name=kerusakan_jalan_v2

# Model terbaik tersimpan di:
# runs/train/kerusakan_jalan_v2/weights/best.pt

# Salin ke project dan aktifkan
cp runs/train/kerusakan_jalan_v2/weights/best.pt ai_models/kerusakan_jalan.pt
# Set YOLO_USE_DUMMY=False di .env lalu restart server
```

### Rollback Fitur 1

Jika fitur ini ingin dinonaktifkan:
1. Hapus endpoint `admin/export-dataset/` dari `geoai_app/api_urls.py`
2. Hapus fungsi `admin_export_dataset()` dari `geoai_app/views.py`
3. Hapus tombol ekspor dari `admin_dashboard.html`
4. Rollback migration: `python manage.py migrate geoai_app 0006` (menghapus field `deteksi_boxes`)
