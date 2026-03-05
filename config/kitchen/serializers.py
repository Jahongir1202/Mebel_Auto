from rest_framework import serializers
from .models import Accessory, Project, Section, Module, MaterialSheetSetting, Detail


class ModuleSerializer(serializers.ModelSerializer):
    class Meta:
        model = Module
        fields = [
            "id", "project", "section",
            "module_type", "subtype",
            "width_mm", "height_mm", "depth_mm",
            "meta", "order", "created_at"
        ]
        read_only_fields = ["id", "created_at"]


class SectionSerializer(serializers.ModelSerializer):
    modules = ModuleSerializer(many=True, read_only=True)

    class Meta:
        model = Section
        fields = ["id", "project", "name", "order", "created_at", "modules"]
        read_only_fields = ["id", "created_at"]


class ProjectSerializer(serializers.ModelSerializer):
    sections = SectionSerializer(many=True, read_only=True)

    class Meta:
        model = Project
        fields = ["id", "name", "floors", "created_at", "sections"]
        read_only_fields = ["id", "created_at"]


class MaterialSheetSettingSerializer(serializers.ModelSerializer):
    class Meta:
        model = MaterialSheetSetting
        fields = ["id", "material", "sheet_w_mm", "sheet_h_mm"]


class DetailSerializer(serializers.ModelSerializer):
    class Meta:
        model = Detail
        fields = '__all__'
        read_only_fields = ["id", "created_at"]
from .models import Sheet, SheetItem

class SheetItemSerializer(serializers.ModelSerializer):
    class Meta:
        model = SheetItem
        fields = ["id", "sheet", "detail", "x_mm", "y_mm", "w_mm", "h_mm", "rotated", "created_at"]
        read_only_fields = ["id", "created_at"]


class SheetSerializer(serializers.ModelSerializer):
    items = SheetItemSerializer(many=True, read_only=True)

    class Meta:
        model = Sheet
        fields = ["id", "project", "material", "sheet_w_mm", "sheet_h_mm", "index", "created_at", "items"]
        read_only_fields = ["id", "created_at"]
class AccessorySerializer(serializers.ModelSerializer):
    class Meta:
        model = Accessory
        fields = "__all__"
