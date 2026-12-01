# Model AI YOLOv8 — GeoVision MRQ

Direktori ini digunakan untuk menyimpan bobot model YOLOv8 (`.pt`) yang tidak disertakan ke dalam repositori Git karena ukuran file yang besar.

## Nama File Model

- **`kerusakan_jalan.pt`** — nama file default yang dikonfigurasi pada `YOLO_MODEL_PATH` di [`geoai_project/settings.py`](../geoai_project/settings.py).
- *(Catatan kode: fungsi `_get_cached_model()` di [`geoai_app/views.py`](../geoai_app/views.py) juga merujuk ke `ai_models/best.pt`; pastikan nama file model sesuai atau atur variabel lingkungan `YOLO_MODEL_PATH` di `.env`.)*

## Kelas Deteksi

Berdasarkan pemetaan kelas pada [`geoai_app/views.py`](../geoai_app/views.py) dan [`geoai_app/models.py`](../geoai_app/models.py):

| Class ID | Label Model | Nilai `JenisKerusakan` | Keterangan |
|----------|-------------|------------------------|------------|
| `0` | `Retak` | `RETAK` | Retak permukaan jalan (memanjang, melintang, buaya) |
| `1` | `Lubang` | `LUBANG` | Lubang pada badan jalan (*pothole*) |
| `2` | `Degradasi` *(opsional)* | `DEGRADASI` | Degradasi permukaan jalan (didukung di model & ekspor dataset) |

## Unduh Model

Unduh file model terlatih melalui GitHub Releases repositori ini:

- **GitHub Releases**: [`https://github.com/<username>/geovision-mrq/releases/latest/download/kerusakan_jalan.pt`](https://github.com/<username>/geovision-mrq/releases/latest/download/kerusakan_jalan.pt) *(placeholder — perbarui URL setelah release dipublikasikan)*

Letakkan file yang sudah diunduh ke:

```text
ai_models/kerusakan_jalan.pt
```

Lalu pastikan `.env` mengatur:

```env
YOLO_MODEL_PATH=ai_models/kerusakan_jalan.pt
YOLO_USE_DUMMY=False
```
