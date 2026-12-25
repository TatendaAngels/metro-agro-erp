from django.conf import settings
from django.conf.urls.static import static
from django.contrib import admin
from django.urls import include, path
from django.views.generic import RedirectView
from apps.pos.views import pwa_manifest, pwa_service_worker

urlpatterns = [
    path("admin/", admin.site.urls),
    path("accounts/", include("apps.accounts.urls", namespace="accounts")),
    path("", RedirectView.as_view(url="/dashboard/today/", permanent=False)),
    path("dashboard/", include("apps.dashboard.urls", namespace="dashboard")),
    path("pos/", include("apps.pos.urls", namespace="pos")),
    path("manage/", include("apps.webui.urls", namespace="webui")),
    path("manifest.json", pwa_manifest, name="pwa_manifest"),
    path("sw.js", pwa_service_worker, name="pwa_service_worker"),
    path("api/public/", include("apps.api_public.urls", namespace="api_public")),
]

if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
    urlpatterns += static(settings.STATIC_URL, document_root=settings.STATIC_ROOT)
    

    