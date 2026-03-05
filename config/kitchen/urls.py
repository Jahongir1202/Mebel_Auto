from django.urls import path, include
from rest_framework.routers import DefaultRouter

from .views import (
    ProjectViewSet, SectionViewSet, ModuleViewSet,
    MaterialSheetSettingViewSet, DetailViewSet,AccessoryViewSet
)

router = DefaultRouter()
router.register(r"projects", ProjectViewSet, basename="projects")
router.register(r"sections", SectionViewSet, basename="sections")
router.register(r"modules", ModuleViewSet, basename="modules")
router.register(r"sheet-settings", MaterialSheetSettingViewSet, basename="sheet-settings")
router.register(r"details", DetailViewSet, basename="details")
router.register(r"accessories", AccessoryViewSet, basename="accessories")  # 👈 qo‘shildi

urlpatterns = [
    path("", include(router.urls)),
]
