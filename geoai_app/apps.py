from django.apps import AppConfig
import logging

logger = logging.getLogger(__name__)


class GeoaiAppConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'geoai_app'

    def ready(self):
        # Pre-load model YOLO saat server start agar request pertama tidak lambat.
        # Dijalankan di thread terpisah supaya tidak menghambat server startup.
        import threading
        threading.Thread(target=self._warmup_model, daemon=True).start()

    @staticmethod
    def _warmup_model():
        try:
            from geoai_app.views import _get_cached_model
            _get_cached_model()
            logger.info('[YOLO] Model pre-warm selesai.')
        except Exception as e:
            logger.warning(f'[YOLO] Pre-warm gagal (tidak menghambat server): {e}')
