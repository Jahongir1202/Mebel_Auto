from django.db import models


class Project(models.Model):
    FLOOR_CHOICES = (
        ("2", "2-etaj"),
        ("3", "3-etaj"),
    )

    name = models.CharField(max_length=150, blank=True, default="")
    floors = models.CharField(max_length=1, choices=FLOOR_CHOICES)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"{self.name or 'Project'} ({self.get_floors_display()})"


class Section(models.Model):
    """
    Bitta Project ichida bir nechta bo‘lim:
    Aka, Uka, Chap devor, O‘ng devor, L-1, L-2...
    """
    project = models.ForeignKey(Project, on_delete=models.CASCADE, related_name="sections")
    name = models.CharField(max_length=120)
    order = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["order", "id"]

    def __str__(self):
        return f"{self.project_id} - {self.name}"


class Module(models.Model):
    MODULE_TYPES = (
        ("MOYKA", "Moyka"),
        ("GAZ", "Gaz"),
        ("TUMBA", "Tumba"),
        ("XOLODILNIK_SHKAF", "Xolodilnik shkaf"),
        ("ODIY_SHKAF", "Odiy shkaf"),
        ("ODIY_SHKAF_3", "Odiy shkaf (3-etaj)")
    )

    project = models.ForeignKey(Project, on_delete=models.CASCADE, related_name="modules")
    section = models.ForeignKey(Section, on_delete=models.CASCADE, related_name="modules")

    module_type = models.CharField(max_length=30, choices=MODULE_TYPES)
    subtype = models.CharField(max_length=30, blank=True, default="")  # oyma_gaz / oddiy_gaz / eshikli / tortmali / ...

    width_mm = models.PositiveIntegerField(default=0)
    height_mm = models.PositiveIntegerField(default=0)
    depth_mm = models.PositiveIntegerField(default=0)

    # eshik_soni, tortma_soni, tortma_turi, xoladenik razmerlari...
    meta = models.JSONField(default=dict, blank=True)

    order = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["order", "id"]

    def __str__(self):
        return f"{self.section.name} | {self.module_type} | {self.width_mm}mm"


class MaterialSheetSetting(models.Model):
    """
    List (plita) o‘lchamlari.
    Default:
      MDF16 = 2750 x 1830
      HDF3  = 2750 x 1830
    User o‘zgartirishi mumkin.
    """
    MATERIAL_CHOICES = (
        ("MDF16", "MDF 16mm"),
        ("HDF3", "HDF 3mm"),
    )

    material = models.CharField(max_length=10, choices=MATERIAL_CHOICES, unique=True)
    sheet_w_mm = models.PositiveIntegerField()
    sheet_h_mm = models.PositiveIntegerField()

    def __str__(self):
        return f"{self.material}: {self.sheet_w_mm}x{self.sheet_h_mm}"


class Detail(models.Model):
    """
    Cut-list (detallar ro‘yxati).
    """
    MATERIAL_CHOICES = (
        ("MDF16", "MDF 16mm"),
        ("HDF3", "HDF 3mm"),
        ("FASAD", "Fasad / eshik"),
    )
    edge_w_sides = models.PositiveSmallIntegerField(default=0)  # w tomoni bo‘yicha nechta (0..2)
    edge_h_sides = models.PositiveSmallIntegerField(default=0)  # edge_w_mm = models.PositiveIntegerField(default=0)  # w tomoni uchun necha mm list qirishi kerak
    project = models.ForeignKey(Project, on_delete=models.CASCADE, related_name="details")
    section = models.ForeignKey(Section, on_delete=models.CASCADE, related_name="details")
    module = models.ForeignKey(Module, on_delete=models.CASCADE, related_name="details")
    
    name = models.CharField(max_length=200)
    material = models.CharField(max_length=10, choices=MATERIAL_CHOICES)

    w_mm = models.PositiveIntegerField()
    h_mm = models.PositiveIntegerField()
    qty = models.PositiveIntegerField(default=1)

    note = models.CharField(max_length=200, blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["id"]

    def __str__(self):
        return f"{self.material} {self.w_mm}x{self.h_mm} x{self.qty}"


class Sheet(models.Model):
    """
    1 dona list (plita).
    material: MDF16 / HDF3 / FASAD (fasad ham MDF listdan kesiladi deb turamiz)
    """
    MATERIAL_CHOICES = (
        ("MDF16", "MDF 16mm"),
        ("HDF3", "HDF 3mm"),
        ("FASAD", "Fasad (MDF/Akreal)"),
    )

    project = models.ForeignKey(Project, on_delete=models.CASCADE, related_name="sheets")
    material = models.CharField(max_length=10, choices=MATERIAL_CHOICES)

    sheet_w_mm = models.PositiveIntegerField()
    sheet_h_mm = models.PositiveIntegerField()

    index = models.PositiveIntegerField(default=1)  # 1,2,3...
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["material", "index", "id"]

    def __str__(self):
        return f"{self.project_id} {self.material} sheet#{self.index} {self.sheet_w_mm}x{self.sheet_h_mm}"


class SheetItem(models.Model):
    """
    Sheet ichida joylashgan bitta detal (1 dona).
    x,y - usable area ichidagi koordinata (margin ichidan)
    rotated - 90° aylantirilganmi
    """
    sheet = models.ForeignKey(Sheet, on_delete=models.CASCADE, related_name="items")
    detail = models.ForeignKey(Detail, on_delete=models.CASCADE, related_name="sheet_items")

    x_mm = models.PositiveIntegerField()
    y_mm = models.PositiveIntegerField()
    w_mm = models.PositiveIntegerField()
    h_mm = models.PositiveIntegerField()
    rotated = models.BooleanField(default=False)

    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["sheet", "y_mm", "x_mm", "id"]

    def __str__(self):
        return f"Sheet#{self.sheet.index} {self.detail_id} at ({self.x_mm},{self.y_mm})"
class Accessory(models.Model):
    project = models.ForeignKey(Project, on_delete=models.CASCADE, related_name="accessories")
    name = models.CharField(max_length=120)
    unit = models.CharField(max_length=30, default="dona")   # dona / pochka / set
    qty = models.IntegerField(default=0)                     # jami dona
    per_pack = models.IntegerField(default=1)                # 20 oyoq kabi
    packs = models.IntegerField(default=0)                   # nechta pochka
    price = models.IntegerField(default=0)                   # ixtiyoriy
    total = models.IntegerField(default=0)                   # packs*price yoki qty*price
    note = models.CharField(max_length=255, blank=True, default="")
    is_auto = models.BooleanField(default=True)              # auto yoki qo‘lda

    def save(self, *args, **kwargs):
        # default total
        if self.unit in ["pochka", "set"]:
            self.total = int(self.packs or 0) * int(self.price or 0)
        else:
            self.total = int(self.qty or 0) * int(self.price or 0)
        super().save(*args, **kwargs)
