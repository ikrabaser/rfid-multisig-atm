from django.apps import AppConfig


class BankaConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "banka"
    verbose_name = "Banka ve Kasa"

    def ready(self):
        from . import checks  # noqa: F401  (sistem kontrollerini kaydeder)
