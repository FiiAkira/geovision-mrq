"""
Models — geoai_app
Sistem Monitoring Deteksi Kerusakan Jalan Kota Merauke
"""

from django.db import models
from django.utils.translation import gettext_lazy as _


# =============================================================================
# CHOICES
# =============================================================================

class JenisKerusakan(models.TextChoices):
    RETAK      = 'RETAK',      _('Retak')
    LUBANG     = 'LUBANG',     _('Lubang')
    DEGRADASI  = 'DEGRADASI',  _('Degradasi Permukaan')


class KelasJalan(models.TextChoices):
    NASIONAL  = 'NASIONAL',  _('Jalan Nasional')
    PROVINSI  = 'PROVINSI',  _('Jalan Provinsi')
    KABUPATEN = 'KABUPATEN', _('Jalan Kabupaten')


class ValidasiAI(models.TextChoices):
    BELUM   = 'BELUM',   _('Belum Divalidasi')
    BENAR   = 'BENAR',   _('Deteksi Benar')
    SALAH   = 'SALAH',   _('Deteksi Salah')
    KOREKSI = 'KOREKSI', _('Dikoreksi Manual')


class TingkatKeparahan(models.TextChoices):
    RINGAN  = 'RINGAN',  _('Ringan')
    SEDANG  = 'SEDANG',  _('Sedang')
    BERAT   = 'BERAT',   _('Berat')


class StatusLaporan(models.TextChoices):
    MENUNGGU        = 'MENUNGGU',        _('Menunggu Verifikasi')
    DIVERIFIKASI    = 'DIVERIFIKASI',    _('Sudah Diverifikasi')
    DALAM_PERBAIKAN = 'DALAM_PERBAIKAN', _('Dalam Perbaikan')
    SELESAI         = 'SELESAI',         _('Selesai Diperbaiki')


# =============================================================================
# HELPER — upload path dinamis
# =============================================================================

def upload_foto_path(instance, filename):
    """Simpan foto asli ke media/uploads/<tahun>/<bulan>/<filename>"""
    from django.utils import timezone
    now = timezone.now()
    return f'uploads/{now.year}/{now.month:02d}/{filename}'


def upload_hasil_deteksi_path(instance, filename):
    """Simpan foto hasil deteksi ke media/hasil_deteksi/<tahun>/<bulan>/<filename>"""
    from django.utils import timezone
    now = timezone.now()
    return f'hasil_deteksi/{now.year}/{now.month:02d}/{filename}'


# =============================================================================
# MODEL UTAMA
# =============================================================================

class LaporanJalan(models.Model):
    """
    Model utama untuk menyimpan laporan kerusakan jalan.
    """

    # Identitas laporan
    nama_pelapor = models.CharField(
        max_length=150,
        verbose_name=_('Nama Pelapor'),
        help_text=_('Nama lengkap warga yang melaporkan kerusakan')
    )

    # Foto
    foto = models.ImageField(
        upload_to=upload_foto_path,
        verbose_name=_('Foto Kerusakan'),
        help_text=_('Foto asli yang diunggah oleh pelapor (JPG/PNG, maks 10 MB)')
    )
    foto_hasil_deteksi = models.ImageField(
        upload_to=upload_hasil_deteksi_path,
        blank=True,
        null=True,
        max_length=500,
        verbose_name=_('Foto Hasil Deteksi AI'),
        help_text=_('Foto dengan anotasi bounding box dari YOLOv8 (diisi otomatis)')
    )

    # Hasil analisis AI
    jenis_kerusakan = models.CharField(
        max_length=20,
        choices=JenisKerusakan.choices,
        blank=True,
        null=True,
        verbose_name=_('Jenis Kerusakan'),
        help_text=_('Diisi otomatis oleh AI setelah foto dianalisis')
    )
    tingkat_keparahan = models.CharField(
        max_length=20,
        choices=TingkatKeparahan.choices,
        blank=True,
        null=True,
        verbose_name=_('Tingkat Keparahan'),
        help_text=_('Diisi otomatis oleh AI setelah foto dianalisis')
    )

    # Lokasi geografis (GIS) - PENINGKATAN PRESISI DESIMAL 9 ANGKA
    latitude = models.DecimalField(
        max_digits=12,
        decimal_places=9,
        verbose_name=_('Latitude'),
        help_text=_('Koordinat lintang dengan akurasi tinggi')
    )
    longitude = models.DecimalField(
        max_digits=12,
        decimal_places=9,
        verbose_name=_('Longitude'),
        help_text=_('Koordinat bujur dengan akurasi tinggi')
    )
    alamat = models.TextField(
        blank=True,
        verbose_name=_('Alamat / Keterangan Lokasi'),
        help_text=_('Alamat hasil reverse geocoding atau diisi manual oleh pelapor')
    )

    # Status penanganan
    status = models.CharField(
        max_length=20,
        choices=StatusLaporan.choices,
        default=StatusLaporan.MENUNGGU,
        verbose_name=_('Status Penanganan'),
        db_index=True
    )

    # Kode tracking publik (GVM-YYYY-XXXXXX)
    kode_tracking = models.CharField(
        max_length=20,
        unique=True,
        blank=True,
        db_index=True,
        verbose_name=_('Kode Tracking')
    )

    # Deteksi duplikat geospasial
    parent = models.ForeignKey(
        'self',
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name='duplikat',
        db_index=True,
        verbose_name=_('Laporan Induk')
    )
    report_count = models.PositiveIntegerField(
        default=1,
        verbose_name=_('Jumlah Pelapor')
    )

    # Skor prioritas SAW
    kelas_jalan = models.CharField(
        max_length=20,
        choices=KelasJalan.choices,
        default=KelasJalan.KABUPATEN,
        blank=True,
        verbose_name=_('Kelas Jalan')
    )
    skor_prioritas = models.FloatField(
        default=0.0,
        db_index=True,
        verbose_name=_('Skor Prioritas')
    )

    # Bounding box hasil deteksi YOLOv8 (disimpan untuk keperluan ekspor dataset)
    # Format: [{"class_id": 0, "x1": 0.2, "y1": 0.3, "x2": 0.6, "y2": 0.8, "confidence": 0.87}, ...]
    deteksi_boxes = models.JSONField(
        null=True,
        blank=True,
        verbose_name=_('Bounding Box Deteksi'),
        help_text=_('Koordinat bbox ternormalisasi dari YOLOv8, disimpan untuk ekspor dataset retraining')
    )

    # Validasi hasil AI oleh admin
    validasi_ai = models.CharField(
        max_length=10,
        choices=ValidasiAI.choices,
        default=ValidasiAI.BELUM,
        verbose_name=_('Validasi AI')
    )
    jenis_koreksi = models.CharField(
        max_length=20,
        choices=JenisKerusakan.choices,
        blank=True,
        null=True,
        verbose_name=_('Jenis Koreksi')
    )
    divalidasi_oleh = models.CharField(
        max_length=150,
        blank=True,
        verbose_name=_('Divalidasi Oleh')
    )
    divalidasi_pada = models.DateTimeField(
        null=True,
        blank=True,
        verbose_name=_('Divalidasi Pada')
    )

    # Timestamp
    created_at = models.DateTimeField(
        auto_now_add=True,
        verbose_name=_('Tanggal Laporan')
    )
    updated_at = models.DateTimeField(
        auto_now=True,
        verbose_name=_('Terakhir Diperbarui')
    )

    class Meta:
        db_table    = 'laporan_jalan'
        verbose_name        = _('Laporan Kerusakan Jalan')
        verbose_name_plural = _('Laporan Kerusakan Jalan')
        ordering = ['-created_at']
        indexes = [
            models.Index(fields=['status'],           name='idx_status'),
            models.Index(fields=['jenis_kerusakan'],  name='idx_jenis'),
            models.Index(fields=['created_at'],       name='idx_created'),
            models.Index(fields=['latitude', 'longitude'], name='idx_koordinat'),
        ]

    def __str__(self):
        jenis  = self.get_jenis_kerusakan_display() or 'Belum terdeteksi'
        status = self.get_status_display()
        return f'[{self.pk}] {jenis} — {self.alamat or "Koordinat: " + str(self.latitude) + ", " + str(self.longitude)} ({status})'

    @property
    def koordinat(self):
        return (float(self.latitude), float(self.longitude))

    @property
    def sudah_dideteksi(self):
        return bool(self.foto_hasil_deteksi)


# =============================================================================
# LAPORAN MASALAH / BANTUAN
# =============================================================================

class JenisMasalah(models.TextChoices):
    LAPORAN_TIDAK_MUNCUL = 'LAPORAN_TIDAK_MUNCUL', _('Laporan tidak muncul di peta')
    ERROR_BUG            = 'ERROR_BUG',            _('Error / bug pada website')
    DATA_TIDAK_AKURAT    = 'DATA_TIDAK_AKURAT',    _('Data tidak akurat')
    LAINNYA              = 'LAINNYA',              _('Lainnya')


class StatusMasalah(models.TextChoices):
    BARU      = 'BARU',      _('Baru')
    DITANGANI = 'DITANGANI', _('Sedang Ditangani')
    SELESAI   = 'SELESAI',   _('Selesai')


class LaporanMasalah(models.Model):
    nama         = models.CharField(max_length=150, blank=True, verbose_name=_('Nama'))
    email        = models.EmailField(blank=True, verbose_name=_('Email'))
    jenis_masalah = models.CharField(
        max_length=30, choices=JenisMasalah.choices,
        verbose_name=_('Jenis Masalah')
    )
    deskripsi    = models.TextField(verbose_name=_('Deskripsi Masalah'))
    status       = models.CharField(
        max_length=10, choices=StatusMasalah.choices,
        default=StatusMasalah.BARU, db_index=True,
        verbose_name=_('Status')
    )
    catatan_admin = models.TextField(blank=True, verbose_name=_('Catatan Admin'))
    created_at   = models.DateTimeField(auto_now_add=True, verbose_name=_('Dikirim Pada'))

    class Meta:
        db_table            = 'laporan_masalah'
        verbose_name        = _('Laporan Masalah')
        verbose_name_plural = _('Laporan Masalah')
        ordering            = ['-created_at']

    def __str__(self):
        return f'[BNT-{self.pk:06d}] {self.get_jenis_masalah_display()} — {self.status}'

    @property
    def nomor_tiket(self):
        return f'BNT-{self.pk:06d}'


# =============================================================================
# RIWAYAT STATUS LAPORAN
# =============================================================================

class RiwayatStatus(models.Model):
    """Rekaman setiap perubahan status laporan oleh admin."""

    laporan = models.ForeignKey(
        LaporanJalan,
        on_delete=models.CASCADE,
        related_name='riwayat_status',
        verbose_name=_('Laporan')
    )
    status = models.CharField(
        max_length=20,
        choices=StatusLaporan.choices,
        verbose_name=_('Status')
    )
    catatan = models.TextField(
        blank=True,
        verbose_name=_('Catatan')
    )
    oleh = models.CharField(
        max_length=150,
        blank=True,
        verbose_name=_('Diubah Oleh')
    )
    created_at = models.DateTimeField(
        auto_now_add=True,
        verbose_name=_('Waktu Perubahan')
    )

    class Meta:
        db_table = 'riwayat_status'
        ordering = ['created_at']
        verbose_name = _('Riwayat Status')
        verbose_name_plural = _('Riwayat Status')

    def __str__(self):
        return f'[{self.laporan_id}] → {self.status} oleh {self.oleh or "sistem"}'