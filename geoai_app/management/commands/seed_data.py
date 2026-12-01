import random
from django.core.management.base import BaseCommand
from django.core.files.uploadedfile import SimpleUploadedFile
from geoai_app.models import LaporanJalan

class Command(BaseCommand):
    help = 'Generate 20 dummy data laporan jalan di sekitar Merauke dengan koordinat yang lebih menyebar'

    def handle(self, *args, **kwargs):
        # Membersihkan data lama (opsional)
        LaporanJalan.objects.all().delete()
        
        jenis_choices = ['RETAK', 'LUBANG', 'DEGRADASI']
        keparahan_choices = ['RINGAN', 'SEDANG', 'BERAT']
        status_choices = ['MENUNGGU', 'DIVERIFIKASI', 'DALAM_PERBAIKAN', 'SELESAI']
        nama_pelapor_list = ['Budi', 'Siti', 'Joko', 'Anonim', 'Warga01', 'Andi', 'Rina']

        # Pusat kota Merauke
        base_lat = -8.4957
        base_lng = 140.3930

        # Dummy file gambar kecil 1x1 pixel agar tidak error saat validasi model
        dummy_image = SimpleUploadedFile(
            name='dummy_jalan.jpg', 
            content=b'\x47\x49\x46\x38\x39\x61\x01\x00\x01\x00\x80\x00\x00\xff\xff\xff\x00\x00\x00\x21\xf9\x04\x01\x00\x00\x00\x00\x2c\x00\x00\x00\x00\x01\x00\x01\x00\x00\x02\x02\x44\x01\x00\x3b',
            content_type='image/jpeg'
        )

        for i in range(20):
            # Memperlebar radius acak menjadi +- 0.05 derajat agar sebaran koordinat tidak menumpuk di satu titik
            lat = base_lat + random.uniform(-0.05, 0.05)
            lng = base_lng + random.uniform(-0.05, 0.05)
            
            LaporanJalan.objects.create(
                foto=dummy_image,
                jenis_kerusakan=random.choice(jenis_choices),
                tingkat_keparahan=random.choice(keparahan_choices),
                latitude=round(lat, 9),
                longitude=round(lng, 9),
                alamat=f"Jl. Trans Papua Patokan Dummy No. {i+1}, Kota Merauke",
                nama_pelapor=random.choice(nama_pelapor_list),
                status=random.choice(status_choices)
            )

        self.stdout.write(self.style.SUCCESS('Berhasil mengonstruksi 20 data dummy spasial di Merauke!'))