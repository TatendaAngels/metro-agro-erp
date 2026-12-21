from django.utils import timezone
from rest_framework.authentication import BaseAuthentication
from rest_framework.exceptions import AuthenticationFailed

from .models import APIKey


class APIKeyAuthentication(BaseAuthentication):
    def authenticate(self, request):
        header = request.headers.get("X-API-Key") or request.GET.get("api_key")
        if not header:
            return None
        key_obj = APIKey.objects.filter(key=header, is_active=True).select_related("created_by").first()
        if not key_obj:
            raise AuthenticationFailed("Invalid or inactive API key.")
        APIKey.objects.filter(pk=key_obj.pk).update(last_used_at=timezone.now())
        return (key_obj.created_by, key_obj)

    def authenticate_header(self, request):
        return "X-API-Key"