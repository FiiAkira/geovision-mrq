"""
views.py — geoai_app
Sistem Monitoring Deteksi Kerusakan Jalan Kota Merauke
"""

import base64
import io
import json
import logging
import math
import os
import pathlib
import secrets
import shutil
import zipfile
from decimal import Decimal, InvalidOperation
from functools import wraps

import numpy as np
from PIL import Image, ImageDraw, ImageFont, ImageOps

from django.conf import settings
from django.core.paginator import Paginator
from django.db.models import Count, Max

from django.http import JsonResponse
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_http_methods
from django.contrib.auth import authenticate, login
from rest_framework.authtoken.models import Token
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAuthenticated, IsAdminUser
from rest_framework.response import Response

from .models import (
    LaporanJalan, JenisKerusakan, TingkatKeparahan, StatusLaporan,
    KelasJalan, ValidasiAI, RiwayatStatus,
    LaporanMasalah, JenisMasalah,
)
from ultralytics import YOLO

logger = logging.getLogger(__name__)

# Model cache — dimuat sekali per proses, dipakai ulang untuk deteksi realtime
_cached_model = None

_ID_NAMES = {0: 'Retak', 1: 'Lubang'}

# Anti-false-positive: hanya analisa 65% bawah frame (jalan selalu di bawah)
_ROAD_ROI_TOP     = 0.35
# Minimum luas bounding box relatif terhadap gambar (0-1); box lebih kecil diabaikan
_MIN_BOX_AREA_RT     = 0.005   # 0.5% untuk deteksi realtime
_MIN_BOX_AREA_UPLOAD = 0.003   # 0.3% untuk foto upload
# Maksimum luas bounding box — orang/wajah dekat kamera menghasilkan box sangat besar
_MAX_BOX_AREA_RT     = 0.35    # lebih dari 35% frame = bukan jalan rusak
_MAX_BOX_AREA_UPLOAD = 0.65   # lebih dari 65% frame = orang/objek besar bukan kerusakan jalan

# =============================================================================
# PARAMETER DETEKSI YOLO — setel nilai di sini untuk eksperimen
# =============================================================================
# Ambang confidence minimum (0-1). Deteksi di bawah nilai ini dibuang.
# Disetel untuk model best.pt terbaru: sebaran confidence valid ber-median ~0.60
# tapi p25 ~0.29 (banyak pothole asli di 0.25-0.40). Ambang 0.40 lama membuang
# ~10% recall foto; 0.30 menyeimbangkan recall vs false-positive.
_CONF_UPLOAD   = 0.30   # foto upload (tahap ①-④)
_CONF_FALLBACK = 0.20   # foto upload tahap ⑤ (fallback terakhir bila ①-④ nihil; bantu recall crack yang lemah)
_CONF_REALTIME = 0.35   # deteksi realtime kamera — tetap ketat agar tidak berkedip/false-positive
# Ambang IoU untuk NMS bawaan ultralytics — makin KECIL makin agresif
# menggabungkan box yang tumpang tindih (coba 0.45 lalu 0.3)
_IOU_NMS = 0.45
# Pasca-proses LINTAS KELAS: jika dua box ber-IoU > nilai ini, box dengan
# confidence lebih rendah dibuang (mencegah "Retak" & "Lubang" bertumpuk)
_IOU_MERGE = 0.60

# Warna bounding box konsisten dengan frontend DETECT_WARNA di laporan.html
_WARNA_BOX = {
    'RETAK':    (245, 158, 11),   # amber  #f59e0b
    'LUBANG':   (239, 68,  68),   # merah  #ef4444
    'DEGRADASI':(148, 163, 184),  # abu    #94a3b8
}

# Deteksi duplikat geospasial
_RADIUS_DUPLIKAT_M = 10

# SAW scoring — bobot per komponen
_BOBOT_KEPARAHAN = 0.40
_BOBOT_PELAPOR   = 0.25
_BOBOT_UMUR      = 0.15
_BOBOT_KELAS     = 0.20

_SKOR_KEPARAHAN = {
    TingkatKeparahan.RINGAN: 0.33,
    TingkatKeparahan.SEDANG: 0.67,
    TingkatKeparahan.BERAT:  1.00,
}
_SKOR_KELAS = {
    'NASIONAL':  1.00,
    'PROVINSI':  0.67,
    'KABUPATEN': 0.33,
}

_URUTAN_KEPARAHAN = [TingkatKeparahan.RINGAN, TingkatKeparahan.SEDANG, TingkatKeparahan.BERAT]


# =============================================================================
# TILING INFERENCE — mendeteksi kerusakan luas/halus yang terlewat single-shot
# =============================================================================

class _TileBox:
    """
    Bungkus hasil tiling agar kompatibel dengan interface YOLO box.
    Mendukung: cls[0].item(), conf[0].item(),
               xyxyn[0].tolist(), xyxyn[0][i].item(),
               xyxy[0].tolist(), xyxy[0][i].item()
    """
    def __init__(self, cid, conf_v, x1n, y1n, x2n, y2n, img_w, img_h):
        self._cls  = np.array([cid],    dtype=np.int32)
        self._conf = np.array([conf_v], dtype=np.float32)
        self._xyn  = np.array([x1n, y1n, x2n, y2n],                         dtype=np.float32)
        self._xy   = np.array([x1n * img_w, y1n * img_h,
                                x2n * img_w, y2n * img_h], dtype=np.float32)

    @property
    def cls(self):   return [self._cls]
    @property
    def conf(self):  return [self._conf]
    @property
    def xyxyn(self): return [self._xyn]
    @property
    def xyxy(self):  return [self._xy]


def _tile_iou(a, b):
    """IoU antara dua box berformat [x1n, y1n, x2n, y2n]."""
    ix1 = max(a[0], b[0]); iy1 = max(a[1], b[1])
    ix2 = min(a[2], b[2]); iy2 = min(a[3], b[3])
    inter = max(0.0, ix2 - ix1) * max(0.0, iy2 - iy1)
    union = (a[2]-a[0])*(a[3]-a[1]) + (b[2]-b[0])*(b[3]-b[1]) - inter
    return inter / union if union > 0 else 0.0


def _nms_tile_boxes(boxes, iou_thresh=_IOU_NMS):
    """Greedy NMS lintas kelas — pertahankan box ber-confidence tertinggi,
    buang box lain yang tumpang tindih melebihi iou_thresh (apapun kelasnya)."""
    if not boxes:
        return []
    sorted_b = sorted(boxes, key=lambda b: b.conf[0].item(), reverse=True)
    keep = []
    for cand in sorted_b:
        c = cand.xyxyn[0].tolist()
        if not any(_tile_iou(c, k.xyxyn[0].tolist()) > iou_thresh for k in keep):
            keep.append(cand)
    return keep


# =============================================================================
# DECORATOR KEAMANAN ADMIN
# =============================================================================

def _require_admin(func):
    """Tolak request jika bukan admin yang login via Django session."""
    @wraps(func)
    def wrapper(request, *args, **kwargs):
        if not request.user.is_authenticated or not (request.user.is_staff or request.user.is_superuser):
            return JsonResponse(
                {'sukses': False, 'pesan': 'Akses ditolak. Login admin diperlukan.'},
                status=401
            )
        return func(request, *args, **kwargs)
    return wrapper


# =============================================================================
# HELPER — kode tracking & geospasial & SAW
# =============================================================================

def _generate_kode_tracking() -> str:
    tahun = timezone.now().year
    while True:
        kode = f"GVM-{tahun}-{secrets.token_hex(3).upper()}"
        if not LaporanJalan.objects.filter(kode_tracking=kode).exists():
            return kode


def _haversine_m(lat1, lon1, lat2, lon2) -> float:
    """Jarak dua koordinat desimal dalam meter (Haversine)."""
    R = 6_371_000
    phi1 = math.radians(float(lat1))
    phi2 = math.radians(float(lat2))
    dphi = math.radians(float(lat2) - float(lat1))
    dlam = math.radians(float(lon2) - float(lon1))
    a = math.sin(dphi / 2) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(dlam / 2) ** 2
    return R * 2 * math.asin(math.sqrt(a))


def _cari_induk_duplikat(latitude, longitude, jenis_kerusakan, exclude_id=None):
    """
    Cari laporan induk (parent IS NULL, belum selesai) dalam radius 10 m
    dengan jenis kerusakan sama. Kembalikan LaporanJalan atau None.
    exclude_id: PK laporan baru agar tidak mendeteksi dirinya sendiri.
    """
    kandidat = LaporanJalan.objects.filter(
        parent__isnull=True,
        jenis_kerusakan=jenis_kerusakan,
    ).exclude(status=StatusLaporan.SELESAI)

    if exclude_id is not None:
        kandidat = kandidat.exclude(pk=exclude_id)

    for lap in kandidat:
        if _haversine_m(latitude, longitude, lap.latitude, lap.longitude) <= _RADIUS_DUPLIKAT_M:
            return lap
    return None


def _hitung_skor_prioritas(laporan, max_report_count: int, max_umur_hari: int) -> float:
    s_keparahan = _SKOR_KEPARAHAN.get(laporan.tingkat_keparahan, 0.33)
    s_pelapor   = min(1.0, laporan.report_count / max(max_report_count, 1))
    umur_hari   = max(0, (timezone.now() - laporan.created_at).days)
    s_umur      = min(1.0, umur_hari / max(max_umur_hari, 1))
    s_kelas     = _SKOR_KELAS.get(laporan.kelas_jalan, 0.33)
    skor = (
        _BOBOT_KEPARAHAN * s_keparahan +
        _BOBOT_PELAPOR   * s_pelapor +
        _BOBOT_UMUR      * s_umur +
        _BOBOT_KELAS     * s_kelas
    ) * 100
    return round(skor, 2)


def _gambar_bounding_box(foto_path, boxes, model_names: dict, output_stem: str = None, flip_180: bool = False, roi_y_offset: int = 0) -> pathlib.Path:
    """
    Gambar bounding box di foto menggunakan Pillow.
    foto_path boleh berupa str/Path atau PIL.Image.
    flip_180=True: koordinat box dikonversi dari ruang rotasi-180° ke ruang asli.
    roi_y_offset: offset piksel Y ketika deteksi dilakukan pada ROI crop (bagian bawah foto).
    """
    img  = (foto_path if isinstance(foto_path, Image.Image) else Image.open(foto_path)).convert('RGB')
    draw = ImageDraw.Draw(img)
    W, H = img.size

    try:
        font_label = ImageFont.truetype('arial.ttf', max(14, H // 40))
    except Exception:
        font_label = ImageFont.load_default()

    label_rects = []  # area label yang sudah terpakai, untuk hindari teks menumpuk

    for box in boxes:
        cid  = int(box.cls[0].item())
        conf = float(box.conf[0].item())
        jenis = _map_class_to_jenis(cid, model_names)
        warna = _WARNA_BOX.get(jenis, (239, 68, 68))

        x1, y1, x2, y2 = [int(v) for v in box.xyxy[0].tolist()]

        # Transformasi koordinat dari ruang rotasi-180° ke ruang gambar asli
        # (rx, ry) → (W-rx, H-ry), sehingga box: (x1,y1,x2,y2) → (W-x2, H-y2, W-x1, H-y1)
        if flip_180:
            x1, y1, x2, y2 = W - x2, H - y2, W - x1, H - y1
        elif roi_y_offset:
            # Geser koordinat Y dari ruang ROI crop ke ruang foto asli
            y1 = min(H - 1, y1 + roi_y_offset)
            y2 = min(H,     y2 + roi_y_offset)

        lw = max(2, H // 200)  # ketebalan garis proporsional

        # Kotak transparan (fill 30% opacity)
        overlay = Image.new('RGBA', img.size, (0, 0, 0, 0))
        ov_draw = ImageDraw.Draw(overlay)
        ov_draw.rectangle([x1, y1, x2, y2], fill=(*warna, 50))
        img = img.convert('RGBA')
        img = Image.alpha_composite(img, overlay).convert('RGB')
        draw = ImageDraw.Draw(img)

        # Border kotak
        draw.rectangle([x1, y1, x2, y2], outline=warna, width=lw)

        # Label background + teks — persen hanya sekali, dibulatkan ("Retak 25%")
        label = f"{_ID_NAMES.get(cid, model_names.get(cid, ''))} {conf * 100:.0f}%"
        bbox_txt = draw.textbbox((x1, y1), label, font=font_label)
        txt_w = bbox_txt[2] - bbox_txt[0]
        txt_h = bbox_txt[3] - bbox_txt[1]
        pad = 4
        lbl_w = txt_w + pad * 2
        lbl_h = txt_h + pad * 2

        # Pilih posisi label yang tidak menumpuk label lain:
        # di atas box → menempel tepi atas box → di bawah box → di bawahnya lagi
        kandidat = [(x1, y1 - lbl_h), (x1, y1), (x1, y2), (x1, y2 + lbl_h)]
        lx = ly = None
        for cx, cy in kandidat:
            cx = min(max(0, cx), max(0, W - lbl_w))
            cy = min(max(0, cy), max(0, H - lbl_h))
            tabrakan = any(
                r[0] < cx + lbl_w and cx < r[2] and r[1] < cy + lbl_h and cy < r[3]
                for r in label_rects
            )
            if lx is None or not tabrakan:
                lx, ly = cx, cy
            if not tabrakan:
                break
        label_rects.append((lx, ly, lx + lbl_w, ly + lbl_h))

        draw.rectangle([lx, ly, lx + lbl_w, ly + lbl_h], fill=warna)
        draw.text((lx + pad, ly + pad // 2), label, fill='white', font=font_label)

    save_dir = pathlib.Path(settings.MEDIA_ROOT) / 'hasil_deteksi' / 'yolo'
    save_dir.mkdir(parents=True, exist_ok=True)
    stem = output_stem or (pathlib.Path(foto_path).stem if isinstance(foto_path, (str, pathlib.Path)) else 'detection')
    out_path = save_dir / f'{stem}.jpg'
    img.save(out_path, 'JPEG', quality=92)
    return out_path


def _get_cached_model():
    global _cached_model
    if _cached_model is None:
        model_path = os.path.join(settings.BASE_DIR, 'ai_models', 'best.pt')
        _cached_model = YOLO(model_path)
        _cached_model.model.names = {k: _ID_NAMES.get(k, v) for k, v in _cached_model.model.names.items()}
        logger.info(f'[YOLO] Model dimuat: {model_path} — kelas: {_cached_model.names}')
    return _cached_model



def _run_tiled_inference(img_pil, conf_val, rows=2, cols=2):
    """
    Bagi gambar menjadi tile rows×cols dengan overlap 25%, jalankan inference
    di setiap tile, petakan koordinat box kembali ke ruang foto asli, lalu
    terapkan NMS untuk hapus deteksi ganda.

    Berguna untuk foto sudut miring / kerusakan luas yang tidak tertangkap
    pada single-shot 640px karena detail terlalu kecil relatif terhadap frame.
    Mengembalikan list _TileBox (kompatibel dengan YOLO box interface).
    """
    model = _get_cached_model()
    W, H  = img_pil.size
    ov    = 0.25                                   # 25 % overlap antar tile
    tw    = max(64, int(W / (cols - ov * (cols - 1))))
    th    = max(64, int(H / (rows - ov * (rows - 1))))
    sx    = max(1,  int(tw * (1 - ov)))
    sy    = max(1,  int(th * (1 - ov)))

    raw = []
    for r in range(rows):
        for c in range(cols):
            x0 = c * sx;          y0 = r * sy
            x1 = min(x0 + tw, W); y1 = min(y0 + th, H)
            tile = np.array(img_pil.crop((x0, y0, x1, y1)))
            res  = model(tile, conf=conf_val, iou=_IOU_NMS, imgsz=640, save=False, verbose=False)[0]
            for b in res.boxes:
                if _map_class_to_jenis(int(b.cls[0].item()), model.names) is None:
                    continue
                bx1, by1, bx2, by2 = b.xyxy[0].tolist()
                # petakan ke koordinat foto asli
                fx1 = (x0 + bx1) / W;  fy1 = (y0 + by1) / H
                fx2 = (x0 + bx2) / W;  fy2 = (y0 + by2) / H
                area = (fx2 - fx1) * (fy2 - fy1)
                if area < _MIN_BOX_AREA_UPLOAD or area > _MAX_BOX_AREA_UPLOAD:
                    continue
                raw.append(_TileBox(
                    cid=int(b.cls[0].item()),   conf_v=float(b.conf[0].item()),
                    x1n=fx1, y1n=fy1, x2n=fx2, y2n=fy2,
                    img_w=W, img_h=H,
                ))
                logger.info(
                    f'[YOLO tile r{r}c{c}] '
                    f'class={b.cls[0].item()} conf={b.conf[0].item():.3f} '
                    f'orig=({fx1:.3f},{fy1:.3f},{fx2:.3f},{fy2:.3f})'
                )
    result = _nms_tile_boxes(raw)
    logger.info(f'[YOLO tiling] raw={len(raw)} → after NMS={len(result)}')
    return result


# =============================================================================
# LOGIKA MAPPING YOLO SUPER SIMPEL & ANTI GAGAL
# =============================================================================

_NON_ROAD_KW = (
    'person', 'people', 'human', 'orang', 'manusia',
    'car', 'truck', 'bus', 'vehicle', 'kendaraan', 'motorbike', 'bicycle',
    'tree', 'pohon', 'sky', 'langit', 'building', 'gedung', 'wall',
    'dog', 'cat', 'animal',
)


def _map_class_to_jenis(class_id: int, model_names: dict) -> str | None:
    """
    Mengubah class_id YOLO menjadi JenisKerusakan Django.
    Mengembalikan None jika kelas bukan kerusakan jalan (orang, kendaraan, dll).
    """
    raw_name = model_names.get(class_id, '').lower().strip()

    if any(kw in raw_name for kw in _NON_ROAD_KW):
        return None

    if 'crack' in raw_name or 'retak' in raw_name or 'transverse' in raw_name or 'longitudinal' in raw_name or 'alligator' in raw_name:
        return JenisKerusakan.RETAK

    if 'pothole' in raw_name or 'lubang' in raw_name:
        return JenisKerusakan.LUBANG

    if 'degradasi' in raw_name or 'degrad' in raw_name or 'raveling' in raw_name:
        return JenisKerusakan.DEGRADASI

    # Fallback berbasis class_id untuk class 0 dan 1 yang umum
    if class_id == 0:
        return JenisKerusakan.RETAK
    if class_id == 1:
        return JenisKerusakan.LUBANG

    # Class tidak dikenal tapi sudah lolos filter _NON_ROAD_KW → anggap kerusakan jalan
    # (model baru dari retraining bisa punya class_id >= 2 yang belum terdaftar)
    logger.info(f'[YOLO] class_id={class_id} name={raw_name!r} → fallback RETAK')
    return JenisKerusakan.RETAK


def _map_confidence_to_keparahan(confidence: float) -> str:
    """Konversi nilai confidence YOLO ke TingkatKeparahan Django."""
    if confidence >= 0.70:
        return TingkatKeparahan.BERAT
    elif confidence >= 0.40:
        return TingkatKeparahan.SEDANG
    else:
        return TingkatKeparahan.RINGAN


def _reject_non_road(img_array: np.ndarray,
                     x1n: float, y1n: float,
                     x2n: float, y2n: float) -> bool:
    """
    True → tolak box ini (bukan permukaan jalan).
    Konservatif: hanya menolak region yang CERAH + BERWARNA VIVID —
    ciri cat kendaraan, baju, plang berwarna, dsb.
    Aspal gelap, beton abu (termasuk terang), tanah merah Merauke tetap lolos.
    """
    H, W = img_array.shape[:2]
    x1 = max(0, int(x1n * W)); y1 = max(0, int(y1n * H))
    x2 = min(W, int(x2n * W)); y2 = min(H, int(y2n * H))
    if x2 <= x1 + 1 or y2 <= y1 + 1:
        return False

    reg = img_array[y1:y2, x1:x2].astype(np.float32)
    R, G, B = reg[:, :, 0], reg[:, :, 1], reg[:, :, 2]
    mx  = np.maximum(np.maximum(R, G), B) + 1e-6
    mn  = np.minimum(np.minimum(R, G), B)
    sat = (mx - mn) / mx      # 0–1  (beton/aspal <0.20, cat mobil >0.30)
    bri = (R + G + B) / 3.0  # 0–255 (aspal <120, beton 130–200, cat cerah >145)

    # Tolak jika >42 % piksel cerah (bri>145) SEKALIGUS berwarna vivid (sat>0.28)
    # Threshold ini aman untuk tanah merah Merauke (bri ≈ 100-115, di bawah 145)
    bright_vivid = float(np.mean((bri > 145) & (sat > 0.28)))
    return bright_vivid > 0.42


def _is_road_like(img_array: np.ndarray, box) -> bool:
    """
    Filter false positive berbasis warna region bounding box.

    Tolak hanya jika region CERAH sekaligus BERWARNA — ciri jelas bukan jalan.
    Jalan aspal (gelap), beton (abu), tanah merah Merauke (gelap-coklat) tetap lulus.
    """
    H, W = img_array.shape[:2]
    x1n, y1n, x2n, y2n = box.xyxyn[0].tolist()
    x1 = max(0, int(x1n * W))
    y1 = max(0, int(y1n * H))
    x2 = min(W, int(x2n * W))
    y2 = min(H, int(y2n * H))
    if x2 <= x1 or y2 <= y1:
        return True

    reg = img_array[y1:y2, x1:x2].astype(np.float32)
    R, G, B = reg[:, :, 0], reg[:, :, 1], reg[:, :, 2]

    mx         = np.maximum(np.maximum(R, G), B) + 1e-6
    mn         = np.minimum(np.minimum(R, G), B)
    saturation = (mx - mn) / mx        # 0–1
    brightness = (R + G + B) / 3.0    # 0–255

    low_sat = float(np.mean(saturation < 0.30))
    dark    = float(np.mean(brightness < 155))

    # Tolak HANYA jika lebih dari setengah piksel cerah sekaligus berwarna
    # (wajah terang, baju warna cerah) — jalan tanah merah tetap lolos karena gelap
    bright_colored = float(np.mean((brightness > 155) & (saturation > 0.28)))
    if bright_colored > 0.50:
        return False

    return (low_sat > 0.25) or (dark > 0.35)


# =============================================================================
# HELPER FUNCTIONS
# =============================================================================

def _foto_url(request, laporan: LaporanJalan, field: str = 'foto') -> str | None:
    image_field = getattr(laporan, field, None)
    if image_field and image_field.name:
        return request.build_absolute_uri(image_field.url)
    return None

def _laporan_to_dict(laporan: LaporanJalan, request) -> dict:
    return {
        'id':                laporan.id,
        'kode_tracking':     laporan.kode_tracking,
        'nama_pelapor':      laporan.nama_pelapor,
        'jenis_kerusakan':   laporan.jenis_kerusakan,
        'jenis_kerusakan_label': laporan.get_jenis_kerusakan_display(),
        'tingkat_keparahan': laporan.tingkat_keparahan,
        'tingkat_keparahan_label': laporan.get_tingkat_keparahan_display(),
        'latitude':          float(laporan.latitude),
        'longitude':         float(laporan.longitude),
        'alamat':            laporan.alamat,
        'status':            laporan.status,
        'status_label':      laporan.get_status_display(),
        'foto_url':          _foto_url(request, laporan, 'foto'),
        'foto_hasil_url':    _foto_url(request, laporan, 'foto_hasil_deteksi'),
        'sudah_dideteksi':   laporan.sudah_dideteksi,
        # Duplikat geospasial
        'parent_id':         laporan.parent_id,
        'report_count':      laporan.report_count,
        # SAW
        'kelas_jalan':       laporan.kelas_jalan,
        'skor_prioritas':    laporan.skor_prioritas,
        # Validasi AI
        'validasi_ai':       laporan.validasi_ai,
        'jenis_koreksi':     laporan.jenis_koreksi,
        'divalidasi_oleh':   laporan.divalidasi_oleh,
        'divalidasi_pada':   laporan.divalidasi_pada.isoformat() if laporan.divalidasi_pada else None,
        'created_at':        laporan.created_at.isoformat(),
        'updated_at':        laporan.updated_at.isoformat(),
    }

def _json_error(pesan: str, status: int = 400) -> JsonResponse:
    return JsonResponse({'sukses': False, 'pesan': pesan}, status=status)

def _validate_koordinat(lat_str, lon_str):
    try:
        lat = Decimal(str(lat_str))
        lon = Decimal(str(lon_str))
    except (InvalidOperation, TypeError, ValueError):
        raise ValueError('latitude dan longitude harus berupa angka desimal.')
    if not (-90 <= lat <= 90): raise ValueError('latitude harus berada antara -90 dan 90.')
    if not (-180 <= lon <= 180): raise ValueError('longitude harus berada antara -180 dan 180.')
    return lat, lon

def _validate_foto(foto_file):
    allowed_ext = getattr(settings, 'ALLOWED_IMAGE_EXTENSIONS', ['jpg', 'jpeg', 'png', 'webp'])
    max_size    = getattr(settings, 'FILE_UPLOAD_MAX_MEMORY_SIZE', 10 * 1024 * 1024)
    ext = os.path.splitext(foto_file.name)[1].lstrip('.').lower()
    if ext not in allowed_ext:
        raise ValueError(f'Format file tidak didukung: .{ext}. Format yang diizinkan: {", ".join(allowed_ext)}')
    if foto_file.size > max_size:
        raise ValueError(f'Ukuran file melebihi batas maksimum.')


# =============================================================================
# 1. GET /api/laporan/ — Daftar semua laporan
# =============================================================================
@csrf_exempt
@require_http_methods(['GET'])
def laporan_list(request):
    try:
        qs = LaporanJalan.objects.all()
        status = request.GET.get('status', '').upper()
        if status and status in StatusLaporan.values: qs = qs.filter(status=status)
        jenis = request.GET.get('jenis', '').upper()
        if jenis and jenis in JenisKerusakan.values: qs = qs.filter(jenis_kerusakan=jenis)
        if request.GET.get('hanya_induk', '').lower() in ('true', '1'):
            qs = qs.filter(parent__isnull=True)

        try:
            per_page = max(1, min(100, int(request.GET.get('per_page', 20))))
            page_num = max(1, int(request.GET.get('page', 1)))
        except ValueError:
            per_page, page_num = 20, 1

        paginator = Paginator(qs, per_page)
        page      = paginator.get_page(page_num)
        data = [_laporan_to_dict(lap, request) for lap in page.object_list]

        return JsonResponse({
            'sukses': True, 'total': paginator.count, 'halaman': page_num,
            'per_halaman': per_page, 'total_halaman': paginator.num_pages, 'data': data,
        })
    except Exception as exc:
        return _json_error('Terjadi kesalahan saat mengambil data laporan.', status=500)


# =============================================================================
# 2. POST /api/laporan/buat/ — Upload foto + deteksi YOLOv8 (LIVE MODEL)
# =============================================================================
@csrf_exempt
@require_http_methods(['POST'])
def laporan_buat(request):
    try:
        # Validasi Input
        foto_file    = request.FILES.get('foto')
        nama_pelapor = request.POST.get('nama_pelapor', '').strip()
        lat_str      = request.POST.get('latitude', '')
        lon_str      = request.POST.get('longitude', '')
        alamat       = request.POST.get('alamat', '').strip()

        errors = {}
        if not foto_file: errors['foto'] = 'File foto wajib disertakan.'
        if not nama_pelapor: errors['nama_pelapor'] = 'Nama pelapor wajib diisi.'
        if not lat_str: errors['latitude'] = 'Latitude wajib diisi.'
        if not lon_str: errors['longitude'] = 'Longitude wajib diisi.'
        if errors: return JsonResponse({'sukses': False, 'pesan': 'Validasi gagal.', 'errors': errors}, status=400)

        try: _validate_foto(foto_file)
        except ValueError as e: return JsonResponse({'sukses': False, 'pesan': str(e), 'errors': {'foto': str(e)}}, status=400)

        try: latitude, longitude = _validate_koordinat(lat_str, lon_str)
        except ValueError as e: return JsonResponse({'sukses': False, 'pesan': str(e), 'errors': {'koordinat': str(e)}}, status=400)

        # Simpan Laporan
        laporan = LaporanJalan(
            nama_pelapor=nama_pelapor, foto=foto_file, latitude=latitude, longitude=longitude,
            alamat=alamat, status=StatusLaporan.MENUNGGU,
        )
        laporan.save()
        laporan.kode_tracking = _generate_kode_tracking()
        laporan.save(update_fields=['kode_tracking'])

        # Koreksi orientasi EXIF — foto HP sering miring di level pixel
        try:
            _path = laporan.foto.path
            _img  = ImageOps.exif_transpose(Image.open(_path))
            _img.save(_path)
        except Exception:
            pass

        # Proses AI
        foto_abs_path = laporan.foto.path
        hasil_ai = {
            'mode': 'live_model', 'jenis_kerusakan': None, 'tingkat_keparahan': None,
            'confidence': 0.0, 'jumlah_deteksi': 0, 'raw_class': None, 'pesan': 'Analisis selesai.'
        }

        try:
            model = _get_cached_model()

            def _norm_area(b):
                xn = b.xyxyn[0].tolist()
                return (xn[2] - xn[0]) * (xn[3] - xn[1])

            def _run_inference(src, conf_val):
                r = model(src, conf=conf_val, iou=_IOU_NMS, imgsz=640, save=False, verbose=False)[0]
                # Log semua deteksi mentah untuk debugging
                for b in r.boxes:
                    cid_raw = int(b.cls[0].item())
                    logger.info(f'[YOLO raw] class={cid_raw} name={model.names.get(cid_raw)} conf={b.conf[0].item():.3f} area={_norm_area(b):.4f}')
                filtered = []
                for b in r.boxes:
                    area = _norm_area(b)
                    if area < _MIN_BOX_AREA_UPLOAD or area > _MAX_BOX_AREA_UPLOAD:
                        logger.info(f'[YOLO filter] area={area:.4f} REJECTED (out of range)')
                        continue
                    if _map_class_to_jenis(int(b.cls[0].item()), model.names) is None:
                        logger.info(f'[YOLO filter] class={model.names.get(int(b.cls[0].item()))} REJECTED (non-road)')
                        continue
                    filtered.append(b)
                return filtered

            # Urutan deteksi (5 tahap, berhenti begitu ada hasil):
            # ① ROI crop bawah 65%  (conf=_CONF_UPLOAD)   — fokus ke area jalan
            # ② Tiling 2×2 foto penuh (conf=_CONF_UPLOAD) — kerusakan luas/sudut miring
            # ③ Full image (conf=_CONF_UPLOAD)            — kerusakan dekat tepi atas frame
            # ④ Rotasi 180° (conf=_CONF_UPLOAD)           — foto diambil terbalik
            # ⑤ Fallback full image (conf=_CONF_FALLBACK) — ambang lebih rendah
            _bbox_img     = None
            _roi_y_offset = 0

            # ① PRIMARY: ROI crop fokus ke area jalan
            try:
                img_full_loaded = Image.open(foto_abs_path).convert('RGB')
                W_f, H_f       = img_full_loaded.size
                roi_top_px     = int(H_f * _ROAD_ROI_TOP)
                img_roi_pil    = img_full_loaded.crop((0, roi_top_px, W_f, H_f))
                vb_roi = _run_inference(np.array(img_roi_pil), _CONF_UPLOAD)
                if vb_roi:
                    valid_boxes   = vb_roi
                    _roi_y_offset = roi_top_px
                else:
                    valid_boxes = []
            except Exception:
                valid_boxes = []

            # ② TILING 2×2 — menangkap kerusakan luas/halus yang terlewat single-shot
            if not valid_boxes:
                try:
                    vb_tile = _run_tiled_inference(img_full_loaded, conf_val=_CONF_UPLOAD)
                    if vb_tile:
                        valid_boxes   = vb_tile
                        _roi_y_offset = 0  # TileBox sudah dalam koordinat foto asli
                except Exception as e:
                    logger.warning(f'[YOLO tiling] error: {e}')

            # ③ Full image — kerusakan mungkin di luar ROI (dekat atas frame)
            if not valid_boxes:
                valid_boxes = _run_inference(foto_abs_path, _CONF_UPLOAD)

            # ④ Rotasi 180° — foto diambil terbalik
            if not valid_boxes:
                try:
                    img_rot = Image.open(foto_abs_path).rotate(180)
                    vb2 = _run_inference(np.array(img_rot), _CONF_UPLOAD)
                    if vb2:
                        valid_boxes = vb2
                        _bbox_img   = img_rot
                except Exception:
                    pass

            # ⑤ Fallback terakhir: conf paling rendah
            if not valid_boxes:
                try:
                    valid_boxes = _run_inference(foto_abs_path, _CONF_FALLBACK)
                except Exception:
                    pass

            if valid_boxes:
                    # Pasca-proses lintas kelas: dua box ber-IoU > _IOU_MERGE dianggap
                    # objek sama — pertahankan yang confidence-nya lebih tinggi
                    valid_boxes = _nms_tile_boxes(valid_boxes, iou_thresh=_IOU_MERGE)

                    # Cari kotak dengan confidence paling tinggi dari kotak valid
                    best_box = max(valid_boxes, key=lambda b: float(b.conf[0].item()))

                    cid  = int(best_box.cls[0].item())
                    conf = float(best_box.conf[0].item())
                    jenis_kerusakan = _map_class_to_jenis(cid, model.names)

                    hasil_ai['jumlah_deteksi']    = len(valid_boxes)
                    hasil_ai['raw_class']         = model.names.get(cid, '')
                    hasil_ai['jenis_kerusakan']   = jenis_kerusakan
                    hasil_ai['tingkat_keparahan'] = _map_confidence_to_keparahan(conf)
                    hasil_ai['confidence']        = round(conf, 4)

                    # Simpan koordinat bbox ternormalisasi untuk ekspor dataset retraining
                    # Koordinat dinormalisasi terhadap foto ASLI (bukan ROI crop)
                    _, H_ref = Image.open(foto_abs_path).size
                    laporan.deteksi_boxes = [
                        {
                            'class_id':   int(b.cls[0].item()),
                            'x1':         round(b.xyxyn[0][0].item(), 6),
                            'y1':         round((b.xyxy[0][1].item() + _roi_y_offset) / H_ref, 6),
                            'x2':         round(b.xyxyn[0][2].item(), 6),
                            'y2':         round((b.xyxy[0][3].item() + _roi_y_offset) / H_ref, 6),
                            'confidence': round(b.conf[0].item(), 4),
                        }
                        for b in valid_boxes
                    ]

                    # Gambar SEMUA valid_boxes di foto asli agar luas kerusakan terlihat
                    # flip_180: transformasi koordinat rotasi; roi_y_offset: geser Y dari ROI ke foto asli
                    saved_file = _gambar_bounding_box(
                        foto_abs_path, valid_boxes, model.names,
                        output_stem=str(laporan.id),
                        flip_180=(_bbox_img is not None),
                        roi_y_offset=_roi_y_offset,
                    )

                    rel_path = saved_file.relative_to(settings.MEDIA_ROOT).as_posix()
                    laporan.foto_hasil_deteksi = rel_path
            else:
                    hasil_ai['pesan'] = 'AI tidak menemukan kerusakan yang jelas.'
                    hasil_ai['jenis_kerusakan'] = None
                    hasil_ai['tingkat_keparahan'] = None

        except Exception as e:
            logger.error(f'[laporan_buat] Error YOLO Inference: {e}', exc_info=True)
            hasil_ai['pesan'] = f'Error saat analisis AI: {str(e)}'
            hasil_ai['jenis_kerusakan'] = None
            hasil_ai['tingkat_keparahan'] = None

        # Update laporan DB
        laporan.jenis_kerusakan   = hasil_ai.get('jenis_kerusakan')
        laporan.tingkat_keparahan = hasil_ai.get('tingkat_keparahan')
        laporan.save(update_fields=['jenis_kerusakan', 'tingkat_keparahan', 'foto_hasil_deteksi', 'deteksi_boxes', 'updated_at'])

        # Deteksi duplikat geospasial (hanya jika AI berhasil mendeteksi jenis)
        is_duplikat = False
        parent_laporan = None
        if laporan.jenis_kerusakan:
            parent_laporan = _cari_induk_duplikat(latitude, longitude, laporan.jenis_kerusakan, exclude_id=laporan.id)
            if parent_laporan:
                # Tandai laporan ini sebagai duplikat
                laporan.parent = parent_laporan
                laporan.save(update_fields=['parent', 'updated_at'])

                # Naikkan report_count induk
                LaporanJalan.objects.filter(pk=parent_laporan.pk).update(
                    report_count=parent_laporan.report_count + 1
                )

                # Perbarui keparahan induk jika laporan baru lebih parah
                if (laporan.tingkat_keparahan and parent_laporan.tingkat_keparahan and
                        _URUTAN_KEPARAHAN.index(laporan.tingkat_keparahan) >
                        _URUTAN_KEPARAHAN.index(parent_laporan.tingkat_keparahan)):
                    LaporanJalan.objects.filter(pk=parent_laporan.pk).update(
                        tingkat_keparahan=laporan.tingkat_keparahan
                    )

                parent_laporan.refresh_from_db()
                is_duplikat = True

        laporan_dict = _laporan_to_dict(laporan, request)
        pesan = (
            f'Laporan berhasil dibuat. Titik ini sudah dilaporkan sebelumnya ({parent_laporan.report_count} pelapor).'
            if is_duplikat else
            'Laporan berhasil dibuat dan dianalisis.'
        )
        return JsonResponse({
            'sukses': True,
            'pesan': pesan,
            'laporan': laporan_dict,
            'hasil_deteksi': hasil_ai,
            'kode_tracking': laporan_dict['kode_tracking'],
            'cek_status_url': f'/cek-status/?kode={laporan_dict["kode_tracking"]}',
            'is_duplikat': is_duplikat,
            'parent_id': parent_laporan.id if parent_laporan else None,
            'parent_lat': float(parent_laporan.latitude) if parent_laporan else None,
            'parent_lon': float(parent_laporan.longitude) if parent_laporan else None,
        }, status=201)

    except Exception as exc:
        logger.error(f'[laporan_buat] OUTER exception: {type(exc).__name__}: {exc}', exc_info=True)
        return _json_error(f'Terjadi kesalahan internal: {type(exc).__name__}: {exc}', status=500)


# =============================================================================
# 3. GET /api/laporan/<id>/ — Detail satu laporan
# =============================================================================
@csrf_exempt
@require_http_methods(['GET'])
def laporan_detail(request, laporan_id: int):
    try:
        laporan = LaporanJalan.objects.get(pk=laporan_id)
        return JsonResponse({'sukses': True, 'data': _laporan_to_dict(laporan, request)})
    except LaporanJalan.DoesNotExist:
        return _json_error('Laporan tidak ditemukan.', status=404)


# =============================================================================
# 4. PUT /api/laporan/<id>/update-status/ — Update status (admin)
# =============================================================================
@csrf_exempt
@require_http_methods(['PUT', 'PATCH'])
@_require_admin
def laporan_update_status(request, laporan_id: int):
    try:
        laporan = LaporanJalan.objects.get(pk=laporan_id)
        body = json.loads(request.body)
        status_baru = body.get('status', '').upper().strip()
        if status_baru not in StatusLaporan.values:
            return _json_error('Status tidak valid.', status=400)

        status_lama = laporan.status
        laporan.status = status_baru
        laporan.save(update_fields=['status', 'updated_at'])

        # Catat riwayat perubahan status
        RiwayatStatus.objects.create(
            laporan=laporan,
            status=status_baru,
            catatan=body.get('catatan', ''),
            oleh=request.user.get_full_name() or request.user.username,
        )

        return JsonResponse({
            'sukses': True, 'pesan': 'Status berhasil diperbarui.',
            'status_lama': status_lama, 'status_baru': laporan.status,
            'status_label': laporan.get_status_display(),
            'updated_at': laporan.updated_at.isoformat(),
        })
    except LaporanJalan.DoesNotExist:
        return _json_error('Laporan tidak ditemukan.', status=404)
    except Exception as exc:
        logger.error(f'[update_status] Error: {exc}', exc_info=True)
        return _json_error('Terjadi kesalahan saat memperbarui status.', status=500)


# =============================================================================
# 5. GET /api/statistik/ — Statistik agregat
# =============================================================================
@csrf_exempt
@require_http_methods(['GET'])
def statistik(request):
    try:
        total = LaporanJalan.objects.count()

        per_jenis = {item['jenis_kerusakan'] or 'BELUM_TERDETEKSI': item['jumlah'] for item in LaporanJalan.objects.values('jenis_kerusakan').annotate(jumlah=Count('id'))}
        for jenis in JenisKerusakan.values: per_jenis.setdefault(jenis, 0)

        per_status = {item['status']: item['jumlah'] for item in LaporanJalan.objects.values('status').annotate(jumlah=Count('id'))}
        for st in StatusLaporan.values: per_status.setdefault(st, 0)

        per_keparahan = {item['tingkat_keparahan'] or 'BELUM_TERDETEKSI': item['jumlah'] for item in LaporanJalan.objects.values('tingkat_keparahan').annotate(jumlah=Count('id'))}
        for kp in TingkatKeparahan.values: per_keparahan.setdefault(kp, 0)

        terbaru = LaporanJalan.objects.order_by('-created_at')[:5]
        data_terbaru = [_laporan_to_dict(lap, request) for lap in terbaru]

        return JsonResponse({
            'sukses': True, 'total_laporan': total, 'per_jenis_kerusakan': per_jenis,
            'per_status': per_status, 'per_tingkat_keparahan': per_keparahan,
            'laporan_terbaru': data_terbaru, 'diperbarui_pada': timezone.now().isoformat(),
        })
    except Exception as exc:
        return _json_error('Terjadi kesalahan saat mengambil statistik.', status=500)


# =============================================================================
# 6. POST /api/admin/login/ — Login admin
# =============================================================================
@csrf_exempt
@require_http_methods(['POST'])
def admin_login(request):
    try:
        body = json.loads(request.body)
        username, password = body.get('username', '').strip(), body.get('password', '')
        user = authenticate(request, username=username, password=password)
        if user is None: return _json_error('Username atau password salah.', status=401)
        if not user.is_staff or not user.is_active: return _json_error('Akses ditolak.', status=403)
        
        login(request, user)
        token, _ = Token.objects.get_or_create(user=user)
        return JsonResponse({'sukses': True, 'token': token.key, 'username': user.username, 'full_name': user.get_full_name() or user.username, 'is_staff': user.is_staff}, status=200)
    except json.JSONDecodeError: return _json_error('Format JSON tidak valid.', status=400)


# =============================================================================
# 7. POST /api/admin/logout/ — Logout admin
# =============================================================================
@api_view(['POST'])
@permission_classes([IsAuthenticated])
def admin_logout(request):
    try: request.user.auth_token.delete()
    except Exception: pass
    return Response({'sukses': True, 'pesan': 'Logout berhasil.'}, status=200)


# =============================================================================
# 8. GET /api/admin/me/ — Info user aktif
# =============================================================================
@api_view(['GET'])
@permission_classes([IsAuthenticated, IsAdminUser])
def admin_me(request):
    user = request.user
    return JsonResponse({'sukses': True, 'id': user.id, 'username': user.username, 'full_name': user.get_full_name(), 'email': user.email, 'is_staff': user.is_staff})


# =============================================================================
# 9. DELETE /api/laporan/<id>/hapus/ — Hapus Laporan
# =============================================================================
@csrf_exempt
@require_http_methods(['DELETE'])
@_require_admin
def laporan_hapus(request, laporan_id: int):
    try:
        laporan = LaporanJalan.objects.get(pk=laporan_id)
        laporan.delete()
        return JsonResponse({'sukses': True, 'pesan': f'Laporan #{laporan_id} berhasil dihapus.'})
    except LaporanJalan.DoesNotExist:
        return _json_error('Laporan tidak ditemukan.', status=404)


# =============================================================================
# 10. POST /api/deteksi-realtime/ — Deteksi bounding box dari frame kamera
# =============================================================================
@csrf_exempt
@require_http_methods(['POST'])
def deteksi_realtime(request):
    """
    Terima satu frame kamera (base64 JPEG), jalankan YOLOv8, kembalikan
    bounding box (koordinat ternormalisasi 0-1) beserta label & confidence.
    Tidak menyimpan apa pun ke database.
    """
    try:
        body       = json.loads(request.body)
        image_data = body.get('image', '')

        if not image_data:
            return JsonResponse({'sukses': False, 'boxes': [], 'pesan': 'Tidak ada gambar.'}, status=400)

        # Hapus header data URI jika ada
        if ',' in image_data:
            image_data = image_data.split(',', 1)[1]

        img_bytes = base64.b64decode(image_data)
        img = Image.open(io.BytesIO(img_bytes)).convert('RGB')

        # ROI crop: analisa hanya bagian bawah 65% frame (area jalan)
        W, H = img.size
        roi_top_px = int(H * _ROAD_ROI_TOP)
        img_roi    = img.crop((0, roi_top_px, W, H))
        img_array  = np.array(img_roi)

        model   = _get_cached_model()
        results = model(img_array, conf=_CONF_REALTIME, iou=_IOU_NMS, imgsz=320, verbose=False)
        result  = results[0]

        def _parse_rt_boxes(result_obj, flip_180=False):
            """Ekstrak bounding box dari hasil YOLO realtime, opsional balik koordinat 180°."""
            out = []
            for box in result_obj.boxes:
                x1n, y1n, x2n, y2n = box.xyxyn[0].tolist()
                box_area = (x2n - x1n) * (y2n - y1n)
                if box_area < _MIN_BOX_AREA_RT or box_area > _MAX_BOX_AREA_RT:
                    continue
                # Tolak kelas non-jalan sebelum transformasi koordinat
                cls_id = int(box.cls[0].item())
                jenis  = _map_class_to_jenis(cls_id, model.names)
                if jenis is None:
                    continue
                # Catatan: _is_road_like tidak dipakai di sini — jalan beton/aspal terang
                # di Merauke bisa salah ditolak (false negative). Class filter sudah cukup.
                if flip_180:
                    x1n, x2n = 1.0 - x2n, 1.0 - x1n
                    y1n, y2n = 1.0 - y2n, 1.0 - y1n
                y1n_full = _ROAD_ROI_TOP + y1n * (1.0 - _ROAD_ROI_TOP)
                y2n_full = _ROAD_ROI_TOP + y2n * (1.0 - _ROAD_ROI_TOP)
                conf = float(box.conf[0].item())
                out.append({
                    'x1': round(x1n, 4), 'y1': round(y1n_full, 4),
                    'x2': round(x2n, 4), 'y2': round(y2n_full, 4),
                    'confidence': round(conf, 3),
                    'jenis': jenis,
                })
            return out

        boxes = _parse_rt_boxes(result)

        # Fallback: jika tidak terdeteksi, coba gambar dirotasi 180°
        if not boxes:
            img_rot = img_array[::-1, ::-1]  # rotate 180° in-place (no copy overhead)
            results_rot = model(img_rot, conf=_CONF_REALTIME, iou=_IOU_NMS, imgsz=320, verbose=False)
            boxes = _parse_rt_boxes(results_rot[0], flip_180=True)

        return JsonResponse({'sukses': True, 'boxes': boxes, 'jumlah': len(boxes)})

    except json.JSONDecodeError:
        return JsonResponse({'sukses': False, 'boxes': [], 'pesan': 'Format JSON tidak valid.'}, status=400)
    except Exception as exc:
        logger.exception('Deteksi realtime gagal: %s', exc)
        return JsonResponse({'sukses': False, 'boxes': [], 'pesan': 'Deteksi gagal.'}, status=500)


# =============================================================================
# 10b. POST /api/deteksi-layar/ — Deteksi kerusakan jalan untuk screen share
#      Full frame (tanpa ROI crop), resolusi lebih tinggi dari endpoint kamera.
#      Tidak menyimpan ke database.
# =============================================================================

@csrf_exempt
@require_http_methods(['POST'])
def deteksi_layar(request):
    """
    Deteksi kerusakan jalan untuk sharescreen.
    Beda dari deteksi_realtime: full frame (tanpa ROI crop), imgsz=640.
    """
    try:
        body = json.loads(request.body)
        image_data = body.get('image', '')
        if not image_data:
            return JsonResponse({'sukses': False, 'boxes': [], 'pesan': 'Tidak ada gambar.'}, status=400)

        if ',' in image_data:
            image_data = image_data.split(',', 1)[1]

        img_bytes = base64.b64decode(image_data)
        img       = Image.open(io.BytesIO(img_bytes)).convert('RGB')
        img_array = np.array(img)

        model   = _get_cached_model()
        results = model(img_array, conf=_CONF_UPLOAD, iou=_IOU_NMS, imgsz=640, verbose=False)

        boxes = []
        for box in results[0].boxes:
            x1n, y1n, x2n, y2n = box.xyxyn[0].tolist()
            area = (x2n - x1n) * (y2n - y1n)
            if area < _MIN_BOX_AREA_RT or area > _MAX_BOX_AREA_RT:
                continue
            cls_id = int(box.cls[0].item())
            jenis  = _map_class_to_jenis(cls_id, model.names)
            if jenis is None:
                continue
            # Sharescreen lebih rentan false positive (konten layar bervariasi) — filter warna
            if _reject_non_road(img_array, x1n, y1n, x2n, y2n):
                continue
            boxes.append({
                'x1': round(x1n, 4), 'y1': round(y1n, 4),
                'x2': round(x2n, 4), 'y2': round(y2n, 4),
                'confidence': round(float(box.conf[0].item()), 3),
                'jenis': jenis,
            })

        return JsonResponse({'sukses': True, 'boxes': boxes, 'jumlah': len(boxes)})

    except json.JSONDecodeError:
        return JsonResponse({'sukses': False, 'boxes': [], 'pesan': 'Format JSON tidak valid.'}, status=400)
    except Exception as exc:
        logger.exception('Deteksi layar gagal: %s', exc)
        return JsonResponse({'sukses': False, 'boxes': [], 'pesan': 'Deteksi gagal.'}, status=500)


# =============================================================================
# 11. GET /api/peta/heatmap/ — Data heatmap publik
# =============================================================================
@csrf_exempt
@require_http_methods(['GET'])
def peta_heatmap(request):
    try:
        laporan = LaporanJalan.objects.filter(
            parent__isnull=True,
        ).exclude(status=StatusLaporan.SELESAI).values('latitude', 'longitude', 'skor_prioritas')

        points = []
        for l in laporan:
            intensitas = round(float(l['skor_prioritas']) / 100, 4) if l['skor_prioritas'] else 0.3
            intensitas = max(0.1, min(1.0, intensitas))
            points.append([float(l['latitude']), float(l['longitude']), intensitas])

        return JsonResponse({'sukses': True, 'data': points, 'jumlah': len(points)})
    except Exception as exc:
        logger.error(f'[peta_heatmap] Error: {exc}', exc_info=True)
        return _json_error('Terjadi kesalahan saat mengambil data heatmap.', status=500)


# =============================================================================
# 12. GET /api/admin/tren/ — Laporan per bulan 12 bulan terakhir
# =============================================================================
@csrf_exempt
@require_http_methods(['GET'])
@_require_admin
def admin_tren(request):
    try:
        batas = timezone.now() - timezone.timedelta(days=365)
        now = timezone.now()

        # Group dalam Python untuk menghindari kebutuhan MySQL timezone tables
        dates = LaporanJalan.objects.filter(
            created_at__gte=batas, created_at__isnull=False
        ).values_list('created_at', flat=True)

        bulan_db: dict[str, int] = {}
        for dt in dates:
            if dt:
                key = dt.strftime('%Y-%m')
                bulan_db[key] = bulan_db.get(key, 0) + 1
        labels, data_values = [], []

        cur = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
        months = []
        for _ in range(12):
            months.append(cur)
            m = cur.month - 1 or 12
            y = cur.year - (1 if cur.month == 1 else 0)
            cur = cur.replace(year=y, month=m, day=1)
        months.reverse()

        NAMA_BULAN = ['Jan','Feb','Mar','Apr','Mei','Jun','Jul','Agu','Sep','Okt','Nov','Des']
        for m in months:
            key = m.strftime('%Y-%m')
            labels.append(f"{NAMA_BULAN[m.month-1]} {m.year}")
            data_values.append(bulan_db.get(key, 0))

        return JsonResponse({
            'sukses': True,
            'labels': labels,
            'data': data_values,
            'total': sum(data_values),
        })
    except Exception as exc:
        logger.error(f'[admin_tren] Error: {exc}', exc_info=True)
        return _json_error('Terjadi kesalahan saat mengambil data tren.', status=500)


# =============================================================================
# 13. GET /api/admin/prioritas/ — Top-N laporan terurut skor SAW
# =============================================================================
@csrf_exempt
@require_http_methods(['GET'])
@_require_admin
def admin_prioritas(request):
    try:
        n = max(1, min(50, int(request.GET.get('n', 10))))

        aktif = list(
            LaporanJalan.objects.filter(
                parent__isnull=True,
            ).exclude(status=StatusLaporan.SELESAI)
        )
        if not aktif:
            return JsonResponse({'sukses': True, 'data': []})

        max_report = max(l.report_count for l in aktif)
        max_umur = max(max(0, (timezone.now() - l.created_at).days) for l in aktif) or 1

        to_update = []
        for lap in aktif:
            lap.skor_prioritas = _hitung_skor_prioritas(lap, max_report, max_umur)
            to_update.append(lap)

        LaporanJalan.objects.bulk_update(to_update, ['skor_prioritas'])

        top = sorted(aktif, key=lambda l: l.skor_prioritas, reverse=True)[:n]
        return JsonResponse({
            'sukses': True,
            'data': [
                {
                    'id': l.id,
                    'kode_tracking': l.kode_tracking,
                    'jenis_kerusakan': l.jenis_kerusakan,
                    'jenis_kerusakan_label': l.get_jenis_kerusakan_display(),
                    'tingkat_keparahan': l.tingkat_keparahan,
                    'tingkat_keparahan_label': l.get_tingkat_keparahan_display(),
                    'alamat': l.alamat,
                    'kelas_jalan': l.kelas_jalan,
                    'report_count': l.report_count,
                    'skor_prioritas': l.skor_prioritas,
                    'latitude': float(l.latitude),
                    'longitude': float(l.longitude),
                    'status': l.status,
                    'status_label': l.get_status_display(),
                    'created_at': l.created_at.isoformat(),
                }
                for l in top
            ],
        })
    except Exception as exc:
        logger.error(f'[admin_prioritas] Error: {exc}', exc_info=True)
        return _json_error('Terjadi kesalahan saat menghitung prioritas.', status=500)


# =============================================================================
# 14. POST /api/admin/laporan/<id>/validasi/ — Simpan validasi AI oleh admin
# =============================================================================
@csrf_exempt
@require_http_methods(['POST'])
@_require_admin
def admin_validasi_laporan(request, laporan_id):
    try:
        laporan = LaporanJalan.objects.get(id=laporan_id)
    except LaporanJalan.DoesNotExist:
        return _json_error('Laporan tidak ditemukan.', status=404)

    try:
        body = json.loads(request.body)
    except (json.JSONDecodeError, ValueError):
        return _json_error('Format JSON tidak valid.', status=400)

    validasi = body.get('validasi_ai', '').strip().upper()
    valid_choices = [c[0] for c in ValidasiAI.choices]
    if validasi not in valid_choices:
        return _json_error(f'Nilai validasi_ai tidak valid. Pilihan: {valid_choices}', status=400)

    laporan.validasi_ai = validasi
    laporan.divalidasi_oleh = request.user.get_full_name() or request.user.username
    laporan.divalidasi_pada = timezone.now()

    if validasi == ValidasiAI.KOREKSI:
        jenis_koreksi = body.get('jenis_koreksi', '').strip().upper()
        jenis_choices = [c[0] for c in JenisKerusakan.choices]
        if jenis_koreksi not in jenis_choices:
            return _json_error(f'Nilai jenis_koreksi tidak valid saat KOREKSI. Pilihan: {jenis_choices}', status=400)
        laporan.jenis_koreksi = jenis_koreksi
        laporan.jenis_kerusakan = jenis_koreksi
    else:
        laporan.jenis_koreksi = None

    laporan.save(update_fields=[
        'validasi_ai', 'jenis_koreksi', 'jenis_kerusakan',
        'divalidasi_oleh', 'divalidasi_pada',
    ])

    return JsonResponse({
        'sukses': True,
        'pesan': 'Validasi berhasil disimpan.',
        'laporan': _laporan_to_dict(laporan, request),
    })


# =============================================================================
# 15. GET /api/admin/validasi/statistik/ — Statistik akurasi validasi AI
# =============================================================================
@csrf_exempt
@require_http_methods(['GET'])
@_require_admin
def admin_validasi_statistik(request):
    try:
        counts = (
            LaporanJalan.objects
            .exclude(validasi_ai=ValidasiAI.BELUM)
            .values('validasi_ai')
            .annotate(jumlah=Count('id'))
        )
        hasil = {row['validasi_ai']: row['jumlah'] for row in counts}

        benar   = hasil.get(ValidasiAI.BENAR,   0)
        salah   = hasil.get(ValidasiAI.SALAH,   0)
        koreksi = hasil.get(ValidasiAI.KOREKSI, 0)
        total   = benar + salah + koreksi
        akurasi = round((benar / total) * 100, 1) if total > 0 else 0.0

        return JsonResponse({
            'sukses': True,
            'total_divalidasi': total,
            'benar': benar,
            'salah': salah,
            'koreksi': koreksi,
            'akurasi_persen': akurasi,
        })
    except Exception as exc:
        logger.error(f'[admin_validasi_statistik] Error: {exc}', exc_info=True)
        return _json_error('Terjadi kesalahan saat mengambil statistik validasi.', status=500)


# =============================================================================
# 11. GET /api/laporan/cek-status/ — Cek status publik via kode tracking
# =============================================================================
@csrf_exempt
@require_http_methods(['GET'])
def cek_status_laporan(request):
    kode = request.GET.get('kode', '').strip().upper()
    if not kode:
        return _json_error('Parameter kode wajib diisi.', status=400)
    try:
        laporan = LaporanJalan.objects.get(kode_tracking=kode)
    except LaporanJalan.DoesNotExist:
        return _json_error('Kode tracking tidak ditemukan.', status=404)

    riwayat = list(
        laporan.riwayat_status.values('status', 'catatan', 'oleh', 'created_at')
    )
    for r in riwayat:
        r['status_label'] = dict(StatusLaporan.choices).get(r['status'], r['status'])
        r['created_at'] = r['created_at'].isoformat()

    return JsonResponse({
        'sukses': True,
        'laporan': _laporan_to_dict(laporan, request),
        'riwayat_status': riwayat,
    })


# =============================================================================
# 16. GET /api/admin/export-dataset/ — Ekspor dataset YOLOv8 (admin)
# =============================================================================

# Pemetaan jenis kerusakan → class_id YOLOv8
_EXPORT_KELAS_MAP = {
    JenisKerusakan.RETAK:    0,
    JenisKerusakan.LUBANG:   1,
    JenisKerusakan.DEGRADASI: 2,
}
_EXPORT_NAMA_KELAS = ['retak', 'lubang', 'degradasi']


@csrf_exempt
@require_http_methods(['GET'])
@_require_admin
def admin_export_dataset(request):
    """
    GET /api/admin/export-dataset/
    Mengekspor laporan tervalidasi (BENAR atau KOREKSI) ke format dataset YOLOv8
    dan mengembalikan file ZIP untuk diunduh admin.
    """
    try:
        qs = LaporanJalan.objects.filter(
            validasi_ai__in=[ValidasiAI.BENAR, ValidasiAI.KOREKSI]
        ).exclude(foto='').order_by('id')

        if not qs.exists():
            return _json_error('Tidak ada laporan tervalidasi untuk diekspor.', status=404)

        # Buffer ZIP in-memory
        zip_buffer = io.BytesIO()

        with zipfile.ZipFile(zip_buffer, 'w', zipfile.ZIP_DEFLATED) as zf:
            # data.yaml
            yaml_content = (
                f'path: ./\n'
                f'train: images\n'
                f'val: images\n'
                f'\n'
                f'nc: {len(_EXPORT_NAMA_KELAS)}\n'
                f'names: {_EXPORT_NAMA_KELAS}\n'
            )
            zf.writestr('dataset_yolo/data.yaml', yaml_content)

            sukses = 0
            for laporan in qs:
                # Tentukan label yang benar
                if laporan.validasi_ai == ValidasiAI.KOREKSI:
                    jenis_label = laporan.jenis_koreksi
                else:
                    jenis_label = laporan.jenis_kerusakan

                if not jenis_label or jenis_label not in _EXPORT_KELAS_MAP:
                    continue

                class_id = _EXPORT_KELAS_MAP[jenis_label]

                # Salin foto ke ZIP
                try:
                    foto_path = pathlib.Path(settings.MEDIA_ROOT) / laporan.foto.name
                    if not foto_path.exists():
                        continue
                    ekstensi = foto_path.suffix.lower() or '.jpg'
                    nama_gambar = f'{laporan.id}{ekstensi}'
                    with open(foto_path, 'rb') as f:
                        zf.writestr(f'dataset_yolo/images/{nama_gambar}', f.read())
                except Exception as e:
                    logger.warning(f'[export_dataset] Skip foto laporan #{laporan.id}: {e}')
                    continue

                # Buat file label .txt
                baris_label = []
                if laporan.deteksi_boxes:
                    for box in laporan.deteksi_boxes:
                        x1, y1, x2, y2 = box['x1'], box['y1'], box['x2'], box['y2']
                        x_center = (x1 + x2) / 2
                        y_center = (y1 + y2) / 2
                        width    = x2 - x1
                        height   = y2 - y1
                        baris_label.append(
                            f'{class_id} {x_center:.6f} {y_center:.6f} {width:.6f} {height:.6f}'
                        )
                else:
                    # Fallback: full-image box (laporan lama tanpa bbox tersimpan)
                    baris_label.append(f'{class_id} 0.500000 0.500000 1.000000 1.000000')

                zf.writestr(f'dataset_yolo/labels/{laporan.id}.txt', '\n'.join(baris_label))
                sukses += 1

        if sukses == 0:
            return _json_error('Tidak ada laporan yang dapat diekspor (foto tidak ditemukan atau label kosong).', status=404)

        zip_buffer.seek(0)

        from django.http import HttpResponse
        response = HttpResponse(zip_buffer.read(), content_type='application/zip')
        response['Content-Disposition'] = f'attachment; filename="dataset_yolo_{timezone.now().strftime("%Y%m%d_%H%M%S")}.zip"'
        logger.info(f'[export_dataset] {sukses} sampel diekspor oleh {request.user.username}')
        return response

    except Exception as exc:
        logger.error(f'[export_dataset] Error: {exc}', exc_info=True)
        return _json_error('Terjadi kesalahan saat membuat dataset.', status=500)


# =============================================================================
# BANTUAN / LAPORAN MASALAH
# =============================================================================

@csrf_exempt
@require_http_methods(['POST'])
def submit_bantuan(request):
    """POST /api/bantuan/ — kirim laporan masalah dari publik, simpan ke DB."""
    try:
        data = json.loads(request.body)
    except (json.JSONDecodeError, ValueError):
        return _json_error('Format data tidak valid.')

    jenis    = data.get('jenis_masalah', '').strip()
    deskripsi = data.get('deskripsi', '').strip()
    nama     = data.get('nama', '').strip()
    email    = data.get('email', '').strip()

    jenis_valid = [c[0] for c in JenisMasalah.choices]
    if jenis not in jenis_valid:
        return _json_error('Jenis masalah tidak valid.')
    if not deskripsi:
        return _json_error('Deskripsi masalah tidak boleh kosong.')
    if len(deskripsi) > 2000:
        return _json_error('Deskripsi terlalu panjang (maks. 2000 karakter).')

    laporan = LaporanMasalah.objects.create(
        nama=nama[:150] if nama else '',
        email=email[:254] if email else '',
        jenis_masalah=jenis,
        deskripsi=deskripsi,
    )

    return JsonResponse({
        'sukses': True,
        'nomor_tiket': laporan.nomor_tiket,
        'pesan': 'Laporan berhasil dikirim. Tim kami akan segera menanganinya.',
    })


@csrf_exempt
@_require_admin
@require_http_methods(['GET'])
def bantuan_list(request):
    """GET /api/bantuan/list/ — daftar laporan masalah (admin only)."""
    qs = LaporanMasalah.objects.all()
    hasil = []
    for obj in qs:
        hasil.append({
            'id':           obj.pk,
            'nomor_tiket':  obj.nomor_tiket,
            'jenis_masalah': obj.jenis_masalah,
            'deskripsi':    obj.deskripsi,
            'nama':         obj.nama,
            'email':        obj.email,
            'status':       obj.status,
            'created_at':   obj.created_at.strftime('%d %b %Y, %H:%M'),
        })
    return JsonResponse({'sukses': True, 'hasil': hasil})


@csrf_exempt
@_require_admin
@require_http_methods(['PATCH'])
def bantuan_update_status(request, masalah_id: int):
    """PATCH /api/bantuan/<id>/update/ — ubah status laporan masalah (admin only)."""
    try:
        obj = LaporanMasalah.objects.get(pk=masalah_id)
    except LaporanMasalah.DoesNotExist:
        return _json_error('Laporan tidak ditemukan.', status=404)

    try:
        data   = json.loads(request.body)
        status = data.get('status', '').strip()
    except (json.JSONDecodeError, ValueError):
        return _json_error('Format data tidak valid.')

    valid_statuses = ['BARU', 'DITANGANI', 'SELESAI']
    if status not in valid_statuses:
        return _json_error('Status tidak valid.')

    obj.status = status
    obj.save(update_fields=['status'])
    return JsonResponse({'sukses': True, 'status': obj.status})