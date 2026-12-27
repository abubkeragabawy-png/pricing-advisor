"""
محرك المحفظة: عدة منتجات، تكلفة واصلة بحسب بلد المنشأ، وخطة شراء مثلى بالبرمجة الخطية.

لا يستخدم أي ذكاء اصطناعي. كل رقم يمكن التحقق منه يدوياً، والتوصيات نصوص بقواعد ثابتة من أرقام المحرك.

الفكرة:
  التكلفة الواصلة للوحدة = سعر الشراء + الشحن + الجمارك (نسبة من الشراء + الشحن) + مصاريف أخرى (تخليص/ترحيل)
  ربح الوحدة = إيراد الوحدة الصافي − التكلفة الواصلة − الإعلان − العمولة − مخصص المرتجعات
  خطة الشراء: نختار كمية كل منتج لتعظيم الربح الكلي بشرط ألا نتجاوز الميزانية ولا سعة المخزن،
  ولا نشتري أكثر مما سيطلبه السوق خلال الفترة.
"""
from __future__ import annotations

import math
import re

import pricing_engine as P
from advisor import fmt, nice_price, to_number

# اسم الحقل: (التسمية العربية، مرادفات للتعرف على أعمدة الملف)
FIELDS = {
    "name": ("المنتج", ["المنتج", "الاسم", "اسم المنتج", "product", "name", "item", "sku"]),
    "origin": ("بلد المنشأ", ["بلد المنشأ", "المنشأ", "البلد", "المصدر", "origin", "country", "supplier country"]),
    "selling_price": ("سعر البيع", ["سعر البيع", "السعر", "سعر", "price", "selling price", "sale price"]),
    "unit_cost": ("سعر الشراء", ["سعر الشراء", "التكلفة", "تكلفة", "تكلفة الشراء", "cost", "unit cost", "purchase price"]),
    "shipping_per_unit": ("الشحن للوحدة", ["الشحن للوحدة", "الشحن", "شحن", "shipping", "freight"]),
    "customs_pct": ("الجمارك %", ["الجمارك %", "الجمارك", "جمارك", "نسبة الجمارك", "customs", "duty", "customs pct"]),
    "other_per_unit": ("مصاريف أخرى للوحدة", ["مصاريف أخرى للوحدة", "مصاريف اخرى", "تخليص", "الترحيل", "ترحيل", "other", "clearance", "handling"]),
    "monthly_units": ("المبيعات الشهرية", ["المبيعات الشهرية", "المبيعات", "الكمية الشهرية", "مبيعات", "units", "monthly units", "sales"]),
    "stock_units": ("المخزون الحالي", ["المخزون الحالي", "المخزون", "مخزون", "stock", "inventory", "on hand"]),
    "waiting_orders": ("طلبات معلّقة", ["طلبات معلقة", "طلبات معلّقة", "طلبات غير ملباة", "backorder", "waiting orders", "pending orders"]),
    "drop_pct": ("نقص المبيعات لو رفعت السعر 10%", ["نقص المبيعات لو رفعت السعر 10%", "حساسية السعر", "حساسية", "drop", "price sensitivity"]),
    "shipment": ("الشحنة", ["الشحنة", "رقم الشحنة", "اسم الشحنة", "shipment", "shipment id", "container"]),
    "ship_qty": ("كمية الشحنة", ["كمية الشحنة", "الكمية المستوردة", "كمية الاستيراد", "ship qty", "shipment qty", "qty"]),
    "weight": ("الوزن للوحدة (كجم)", ["الوزن للوحدة (كجم)", "الوزن", "وزن الوحدة", "weight", "kg"]),
    "volume": ("الحجم للوحدة (م³)", ["الحجم للوحدة (م³)", "الحجم", "حجم الوحدة", "volume", "cbm", "m3"]),
}
TEXT_FIELDS = ("name", "origin", "shipment")

# طرق توزيع تكاليف الشحنة
METHODS = {"value": "بالقيمة", "weight": "بالوزن", "volume": "بالحجم", "units": "بالعدد"}
_METHOD_SYN = {"value": "value", "weight": "weight", "volume": "volume", "units": "units", "unit": "units", "count": "units",
               "قيمه": "value", "بالقيمه": "value", "وزن": "weight", "بالوزن": "weight", "حجم": "volume", "بالحجم": "volume",
               "عدد": "units", "بالعدد": "units", "كميه": "units"}

# أعمدة جدول الشحنات
SHIP_FIELDS = {
    "name": ("الشحنة", ["الشحنة", "اسم الشحنة", "رقم الشحنة", "shipment", "name"]),
    "origin": ("بلد المنشأ", ["بلد المنشأ", "المنشأ", "البلد", "origin", "country"]),
    "freight_total": ("إجمالي الشحن", ["إجمالي الشحن", "اجمالي الشحن", "الشحن", "تكلفة الشحن", "freight", "freight total", "shipping"]),
    "other_total": ("تخليص وترحيل (إجمالي)", ["تخليص وترحيل (إجمالي)", "التخليص", "تخليص", "ترحيل", "مصاريف اخرى", "other", "clearance", "handling"]),
    "method": ("طريقة التوزيع", ["طريقة التوزيع", "التوزيع", "طريقة", "method", "allocation"]),
}
REQUIRED = ["name", "selling_price", "unit_cost", "monthly_units"]
NUMERIC = [k for k in FIELDS if k not in TEXT_FIELDS]
LOCAL_WORDS = {"", "محلي", "محلى", "السعودية", "المملكة", "local", "ksa", "saudi", "saudi arabia"}

DEFAULT_DROP = 15.0


def _norm(s):
    s = str(s).strip().lower()
    s = re.sub(r"[\u064b-\u0652\u0640]", "", s)  # تشكيل وتطويل
    s = s.replace("أ", "ا").replace("إ", "ا").replace("آ", "ا").replace("ى", "ي").replace("ة", "ه")
    return re.sub(r"\s+", " ", s)


_SYN = {}
for _k, (_label, _syns) in FIELDS.items():
    for _s in [_label] + _syns:
        _SYN[_norm(_s)] = _k


def map_columns(columns):
    """يعيد (خريطة {اسم العمود في الملف: الحقل}, أعمدة لم نتعرف عليها)."""
    mapping, unknown, used = {}, [], set()
    for c in columns:
        k = _SYN.get(_norm(c))
        if k and k not in used:
            mapping[c] = k
            used.add(k)
        else:
            unknown.append(c)
    return mapping, unknown


def rows_from_dataframe(df):
    """
    يحوّل جدولاً (من ملف أو من المحرر) إلى قائمة منتجات نظيفة.
    يعيد (products, problems) حيث problems رسائل للمستخدم.
    """
    mapping, unknown = map_columns(list(df.columns))
    problems = []
    missing_cols = [FIELDS[k][0] for k in REQUIRED if k not in mapping.values()]
    if missing_cols:
        problems.append("أعمدة أساسية غير موجودة: " + "، ".join(missing_cols))
        return [], problems
    if unknown:
        problems.append("أعمدة لم أستخدمها: " + "، ".join(str(u) for u in unknown))
    products = []
    for i, (_, row) in enumerate(df.iterrows(), start=1):
        p = {}
        for col, k in mapping.items():
            v = row[col]
            if k in TEXT_FIELDS:
                p[k] = "" if v is None or (isinstance(v, float) and math.isnan(v)) else str(v).strip()
            else:
                p[k] = to_number(v)
        if not p.get("name") and all(p.get(k) is None for k in NUMERIC):
            continue  # صف فارغ
        bad = [FIELDS[k][0] for k in REQUIRED if k != "name" and p.get(k) is None]
        if not p.get("name"):
            p["name"] = f"منتج {i}"
        if bad:
            problems.append(f"«{p['name']}»: ينقصه {('، '.join(bad))}، فتجاهلته.")
            continue
        if p["selling_price"] <= 0 or p["unit_cost"] < 0 or p["monthly_units"] < 0:
            problems.append(f"«{p['name']}»: أرقامه غير منطقية (سعر أو كمية سالبة أو صفرية)، فتجاهلته.")
            continue
        p.setdefault("origin", "")
        p.setdefault("shipment", "")
        products.append(p)
    if not products and not problems:
        problems.append("لم أجد منتجات في الجدول.")
    return products, problems


_SHIP_SYN = {}
for _k, (_label, _syns) in SHIP_FIELDS.items():
    for _s in [_label] + _syns:
        _SHIP_SYN[_norm(_s)] = _k


def shipments_from_dataframe(df):
    """جدول الشحنات: كل صف شحنة فيها إجمالي الشحن وطريقة التوزيع."""
    mapping, used = {}, set()
    for c in df.columns:
        k = _SHIP_SYN.get(_norm(c))
        if k and k not in used:
            mapping[c] = k
            used.add(k)
    problems, out = [], []
    if "name" not in used or "freight_total" not in used:
        if len(df.columns) and len(df.dropna(how="all")):
            problems.append("جدول الشحنات يحتاج عمودي «الشحنة» و«إجمالي الشحن».")
        return [], problems
    for _, row in df.iterrows():
        d = {}
        for col, k in mapping.items():
            v = row[col]
            if k in ("name", "origin"):
                d[k] = "" if v is None or (isinstance(v, float) and math.isnan(v)) else str(v).strip()
            elif k == "method":
                raw = "" if v is None or (isinstance(v, float) and math.isnan(v)) else _norm(v)
                d[k] = _METHOD_SYN.get(raw, "value")
            else:
                d[k] = to_number(v)
        if not d.get("name"):
            continue
        if d.get("freight_total") is None and d.get("other_total") is None:
            problems.append(f"الشحنة «{d['name']}»: لا يوجد إجمالي شحن، فتجاهلتها.")
            continue
        d.setdefault("method", "value")
        out.append(d)
    return out, problems


def allocate_shipments(products, shipments):
    """
    يوزّع إجمالي الشحن والتخليص في كل شحنة على منتجاتها، ويضع الشحن للوحدة في المنتج.
    يعدّل المنتجات في مكانها (مرّر نسخاً). يعيد (تفاصيل الشحنات، تحذيرات).
    """
    warnings, info = [], []
    by_name = {_norm(s["name"]): s for s in shipments}
    groups = {}
    for p in products:
        sn = (p.get("shipment") or "").strip()
        if not sn:
            continue
        sh = by_name.get(_norm(sn))
        if sh is None:
            warnings.append(f"«{p['name']}»: الشحنة «{sn}» غير موجودة في جدول الشحنات، فلم تُوزَّع عليه تكاليفها.")
            continue
        if not p.get("ship_qty") or p["ship_qty"] <= 0:
            warnings.append(f"«{p['name']}»: لم تُدخل كمية الشحنة، فلم تُوزَّع عليه تكاليف الشحنة.")
            continue
        groups.setdefault(_norm(sn), []).append(p)

    def basis(p, m):
        q = p["ship_qty"]
        if m == "value":
            return q * p["unit_cost"]
        if m == "weight":
            return q * (p.get("weight") or 0.0)
        if m == "volume":
            return q * (p.get("volume") or 0.0)
        return float(q)

    for key, ps in groups.items():
        sh = by_name[key]
        method = sh.get("method") or "value"
        used = method
        if method in ("weight", "volume") and any(not p.get(method) for p in ps):
            warnings.append(f"الشحنة «{sh['name']}»: اخترت التوزيع {METHODS[method]} لكن بعض منتجاتها بلا {'وزن' if method == 'weight' else 'حجم'}، فوزّعتها بالقيمة.")
            used = "value"
        bases = [basis(p, used) for p in ps]
        if sum(bases) <= 0:
            used = "units"
            bases = [basis(p, "units") for p in ps]
        tot = sum(bases)
        freight = sh.get("freight_total") or 0.0
        other = sh.get("other_total") or 0.0
        rows = []
        for p, b in zip(ps, bases):
            share = b / tot
            q = p["ship_qty"]
            if p.get("shipping_per_unit"):
                warnings.append(f"«{p['name']}»: كتبت له شحناً للوحدة وله شحنة أيضاً. اعتمدنا توزيع الشحنة وتجاهلنا الرقم اليدوي.")
            ship_u = share * freight / q
            other_u = share * other / q
            p["shipping_per_unit"] = ship_u
            p["other_per_unit"] = (p.get("other_per_unit") or 0.0) + other_u
            if not p.get("origin") and sh.get("origin"):
                p["origin"] = sh["origin"]
            rows.append({"name": p["name"], "qty": q, "share_pct": share * 100.0, "ship_per_unit": ship_u, "other_per_unit": other_u})
        info.append({
            "name": sh["name"], "origin": sh.get("origin") or "", "method": used, "method_label": METHODS[used],
            "freight": freight, "other": other, "units": sum(p["ship_qty"] for p in ps), "rows": rows,
        })
    return info, warnings


def is_local(origin):
    return _norm(origin or "") in {_norm(w) for w in LOCAL_WORDS}


def landed_cost(p):
    """التكلفة الواصلة للوحدة، مع تفصيلها."""
    cost = p["unit_cost"]
    ship = p.get("shipping_per_unit") or 0.0
    customs = (p.get("customs_pct") or 0.0) / 100.0 * (cost + ship)
    other = p.get("other_per_unit") or 0.0
    return {
        "purchase": cost,
        "shipping": ship,
        "customs": customs,
        "other": other,
        "total": cost + ship + customs + other,
    }


def product_items(p, store, landed):
    items = [{"name": "التكلفة الواصلة", "kind": P.FIXED, "value": landed}]
    if store.get("ad_cost_per_order"):
        items.append({"name": "الإعلان لكل طلب", "kind": P.FIXED, "value": float(store["ad_cost_per_order"])})
    if store.get("commission_pct"):
        items.append({"name": "عمولة المنصة والدفع", "kind": P.PCT, "value": float(store["commission_pct"])})
    if store.get("returns_pct"):
        items.append({"name": "مخصص المرتجعات", "kind": P.PCT, "value": float(store["returns_pct"])})
    return items


# ----------------------------------------------------------------------
# خطة الشراء بالبرمجة الخطية
# ----------------------------------------------------------------------
def plan_purchases(ub, landed, unit_profit, budget=None, space=None):
    """
    تعظيم Σ ربح_i × س_i
    بشرط: Σ تكلفة_i × س_i ≤ الميزانية ، Σ س_i ≤ المساحة ، 0 ≤ س_i ≤ ub_i
    يعيد الكميات (صحيحة) وأسعار الظل (قيمة ريال إضافي في الميزانية / وحدة مساحة إضافية).
    """
    n = len(ub)
    ub = [max(0.0, float(u)) for u in ub]
    # المنتجات غير المربحة لا تُشترى أبداً
    cap = [ub[i] if unit_profit[i] > 1e-9 else 0.0 for i in range(n)]
    res = {"x": [0] * n, "shadow_budget": 0.0, "shadow_space": 0.0, "budget_binding": False, "space_binding": False}
    if n == 0:
        return res
    A, b, names = [], [], []
    if budget is not None:
        A.append([landed[i] for i in range(n)])
        b.append(float(budget))
        names.append("budget")
    if space is not None:
        A.append([1.0] * n)
        b.append(max(0.0, float(space)))
        names.append("space")
    if not A:
        res["x"] = [int(math.floor(c + 1e-9)) for c in cap]
        return res
    from scipy.optimize import linprog

    r = linprog(
        c=[-unit_profit[i] for i in range(n)],
        A_ub=A,
        b_ub=b,
        bounds=[(0.0, cap[i]) for i in range(n)],
        method="highs",
    )
    if not r.success:
        raise RuntimeError("تعذر حل خطة الشراء: " + str(r.message))
    x = [max(0.0, v) for v in r.x]
    marg = list(getattr(r.ineqlin, "marginals", []))
    for name, m in zip(names, marg):
        if name == "budget":
            res["shadow_budget"] = max(0.0, -float(m))
        else:
            res["shadow_space"] = max(0.0, -float(m))
    # الكميات النهائية أعداد صحيحة: حل صحيح مضبوط (MILP). وإن تعذر نرجع للتقريب لأسفل.
    xi = [int(math.floor(v + 1e-9)) for v in x]
    try:
        from scipy.optimize import Bounds, LinearConstraint, milp

        mr = milp(
            c=[-unit_profit[i] for i in range(n)],
            constraints=LinearConstraint(A, -float("inf"), b),
            integrality=[1] * n,
            bounds=Bounds([0.0] * n, [float(math.floor(cap[i] + 1e-9)) for i in range(n)]),
        )
        if mr.success and mr.x is not None:
            xi = [int(round(v)) for v in mr.x]
    except Exception:  # noqa: BLE001
        pass
    res["x"] = xi
    res["budget_binding"] = budget is not None and res["shadow_budget"] > 1e-9
    res["space_binding"] = space is not None and res["shadow_space"] > 1e-9
    return res


# ----------------------------------------------------------------------
# التحليل الكامل
# ----------------------------------------------------------------------
def _median(v):
    s = sorted(v)
    n = len(s)
    if n == 0:
        return 0.0
    return s[n // 2] if n % 2 else (s[n // 2 - 1] + s[n // 2]) / 2.0


def analyze_portfolio(products, store, shipments=None):
    if not products:
        raise ValueError("لا توجد منتجات.")
    products = [dict(p) for p in products]
    ship_info, ship_warn = allocate_shipments(products, shipments or [])
    vat_mode = store.get("vat_mode") or P.VAT_INCLUSIVE
    horizon = float(store.get("horizon_months") or 2.0)
    growth = float(store.get("growth_pct") or 0.0) / 100.0
    reorder_days = float(store.get("reorder_days") or 30.0)
    stale_days = float(store.get("stale_days") or 120.0)
    budget = store.get("budget")
    space = store.get("storage_capacity")
    monthly_fixed = float(store.get("monthly_fixed") or 0.0)
    warnings = list(ship_warn)

    rows = []
    for p in products:
        L = landed_cost(p)
        items = product_items(p, store, L["total"])
        price, units = p["selling_price"], p["monthly_units"]
        eco = P.unit_economics(price, items, vat_mode)
        floor = P.break_even_price(items, vat_mode)
        stock = p.get("stock_units") or 0.0
        waiting = p.get("waiting_orders") or 0.0
        monthly_profit = eco["profit"] * units
        invested = units * L["total"]
        roi = (eco["profit"] / L["total"]) if L["total"] > 0 else None
        cover = (stock / (units / 30.0)) if units > 0 else None
        drop_assumed = p.get("drop_pct") is None
        drop = DEFAULT_DROP if drop_assumed else p["drop_pct"]
        row = {
            "name": p["name"], "origin": p.get("origin") or "", "price": price, "units": units,
            "stock": stock, "waiting": waiting,
            "landed": L, "overhead_pct": ((L["total"] - L["purchase"]) / L["purchase"] * 100.0) if L["purchase"] > 0 else None,
            "unit_profit": eco["profit"], "margin_pct": (eco["margin"] * 100.0) if eco["margin"] is not None else None,
            "floor": floor, "monthly_profit": monthly_profit, "roi": roi,
            "stock_value": stock * L["total"], "cover_days": cover,
            "drop_pct": drop, "drop_assumed": drop_assumed, "invested_monthly": invested,
        }
        # مراجعة السعر
        row["price_action"] = "keep"
        row["test_price"] = price
        row["price_gain"] = 0.0
        if floor is not None and units > 0:
            el = P.elasticity_from_drop(drop)
            cmp_ = P.compare_scenarios(P.price_grid(price, units, el), items, vat_mode)
            best = cmp_["rows"][cmp_["best_index"]]
            cap = 0.10 * price
            step = max(-cap, min(cap, best["price"] - price))
            cand = max(nice_price(price + step), float(math.ceil(floor)))
            if abs(cand - price) > 1e-9:
                e_new = P.unit_economics(cand, items, vat_mode)
                total_new = e_new["profit"] * P.demand_at(cand, price, units, el)
                gain = total_new - monthly_profit
                if gain >= max(50.0, 0.03 * abs(monthly_profit)):
                    row.update(price_action="raise" if cand > price else "lower", test_price=cand, price_gain=gain)
        elif floor is None:
            row["price_action"] = "impossible"
        # تحذيرات نقص بيانات الاستيراد
        if not is_local(p.get("origin")):
            lack = [FIELDS[k][0] for k in ("shipping_per_unit", "customs_pct") if p.get(k) is None]
            if lack:
                warnings.append(f"«{p['name']}» (من {p['origin']}): لم تُدخل {('، '.join(lack))}، فاحتُسبت صفراً وربحه الحقيقي أقل غالباً.")
        rows.append(row)

    n = len(rows)
    # تصنيف
    profitable = [r for r in rows if r["unit_profit"] > 1e-9 and r["units"] > 0]
    med_roi = _median([r["roi"] for r in profitable if r["roi"] is not None])
    med_mp = _median([r["monthly_profit"] for r in profitable])
    for r in rows:
        if r["unit_profit"] <= 1e-9:
            r["klass"] = "loss"
        elif r["units"] <= 0:
            r["klass"] = "nosales"
        elif len(profitable) < 3:
            r["klass"] = "ok"
        else:
            hi_roi = (r["roi"] or 0) >= med_roi
            hi_mp = r["monthly_profit"] >= med_mp
            r["klass"] = "star" if (hi_roi and hi_mp) else "cow" if hi_mp else "promising" if hi_roi else "weak"
        r["stale"] = r["stock"] > 0 and (r["units"] <= 0 or (r["cover_days"] or 0) > stale_days)
        r["low_stock"] = r["units"] > 0 and r["unit_profit"] > 0 and (r["cover_days"] or 0) < reorder_days

    # خطة الشراء
    landed = [r["landed"]["total"] for r in rows]
    uprof = [r["unit_profit"] for r in rows]
    ub = [max(0.0, r["units"] * horizon * (1 + growth) + r["waiting"] - r["stock"]) for r in rows]
    free_space = None
    if space is not None:
        free_space = max(0.0, float(space) - sum(r["stock"] for r in rows))
    plan = plan_purchases(ub, landed, uprof, budget, free_space)
    for r, x, u in zip(rows, plan["x"], ub):
        r["need"] = u
        r["buy"] = x
        r["buy_cost"] = x * r["landed"]["total"]
        r["buy_profit"] = x * r["unit_profit"]
    plan_cost = sum(r["buy_cost"] for r in rows)
    plan_profit = sum(r["buy_profit"] for r in rows)
    full_need_cost = sum(landed[i] * ub[i] for i in range(n))
    full_need_units = sum(ub)

    # المقارنة بالشراء المتناسب (بلا تحسين)
    scale = 1.0
    if budget is not None and full_need_cost > 0:
        scale = min(scale, float(budget) / full_need_cost)
    if free_space is not None and full_need_units > 0:
        scale = min(scale, free_space / full_need_units)
    naive_profit = sum(uprof[i] * ub[i] * scale for i in range(n))
    constrained = (budget is not None and budget < full_need_cost - 1e-9) or (
        free_space is not None and free_space < full_need_units - 1e-9
    )

    # حساسية الميزانية
    budget_sens = []
    if budget is not None:
        for f in (0.5, 0.8, 1.0, 1.2, 1.5):
            pr = plan_purchases(ub, landed, uprof, float(budget) * f, free_space)
            budget_sens.append(
                {"factor": f, "budget": float(budget) * f, "profit": sum(uprof[i] * pr["x"][i] for i in range(n))}
            )

    # حسب بلد المنشأ
    origins = {}
    for r in rows:
        key = r["origin"] or "محلي"
        o = origins.setdefault(key, {"origin": key, "n": 0, "purchase": 0.0, "landed": 0.0, "profit": 0.0, "invested": 0.0})
        o["n"] += 1
        o["purchase"] += r["units"] * r["landed"]["purchase"]
        o["landed"] += r["units"] * r["landed"]["total"]
        o["profit"] += r["monthly_profit"]
        o["invested"] += r["invested_monthly"]
    origin_rows = []
    for o in origins.values():
        o["overhead_pct"] = ((o["landed"] - o["purchase"]) / o["purchase"] * 100.0) if o["purchase"] > 0 else None
        o["roi"] = (o["profit"] / o["invested"]) if o["invested"] > 0 else None
        origin_rows.append(o)
    origin_rows.sort(key=lambda o: -(o["roi"] or -9))

    total_profit = sum(r["monthly_profit"] for r in rows)
    out = {
        "rows": rows, "n": n, "warnings": warnings, "vat_mode": vat_mode,
        "total_monthly_profit": total_profit, "after_overhead": total_profit - monthly_fixed, "monthly_fixed": monthly_fixed,
        "inventory_value": sum(r["stock_value"] for r in rows),
        "stale_value": sum(r["stock_value"] for r in rows if r["stale"]),
        "plan": {
            "cost": plan_cost, "profit": plan_profit, "naive_profit": naive_profit, "constrained": constrained,
            "budget": budget, "free_space": free_space, "shadow_budget": plan["shadow_budget"],
            "shadow_space": plan["shadow_space"], "budget_binding": plan["budget_binding"],
            "space_binding": plan["space_binding"], "full_need_cost": full_need_cost, "full_need_units": full_need_units,
            "horizon": horizon, "budget_sens": budget_sens,
        },
        "origin_rows": origin_rows,
        "shipments": ship_info,
        "median_roi": med_roi,
    }
    top = max(rows, key=lambda r: r["monthly_profit"])
    out["top_share_pct"] = (top["monthly_profit"] / total_profit * 100.0) if total_profit > 1e-9 and n > 1 else None
    out["top_name"] = top["name"]
    out["recommendations"] = recommendations(out, store)
    return out


# ----------------------------------------------------------------------
# التوصيات (نصوص بقواعد ثابتة، كل رقم فيها من المحرك)
# ----------------------------------------------------------------------
def recommendations(a, store):
    rows, plan = a["rows"], a["plan"]
    recs = []

    for r in rows:
        if r["klass"] == "loss":
            if r["floor"] is None:
                txt = f"«{r['name']}» تخسر {fmt(-r['unit_profit'], 2)} ريال في كل وحدة ولا يوجد سعر يغطي تكاليفه النسبية. أوقف الشراء وراجع المورد."
            else:
                txt = (
                    f"«{r['name']}» تخسر {fmt(-r['unit_profit'], 2)} ريال في كل وحدة عند سعر {fmt(r['price'], 0)}. "
                    f"أقل سعر لا تخسر عنده {fmt(r['floor'], 2)} ريال. ارفع السعر إليه أو أوقف شراءه."
                )
            recs.append({"kind": "loss", "title": "منتج خاسر", "text": txt})

    stars = sorted([r for r in rows if r["klass"] == "star"], key=lambda r: -r["monthly_profit"])
    for r in stars[:2]:
        txt = (
            f"«{r['name']}» من أفضل منتجاتك: يربحك {fmt(r['unit_profit'], 2)} ريال من كل وحدة، "
            f"وكل ريال تضعه فيه يعود بربح {fmt(r['roi'], 2)} ريال (متوسط محفظتك {fmt(a['median_roi'], 2)}). "
            "فكّر في زيادة مخزونه وتسويقه."
        )
        if plan["budget_binding"]:
            txt += f" ميزانية الشراء هي القيد الآن: كل ريال إضافي فيها يضيف نحو {fmt(plan['shadow_budget'], 2)} ريال ربحاً."
        recs.append({"kind": "star", "title": "ضاعف", "text": txt})

    prom = sorted([r for r in rows if r["klass"] == "promising"], key=lambda r: -(r["roi"] or 0))
    for r in prom[:2]:
        recs.append({
            "kind": "promising", "title": "فرصة نمو",
            "text": f"«{r['name']}» عائده على المال جيد ({fmt(r['roi'], 2)} ريال ربح لكل ريال) لكن مبيعاته قليلة ({fmt(r['units'], 0)} شهرياً). جرّب تسويقه أو عرضه أكثر.",
        })

    for r in sorted([r for r in rows if r["stale"]], key=lambda r: -r["stock_value"])[:3]:
        cover = "لا مبيعات له" if r["units"] <= 0 else f"مخزونه يكفي {fmt(r['cover_days'], 0)} يوماً"
        floor_txt = f" لا تنزل بسعره تحت {fmt(r['floor'], 2)} ريال." if r["floor"] is not None else ""
        recs.append({
            "kind": "stale", "title": "مخزون راكد",
            "text": f"«{r['name']}»: {cover}، ومحبوس فيه {fmt(r['stock_value'], 0)} ريال. أوقف شراءه وفكّر في عرض لتصريفه.{floor_txt}",
        })

    for r in sorted([r for r in rows if r["low_stock"]], key=lambda r: -r["monthly_profit"])[:3]:
        recs.append({
            "kind": "low", "title": "قرب النفاد",
            "text": f"«{r['name']}» مربح لكن مخزونه يكفي {fmt(r['cover_days'], 0)} يوم فقط. اطلبه قبل أن ينفد، فكل يوم نفاد يضيّع عليك ربحاً.",
        })

    for r in sorted([r for r in rows if r["price_action"] in ("raise", "lower")], key=lambda r: -r["price_gain"])[:3]:
        verb = "ارفع" if r["price_action"] == "raise" else "اخفض"
        recs.append({
            "kind": "price", "title": "مراجعة السعر",
            "text": (
                f"«{r['name']}»: {verb} السعر من {fmt(r['price'], 0)} إلى {fmt(r['test_price'], 0)} ريال تجربةً لأسبوعين. "
                f"الأثر التقديري {fmt(r['price_gain'], 0)} ريال شهرياً" + (" (بافتراض حساسية 15%)." if r["drop_assumed"] else ".")
            ),
        })

    if a["top_share_pct"] is not None and a["top_share_pct"] >= 50:
        recs.append({
            "kind": "concentration", "title": "تركّز الربح",
            "text": f"{fmt(a['top_share_pct'], 0)}% من ربحك يأتي من «{a['top_name']}» وحده. لو تعثر مورده أو ارتفع سعره تتأثر محفظتك كلها. فكّر في تنويع المصدر أو المنتجات.",
        })

    orows = [o for o in a["origin_rows"] if o["roi"] is not None]
    if len(orows) >= 2:
        best, worst = orows[0], orows[-1]
        if best["roi"] > 0 and worst["roi"] < best["roi"] * 0.8:
            recs.append({
                "kind": "origin", "title": "مقارنة الدول",
                "text": (
                    f"المنتجات من «{best['origin']}» تعطيك {fmt(best['roi'], 2)} ريال ربح لكل ريال مستثمر، "
                    f"بينما «{worst['origin']}» تعطيك {fmt(worst['roi'], 2)}"
                    + (f" وتضيف الشحن والجمارك عليها {fmt(worst['overhead_pct'], 0)}% فوق سعر الشراء." if worst["overhead_pct"] is not None else ".")
                    + " قارن الموردين قبل الطلب القادم."
                ),
            })

    if plan["constrained"] and plan["profit"] > plan["naive_profit"] + 1:
        recs.append({
            "kind": "plan", "title": "خطة الشراء",
            "text": (
                f"ميزانيتك أو مخزنك لا يكفيان لتغطية كل الطلب المتوقع. التوزيع الأمثل يعطي ربحاً متوقعاً {fmt(plan['profit'], 0)} ريال "
                f"مقابل {fmt(plan['naive_profit'], 0)} لو وزّعت الشراء بالتناسب مع المبيعات."
            ),
        })
    return recs


def summary_text(a):
    lines = ["تحليل محفظة المنتجات", f"- عدد المنتجات: {a['n']}",
             f"- ربحك الشهري الحالي: {fmt(a['total_monthly_profit'], 0)} ريال"]
    if a["monthly_fixed"]:
        lines.append(f"- بعد المصاريف الثابتة: {fmt(a['after_overhead'], 0)} ريال")
    lines.append(f"- قيمة المخزون: {fmt(a['inventory_value'], 0)} ريال (راكد منه {fmt(a['stale_value'], 0)})")
    pl = a["plan"]
    lines.append(f"- خطة الشراء: تكلفتها {fmt(pl['cost'], 0)} ريال وربحها المتوقع {fmt(pl['profit'], 0)} ريال")
    lines.append("")
    lines.append("التوصيات:")
    for r in a["recommendations"]:
        lines.append(f"* {r['title']}: {r['text']}")
    lines.append("")
    lines.append("هذه تقديرات مبنية على أرقامك وليست ضماناً.")
    return "\n".join(lines)


def template_dataframe():
    import pandas as pd

    cols = [FIELDS[k][0] for k in FIELDS]
    # الاسم، المنشأ، السعر، الشراء، شحن/وحدة، جمارك%، أخرى، مبيعات، مخزون، معلّقة، حساسية، شحنة، كمية الشحنة، وزن، حجم
    data = [
        ["عطر رجالي", "فرنسا", 100, 40, None, 5, None, 110, 150, 0, 15, "شحنة فرنسا", 300, 0.4, 0.001],
        ["ساعة ذكية", "الصين", 180, 70, None, 5, None, 60, 40, 10, 25, "شحنة الصين", 200, 0.2, 0.0006],
        ["سماعة بلوتوث", "الصين", 90, 30, None, 5, None, 80, 20, 0, 20, "شحنة الصين", 150, 0.15, 0.0005],
        ["حقيبة جلد", "تركيا", 220, 95, None, 12, None, 25, 120, 0, 10, "شحنة تركيا", 100, 1.2, 0.01],
        ["قهوة محمصة", "محلي", 60, 25, 0, 0, 1, 90, 30, 0, 5, None, None, None, None],
    ]
    return pd.DataFrame(data, columns=cols)


def template_shipments_dataframe():
    import pandas as pd

    cols = [SHIP_FIELDS[k][0] for k in SHIP_FIELDS]
    data = [
        ["شحنة فرنسا", "فرنسا", 900, 300, "بالقيمة"],
        ["شحنة الصين", "الصين", 1800, 500, "بالوزن"],
        ["شحنة تركيا", "تركيا", 800, 200, "بالحجم"],
    ]
    return pd.DataFrame(data, columns=cols)
