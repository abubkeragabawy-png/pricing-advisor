"""
منطق المستشار: يجمع بيانات التاجر، ويحللها بمحرك التسعير، ويحمي الشرح من الأرقام المخترعة.

لا ذكاء اصطناعي هنا. الذكاء الاصطناعي يفهم الكلام ويكتب الشرح (في llm.py)،
وكل رقم في التوصية يأتي من هذا الملف ومن pricing_engine.py.
"""
from __future__ import annotations

import math
import re

import pricing_engine as P

# الحقول الرقمية: المفتاح ← (الاسم بالعربية، الوحدة، أدنى قيمة، أقصى قيمة)
NUM_FIELDS = {
    "selling_price": ("سعر البيع الحالي", "ريال", 0.01, None),
    "unit_cost": ("تكلفة المنتج عليك", "ريال", 0.0, None),
    "units_per_month": ("مبيعاتك الشهرية", "وحدة", 0.0, None),
    "shipping_cost": ("الشحن الذي تتحمله لكل طلب", "ريال", 0.0, None),
    "packaging_cost": ("التغليف لكل طلب", "ريال", 0.0, None),
    "ad_cost_per_order": ("الإعلان لكل طلب", "ريال", 0.0, None),
    "platform_commission_pct": ("عمولة المنصة والدفع", "%", 0.0, 100.0),
    "returns_pct": ("المرتجعات", "%", 0.0, 100.0),
    "monthly_fixed_costs": ("مصاريف شهرية ثابتة", "ريال", 0.0, None),
    "drop_pct_if_price_up_10": ("نقص مبيعاتك لو رفعت السعر 10%", "%", 0.0, 95.0),
}
REQUIRED = ["selling_price", "unit_cost", "units_per_month"]
VAT_VALUES = (P.VAT_INCLUSIVE, P.VAT_EXCLUSIVE, P.VAT_NONE)
VAT_LABELS = {
    P.VAT_INCLUSIVE: "سعري شامل الضريبة (15%)",
    P.VAT_EXCLUSIVE: "الضريبة تُضاف فوق سعري",
    P.VAT_NONE: "لا أخضع للضريبة",
}
DEFAULT_DROP = 15.0

_AR_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩٫٬", "0123456789.,")


def to_number(v):
    """يحوّل قيمة إلى رقم (يقبل الأرقام العربية). يعيد None إن لم يكن رقماً."""
    if v is None or isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        return None if (isinstance(v, float) and math.isnan(v)) else float(v)
    if isinstance(v, str):
        s = v.strip().translate(_AR_DIGITS).replace(",", "")
        try:
            return float(s)
        except ValueError:
            return None
    return None


def empty_case():
    c = {k: None for k in NUM_FIELDS}
    c.update({"product_name": None, "vat_mode": None, "competitor_prices": [], "unknown_fields": []})
    return c


def merge_updates(case, updates, unknown=None):
    """يدمج ما فهمه النموذج في الحالة بعد التحقق منه. يعيد (حالة جديدة، قائمة المرفوض)."""
    new = {**case, "competitor_prices": list(case["competitor_prices"]), "unknown_fields": list(case["unknown_fields"])}
    rejected = []
    updates = updates or {}
    for key, (_, _, lo, hi) in NUM_FIELDS.items():
        if key not in updates or updates[key] is None:
            continue
        v = to_number(updates[key])
        if v is None or v < lo or (hi is not None and v > hi):
            rejected.append(key)
            continue
        new[key] = v
        if key in new["unknown_fields"]:
            new["unknown_fields"].remove(key)
    if updates.get("product_name"):
        new["product_name"] = str(updates["product_name"]).strip()[:60]
    vm = updates.get("vat_mode")
    if vm in VAT_VALUES:
        new["vat_mode"] = vm
    elif vm is not None:
        rejected.append("vat_mode")
    comps = updates.get("competitor_prices")
    if comps:
        vals = [to_number(x) for x in comps]
        new["competitor_prices"] = [v for v in vals if v is not None and v > 0][:6]
    for k in unknown or []:
        if k in NUM_FIELDS and new[k] is None and k not in new["unknown_fields"]:
            new["unknown_fields"].append(k)
    return new, rejected


def missing_required(case):
    return [k for k in REQUIRED if case.get(k) is None]


def is_complete_enough(case):
    """هل جمعنا ما يكفي؟ المطلوب الثلاثة، وبقية البنود إما معروفة أو قال التاجر إنه لا يعرفها."""
    if missing_required(case):
        return False
    core_optional = ["shipping_cost", "platform_commission_pct", "ad_cost_per_order", "returns_pct"]
    return all(case.get(k) is not None or k in case["unknown_fields"] for k in core_optional)


def build_items(case):
    items, not_counted = [], []

    def add(key, name, kind):
        v = case.get(key)
        if v is None:
            if key != "unit_cost":
                not_counted.append(NUM_FIELDS[key][0])
            return
        items.append({"name": name, "kind": kind, "value": float(v)})

    add("unit_cost", "تكلفة المنتج", P.FIXED)
    add("shipping_cost", "الشحن", P.FIXED)
    add("packaging_cost", "التغليف", P.FIXED)
    add("ad_cost_per_order", "الإعلان لكل طلب", P.FIXED)
    add("platform_commission_pct", "عمولة المنصة والدفع", P.PCT)
    add("returns_pct", "مخصص المرتجعات", P.PCT)
    return items, not_counted


def nice_price(x):
    return float(round(x)) if x >= 20 else round(x * 2) / 2.0


def analyze(case):
    """التحليل الكامل. كل رقم يظهر في التوصية يأتي من هنا."""
    miss = missing_required(case)
    if miss:
        raise ValueError("بيانات ناقصة: " + "، ".join(NUM_FIELDS[k][0] for k in miss))
    price, units = case["selling_price"], case["units_per_month"]
    vat_mode = case["vat_mode"] or P.VAT_INCLUSIVE
    assumptions = []
    if case["vat_mode"] is None:
        assumptions.append("افترضنا أن سعرك شامل الضريبة 15%.")
    drop = case["drop_pct_if_price_up_10"]
    drop_assumed = drop is None
    if drop_assumed:
        drop = DEFAULT_DROP
        assumptions.append(
            f"لم تحدد كم تنقص مبيعاتك لو رفعت السعر 10%، فافترضنا {DEFAULT_DROP:.0f}%. وهذا أضعف رقم في الحساب."
        )
    monthly_fixed = case["monthly_fixed_costs"] or 0.0
    items, not_counted = build_items(case)
    if not_counted:
        assumptions.append("لم تُحتسب في التكلفة (لم تذكرها): " + "، ".join(not_counted) + ". إن كانت موجودة فربحك الفعلي أقل.")

    eco = P.unit_economics(price, items, vat_mode)
    floor = P.break_even_price(items, vat_mode)
    out = {
        "product_name": case.get("product_name"),
        "price": price,
        "units": units,
        "vat_mode": vat_mode,
        "unit_profit": eco["profit"],
        "margin_pct": (eco["margin"] * 100.0) if eco["margin"] is not None else None,
        "vat_amount": eco["vat"],
        "cost_rows": [{"name": r["name"], "amount": r["amount"]} for r in eco["items"]],
        "floor": floor,
        "impossible": floor is None,
        "assumptions": assumptions,
        "drop_pct": drop,
        "drop_assumed": drop_assumed,
        "monthly_fixed": monthly_fixed,
    }
    current_total = eco["profit"] * units
    out["current_monthly_profit"] = current_total
    out["current_after_overhead"] = current_total - monthly_fixed
    if floor is None:
        return out

    el = P.elasticity_from_drop(drop)
    grid = P.price_grid(price, units, el)
    cmp_ = P.compare_scenarios(grid, items, vat_mode, monthly_fixed=monthly_fixed)
    rows = cmp_["rows"]
    bi = cmp_["best_index"]
    best = rows[bi]
    out["scenario_rows"] = [
        {"price": r["price"], "units": r["units"], "unit_profit": r["unit_profit"], "total_profit": r["total_profit"]}
        for r in rows
    ]
    out["best_price"] = best["price"]
    out["best_total_profit"] = best["total_profit"]
    out["best_at_edge"] = bi in (0, len(rows) - 1)

    # حساسية: ماذا لو كان الزبائن أكثر أو أقل حساسية للسعر؟
    sens = []
    for d in (5.0, 15.0, 30.0):
        g = P.price_grid(price, units, P.elasticity_from_drop(d))
        c = P.compare_scenarios(g, items, vat_mode)
        b = c["rows"][c["best_index"]]
        sens.append({"drop_pct": d, "best_price": b["price"]})
    out["sensitivity"] = sens

    # سعر التجربة: خطوة لا تتجاوز 10% نحو الأفضل، ولا تنزل تحت أقل سعر آمن
    cap = 0.10 * price
    step = max(-cap, min(cap, best["price"] - price))
    cand = nice_price(price + step)
    floor_cap = float(math.ceil(floor))
    out["forced_by_floor"] = cand < floor_cap
    cand = max(cand, floor_cap)
    out["test_price"] = cand
    out["action"] = "keep" if abs(cand - price) < 1e-9 else ("raise" if cand > price else "lower")
    e_new = P.unit_economics(cand, items, vat_mode)
    units_new = P.demand_at(cand, price, units, el)
    total_new = e_new["profit"] * units_new
    out["test_unit_profit"] = e_new["profit"]
    out["test_units"] = units_new
    out["test_monthly_profit"] = total_new
    out["monthly_change"] = total_new - current_total
    out["price_change_pct"] = (cand / price - 1.0) * 100.0
    out["stop_loss_units"] = (current_total / e_new["profit"]) if (e_new["profit"] > 1e-9 and current_total > 0) else None

    comps = [{"name": f"منافس {i + 1}", "price": p} for i, p in enumerate(case["competitor_prices"])]
    out["competitors"] = P.competitor_check(comps, items, vat_mode) if comps else []
    return out


# ----------------------------------------------------------------------
# تنسيق وشرح بديل
# ----------------------------------------------------------------------
def fmt(x, d=0):
    return f"{x:,.{d}f}"


def fallback_narrative(a):
    """شرح بقواعد ثابتة، يُستخدم عند غياب النموذج أو عند رفض شرحه."""
    L = []
    name = a["product_name"] or "منتجك"
    if a["impossible"]:
        return "النسب التي ذكرتها (عمولات وضريبة) تأكل كل سعر البيع، فلا يوجد سعر يحقق ربحاً. راجع هذه النسب أولاً."
    L.append(
        f"**الخلاصة:** ربحك الفعلي من {name} {fmt(a['unit_profit'], 2)} ريال لكل بيعة "
        f"({fmt(a['margin_pct'], 1)}% من إيرادك بعد الضريبة)، وأقل سعر لا تخسر عنده {fmt(a['floor'], 2)} ريال."
    )
    if a["unit_profit"] < 0:
        L.append(f"**تنبيه:** أنت تخسر {fmt(-a['unit_profit'], 2)} ريال في كل بيعة بسعرك الحالي.")
    if a["action"] == "keep":
        L.append("**التوصية:** سعرك الحالي مناسب بحسب أرقامك، فلا نقترح تغييره الآن.")
    else:
        verb = "ارفع" if a["action"] == "raise" else "اخفض"
        if a.get("forced_by_floor"):
            L.append(
                f"**تنبيه:** سعرك الحالي تحت أقل سعر لا تخسر عنده ({fmt(a['floor'], 2)} ريال)، "
                "فأقل ما يجب عمله أن ترفعه إلى هذا الحد حتى لو تجاوز الرفع 10%."
            )
        L.append(
            f"**التوصية:** {verb} السعر تجربةً إلى {fmt(a['test_price'], 2)} ريال لمدة أسبوعين. "
            f"بتقديرنا أن مبيعاتك تنقص {fmt(a['drop_pct'], 0)}% لو رفعت السعر 10%، يصبح ربحك الشهري نحو "
            f"{fmt(a['test_monthly_profit'])} ريال بدل {fmt(a['current_monthly_profit'])} ريال."
        )
        if a["stop_loss_units"]:
            L.append(
                f"**متى تتراجع:** إن بعت أقل من {fmt(a['stop_loss_units'])} وحدة شهرياً بالسعر الجديد "
                "فالسعر القديم كان أفضل لك."
            )
    if a["competitors"]:
        under = [c["name"] for c in a["competitors"] if c["below_floor"]]
        if under:
            L.append("**المنافسون:** لا تلاحق " + "، ".join(under) + " في السعر، فسعرهم تحت حدّك الآمن.")
    if a["assumptions"]:
        L.append("**ما يجب أن تعرفه:** " + " ".join(a["assumptions"]))
    return "\n\n".join(L)


def summary_text(a):
    """ملخص يمكن نسخه وإرساله للتاجر."""
    lines = [f"تحليل تسعير: {a['product_name'] or 'المنتج'}"]
    if a["impossible"]:
        lines.append("النسب المدخلة تأكل كل سعر البيع.")
        return "\n".join(lines)
    lines += [
        f"- سعرك الحالي: {fmt(a['price'], 2)} ريال",
        f"- ربحك الفعلي لكل بيعة: {fmt(a['unit_profit'], 2)} ريال",
        f"- أقل سعر لا تخسر عنده: {fmt(a['floor'], 2)} ريال",
    ]
    if a["action"] == "keep":
        lines.append("- التوصية: أبقِ السعر الحالي")
    else:
        lines.append(f"- سعر التجربة المقترح (أسبوعان): {fmt(a['test_price'], 2)} ريال")
        if a["stop_loss_units"]:
            lines.append(f"- تراجع إن بعت أقل من {fmt(a['stop_loss_units'])} وحدة شهرياً")
    lines.append("هذه تقديرات مبنية على أرقامك وافتراضات مذكورة، وليست ضماناً للنتائج.")
    return "\n".join(lines)


# ----------------------------------------------------------------------
# حارس الأرقام: لا يُقبل شرح فيه رقم ليس من المحرك أو من كلام التاجر
# ----------------------------------------------------------------------
_NUM_RE = re.compile(r"\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?")
_SAFE_SMALL = {1, 2, 3, 4, 10, 15, 100}


def _collect_numbers(obj, acc):
    if isinstance(obj, bool) or obj is None:
        return
    if isinstance(obj, (int, float)):
        if not (isinstance(obj, float) and (math.isnan(obj) or math.isinf(obj))):
            acc.append(float(obj))
    elif isinstance(obj, dict):
        for v in obj.values():
            _collect_numbers(v, acc)
    elif isinstance(obj, (list, tuple)):
        for v in obj:
            _collect_numbers(v, acc)


def allowed_numbers(analysis, case):
    acc = []
    _collect_numbers(analysis, acc)
    _collect_numbers({k: v for k, v in case.items() if k != "unknown_fields"}, acc)
    allowed = set()
    for a in acc:
        for d in (0, 1, 2):
            allowed.add(round(abs(a), d))
        allowed.add(float(math.floor(abs(a))))
        allowed.add(float(math.ceil(abs(a))))
    return allowed


def guard_ok(text, analysis, case):
    """يعيد (نجح؟، قائمة الأرقام الغريبة)."""
    allowed = allowed_numbers(analysis, case)
    bad = []
    t = text.translate(_AR_DIGITS)
    for m in _NUM_RE.findall(t):
        n = float(m.replace(",", ""))
        if n in _SAFE_SMALL:
            continue
        if any(abs(n - a) < 1e-9 for a in allowed):
            continue
        bad.append(m)
    return (not bad), bad


def safe_explanation(ai_text, analysis, case):
    """يعيد (النص، هل هو من النموذج؟)."""
    if ai_text and ai_text.strip():
        ok, _ = guard_ok(ai_text, analysis, case)
        if ok:
            return ai_text.strip(), True
    return fallback_narrative(analysis), False


def facts_for_llm(a):
    """الأرقام التي يُسمح للنموذج بالكتابة عنها. كلها محسوبة مسبقاً."""
    if a["impossible"]:
        return {"impossible": True, "note": "النسب المدخلة تأكل كل سعر البيع"}
    f = {
        "product_name": a["product_name"],
        "current_price": a["price"],
        "units_per_month": a["units"],
        "unit_profit_now": round(a["unit_profit"], 2),
        "margin_pct_now": round(a["margin_pct"], 1),
        "floor_price": round(a["floor"], 2),
        "monthly_profit_now": round(a["current_monthly_profit"]),
        "action": a["action"],
        "assumed_drop_pct_if_price_up_10": a["drop_pct"],
        "drop_was_assumed_not_told_by_merchant": a["drop_assumed"],
        "best_price_range_across_sensitivity": [{"drop_pct": s["drop_pct"], "best_price": round(s["best_price"], 2)} for s in a["sensitivity"]],
        "assumptions": a["assumptions"],
    }
    if a["action"] != "keep":
        f.update(
            {
                "test_price": a["test_price"],
                "price_change_pct": round(a["price_change_pct"], 1),
                "test_unit_profit": round(a["test_unit_profit"], 2),
                "projected_units_per_month": round(a["test_units"]),
                "projected_monthly_profit": round(a["test_monthly_profit"]),
                "monthly_profit_change": round(a["monthly_change"]),
                "stop_loss_units_per_month": round(a["stop_loss_units"]) if a["stop_loss_units"] else None,
                "price_raised_only_because_current_price_is_below_floor": a.get("forced_by_floor", False),
            }
        )
    if a["competitors"]:
        f["competitors"] = [
            {"name": c["name"], "price": c["price"], "your_unit_profit_at_their_price": round(c["unit_profit"], 2), "below_your_floor": c["below_floor"]}
            for c in a["competitors"]
        ]
    return f
