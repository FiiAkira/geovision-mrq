from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('geoai_app', '0007_laporanjalan_deteksi_boxes'),
    ]

    operations = [
        migrations.CreateModel(
            name='LaporanMasalah',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('nama', models.CharField(blank=True, max_length=150, verbose_name='Nama')),
                ('email', models.EmailField(blank=True, verbose_name='Email')),
                ('jenis_masalah', models.CharField(
                    choices=[
                        ('LAPORAN_TIDAK_MUNCUL', 'Laporan tidak muncul di peta'),
                        ('ERROR_BUG', 'Error / bug pada website'),
                        ('DATA_TIDAK_AKURAT', 'Data tidak akurat'),
                        ('LAINNYA', 'Lainnya'),
                    ],
                    max_length=30,
                    verbose_name='Jenis Masalah',
                )),
                ('deskripsi', models.TextField(verbose_name='Deskripsi Masalah')),
                ('status', models.CharField(
                    choices=[
                        ('BARU', 'Baru'),
                        ('DITANGANI', 'Sedang Ditangani'),
                        ('SELESAI', 'Selesai'),
                    ],
                    db_index=True,
                    default='BARU',
                    max_length=10,
                    verbose_name='Status',
                )),
                ('catatan_admin', models.TextField(blank=True, verbose_name='Catatan Admin')),
                ('created_at', models.DateTimeField(auto_now_add=True, verbose_name='Dikirim Pada')),
            ],
            options={
                'verbose_name': 'Laporan Masalah',
                'verbose_name_plural': 'Laporan Masalah',
                'db_table': 'laporan_masalah',
                'ordering': ['-created_at'],
            },
        ),
    ]
