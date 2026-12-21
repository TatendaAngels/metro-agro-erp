from django.apps import AppConfig


class ApiPublicConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.api_public"
    verbose_name = "Public Website API"