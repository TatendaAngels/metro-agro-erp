from django.urls import path
from . import views

app_name = "webui"

urlpatterns = [
    path("business-settings/", views.business_settings_2026, name="business_settings"),
    path("<str:slug>/", views.module_list, name="list"),
    path("<str:slug>/add/", views.module_create, name="create"),
    path("<str:slug>/<int:pk>/edit/", views.module_edit, name="edit"),
    path("grn/<int:pk>/receive/", views.grn_receive_action, name="grn_receive"),
]