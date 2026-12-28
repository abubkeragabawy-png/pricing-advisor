"""واجهة وضع «محفظة المنتجات». لا تحتاج مفتاح API لأنها لا تستخدم نموذجاً لغوياً."""
from __future__ import annotations

import io

import pandas as pd
import streamlit as st

import advisor as A
import portfolio as PF
import pricing_engine as P

KLASS = {
    "star": "⭐ نجم",
    "cow": "🐄 مربح ثابت",
    "promising": "🌱 واعد",
    "weak": "⚠️ ضعيف",
    "loss": "🔻 خاسر",
    "nosales": "⏸ بلا مبيعات",
    "ok": "✅ مربح",
}
KIND_ICON = {
    "loss": "🔻", "star": "⭐", "promising": "🌱", "stale": "📦", "low": "⏳",
    "price": "🏷️", "concentration": "🎯", "origin": "🌍", "plan": "🧮",
}
LABELS = [PF.FIELDS[k][0] for k in PF.FIELDS]


def _excel_bytes(sheets):
    buf = io.BytesIO()
    with pd.ExcelWriter(buf, engine="openpyxl") as w:
        for name, df in sheets.items():
            df.to_excel(w, sheet_name=name[:31], index=False)
    return buf.getvalue()


def _blank_df():
    return pd.DataFrame({l: pd.Series(dtype="object" if k in PF.TEXT_FIELDS else "float64")
                         for k, l in zip(PF.FIELDS, LABELS)})


SHIP_LABELS = [PF.SHIP_FIELDS[k][0] for k in PF.SHIP_FIELDS]


def _blank_ship_df():
    return pd.DataFrame({l: pd.Series(dtype="object" if k in ("name", "origin", "method") else "float64")
                         for k, l in zip(PF.SHIP_FIELDS, SHIP_LABELS)})


def _ship_config():
    return {
        "الشحنة": st.column_config.TextColumn("الشحنة"),
        "بلد المنشأ": st.column_config.TextColumn("بلد المنشأ"),
        "إجمالي الشحن": st.column_config.NumberColumn("إجمالي الشحن", min_value=0.0),
        "تخليص وترحيل (إجمالي)": st.column_config.NumberColumn("تخليص وترحيل (إجمالي)", min_value=0.0),
        "طريقة التوزيع": st.column_config.SelectboxColumn("طريقة التوزيع", options=list(PF.METHODS.values()), default="بالقيمة"),
    }


def _col_config():
    cfg = {}
    for k, (label, _) in PF.FIELDS.items():
        if k in PF.TEXT_FIELDS:
            cfg[label] = st.column_config.TextColumn(label)
        else:
            cfg[label] = st.column_config.NumberColumn(label, min_value=0.0)
    return cfg


def _ship_to_labels(df):
    """يربط أعمدة جدول الشحنات (عربية أو إنجليزية) ويحوّلها إلى الأعمدة الموحّدة للمحرر."""
    m = PF.suggest_mapping(list(df.columns), PF.SHIP_FIELDS)
    out = PF.apply_mapping(df, m, PF.SHIP_FIELDS).reindex(columns=SHIP_LABELS)
    out["طريقة التوزيع"] = out["طريقة التوزيع"].map(
        lambda v: PF.METHODS.get(PF._METHOD_SYN.get(PF._norm(v), "value"), "بالقيمة") if pd.notna(v) else "بالقيمة")
    for c in ("إجمالي الشحن", "تخليص وترحيل (إجمالي)"):
        out[c] = pd.to_numeric(out[c], errors="coerce")
    return out


def _ship_from_labels(df):
    return df


def _rebuild_products():
    """يبني جدول المنتجات من الملف الخام وربط الأعمدة الحالي، ويدمج الصفوف المتكررة إن وُجدت."""
    ss = st.session_state
    lab = PF.apply_mapping(ss.pf_raw, ss.pf_map)
    ss.pf_dup = False
    if PF.FIELDS["name"][0] in lab.columns and PF.has_duplicate_products(lab):
        ss.pf_dup = True
        lab = PF.aggregate_rows(lab, ss.get("pf_months", 1.0))
    lab, ss.pf_cost_est = PF.fill_estimated_cost(lab, ss.get("pf_cost_pct", 0.0))
    out = lab.reindex(columns=LABELS)
    for k, l in zip(PF.FIELDS, LABELS):
        if k in PF.TEXT_FIELDS:
            out[l] = out[l].fillna("").astype(str)
        else:
            out[l] = pd.to_numeric(out[l].map(A.to_number), errors="coerce").round(2)
    ss.pf_df = out
    ss.pf_result = None
    ss.pf_ver = ss.get("pf_ver", 0) + 1


def _mapping_panel():
    ss = st.session_state
    if ss.get("pf_raw") is None:
        return
    cols = list(ss.pf_raw.columns)
    missing = PF.missing_required_fields(ss.pf_map)
    if ss.get("pf_cost_est"):
        missing = [m for m in missing if m != PF.FIELDS["unit_cost"][0]]
    if missing:
        st.warning("لم أتعرف على: " + "، ".join(missing) + ". اختر العمود المناسب من «ربط أعمدة ملفك» أدناه.")
    if ss.get("pf_cost_est"):
        st.warning(f"تنبيه: سعر الشراء لـ {ss.pf_cost_est} صف مقدَّر بنسبة {ss.get('pf_cost_pct', 0):.0f}% من سعر البيع وليس رقماً حقيقياً. الأرباح والتوصيات هنا تقريبية، فاستبدله بالتكلفة الفعلية قبل أي قرار.")
    if ss.get("pf_months_auto"):
        st.info(f"قدّرتُ من عمود التاريخ أن الملف يغطي نحو {ss.pf_months_auto:g} شهراً. عدّل الرقم إن كان خطأ.")
    if ss.get("pf_dup"):
        st.info("ملفك فيه صفوف متكررة للمنتج نفسه (كأنها عمليات بيع). دمجتها في صف لكل منتج. اكتب عدد الأشهر التي يغطيها الملف لأحسب المبيعات الشهرية.")
    with st.expander("🔗 ربط أعمدة ملفك", expanded=bool(missing)):
        st.caption("اخترنا الأعمدة تلقائياً. صحّح أي اختيار خاطئ ثم اضغط «طبّق الربط».")
        none = "— لا شيء —"
        chosen = {}
        for k in PF.FIELDS:
            cur = ss.pf_map.get(k)
            idx = (cols.index(cur) + 1) if cur in cols else 0
            star = " *" if k in PF.REQUIRED else ""
            v = st.selectbox(PF.FIELDS[k][0] + star, [none] + [str(c) for c in cols], index=idx, key=f"map_{k}_{ss.get('pf_map_ver', 0)}")
            chosen[k] = None if v == none else cols[[str(c) for c in cols].index(v)]
        cost_pct = st.number_input(
            "لا يوجد عمود تكلفة؟ اكتب تكلفة تقديرية كنسبة % من سعر البيع (اتركها 0 إن كانت عندك التكلفة)",
            0.0, 100.0, float(ss.get("pf_cost_pct", 0.0)), step=5.0, key="pf_cost_in")
        months = st.number_input("كم شهراً يغطي الملف؟ (يُستخدم إذا تكررت المنتجات)", 0.5, 120.0, float(ss.get("pf_months", 1.0)), step=0.5, key=f"pf_months_in_{ss.get('pf_map_ver', 0)}")
        if st.button("✅ طبّق الربط"):
            ss.pf_map = chosen
            ss.pf_months = months
            ss.pf_cost_pct = cost_pct
            _rebuild_products()
            st.rerun()


def render():
    ss = st.session_state
    st.subheader("📊 محفظة منتجاتك")
    st.caption(
        "أدخل منتجاتك (أو ارفع ملفاً)، ونحسب لكل منتج تكلفته الواصلة بحسب بلد منشئه، "
        "ونرتّبها بحسب ربحها وعائدها على المال، ونوزّع ميزانية الشراء على أفضلها بالبرمجة الخطية."
    )

    if "pf_df" not in ss:
        ss.pf_df = _blank_df()
        ss.pf_ship_df = _blank_ship_df()
        ss.pf_file_id = None
        ss.pf_raw = None
        ss.pf_result = None

    # --- الإدخال
    c1, c2 = st.columns(2)
    tpl = PF.template_dataframe()
    tpl_ship = PF.template_shipments_dataframe()
    c1.download_button("⬇️ قالب Excel جاهز", _excel_bytes({"المنتجات": tpl, "الشحنات": tpl_ship}), "قالب المنتجات.xlsx",
                       mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", width="stretch")
    if c2.button("🧪 جرّب بمثال", width="stretch"):
        ss.pf_df = tpl.copy()
        ss.pf_ship_df = _ship_to_labels(tpl_ship)
        ss.pf_raw = None
        ss.pf_result = None
        ss.pf_ver = ss.get("pf_ver", 0) + 1
        st.rerun()

    up = st.file_uploader("ارفع ملف المنتجات (Excel أو CSV). إن كان فيه ورقة اسمها «الشحنات» قرأناها أيضاً.", type=["xlsx", "xls", "csv"])
    if up is not None:
        fid = (up.name, up.size)
        if ss.pf_file_id != fid:
            try:
                if up.name.lower().endswith(".csv"):
                    prod_df, ship_df = pd.read_csv(up), None
                else:
                    sheets = pd.read_excel(up, sheet_name=None)
                    names = list(sheets)
                    ship_name = next((n for n in names if "شحن" in str(n) or "shipment" in str(n).lower()), None)
                    prod_name = next((n for n in names if n != ship_name and ("منتج" in str(n) or "product" in str(n).lower())), None)
                    if prod_name is None:
                        prod_name = next(n for n in names if n != ship_name)
                    prod_df, ship_df = sheets[prod_name], (sheets[ship_name] if ship_name else None)
                ss.pf_raw = prod_df
                ss.pf_map = PF.suggest_mapping(list(prod_df.columns))
                ss.pf_map_ver = ss.get("pf_map_ver", 0) + 1
                ss.pf_cost_pct = 0.0
                ss.pf_months_auto = PF.detect_months(prod_df)
                ss.pf_months = ss.pf_months_auto or 1.0
                _rebuild_products()
                if ship_df is not None:
                    ss.pf_ship_df = _ship_to_labels(ship_df)
                ss.pf_file_id = fid
                st.rerun()
            except Exception:  # noqa: BLE001
                st.error("تعذرت قراءة الملف. تأكد أنه Excel أو CSV سليم، أو استخدم القالب.")

    _mapping_panel()

    st.markdown("**جدول منتجاتك** (يمكنك التعديل والإضافة هنا مباشرة)")
    st.caption(
        "الأساسي: المنتج، سعر البيع، سعر الشراء، المبيعات الشهرية. الباقي اختياري لكنه يرفع دقة التوصية. "
        "للمنتج المحلي اترك الشحن والجمارك فارغة أو اكتب «محلي» في بلد المنشأ."
    )
    edited = st.data_editor(
        ss.pf_df,
        num_rows="dynamic",
        width="stretch",
        column_config=_col_config() if list(ss.pf_df.columns) == LABELS else None,
        key=f"pf_editor_{ss.get('pf_ver', 0)}",
    )

    st.markdown("**جدول الشحنات** (اختياري: إن استوردت عدة منتجات في شحنة واحدة)")
    st.caption(
        "اكتب لكل شحنة إجمالي الشحن والتخليص مرة واحدة، ثم اكتب اسم الشحنة وكمية المنتج فيها في جدول المنتجات. "
        "نوزّع التكلفة على المنتجات بالقيمة أو الوزن أو الحجم أو العدد. الوزن والحجم يُكتبان للوحدة الواحدة في جدول المنتجات. "
        "الجمارك لا توزَّع، فتُحسب لكل منتج بنسبته."
    )
    ship_edit = st.data_editor(
        ss.pf_ship_df, num_rows="dynamic", width="stretch",
        column_config=_ship_config() if list(ss.pf_ship_df.columns) == SHIP_LABELS else None,
        key=f"pf_ship_editor_{ss.get('pf_ver', 0)}",
    )

    # --- إعدادات المتجر
    st.markdown("**إعدادات متجرك** (تنطبق على كل المنتجات)")
    s1, s2 = st.columns(2)
    vat = s1.radio("ضريبة القيمة المضافة", [P.VAT_INCLUSIVE, P.VAT_EXCLUSIVE, P.VAT_NONE],
                   format_func=lambda v: A.VAT_LABELS[v], key="pf_vat")
    commission = s2.number_input("عمولة المنصة والدفع %", 0.0, 60.0, 0.0, step=0.5, key="pf_comm")
    s3, s4 = st.columns(2)
    ad = s3.number_input("الإعلان لكل طلب (ريال)", 0.0, 10000.0, 0.0, step=1.0, key="pf_ad")
    ret = s4.number_input("المرتجعات %", 0.0, 60.0, 0.0, step=0.5, key="pf_ret")
    s5, s6 = st.columns(2)
    fixed = s5.number_input("مصاريفك الثابتة الشهرية (ريال)", 0.0, 10_000_000.0, 0.0, step=100.0, key="pf_fixed")
    budget = s6.number_input("ميزانية الشراء القادم (ريال)", value=None, min_value=0.0, step=500.0,
                             placeholder="اتركها فارغة إن لم تحدد", key="pf_budget")
    with st.expander("إعدادات متقدمة"):
        t1, t2 = st.columns(2)
        space = t1.number_input("سعة المخزن (عدد وحدات)", value=None, min_value=0.0, step=50.0,
                                placeholder="اتركها فارغة إن لم تحدد", key="pf_space")
        horizon = t2.number_input("الشراء يغطي كم شهراً؟", 0.5, 12.0, 2.0, step=0.5, key="pf_horizon")
        t3, t4 = st.columns(2)
        growth = t3.number_input("نمو مبيعات متوقع %", 0.0, 200.0, 0.0, step=5.0, key="pf_growth")
        reorder = t4.number_input("نبّهني إذا كفى المخزون أقل من (يوم)", 1.0, 365.0, 30.0, step=5.0, key="pf_reorder")
        stale = st.number_input("اعتبر المخزون راكداً إذا كفى أكثر من (يوم)", 30.0, 720.0, 120.0, step=10.0, key="pf_stale")

    if st.button("🔍 حلّل المحفظة", type="primary", width="stretch"):
        products, problems = PF.rows_from_dataframe(edited)
        shipments, sprob = PF.shipments_from_dataframe(_ship_from_labels(ship_edit))
        problems = list(problems) + sprob
        ss.pf_problems = problems
        if not products:
            ss.pf_result = None
        else:
            store = {
                "vat_mode": vat, "commission_pct": commission, "ad_cost_per_order": ad, "returns_pct": ret,
                "monthly_fixed": fixed, "budget": budget, "storage_capacity": space, "horizon_months": horizon,
                "growth_pct": growth, "reorder_days": reorder, "stale_days": stale,
            }
            try:
                ss.pf_result = PF.analyze_portfolio(products, store, shipments)
            except Exception as e:  # noqa: BLE001
                ss.pf_result = None
                ss.pf_problems = list(problems) + [f"تعذر الحساب: {e}"]

    for msg in ss.get("pf_problems", []) or []:
        st.warning(msg)

    a = ss.get("pf_result")
    if a is None:
        return
    _show(a)


def A_explain(r):
    return PF.explain_product(r)


def _show(a):
    st.divider()
    st.subheader("النتيجة")
    m1, m2, m3 = st.columns(3)
    m1.metric("ربحك الشهري الحالي", f"{A.fmt(a['total_monthly_profit'], 0)} ريال")
    m2.metric("قيمة مخزونك", f"{A.fmt(a['inventory_value'], 0)} ريال")
    m3.metric("منه راكد", f"{A.fmt(a['stale_value'], 0)} ريال")
    if a["monthly_fixed"]:
        st.caption(f"بعد مصاريفك الثابتة ({A.fmt(a['monthly_fixed'], 0)}): {A.fmt(a['after_overhead'], 0)} ريال شهرياً.")
    for w in a["warnings"]:
        st.warning(w)

    st.markdown("### ماذا تفعل الآن؟")
    if not a["recommendations"]:
        st.info("لا توجد توصية بارزة. محفظتك متوازنة بحسب الأرقام المدخلة.")
    for r in a["recommendations"]:
        st.markdown(f"{KIND_ICON.get(r['kind'], '•')} **{r['title']}**: {r['text']}")

    st.markdown("### منتجاتك مرتبة بالأرباح")
    rows = sorted(a["rows"], key=lambda r: -r["monthly_profit"])
    def _test_label(r):
        if r["price_action"] == "impossible":
            return "راجع التكلفة"
        if r["price_action"] == "keep":
            return "أبقِ سعرك"
        return f"{r['test_price']:.0f} ({(r['test_price'] / r['price'] - 1) * 100:+.0f}%)"

    full_tbl = pd.DataFrame({
        "المنتج": [r["name"] for r in rows],
        "الحالة": [KLASS.get(r["klass"], "") + (" 📦" if r["stale"] else "") + (" ⏳" if r["low_stock"] else "") for r in rows],
        "سعر البيع الحالي": [round(r["price"], 2) for r in rows],
        "سعر التجربة المقترح": [_test_label(r) for r in rows],
        "الوحدات شهرياً": [round(r["units"], 1) for r in rows],
        "ربح الوحدة": [round(r["unit_profit"], 2) for r in rows],
        "الربح الشهري": [round(r["monthly_profit"]) for r in rows],
                "أيام المخزون": [round(r["cover_days"]) if r["cover_days"] is not None else None for r in rows],
        "ربح إضافي متوقع (ريال/شهر)": [round(r["price_gain"]) if r["price_action"] in ("raise", "lower") else 0 for r in rows],
        "التكلفة الواصلة": [round(r["landed"]["total"], 2) for r in rows],
        "الهامش %": [round(r["margin_pct"], 1) if r["margin_pct"] is not None else None for r in rows],
        "ربح كل ريال مستثمر": [round(r["roi"], 2) if r["roi"] is not None else None for r in rows],
        "أقل سعر آمن": [round(r["floor"], 2) if r["floor"] is not None else None for r in rows],
    })
    compact = ["المنتج", "الحالة", "سعر البيع الحالي", "سعر التجربة المقترح", "الوحدات شهرياً", "ربح الوحدة", "الربح الشهري", "ربح إضافي متوقع (ريال/شهر)", "أيام المخزون"]
    show_full = st.checkbox("إظهار كل التفاصيل (الهامش، التكلفة الواصلة، أقل سعر آمن...)", key="pf_full")
    tbl = full_tbl if show_full else full_tbl[compact]
    st.dataframe(tbl, hide_index=True, width="stretch")
    with st.expander("📖 كيف أقرأ هذا الجدول؟ (بكلام بسيط)"):
        st.markdown(
            "- **ربح الوحدة**: ما يبقى لك من كل قطعة تبيعها، بعد الضريبة وتكلفة القطعة وعمولاتك وإعلاناتك.\n"
            "- **الربح الشهري**: ربح الوحدة × عدد القطع التي تبيعها في الشهر.\n"
            "- **سعر التجربة المقترح**: سعر جديد جرّبه أسبوعين فقط، لا تغيّر به كل شيء.\n"
            "- **ربح إضافي متوقع**: كم ريالاً ستربح زيادةً على ربحك الحالي كل شهر إذا اعتمدت سعر التجربة.\n"
            "- **افتراض مهم**: إذا رفعت السعر 10% نفترض أن مبيعاتك تقل 15% (والعكس عند الخفض). هذا تخمين، والتجربة هي التي تؤكده؛ ولهذا تجد الربح الإضافي أقل من لو بقيت المبيعات كما هي.\n"
            "- ⭐ نجم: ربحه الشهري وعائده فوق المتوسط. 🌱 واعد: عائده جيد ومبيعاته قليلة. 📦 راكد: مخزونه يكفي مدة طويلة. ⏳ قرب النفاد."
        )
    pick = st.selectbox("🔎 اشرح لي حساب منتج بالتفصيل", [r["name"] for r in rows], key="pf_explain")
    rr = next(r for r in rows if r["name"] == pick)
    st.info("\n\n".join(A_explain(rr)))
    st.bar_chart(pd.DataFrame({"الربح الشهري": [r["monthly_profit"] for r in rows]}, index=[r["name"] for r in rows]))

    pl = a["plan"]
    st.markdown("### خطة الشراء المثلى (برمجة خطية)")
    if pl["budget"] is None and pl["free_space"] is None:
        st.info("لم تحدد ميزانية ولا سعة مخزن، فالخطة تغطي كل الطلب المتوقع. حدد ميزانية لنوزعها بالأفضل عائداً.")
    plan_df = pd.DataFrame({
        "المنتج": [r["name"] for r in rows],
        "الطلب المتوقع (وحدة)": [round(r["need"]) for r in rows],
        "اشترِ": [r["buy"] for r in rows],
        "التكلفة": [round(r["buy_cost"]) for r in rows],
        "الربح المتوقع": [round(r["buy_profit"]) for r in rows],
    })
    st.dataframe(plan_df, hide_index=True, width="stretch")
    st.markdown(f"تكلفة الخطة **{A.fmt(pl['cost'], 0)}** ريال، وربحها المتوقع **{A.fmt(pl['profit'], 0)}** ريال خلال {A.fmt(pl['horizon'], 1)} شهر.")
    if pl["constrained"]:
        st.markdown(f"لو وزّعت الشراء بالتناسب مع المبيعات بلا تحسين لكان الربح نحو {A.fmt(pl['naive_profit'], 0)} ريال.")
    if pl["budget_binding"]:
        st.success(f"الميزانية هي القيد: كل ريال إضافي فيها يضيف نحو {A.fmt(pl['shadow_budget'], 2)} ريال ربحاً (تقدير يصح لزيادات صغيرة).")
    if pl["space_binding"]:
        st.success(f"سعة المخزن هي القيد: كل وحدة مساحة إضافية تضيف نحو {A.fmt(pl['shadow_space'], 2)} ريال ربحاً.")
    if pl["budget_sens"]:
        st.markdown("**ماذا لو تغيّرت الميزانية؟**")
        sens = pd.DataFrame({
            "الميزانية": [round(b["budget"]) for b in pl["budget_sens"]],
            "الربح المتوقع": [round(b["profit"]) for b in pl["budget_sens"]],
        })
        st.dataframe(sens, hide_index=True, width="stretch")
    st.caption("الخطة تفترض أن ما تشتريه يُباع خلال الفترة، ولا تتجاوز الطلب المتوقع. المنتجات الخاسرة لا تُشترى.")

    with st.expander("مقارنة الدول وتفصيل التكلفة الواصلة"):
        od = pd.DataFrame({
            "بلد المنشأ": [o["origin"] for o in a["origin_rows"]],
            "عدد المنتجات": [o["n"] for o in a["origin_rows"]],
            "شحن وجمارك فوق الشراء %": [round(o["overhead_pct"], 1) if o["overhead_pct"] is not None else None for o in a["origin_rows"]],
            "ربح كل ريال مستثمر": [round(o["roi"], 2) if o["roi"] is not None else None for o in a["origin_rows"]],
            "الربح الشهري": [round(o["profit"]) for o in a["origin_rows"]],
        })
        st.dataframe(od, hide_index=True, width="stretch")
        ld = pd.DataFrame({
            "المنتج": [r["name"] for r in rows],
            "البلد": [r["origin"] or "محلي" for r in rows],
            "الشراء": [round(r["landed"]["purchase"], 2) for r in rows],
            "الشحن": [round(r["landed"]["shipping"], 2) for r in rows],
            "الجمارك": [round(r["landed"]["customs"], 2) for r in rows],
            "أخرى": [round(r["landed"]["other"], 2) for r in rows],
            "الواصل": [round(r["landed"]["total"], 2) for r in rows],
        })
        st.dataframe(ld, hide_index=True, width="stretch")
        st.caption("الجمارك تُحسب نسبةً من (الشراء + الشحن). نفترض أن ضريبة الاستيراد قابلة للاسترداد ولا تدخل في التكلفة.")

    if a.get("shipments"):
        with st.expander("توزيع تكاليف الشحنات على المنتجات"):
            for sh in a["shipments"]:
                st.markdown(
                    f"**{sh['name']}** {('(' + sh['origin'] + ')') if sh['origin'] else ''}: شحن {A.fmt(sh['freight'], 0)} "
                    f"+ تخليص وترحيل {A.fmt(sh['other'], 0)} ريال، {A.fmt(sh['units'], 0)} وحدة، التوزيع {sh['method_label']}."
                )
                st.dataframe(pd.DataFrame({
                    "المنتج": [r["name"] for r in sh["rows"]],
                    "الكمية": [round(r["qty"]) for r in sh["rows"]],
                    "نصيبه %": [round(r["share_pct"], 1) for r in sh["rows"]],
                    "شحن للوحدة": [round(r["ship_per_unit"], 2) for r in sh["rows"]],
                    "تخليص للوحدة": [round(r["other_per_unit"], 2) for r in sh["rows"]],
                }), hide_index=True, width="stretch")

    with st.expander("افتراضات مهمة"):
        st.markdown(
            "- المبيعات الحالية تستمر بنفس معدلها، وأسعار الموردين والشحن ثابتة.\n"
            "- حساسية السعر: إن لم تُدخلها لمنتج افترضنا أن رفع سعره 10% ينقص مبيعاته 15%. وهذا تخمين فجرّب قبل التعميم.\n"
            "- الخطة تدرس ربح المشتريات الجديدة فقط ولا تحسب المخزون الموجود.\n"
            "- التوصيات مبنية على أرقامك فقط، وقد توجد عوامل لا نراها (موسم، منافس، جودة، مورد)."
        )

    st.markdown("**ملخص تنسخه أو تنزّل التفاصيل**")
    st.text_area("ملخص", PF.summary_text(a), height=220, label_visibility="collapsed")
    st.download_button(
        "⬇️ نزّل التحليل (Excel)",
        _excel_bytes({"المنتجات": full_tbl, "خطة الشراء": plan_df, "التكلفة الواصلة": ld,
                      "التوصيات": pd.DataFrame({"النوع": [r["title"] for r in a["recommendations"]],
                                                "التوصية": [r["text"] for r in a["recommendations"]]})}),
        "تحليل المحفظة.xlsx",
        mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )
