from django.contrib import admin
from .models import Project, Section, Module, MaterialSheetSetting, Detail


@admin.register(Project)
class ProjectAdmin(admin.ModelAdmin):
    list_display = ("id", "name", "floors", "created_at")
    search_fields = ("name",)


@admin.register(Section)
class SectionAdmin(admin.ModelAdmin):
    list_display = ("id", "project", "name", "order", "created_at")
    list_filter = ("project",)
    search_fields = ("name", "project__name")


@admin.register(Module)
class ModuleAdmin(admin.ModelAdmin):
    list_display = ("id", "project", "section", "module_type", "subtype", "width_mm", "order", "created_at")
    list_filter = ("module_type", "subtype", "project")
    search_fields = ("section__name", "project__name")


@admin.register(MaterialSheetSetting)
class MaterialSheetSettingAdmin(admin.ModelAdmin):
    list_display = ("material", "sheet_w_mm", "sheet_h_mm")


@admin.register(Detail)
class DetailAdmin(admin.ModelAdmin):
    list_display = ("id", "project", "section", "module", "material", "w_mm", "h_mm", "qty")
    list_filter = ("material", "project")
    search_fields = ("name", "section__name", "project__name")
