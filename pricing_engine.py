"""
محرك التسعير: حساب الربح الفعلي للبيعة، وأقل سعر آمن، وأفضل سعر.

حساب بسيط وشفاف بلا أي ذكاء اصطناعي، فكل رقم يمكن التحقق منه يدوياً.

النموذج:
  سعر البيع P (كما يراه العميل أو كما تكتبه أنت بحسب وضع الضريبة)
  الإيراد الصافي = a × P
  المبلغ الذي يدفعه العميل = b × P
  البنود النسبية تُحسب من المبلغ الذي يدفعه العميل
  الربح للبيعة = P × (a − b × مجموع النسب) − مجموع البنود الثابتة
"""
from __future__ import annotations

import math

VAT_RATE = 0.15

VAT_INCLUSIVE = "inclusive"  # السعر الذي أكتبه شامل الضريبة (الأشيع في التجزئة)
VAT_EXCLUSIVE = "exclusive"  # الضريبة تُضاف فوق سعري
VAT_NONE = "none"            # لا أخضع للضريبة

FIXED = "fixed"   # ريال لكل وحدة
PCT = "pct"       # نسبة من سعر البيع (%)


def _factors(vat_mode, vat_rate):
    """a: نسبة الإيراد الصافي من السعر المكتوب، b: نسبة ما يدفعه العميل منه."""
    if vat_mode == VAT_INCLUSIVE:
        return 1.0 / (1.0 + vat_rate), 1.0
    if vat_mode == VAT_EXCLUSIVE:
        return 1.0, 1.0 + vat_rate
    return 1.0, 1.0


def split_items(items):
    """يفصل بنود التكلفة إلى مجموع ثابت (ريال) ومجموع نسبي (كسر من 1)."""
    fixed = sum(i["value"] for i in items if i["kind"] == FIXED)
    pct = sum(i["value"] for i in items if i["kind"] == PCT) / 100.0
    return fixed, pct


def unit_economics(price, items, vat_mode=VAT_INCLUSIVE, vat_rate=VAT_RATE):
    """تفصيل ربح البيعة الواحدة عند سعر معيّن."""
    a, b = _factors(vat_mode, vat_rate)
    paid = b * price
    net_revenue = a * price
    vat_amount = (paid - net_revenue) if vat_mode != VAT_NONE else 0.0
    rows = []
    for it in items:
        amt = it["value"] if it["kind"] == FIXED else paid * it["value"] / 100.0
        rows.append({"name": it["name"], "amount": amt})
    total_costs = sum(r["amount"] for r in rows)
    profit = net_revenue - total_costs
    return {
        "price": price,
        "paid_by_customer": paid,
        "vat": vat_amount,
        "net_revenue": net_revenue,
        "items": rows,
        "total_costs": total_costs,
        "profit": profit,
        "margin": (profit / net_revenue) if net_revenue > 0 else None,
    }


def _slope(items, vat_mode, vat_rate):
    a, b = _factors(vat_mode, vat_rate)
    fixed, pct = split_items(items)
    return a - b * pct, fixed, a, b, pct


def break_even_price(items, vat_mode=VAT_INCLUSIVE, vat_rate=VAT_RATE):
    """أقل سعر لا تخسر عنده (الربح = 0). None إن كانت النسب تأكل كل السعر."""
    slope, fixed, *_ = _slope(items, vat_mode, vat_rate)
    if slope <= 1e-12:
        return None
    return fixed / slope


def price_for_profit(target_profit, items, vat_mode=VAT_INCLUSIVE, vat_rate=VAT_RATE):
    """السعر الذي يعطي ربحاً محدداً (ريال) للبيعة الواحدة."""
    slope, fixed, *_ = _slope(items, vat_mode, vat_rate)
    if slope <= 1e-12:
        return None
    return (fixed + target_profit) / slope


def price_for_margin(target_margin, items, vat_mode=VAT_INCLUSIVE, vat_rate=VAT_RATE):
    """
    السعر الذي يبقي لك نسبة معينة من الإيراد الصافي (بعد الضريبة) ربحاً.
    target_margin: كسر من 1 (0.20 تعني 20%).
    """
    slope, fixed, a, b, pct = _slope(items, vat_mode, vat_rate)
    denom = a * (1.0 - target_margin) - b * pct
    if denom <= 1e-12:
        return None
    return fixed / denom


def elasticity_from_drop(drop_pct_for_10pct_rise):
    """
    يحوّل جملة بسيطة إلى مرونة: «لو رفعت السعر 10% تنقص مبيعاتي X%».
    يعيد رقماً سالباً.
    """
    d = min(max(drop_pct_for_10pct_rise / 100.0, 0.0), 0.95)
    if d <= 0:
        return 0.0
    return math.log(1.0 - d) / math.log(1.10)


def demand_at(price, base_price, base_units, elasticity):
    if base_price <= 0:
        return 0.0
    return base_units * (price / base_price) ** elasticity


def price_grid(base_price, base_units, elasticity, low=-0.20, high=0.30, step=0.05):
    """أسعار من −20% إلى +30% حول السعر الحالي، مع المبيعات المتوقعة بالمرونة."""
    out = []
    n_low, n_high = int(round(low / step)), int(round(high / step))
    for k in range(n_low, n_high + 1):
        p = base_price * (1 + k * step)
        out.append({"price": p, "units": demand_at(p, base_price, base_units, elasticity)})
    return out


def compare_scenarios(scenarios, items, vat_mode=VAT_INCLUSIVE, vat_rate=VAT_RATE, monthly_fixed=0.0):
    """
    scenarios: قائمة {price, units}
    يعيد صفوفاً فيها ربح البيعة والربح الكلي، وأفضل صف.
    """
    rows = []
    for s in scenarios:
        e = unit_economics(s["price"], items, vat_mode, vat_rate)
        total = e["profit"] * s["units"]
        be_units = None
        if monthly_fixed > 0 and e["profit"] > 1e-9:
            be_units = monthly_fixed / e["profit"]
        rows.append(
            {
                "price": s["price"],
                "units": s["units"],
                "unit_profit": e["profit"],
                "margin": e["margin"],
                "total_profit": total,
                "after_overhead": total - monthly_fixed,
                "break_even_units": be_units,
            }
        )
    best = max(range(len(rows)), key=lambda i: rows[i]["total_profit"]) if rows else None
    return {"rows": rows, "best_index": best}


def competitor_check(competitors, items, vat_mode=VAT_INCLUSIVE, vat_rate=VAT_RATE):
    """ماذا يحدث لربحك لو بعت بسعر كل منافس؟"""
    floor = break_even_price(items, vat_mode, vat_rate)
    rows = []
    for c in competitors:
        e = unit_economics(c["price"], items, vat_mode, vat_rate)
        rows.append(
            {
                "name": c["name"],
                "price": c["price"],
                "unit_profit": e["profit"],
                "below_floor": (floor is not None and c["price"] < floor - 1e-9) or floor is None,
            }
        )
    return rows
