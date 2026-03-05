from rest_framework import viewsets, status
from rest_framework.decorators import action
from rest_framework.filters import OrderingFilter
from rest_framework.response import Response
from .models import Accessory
from .serializers import AccessorySerializer
from rest_framework.decorators import action
from rest_framework.response import Response
from django.db.models import F
import math

from .models import Project, Section, Module, Detail, MaterialSheetSetting
from .serializers import (
    ProjectSerializer, SectionSerializer, ModuleSerializer,
    DetailSerializer, MaterialSheetSettingSerializer
)
SHEET_MARGIN_MM = 5  # list chetidan
SAW_KERF_MM = 3      # arraning yo‘li (detallar orasidagi bo‘shliq)

# Tandem defaults (o'zgartiriladi)
TANDEM_SIDE_DEPTH_DEFAULT = 400   # yon uzunligi
TANDEM_BACK_FRONT_H_DEFAULT = 100 # old/orqa balandligi (siz aytgan)
TANDEM_SIDE_H_DEFAULT = 126       # yon balandligi
TANDEM_BOTTOM_MATERIAL_DEFAULT = "MDF16"  # sizda "laminat dsp" bo'lsa MDF16 deb turamiz

TANDEM_INSIDE_WIDTH_REDUCTION = 32 + 32 + 11  # W - 75

# --------- Global defaults / formulas ----------
LAMINATE_THICKNESS = 16
DOUBLE_THICKNESS = 32

DRAWER_DEFAULT_HEIGHT = 100  # user meta bilan o‘zgartiradi
DRAWER_DEFAULT_DEPTH = 350   # user meta bilan o‘zgartiradi
DRAWER_INSIDE_WIDTH_REDUCTION = 32 + 26  # W - 58

def _calc_edges(module, name: str, material: str, w_mm: int, h_mm: int):
    """
    edge_w_sides: w bo'yicha nechta tomon (0/1/2)
    edge_h_sides: h bo'yicha nechta tomon (0/1/2)
    """
    n = (name or "").lower()
    mtype = getattr(module, "module_type", "")
    subtype = (getattr(module, "subtype", "") or "").lower()

    # HDF ga kromka yo'q
    if material == "HDF3":
        return 0, 0

    # Eshik/Fasad: hamma tomoni
    if material == "FASAD" or "eshik" in n or "fasad" in n:
        return 2, 2

    # Pastki modullar (tumba/moyka/oyma gaz) qoidang:
    is_oyma_gaz = (mtype == "GAZ" and "oyma" in subtype)
    is_base_like = (mtype in ["TUMBA", "MOYKA"]) or is_oyma_gaz

    # Yon bakavoy:
    if "yon bakavoy" in n or "bakavoy" in n:
        if is_base_like or mtype == "XOLODILNIK_SHKAF":
            # faqat 1ta uzun tomoni (balandlik bo'yicha)
            return 0, 1

        # 2-3 etaj: "2ta chuqurligi + 1ta balandligi"
        if mtype in ["ODIY_SHKAF", "ODIY_SHKAF_3"]:
            return 2, 1

        return 0, 0

    # Pol / polka / tom / pastki pol / yuqori pol / shelf:
    if "pol" in n or "polka" in n or "tom" in n:
        # eni bo'yicha 1ta tomoni
        return 1, 0

    # Tortma ichki detallar:
    if "tortma old/orqa" in n or "tandem old/orqa" in n:
        # eni bo'yicha 1ta
        return 1, 0

    if "tortma yon devor" in n or "tandem yon devor" in n:
        # chuqurlik bo'yicha 1ta
        return 1, 0

    if "tortma pol" in n or "tandem pol" in n:
        # odatda ko'rinmaydi, hozir 0 qoldiramiz
        return 0, 0

    # Planka va boshqalar: hozir 0
    return 0, 0

def _add_detail(project, section, module, name, material, w_mm, h_mm, qty=1, note="", edge_w=None, edge_h=None):
    if int(w_mm) <= 0 or int(h_mm) <= 0 or int(qty) <= 0:
        return

    w_mm = int(w_mm)
    h_mm = int(h_mm)

    if edge_w is None or edge_h is None:
        ew, eh = _calc_edges(module, name, material, w_mm, h_mm)
        if edge_w is None:
            edge_w = ew
        if edge_h is None:
            edge_h = eh

    Detail.objects.create(
        project=project,
        section=section,
        module=module,
        name=name,
        material=material,
        w_mm=w_mm,
        h_mm=h_mm,
        qty=int(qty),
        note=note,
        edge_w_sides=int(edge_w or 0),
        edge_h_sides=int(edge_h or 0),
    )



def _doors_for_module(width, height, door_count):
    """
    Qoidang:
      1 eshik: h-4, w-2
      2 eshik: h-4, (w/2)-2
    """
    if door_count == 1:
        return [(width - 2, height - 4, 1)]
    if door_count == 2:
        return [((width // 2) - 2, height - 4, 2)]
    return [(width - 2, height - 4, 1)]
    
    
def generate_details_for_module(project, section, module, floors):
    # ✅ module type flaglar (m emas, module!)
    mtype = module.module_type
    is_upper_2 = (mtype == "ODIY_SHKAF")        # 2-etaj
    is_upper_3 = (mtype == "ODIY_SHKAF_3")      # 3-etaj
    is_upper = is_upper_2 or is_upper_3

    # ✅ o‘lchamlar
    W = int(module.width_mm or 0)
    H = int(module.height_mm or 0)
    D = int(module.depth_mm or 0)

    subtype = (module.subtype or "").lower()
    meta = module.meta or {}

    # Gaz+pech uchun eshik balandligi (custom)
    custom_door_h = int(meta.get("eshik_balandlik_mm") or meta.get("door_height_mm") or 0)

    # ❗ W/H/D 0 bo‘lsa detail chiqmaydi
    if W <= 0 or H <= 0 or D <= 0:
        return

    # Pastki kabi ishlaydiganlar:
    is_base_like = (mtype in ["TUMBA", "MOYKA"]) or (mtype == "GAZ" and "oyma" in subtype)

    # Oddiy gaz (mebel yo‘q)
    if mtype == "GAZ" and (("oddiy" in subtype) or (subtype == "")):
        return

    # -------------------------
    # BASE-LIKE: TUMBA/MOYKA/GAZ(OYMA TAGI)
    # -------------------------
    if is_base_like:
        is_oyma_gaz = (mtype == "GAZ" and "oyma" in subtype)
        is_pechli = is_oyma_gaz and (("pech" in subtype) or bool(meta.get("pechli")) or bool(meta.get("pech")))

        door_count = int(meta.get("eshik_soni") or meta.get("door_count") or 0)
        drawer_count = int(meta.get("tortma_soni") or meta.get("drawer_count") or 0)

        drawer_type = (meta.get("tortma_turi") or meta.get("drawer_type") or "").lower().strip()
        if not drawer_type:
            drawer_type = "tandem" if "tandem" in subtype else "oddiy"

        is_drawer_module = ("tortma" in subtype) or (drawer_count > 0)

        # 1) Korpus: 2 yon + 1 pol
        _add_detail(project, section, module, "Yon bakavoy", "MDF16",
                    w_mm=D, h_mm=(H - LAMINATE_THICKNESS), qty=2)

        _add_detail(project, section, module, "Pastki pol", "MDF16",
                    w_mm=W, h_mm=D, qty=1)

        # 2) Pastki modullarda polka:
        if (not is_drawer_module) and (mtype != "MOYKA"):
            _add_detail(project, section, module, "Polka", "MDF16",
                        w_mm=(W - DOUBLE_THICKNESS), h_mm=D, qty=1)

        # 3) Orqa HDF:
        if mtype != "MOYKA":
            _add_detail(project, section, module, "Orqa (HDF)", "HDF3",
                        w_mm=W, h_mm=H, qty=1)

        # 4) Planka 70mm:
        _add_detail(project, section, module, "Planka 70mm", "MDF16",
                    w_mm=(W - DOUBLE_THICKNESS), h_mm=70, qty=2)

        # 5) Fasad: tortma yoki eshik
        if is_drawer_module and drawer_count > 0:
            one_h = max((H // drawer_count) - 4, 1)
            one_w = max(W - 2, 1)
            _add_detail(project, section, module, "Tortma fasad", "FASAD",
                        w_mm=one_w, h_mm=one_h, qty=drawer_count,
                        note=f"{drawer_type} tortma (fasad)")

            # Oddiy tortma ichki detallar
            if drawer_type == "oddiy":
                drawer_box_h = int(meta.get("tortma_ich_balandlik_mm") or meta.get("drawer_box_height_mm") or DRAWER_DEFAULT_HEIGHT)
                drawer_depth = int(meta.get("tortma_ich_chuqurlik_mm") or meta.get("drawer_depth_mm") or DRAWER_DEFAULT_DEPTH)
                inside_w = W - DRAWER_INSIDE_WIDTH_REDUCTION  # W - 58

                if inside_w > 0 and drawer_depth > 0 and drawer_box_h > 0:
                    _add_detail(project, section, module, "Tortma yon devor", "MDF16",
                                w_mm=drawer_depth, h_mm=drawer_box_h, qty=2 * drawer_count, note="Oddiy tortma")
                    _add_detail(project, section, module, "Tortma old/orqa", "MDF16",
                                w_mm=inside_w, h_mm=drawer_box_h, qty=2 * drawer_count, note="Oddiy tortma")
                    _add_detail(project, section, module, "Tortma pol (HDF)", "HDF3",
                                w_mm=inside_w, h_mm=drawer_depth + 32, qty=drawer_count, note="Oddiy tortma")

            elif drawer_type == "tandem":
                tandem_side_depth = int(meta.get("tandem_yon_uzunlik_mm") or meta.get("tandem_side_depth_mm") or TANDEM_SIDE_DEPTH_DEFAULT)
                tandem_back_front_h = int(meta.get("tandem_old_orqa_balandlik_mm") or meta.get("tandem_back_front_height_mm") or TANDEM_BACK_FRONT_H_DEFAULT)
                tandem_side_h = int(meta.get("tandem_yon_balandlik_mm") or meta.get("tandem_side_height_mm") or TANDEM_SIDE_H_DEFAULT)

                inside_w = W - TANDEM_INSIDE_WIDTH_REDUCTION  # W - 75

                if inside_w > 0 and tandem_side_depth > 0 and tandem_back_front_h > 0 and tandem_side_h > 0:
                    _add_detail(project, section, module, "Tandem old/orqa", "MDF16",
                                w_mm=inside_w, h_mm=tandem_back_front_h, qty=2 * drawer_count, note="Tandem tortma (old+orqa)")
                    _add_detail(project, section, module, "Tandem yon devor", "MDF16",
                                w_mm=tandem_side_depth, h_mm=tandem_side_h, qty=2 * drawer_count, note="Tandem tortma (yonlar)")
                    _add_detail(project, section, module, "Tandem pol", "MDF16",
                                w_mm=inside_w, h_mm=tandem_side_depth, qty=drawer_count, note="Tandem tortma (pol)")

        else:
            # Eshikli
            if door_count <= 0:
                door_count = 2 if W >= 500 else 1

            # ✅ Gaz+pech bo‘lsa: eshik balandligi user kiritgan bo‘lsa shuni olamiz
            door_H = custom_door_h if (is_pechli and custom_door_h > 0) else H

            for dw, dh, qty in _doors_for_module(W, door_H, door_count):
                _add_detail(project, section, module, "Eshik", "FASAD",
                            w_mm=dw, h_mm=dh, qty=qty,
                            note="Pechli oyma gaz" if is_pechli else "")

        return

    # -------------------------
    # XOLODILNIK_SHKAF (FIXED)
    # -------------------------

    if mtype == "XOLODILNIK_SHKAF":
        fridge_h = int(meta.get("xoladenik_boyi") or meta.get("fridge_height_mm") or 0)

        # ✅ Zazor endi meta dan keladi (default 50)
        zazor = int(meta.get("zazor_mm") or 50)

        # ✅ Polka soni meta dan keladi (default 1)
        top_shelf_count = int(meta.get("top_shelf_count") or 1)

        door_count = int(meta.get("eshik_soni") or meta.get("door_count") or 2)

        thk = 1
        inner_w = W - 2 * thk

        _add_detail(project, section, module, "Xolodilnik bakavoy", "MDF16", w_mm=D, h_mm=H, qty=2)
        _add_detail(project, section, module, "Xolodilnik orqa (HDF)", "HDF3", w_mm=W, h_mm=H, qty=1)

        if fridge_h <= 0:
            return

        top_cab_h = H - fridge_h - zazor

        if top_cab_h > 0:
            _add_detail(project, section, module, "Xolodilnik tepa pol", "MDF16", w_mm=inner_w, h_mm=D, qty=1)
            _add_detail(project, section, module, "Xolodilnik tepa tom", "MDF16", w_mm=inner_w, h_mm=D, qty=1)

            # ✅ Polka soni 2-3 bo‘lsa ham qty shuncha chiqadi
            if top_shelf_count and top_shelf_count > 0:
                _add_detail(project, section, module, "Xolodilnik tepa polka", "MDF16",
                            w_mm=inner_w, h_mm=D, qty=top_shelf_count)

            if door_count <= 0:
                door_count = 2 if inner_w >= 500 else 1

            door_H = max(top_cab_h , 1)
            for dw, dh, qty in _doors_for_module(inner_w, door_H, door_count):
                _add_detail(project, section, module, "Xolodilnik tepa eshik", "FASAD",
                            w_mm=dw, h_mm=dh, qty=qty,
                            note=f"H - fridge_h - zazor({zazor})")
        return
    # 2-ETAJ / ODIY_SHKAF
    # -------------------------
    if mtype == "ODIY_SHKAF":
        door_count = int(meta.get("eshik_soni") or meta.get("door_count") or 0)
        if door_count <= 0:
            door_count = 2 if W >= 500 else 1

        # subtype allaqachon lower()
        is_gaz_top = ("gaz_usti" in subtype)
        is_odiy_gaz_usti = (subtype == "odiy_shkaf_gaz_usti")

        inner_w = W - DOUBLE_THICKNESS

        # ✅ faqat odiy_gaz_usti da bakavoy H-230
        bakavoy_h = max(H - 230, 1) if is_odiy_gaz_usti else H
        _add_detail(project, section, module, "Yuqori bakavoy", "MDF16", w_mm=D, h_mm=bakavoy_h, qty=2)

        _add_detail(project, section, module, "Yuqori tom", "MDF16", w_mm=inner_w, h_mm=D, qty=1)

        if not is_gaz_top:
            _add_detail(project, section, module, "Yuqori orqa (HDF)", "HDF3", w_mm=W, h_mm=H, qty=1)

        door_H = H - 230 if is_gaz_top else H
        for dw, dh, qty in _doors_for_module(W, door_H, door_count):
            _add_detail(project, section, module, "Yuqori eshik", "FASAD",
                        w_mm=dw, h_mm=dh, qty=qty, note="Gaz usti" if is_gaz_top else "")
        return
    # --------------
    # 
    # 
    # -----------
    # -------------------------
    # 2-ETAJ / ODIY_SHKAF_GAZ_USTI (NEW)
    # -------------------------
    if mtype == "ODIY_SHKAF_GAZ_USTI":
        door_count = int(meta.get("eshik_soni") or meta.get("door_count") or 0)
        if door_count <= 0:
            door_count = 2 if W >= 500 else 1

        inner_w = W - DOUBLE_THICKNESS

        # ✅ FARQ: bakavoy balandligi H-230
        bakavoy_h = H
        if is_odiy_gaz_usti:
            bakavoy_h = max(H - 230, 1)

        _add_detail(project, section, module, "Yuqori bakavoy", "MDF16", w_mm=D, h_mm=bakavoy_h, qty=2)
        # pol/tom/polka odatdagidek
        _add_detail(project, section, module, "Yuqori tom", "MDF16", w_mm=inner_w, h_mm=D, qty=1)

        # orqa HDF odatdagidek
        _add_detail(project, section, module, "Yuqori orqa (HDF)", "HDF3", w_mm=W, h_mm=H, qty=1)

        # eshik balandligi gaz-usti kabi: H-230
        door_H = max(H - 230, 1)
        for dw, dh, qty in _doors_for_module(W, door_H, door_count):
            _add_detail(project, section, module, "Yuqori eshik", "FASAD",
                        w_mm=dw, h_mm=dh, qty=qty, note="Gaz usti (bakavoy H-230)")
        return
    
    # 3-ETAJ / ODIY_SHKAF_3
    # -------------------------
    if mtype == "ODIY_SHKAF_3":
        door_count = int(meta.get("eshik_soni") or meta.get("door_count") or 0)
        if door_count <= 0:
            door_count = 2 if W >= 500 else 1

        _add_detail(project, section, module, "3-etaj bakavoy", "MDF16", w_mm=D, h_mm=H, qty=2)

        inner_w = W - DOUBLE_THICKNESS
        _add_detail(project, section, module, "3-etaj pol (pastki)", "MDF16", w_mm=inner_w, h_mm=D, qty=1)
        _add_detail(project, section, module, "3-etaj tom (tepa)", "MDF16", w_mm=inner_w, h_mm=D, qty=1)

        _add_detail(project, section, module, "3-etaj orqa (HDF)", "HDF3", w_mm=W, h_mm=H, qty=1)

        for dw, dh, qty in _doors_for_module(W, H, door_count):
            _add_detail(project, section, module, "3-etaj eshik", "FASAD", w_mm=dw, h_mm=dh, qty=qty)

        return



# -------------------------
# ViewSets
# -------------------------
class ProjectViewSet(viewsets.ModelViewSet):

    
    @action(detail=True, methods=["post"])
    def pack_sheets(self, request, pk=None):
        """
        Detallarni listga joylaydi (nesting).
        material bo‘yicha alohida: MDF16, HDF3, FASAD
        """
        project = self.get_object()

        # Agar mapping kerak bo‘lsa (eski material nomlarini bir xil qilish uchun)
        MAP = {
            "MDF": "MDF16",
            "HDF": "HDF3",
            "YUZA": "FASAD",
        }

        # Avval eski sheetlarni tozalaymiz
        SheetItem.objects.filter(sheet__project=project).delete()
        Sheet.objects.filter(project=project).delete()

        details = Detail.objects.filter(project=project)
        if not details.exists():
            return Response(
                {"ok": False, "error": "Detail topilmadi. Avval generate_details qiling."},
                status=status.HTTP_400_BAD_REQUEST
            )

        mats = ["MDF16", "HDF3", "FASAD"]
        result = {}

        for mat in mats:
            # shu materialga mos detallar (map orqali eski nomlar ham kiradi)
            raw_keys = [k for k, v in MAP.items() if v == mat]
            mat_details = Detail.objects.filter(project=project, material=mat)

            if not mat_details.exists():
                result[mat] = {"sheets_used": 0, "items_placed": 0}
                continue

            # qty bo‘yicha expand
            parts = []
            for d in mat_details:
                qty = int(d.qty or 1)
                for _ in range(qty):
                    parts.append({
                        "detail_id": d.id,
                        "w": int(d.w_mm),
                        "h": int(d.h_mm),
                    })

            # katta-kichik qilib sort
            parts.sort(key=lambda p: (p["w"] * p["h"], max(p["w"], p["h"])), reverse=True)

            sheet_w, sheet_h = _get_sheet_setting(mat)

            sheet_index = 0
            placed_total = 0

            while parts:
                print("---- NEW SHEET", mat, "index", sheet_index, "parts:", len(parts))

                sheet_index += 1

                # _place_in_sheet 2ta qiymat qaytarishi shart: (placements, remaining)
                prefer = request.data.get("prefer") or "auto"  # "auto" / "uzunasiga" / "yonmacha"
                allow_rotate = bool(request.data.get("allow_rotate", True))

                placements, remaining, free_rects = _maxrects_place(
                    parts, sheet_w, sheet_h,
                    allow_rotate=allow_rotate,
                    prefer=prefer
                )

                print("MAT:", mat, "parts_in:", len(parts), "placed:", len(placements), "remaining:", len(remaining))

                if not placements:
                    biggest = parts[0]
                    return Response(
                        {
                            "ok": False,
                            "error": f"{mat} uchun detal sheetga sig‘madi",
                            "detail_id": biggest["detail_id"],
                            "detail_size": f'{biggest["w"]}x{biggest["h"]}',
                            "sheet_size": f"{sheet_w}x{sheet_h}",
                            "usable_size": f"{sheet_w-2*SHEET_MARGIN_MM}x{sheet_h-2*SHEET_MARGIN_MM}",
                            "margin_mm": SHEET_MARGIN_MM,
                            "kerf_mm": SAW_KERF_MM,
                        },
                        status=status.HTTP_400_BAD_REQUEST
                    )

                sheet = Sheet.objects.create(
                    project=project,
                    material=mat,
                    sheet_w_mm=sheet_w,
                    sheet_h_mm=sheet_h,
                    index=sheet_index
                )

                for plc in placements:
                    d = Detail.objects.get(id=plc["detail_id"])
                    SheetItem.objects.create(
                        sheet=sheet,
                        detail=d,
                        x_mm=int(plc["x"] + SHEET_MARGIN_MM),
                        y_mm=int(plc["y"] + SHEET_MARGIN_MM),
                        w_mm=int(plc["w"]),
                        h_mm=int(plc["h"]),
                        rotated=bool(plc.get("rotated")),
                    )
                    placed_total += 1

                parts = remaining

            result[mat] = {
                "sheets_used": sheet_index,
                "items_placed": placed_total,
                "sheet_size": f"{sheet_w}x{sheet_h}",
                "margin_mm": SHEET_MARGIN_MM,
                "kerf_mm": SAW_KERF_MM,
                
            }
            


        # ---- FOR tugadi, endi HAMMA SHEETLARNI JSON qilib qaytaramiz ----
        sheets_payload = []
        sheets = (
            Sheet.objects
            .filter(project=project)
            .prefetch_related("items__detail")
            .order_by("material", "index")
        )

        for sh in sheets:
            items_payload = []
            for it in sh.items.all():
                items_payload.append({
                    "id": it.id,
                    "x_mm": it.x_mm,
                    "y_mm": it.y_mm,
                    "w_mm": it.w_mm,
                    "h_mm": it.h_mm,
                    "rotated": it.rotated,
                    "detail": {
                        "id": it.detail.id,
                        "name": it.detail.name,
                        "material": it.detail.material,
                        "w_mm": it.detail.w_mm,
                        "h_mm": it.detail.h_mm,
                        "qty": it.detail.qty,
                        "note": it.detail.note,
                        "edge_w_sides": getattr(it.detail, "edge_w_sides", 0),
                        "edge_h_sides": getattr(it.detail, "edge_h_sides", 0),
                        "edge_w_sides": int(getattr(it.detail, "edge_w_sides", 0) or 0),
                        "edge_h_sides": int(getattr(it.detail, "edge_h_sides", 0) or 0),
                    },

                })

            sheets_payload.append({
                "id": sh.id,
                "material": sh.material,
                "sheet_w_mm": sh.sheet_w_mm,
                "sheet_h_mm": sh.sheet_h_mm,
                "index": sh.index,
                "items": items_payload,
                "waste_rects": [
                {"x_mm": int(r[0] + SHEET_MARGIN_MM), "y_mm": int(r[1] + SHEET_MARGIN_MM), "w_mm": int(r[2]), "h_mm": int(r[3])}
                for r in free_rects
                ]
            })
        print("ALL DETAILS:", Detail.objects.filter(project=project).count())
        print("MDF16 DETAILS:", Detail.objects.filter(project=project, material="MDF16").count())
        print("HDF3 DETAILS:", Detail.objects.filter(project=project, material="HDF3").count())
        print("FASAD DETAILS:", Detail.objects.filter(project=project, material="FASAD").count())


        return Response(
            {"ok": True, "result": result, "sheets": sheets_payload},
            status=status.HTTP_200_OK
        )
    
    
    # asdadas
    queryset = Project.objects.all().order_by("-id")
    serializer_class = ProjectSerializer

    @action(detail=True, methods=["get"])
    def summary(self, request, pk=None):
        project = self.get_object()

        sections = Section.objects.filter(project=project).order_by("order", "id")

        total_width = 0
        total_counts = {
            "MOYKA": 0,
            "GAZ": 0,
            "TUMBA": 0,
            "XOLODILNIK_SHKAF": 0,
            "ODIY_SHKAF": 0,
        }

        result_sections = []
        for sec in sections:
            mods = Module.objects.filter(project=project, section=sec).order_by("order", "id")

            sec_width = 0
            sec_counts = {k: 0 for k in total_counts.keys()}

            mods_data = []
            for m in mods:
                sec_width += int(m.width_mm or 0)
                sec_counts[m.module_type] = sec_counts.get(m.module_type, 0) + 1
                total_counts[m.module_type] = total_counts.get(m.module_type, 0) + 1
                mods_data.append(ModuleSerializer(m).data)

            total_width += sec_width
            result_sections.append({
                "section_id": sec.id,
                "section_name": sec.name,
                "section_order": sec.order,
                "total_width_mm": sec_width,
                "counts": sec_counts,
                "modules": mods_data,
            })

        return Response({
            "project": {"id": project.id, "name": project.name, "floors": project.floors},
            "total_width_mm": total_width,
            "total_counts": total_counts,
            "sections": result_sections,
        })

    @action(detail=True, methods=["post"])
    def generate_details(self, request, pk=None):
        project = self.get_object()

        # oldini o‘chirib yangidan generatsiya
        Detail.objects.filter(project=project).delete()

        floors = project.floors
        modules = (
            Module.objects.filter(project=project)
            .select_related("section")
            .order_by("section__order", "order", "id")
        )

        for m in modules:
            generate_details_for_module(project, m.section, m, floors)

        return Response(
            {"ok": True, "details_count": Detail.objects.filter(project=project).count()},
            status=status.HTTP_200_OK
        )
    @action(detail=True, methods=["get"])
    def edge_summary(self, request, pk=None):
        project = self.get_object()
        qs = Detail.objects.filter(project=project)

        # metr narxlar (xohlagancha keyin o‘zgartirasan)
        price_m_body = 6000   # MDF16 uchun 1 metr
        price_m_door = 9000   # FASAD uchun 1 metr

        def calc(qs_):
            total_mm = 0
            for d in qs_:
                mm = (d.edge_w_sides * d.w_mm + d.edge_h_sides * d.h_mm) * d.qty
                total_mm += mm
            m = total_mm / 1000.0
            return round(m, 3)

        doors = qs.filter(material="FASAD")
        body = qs.exclude(material="FASAD").exclude(material="HDF3")  # HDF ga kromka qilmaymiz

        m_body = calc(body)
        m_door = calc(doors)

        return Response({
            "ok": True,
            "body_m": m_body,
            "door_m": m_door,
            "total_m": round(m_body + m_door, 3),
            "prices": {"body_per_m": price_m_body, "door_per_m": price_m_door},
            "cost": {
                "body": int(m_body * price_m_body),
                "door": int(m_door * price_m_door),
                "total": int(m_body * price_m_body + m_door * price_m_door),
            }
        })
    @action(detail=True, methods=["get"])
    def details(self, request, pk=None):
        project = self.get_object()
        qs = Detail.objects.filter(project=project).order_by("section__order", "id")
        return Response(DetailSerializer(qs, many=True).data)
    @action(detail=True, methods=["post"])

    
    def generate_accessories(self, request, pk=None):
        import math
        project = self.get_object()
        details = Detail.objects.filter(project=project)

        edge_fasad_mm = 0
        edge_mdf_mm = 0

        for d in details:
            ew = int(d.edge_w_sides or 0)
            eh = int(d.edge_h_sides or 0)

            total_mm = ((d.w_mm * ew) + (d.h_mm * eh)) * (d.qty or 1)

            if d.material == "FASAD":
                edge_fasad_mm += total_mm
            elif d.material == "MDF16":
                edge_mdf_mm += total_mm

        edge_fasad_m = round(edge_fasad_mm / 1000, 2)
        edge_mdf_m = round(edge_mdf_mm / 1000, 2)


        # eski AUTO larni o‘chirib, qo‘lda qo‘shilganlarini qoldiramiz
        Accessory.objects.filter(project=project, is_auto=True).delete()

        modules = Module.objects.filter(project=project)

        hinge_packs = 0     # sharnel pochka soni
        handle_qty = 0      # ruchka dona
        ushka_qty = 0       # ushka dona
        foot_qty = 0        # oyoq dona (keyin pochka qilamiz)
        slide_sets = 0      # saleska set

        # ✅ ESHIKLARNI DETAIL'DAN OLYAPMIZ (ISHONCHLI)
        # FASAD ichida "eshik" bo'lgan detallar
        door_details = (
            Detail.objects
            .filter(project=project, material="FASAD", name__icontains="eshik")
            .select_related("module")
        )

        for d in door_details:
            q = int(d.qty or 0)
            if q <= 0:
                continue

            # 1 eshik = 1 ruchka
            handle_qty += q

            # Sharnel qoidang:
            # - oddiy eshik: 1 eshik = 1 pochka
            # - shkaf (2-3 etaj): 1 eshik = 2 pochka
            # - xolodilnik: 1 eshik = 1 pochka
            m = d.module
            if m and m.module_type == "XOLODILNIK_SHKAF":
                hinge_packs += q * 1
            elif m and m.module_type in ["ODIY_SHKAF", "ODIY_SHKAF_3"]:
                hinge_packs += q * 2
            else:
                hinge_packs += q * 1

        # Qolganlari module bo‘yicha
        for m in modules:
            meta = m.meta or {}
            drawer_count = int(meta.get("tortma_soni") or 0)
            subtype = (m.subtype or "").lower()

            # Ushka (2-3 etaj): har modulga 2 dona
            if m.module_type in ["ODIY_SHKAF", "ODIY_SHKAF_3"]:
                ushka_qty += 2

            # Oyoq: pastki (tumba/moyka/oyma gaz) har modulga 4 dona
            is_oyma_gaz = (m.module_type == "GAZ" and "oyma" in subtype)
            if m.module_type in ["TUMBA", "MOYKA"] or is_oyma_gaz:
                foot_qty += 4

            # Saleska: har tortmaga 1 set
            if drawer_count > 0:
                slide_sets += drawer_count

        # oyoq pack: 20 dona / pochka
        foot_packs = math.ceil(foot_qty / 20) if foot_qty > 0 else 0

        mdf_edge_mm = 0
        fasad_edge_mm = 0

        details = Detail.objects.filter(project=project)
        for d in details:
            ew = int(getattr(d, "edge_w_sides", 0) or 0)
            eh = int(getattr(d, "edge_h_sides", 0) or 0)
            if ew == 0 and eh == 0:
                continue

            mm = int(d.qty or 1) * (ew * int(d.w_mm or 0) + eh * int(d.h_mm or 0))

            if d.material == "MDF16":
                mdf_edge_mm += mm
            elif d.material == "FASAD":
                fasad_edge_mm += mm

        mdf_edge_m = round(mdf_edge_mm / 1000.0, 2)
        fasad_edge_m = round(fasad_edge_mm / 1000.0, 2)


        # --- create rows ---
        Accessory.objects.create(
            project=project,
            name="Sharnel",
            unit="pochka",
            qty=hinge_packs,      # ✅ nechta pochka
            per_pack=2,           # 1 pochka=2 dona sharnel
            packs=hinge_packs,
            price=12000,
            note="Oddiy: 1 eshik=1 pochka, 2-3 etaj shkaf: 1 eshik=2 pochka, Xolodilnik: 1 eshik=1 pochka",
            is_auto=True
        )

        Accessory.objects.create(
            project=project,
            name="Ruchka",
            unit="dona",
            qty=handle_qty,
            per_pack=1,
            packs=0,
            price=8000,
            note="1 eshik = 1 ruchka",
            is_auto=True
        )

        Accessory.objects.create(
            project=project,
            name="Ushka (osish)",
            unit="dona",
            qty=ushka_qty,
            per_pack=1,
            packs=0,
            price=3000,
            note="2-3 etaj: har modulga 2 dona",
            is_auto=True
        )

        # oyoqni pochka qilib chiqaramiz (20 dona)
        Accessory.objects.create(
            project=project,
            name="Oyoq",
            unit="pochka",
            qty=foot_packs,        # ✅ pochka soni
            per_pack=20,
            packs=foot_packs,
            price=25000,
            note=f"Pastki: har modulga 4 dona. Jami oyoq={foot_qty} dona. 1 pochka=20 dona",
            is_auto=True
        )

        Accessory.objects.create(
            project=project,
            name="Saleska (tortma)",
            unit="set",
            qty=slide_sets,        # ✅ set soni
            per_pack=1,
            packs=0,
            price=35000,
            note="Har tortmaga 1 set",
            is_auto=True
        )
        # --- EDGE FASAD ---
        Accessory.objects.create(
            project=project,
            name="Kromka FASAD",
            unit="metr",
            qty=edge_fasad_m,
            per_pack=1,
            packs=0,
            price=5000,
            note="Fasad kromka (auto)",
            is_auto=True
        )

        # --- EDGE MDF ---
        Accessory.objects.create(
            project=project,
            name="Kromka MDF",
            unit="metr",
            qty=edge_mdf_m,
            per_pack=1,
            packs=0,
            price=4200,
            note="MDF kromka (auto)",
            is_auto=True
        )
        Accessory.objects.create(
            project=project, name="Kromka MDF", unit="metr",
            qty=mdf_edge_m, per_pack=1, packs=0, price=4200,
            note="MDF kromka (metr bo‘yicha)", is_auto=True
        )

        Accessory.objects.create(
            project=project, name="Kromka FASAD", unit="metr",
            qty=fasad_edge_m, per_pack=1, packs=0, price=5000,
            note="Fasad kromka (metr bo‘yicha)", is_auto=True
        )

        # keyin qo‘shamiz:
        Accessory.objects.create(project=project, name="Plintus", unit="metr",
                                qty=0, per_pack=1, packs=0, price=0, note="keyin", is_auto=True)
        Accessory.objects.create(project=project, name="Bortik", unit="metr",
                                qty=0, per_pack=1, packs=0, price=0, note="keyin", is_auto=True)
        Accessory.objects.create(project=project, name="Yevro shurup", unit="dona",
                                qty=0, per_pack=1, packs=0, price=0, note="keyin", is_auto=True)

        return Response({"ok": True, "count": Accessory.objects.filter(project=project).count()})
    
    

class SectionViewSet(viewsets.ModelViewSet):
    serializer_class = SectionSerializer
    filter_backends = [OrderingFilter]
    ordering_fields = ["order", "id", "created_at"]
    ordering = ["order", "id"]

    def get_queryset(self):
        qs = Section.objects.all()
        project_id = self.request.query_params.get("project")
        if project_id:
            qs = qs.filter(project_id=project_id)
        return qs
    @action(detail=True, methods=["get"])
    def sheets_view(self, request, pk=None):
        project = self.get_object()

        sheets = (
            Sheet.objects
            .filter(project=project)
            .prefetch_related("items", "items__detail")
            .order_by("material", "index", "id")
        )

        data = []
        for sh in sheets:
            data.append({
                "id": sh.id,
                "material": sh.material,
                "index": sh.index,
                "sheet_w_mm": sh.sheet_w_mm,
                "sheet_h_mm": sh.sheet_h_mm,
                "items": [
                    {
                        "id": it.id,
                        "x_mm": it.x_mm,
                        "y_mm": it.y_mm,
                        "w_mm": it.w_mm,
                        "h_mm": it.h_mm,
                        "rotated": it.rotated,
                        "detail": {
                            "id": it.detail.id,
                            "name": it.detail.name,
                            "material": it.detail.material,
                            "note": it.detail.note,
                            "edge_w_sides": getattr(it.detail, "edge_w_sides", 0),
                            "edge_h_sides": getattr(it.detail, "edge_h_sides", 0),

                        }
                    }
                    for it in sh.items.all()
                ]
            })

        return Response({"ok": True, "sheets": data})


class ModuleViewSet(viewsets.ModelViewSet):
    serializer_class = ModuleSerializer
    filter_backends = [OrderingFilter]
    ordering_fields = ["order", "id", "created_at"]
    ordering = ["order", "id"]

    def get_queryset(self):
        qs = Module.objects.all()
        project_id = self.request.query_params.get("project")
        section_id = self.request.query_params.get("section")

        if project_id:
            qs = qs.filter(project_id=project_id)
        if section_id:
            qs = qs.filter(section_id=section_id)

        return qs


class MaterialSheetSettingViewSet(viewsets.ModelViewSet):
    queryset = MaterialSheetSetting.objects.all().order_by("material")
    serializer_class = MaterialSheetSettingSerializer


class DetailViewSet(viewsets.ModelViewSet):
    queryset = Detail.objects.all().order_by("-id")
    serializer_class = DetailSerializer

    def get_queryset(self):
        qs = super().get_queryset()
        project_id = self.request.query_params.get("project")
        section_id = self.request.query_params.get("section")
        module_id = self.request.query_params.get("module")

        if project_id:
            qs = qs.filter(project_id=project_id)
        if section_id:
            qs = qs.filter(section_id=section_id)
        if module_id:
            qs = qs.filter(module_id=module_id)
        return qs

from .models import Sheet, SheetItem

def _get_sheet_setting(material: str):
    # Agar setting topilmasa defaultlar:
    defaults = {
        "MDF16": (2750, 1830),
        "HDF3": (2750, 1830),
        "FASAD": (1220, 2440),  
    }
    try:
        s = MaterialSheetSetting.objects.get(material=material)
        return s.sheet_w_mm, s.sheet_h_mm
    except MaterialSheetSetting.DoesNotExist:
        return defaults.get(material, (2750, 1830))


def _prune_free_rects(free_rects):
    # Ichiga kirib ketgan free rectlarni olib tashlaymiz
    pruned = []
    for i, a in enumerate(free_rects):
        ax, ay, aw, ah = a
        contained = False
        for j, b in enumerate(free_rects):
            if i == j:
                continue
            bx, by, bw, bh = b
            if ax >= bx and ay >= by and ax + aw <= bx + bw and ay + ah <= by + bh:
                contained = True
                break
        if not contained:
            pruned.append(a)
    return pruned


def _place_in_sheet(parts, sheet_w, sheet_h, allow_rotate=True):
    """
    parts: [{"detail_id":.., "w":.., "h":..}, ...]
    return: (placements, remaining)
    placements: [{"detail_id":.., "x":.., "y":.., "w":.., "h":.., "rotated":..}, ...]
    x,y - usable area ichida (margin qo‘shilmagan)
    """
    usable_w = sheet_w - 2 * SHEET_MARGIN_MM
    usable_h = sheet_h - 2 * SHEET_MARGIN_MM

    x = 0
    y = 0
    row_h = 0

    placements = []
    remaining = []

    for p in parts:
        w = int(p["w"])
        h = int(p["h"])

        # 1) mos orientatsiyani tanlaymiz
        cand = [(w, h, False)]
        if allow_rotate and w != h:
            cand.append((h, w, True))

        placed = False
        for ww, hh, rot in cand:
            # rowga sig‘masa -> yangi row
            if x > 0 and x + ww > usable_w:
                x = 0
                y += row_h + SAW_KERF_MM
                row_h = 0

            # endi sheetga sig‘adimi?
            if x + ww <= usable_w and y + hh <= usable_h:
                placements.append({
                    "detail_id": p["detail_id"],
                    "x": x,
                    "y": y,
                    "w": ww,
                    "h": hh,
                    "rotated": rot,
                })
                x += ww + SAW_KERF_MM
                row_h = max(row_h, hh)
                placed = True
                break

        if not placed:
            remaining.append(p)

    return placements, remaining


def _rect_intersect(a, b):
    ax, ay, aw, ah = a
    bx, by, bw, bh = b
    return not (ax + aw <= bx or bx + bw <= ax or ay + ah <= by or by + bh <= ay)

def _rect_contains(a, b):
    ax, ay, aw, ah = a
    bx, by, bw, bh = b
    return bx >= ax and by >= ay and bx + bw <= ax + aw and by + bh <= ay + ah

def _split_free_rect(free_rect, used_rect):
    # free_rect: (fx,fy,fw,fh)
    # used_rect: (ux,uy,uw,uh)
    fx, fy, fw, fh = free_rect
    ux, uy, uw, uh = used_rect

    out = []

    # No intersection -> keep original
    if not _rect_intersect(free_rect, used_rect):
        return [free_rect]

    # Split into up to 4 rectangles around used_rect
    # Top
    if uy > fy:
        out.append((fx, fy, fw, uy - fy))
    # Bottom
    if uy + uh < fy + fh:
        out.append((fx, uy + uh, fw, (fy + fh) - (uy + uh)))
    # Left
    if ux > fx:
        out.append((fx, fy, ux - fx, fh))
    # Right
    if ux + uw < fx + fw:
        out.append((ux + uw, fy, (fx + fw) - (ux + uw), fh))

    # Remove invalid
    out = [r for r in out if r[2] > 0 and r[3] > 0]
    return out

def _prune_free_rects(free_rects):
    # ichiga kirib ketgan rectlarni olib tashlaymiz
    pruned = []
    for i, a in enumerate(free_rects):
        contained = False
        for j, b in enumerate(free_rects):
            if i == j:
                continue
            if _rect_contains(b, a):
                contained = True
                break
        if not contained:
            pruned.append(a)
    return pruned

def _maxrects_place(parts, sheet_w, sheet_h, allow_rotate=True, prefer="auto"):
    """
    parts: [{"detail_id":.., "w":.., "h":..}, ...]
    return: (placements, remaining, free_rects)
    placements: [{"detail_id", "x","y","w","h","rotated"}]
    free_rects: [(x,y,w,h)] usable area ichida
    prefer:
      - "auto"       : Best Area Fit
      - "uzunasiga"  : yondashuv: birinchi navbatda W katta bo'lsa shuni quvlaydi
      - "yonmacha"   : birinchi navbatda H katta bo'lsa shuni quvlaydi
    """
    usable_w = sheet_w - 2 * SHEET_MARGIN_MM
    usable_h = sheet_h - 2 * SHEET_MARGIN_MM

    free_rects = [(0, 0, usable_w, usable_h)]
    placements = []
    remaining = []

    # katta detallarni avval joylash – yaxshi
    parts_sorted = sorted(parts, key=lambda p: (p["w"] * p["h"], max(p["w"], p["h"])), reverse=True)

    def score_fit(fr, ww, hh):
        # Best Area Fit + tie-breaker
        fx, fy, fw, fh = fr
        if ww > fw or hh > fh:
            return None
        leftover_area = (fw * fh) - (ww * hh)
        short_side = min(fw - ww, fh - hh)
        long_side = max(fw - ww, fh - hh)

        # Rejimga qarab score ni buramiz
        if prefer == "uzunasiga":
            # x bo'yicha "uzun" joylashga moyil
            return (leftover_area, short_side, long_side, -(ww))
        if prefer == "yonmacha":
            return (leftover_area, short_side, long_side, -(hh))

        return (leftover_area, short_side, long_side)

    for p in parts_sorted:
        w0 = int(p["w"])
        h0 = int(p["h"])

        candidates = [(w0, h0, False)]
        if allow_rotate and w0 != h0:
            candidates.append((h0, w0, True))

        best = None  # (score, fr_index, x,y,ww,hh,rot)
        for fi, fr in enumerate(free_rects):
            fx, fy, fw, fh = fr

            for ww, hh, rot in candidates:
                sc = score_fit(fr, ww, hh)
                if sc is None:
                    continue
                # joy: free rectning chap-tepasidan qo'yamiz
                cand = (sc, fi, fx, fy, ww, hh, rot)
                if best is None or cand[0] < best[0]:
                    best = cand

        if best is None:
            remaining.append(p)
            continue

        _, fi, x, y, ww, hh, rot = best

        # SAW_KERF ni "bo'sh joy"ni yeyayotgan qilib hisoblaymiz
        used = (x, y, ww + SAW_KERF_MM, hh + SAW_KERF_MM)

        placements.append({
            "detail_id": p["detail_id"],
            "x": x,
            "y": y,
            "w": ww,
            "h": hh,
            "rotated": rot,
        })
        # split all free rects by used rect
        new_free = []
        for fr in free_rects:
            new_free.extend(_split_free_rect(fr, used))
        free_rects = _prune_free_rects(new_free)

    return placements, remaining, free_rects


from .models import Accessory
from .serializers import AccessorySerializer

class AccessoryViewSet(viewsets.ModelViewSet):
    queryset = Accessory.objects.all().order_by("-id")
    serializer_class = AccessorySerializer

    def get_queryset(self):
        qs = super().get_queryset()
        project_id = self.request.query_params.get("project")
        if project_id:
            qs = qs.filter(project_id=project_id)
        return qs

