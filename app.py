"""
مستشار التسعير: حوار مع التاجر ← فهم الأرقام ← تأكيد ← حساب بمحرك رياضي ← توصية مشروحة.
الذكاء الاصطناعي يفهم ويشرح فقط. كل رقم يأتي من المحرك (pricing_engine.py).
التشغيل محلياً:  streamlit run app.py
"""
import os

import pandas as pd
import streamlit as st

import advisor as A
import pricing_engine as P

if os.environ.get("ADVISOR_FAKE") == "1":  # للاختبار فقط
    import fake_llm as llm
else:
    import llm

MAX_CALLS = 40  # سقف استدعاءات النموذج للجلسة الواحدة، حماية لرصيدك

st.set_page_config(page_title="مستشار التسعير", page_icon="💬", layout="centered", initial_sidebar_state="collapsed")

st.markdown(
    """
    <style>
    [data-testid="stAppViewContainer"] {direction: rtl; text-align: right;}
    [data-testid="stChatMessage"] {direction: rtl; text-align: right;}
    [data-testid="stChatInput"] textarea {direction: rtl; text-align: right;}
    [data-testid="stDataFrame"] {direction: rtl;}
    [data-testid="stSidebar"] {overflow: hidden;}
    h1, h2, h3, p, label, li {text-align: right;}
    </style>
    """,
    unsafe_allow_html=True,
)

GREETING = (
    "أهلاً! أنا مستشارك في التسعير. 👋\n\n"
    "احكِ لي عن منتج تبيعه: ما هو، وبكم تبيعه الآن، وكم يكلفك. اكتب بأي طريقة تناسبك، "
    "وسأسألك عن الناقص خطوة بخطوة.\n\n"
    "مثال: «أبيع عطراً بـ 120 ريال وتكلفته عليّ 45، وأبيع نحو 80 في الشهر.»"
)


def get_secret(name):
    try:
        return st.secrets.get(name)
    except Exception:
        return None


def friendly_error(e):
    name = type(e).__name__
    msg = str(e)
    if "Authentication" in name or "401" in msg:
        return "المفتاح غير صحيح أو انتهت صلاحيته. تحقق منه في حسابك."
    if "NotFound" in name or "404" in msg:
        return "اسم النموذج غير معروف لحسابك. غيّره من الإعدادات (CONVERSE_MODEL / EXPLAIN_MODEL)."
    if "RateLimit" in name or "429" in msg:
        return "ضغط على الخدمة الآن. انتظر دقيقة وأعد المحاولة."
    if "credit" in msg.lower() or "billing" in msg.lower():
        return "رصيد الحساب غير كافٍ. أضف رصيداً من صفحة الفوترة."
    if "Timeout" in name or "Connection" in name:
        return "تعذر الاتصال بالنموذج. أعد المحاولة بعد قليل."
    return "حدث خطأ غير متوقع أثناء الاتصال بالنموذج."


ss = st.session_state

# ----------------------------------------------------------------------
# رمز الدخول (اختياري): يحمي رصيدك من الزوار غير المدعوين
# ----------------------------------------------------------------------
access_code = get_secret("APP_ACCESS_CODE")
if access_code and not ss.get("authed"):
    st.title("💬 مستشار التسعير")
    code = st.text_input("رمز الدخول", type="password")
    if code:
        if code == str(access_code):
            ss["authed"] = True
            st.rerun()
        else:
            st.error("الرمز غير صحيح.")
    st.stop()

# ----------------------------------------------------------------------
# المفتاح
# ----------------------------------------------------------------------
fake = os.environ.get("ADVISOR_FAKE") == "1"
api_key = get_secret("ANTHROPIC_API_KEY") or os.environ.get("ANTHROPIC_API_KEY")
with st.sidebar:
    st.header("عن المستشار")
    st.write("يحاورك لفهم منتجك وتكاليفك، ثم يحسب بمحرك رياضي ويقترح عليك سعراً للتجربة.")
    st.caption("أرقامك تبقى في هذه الجلسة فقط ولا تُحفظ. النتائج تقديرات وليست ضماناً.")
    if not api_key and not fake:
        st.divider()
        st.text_input("مفتاح API (للتجربة فقط)", type="password", key="api_key_in", help="يبقى في جلستك ولا يُحفظ.")
        api_key = ss.get("api_key_in") or None
    if st.button("🔄 حالة جديدة"):
        for k in ("messages", "case", "stage", "calls", "ver", "result", "error"):
            ss.pop(k, None)
        st.rerun()

st.title("💬 مستشار التسعير")
mode = st.radio("ماذا تريد؟", ["one", "pf"], horizontal=True, key="mode",
                format_func=lambda v: "📊 محفظة منتجات" if v == "pf" else "💬 منتج واحد بالحوار")
if mode == "pf":
    import portfolio_ui
    portfolio_ui.render()
    st.stop()
st.caption("احكِ عن منتجك بكلامك، ونحسب لك ربحك الفعلي وسعراً مقترحاً للتجربة.")

if not api_key and not fake:
    st.info(
        "هذه النسخة تحتاج مفتاح API للنموذج اللغوي ليفهم كلامك.\n\n"
        "ضعه في إعدادات الأسرار باسم `ANTHROPIC_API_KEY`، أو الصقه مؤقتاً في الشريط الجانبي للتجربة."
    )
    st.stop()

client = llm.make_client(api_key)
model_converse = get_secret("CONVERSE_MODEL") or llm.DEFAULT_MODEL
model_explain = get_secret("EXPLAIN_MODEL") or llm.DEFAULT_MODEL

if "messages" not in ss:
    ss.messages = [{"role": "assistant", "content": GREETING}]
    ss.case = A.empty_case()
    ss.stage = "chat"
    ss.calls = 0
    ss.ver = 0
    ss.result = None
    ss.error = None


def go(stage):
    ss.stage = stage
    ss.ver += 1
    st.rerun()


# ----------------------------------------------------------------------
# المحادثة
# ----------------------------------------------------------------------
for m in ss.messages:
    with st.chat_message(m["role"]):
        st.markdown(m["content"])

if ss.error:
    st.error(ss.error)

if ss.stage == "chat":
    if ss.calls >= MAX_CALLS:
        st.warning("وصلنا إلى الحد الأعلى للمحادثة في هذه الجلسة. ابدأ حالة جديدة من الشريط الجانبي.")
    else:
        prompt = st.chat_input("اكتب هنا...")
        if prompt:
            ss.error = None
            ss.messages.append({"role": "user", "content": prompt})
            try:
                with st.spinner("أقرأ كلامك..."):
                    res = llm.converse(client, model_converse, ss.messages, ss.case)
                ss.calls += 1
            except Exception as e:  # noqa: BLE001
                ss.error = friendly_error(e)
                st.rerun()
            ss.case, _ = A.merge_updates(ss.case, res["updates"], res["unknown"])
            ss.messages.append({"role": "assistant", "content": res["reply"]})
            if res["ready"] and not A.missing_required(ss.case):
                go("confirm")
            st.rerun()
    if ss.case["selling_price"] is not None and not A.missing_required(ss.case):
        if st.button("أكتفي بهذا، أريد مراجعة الأرقام والحساب"):
            go("confirm")

# ----------------------------------------------------------------------
# بطاقة التأكيد
# ----------------------------------------------------------------------
elif ss.stage == "confirm":
    st.subheader("هل فهمتُ أرقامك صحيحاً؟")
    st.caption("عدّل أي رقم. واترك الخانة فارغة إن كنت لا تعرفه، وسنذكر ذلك في التوصية.")
    case = ss.case
    v = ss.ver
    vals = {}

    name = st.text_input("اسم المنتج", value=case["product_name"] or "", key=f"c_name_{v}")

    def num_field(key, required=False):
        label, unit, lo, hi = A.NUM_FIELDS[key]
        lbl = f"{label} ({unit})" + (" *" if required else "")
        vals[key] = st.number_input(
            lbl, min_value=float(lo), max_value=(float(hi) if hi is not None else None),
            value=case[key], step=1.0, key=f"c_{key}_{v}", placeholder="غير معروف",
        )

    st.markdown("**الأساسيات** (مطلوبة)")
    c1, c2, c3 = st.columns(3)
    with c1:
        num_field("selling_price", True)
    with c2:
        num_field("unit_cost", True)
    with c3:
        num_field("units_per_month", True)

    vat_opts = list(A.VAT_LABELS.keys())
    vat_idx = vat_opts.index(case["vat_mode"]) if case["vat_mode"] in vat_opts else None
    vat_choice = st.radio("الضريبة", vat_opts, index=vat_idx, format_func=lambda k: A.VAT_LABELS[k], key=f"c_vat_{v}")

    st.markdown("**ما يُصرف على كل بيعة**")
    d1, d2 = st.columns(2)
    with d1:
        num_field("shipping_cost")
        num_field("ad_cost_per_order")
        num_field("returns_pct")
    with d2:
        num_field("packaging_cost")
        num_field("platform_commission_pct")
        num_field("monthly_fixed_costs")

    st.markdown("**اختياري**")
    num_field("drop_pct_if_price_up_10")
    comp_txt = st.text_input(
        "أسعار المنافسين (افصل بينها بفاصلة)",
        value="، ".join(f"{p:g}" for p in case["competitor_prices"]),
        key=f"c_comp_{v}",
    )

    b1, b2 = st.columns(2)
    do_calc = b1.button("✅ نعم، احسب", type="primary", width="stretch")
    do_back = b2.button("↩️ أريد أن أكمل الحوار", width="stretch")

    if do_back:
        go("chat")
    if do_calc:
        comps = [x for x in comp_txt.replace("،", ",").replace("٫", ".").split(",") if x.strip()]
        updates = {k: val for k, val in vals.items() if val is not None}
        updates["product_name"] = name or None
        updates["vat_mode"] = vat_choice
        updates["competitor_prices"] = comps
        unknown = [k for k, val in vals.items() if val is None and k not in A.REQUIRED]
        new_case, rejected = A.merge_updates(A.empty_case(), updates, unknown)
        miss = A.missing_required(new_case)
        if miss:
            st.error("أكمل الخانات المطلوبة: " + "، ".join(A.NUM_FIELDS[k][0] for k in miss))
        elif rejected:
            st.error("راجع هذه الخانات (قيمة غير صالحة): " + "، ".join(A.NUM_FIELDS[k][0] if k in A.NUM_FIELDS else k for k in rejected))
        else:
            ss.case = new_case
            analysis = A.analyze(new_case)
            ai_text = None
            if ss.calls < MAX_CALLS:
                try:
                    with st.spinner("أحسب وأكتب التوصية..."):
                        ai_text = llm.explain(client, model_explain, A.facts_for_llm(analysis))
                    ss.calls += 1
                except Exception as e:  # noqa: BLE001
                    ss.error = friendly_error(e)
            narrative, used_ai = A.safe_explanation(ai_text, analysis, new_case)
            ss.result = {"analysis": analysis, "narrative": narrative, "used_ai": used_ai}
            go("result")

# ----------------------------------------------------------------------
# النتيجة
# ----------------------------------------------------------------------
elif ss.stage == "result":
    r = ss.result
    a = r["analysis"]
    st.subheader("توصيتك")
    if a["impossible"]:
        st.error(r["narrative"])
    else:
        m1, m2, m3 = st.columns(3)
        m1.metric("ربحك من كل بيعة", f"{A.fmt(a['unit_profit'], 2)} ريال")
        m2.metric("أقل سعر لا تخسر عنده", f"{A.fmt(a['floor'], 2)} ريال")
        if a["action"] == "keep":
            m3.metric("سعر التجربة", "أبقِ سعرك")
        else:
            m3.metric("سعر التجربة المقترح", f"{A.fmt(a['test_price'], 2)} ريال", f"{a['price_change_pct']:+.0f}%", delta_color="off")
        st.markdown(r["narrative"])
        if not r["used_ai"]:
            st.caption("هذا الشرح مكتوب بقواعد ثابتة من أرقام المحرك.")

        with st.expander("تفاصيل الحساب"):
            rows = [{"البند": "سعر البيع", "المبلغ (ريال)": round(a["price"], 2)}]
            if a["vat_amount"] > 1e-9:
                rows.append({"البند": "ضريبة القيمة المضافة", "المبلغ (ريال)": -round(a["vat_amount"], 2)})
            for c in a["cost_rows"]:
                rows.append({"البند": c["name"], "المبلغ (ريال)": -round(c["amount"], 2)})
            rows.append({"البند": "الربح الفعلي", "المبلغ (ريال)": round(a["unit_profit"], 2)})
            st.markdown("**ربحك من البيعة الواحدة**")
            st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch")

            st.markdown("**ربحك الشهري عند أسعار مختلفة** (بحسب تقدير حساسية زبائنك)")
            sc = pd.DataFrame(
                {
                    "السعر": [round(x["price"], 2) for x in a["scenario_rows"]],
                    "المبيعات المتوقعة": [round(x["units"]) for x in a["scenario_rows"]],
                    "ربح البيعة": [round(x["unit_profit"], 2) for x in a["scenario_rows"]],
                    "الربح الشهري": [round(x["total_profit"]) for x in a["scenario_rows"]],
                }
            )
            st.dataframe(sc, hide_index=True, width="stretch")
            st.bar_chart(sc.set_index("السعر")["الربح الشهري"])
            if a["best_at_edge"]:
                st.caption("أفضل سعر وصل إلى حد ما جرّبناه (من −20% إلى +30%)، لذلك لا تتجاوز الخطوة المقترحة.")

            st.markdown("**هل تغيّر حساسية الزبائن التوصية؟**")
            sens = pd.DataFrame(
                {
                    "لو رفعت السعر 10% تنقص مبيعاتك": [f"{s['drop_pct']:.0f}%" for s in a["sensitivity"]],
                    "أفضل سعر": [round(s["best_price"], 2) for s in a["sensitivity"]],
                }
            )
            st.dataframe(sens, hide_index=True, width="stretch")
            if a["competitors"]:
                st.markdown("**المنافسون**")
                st.dataframe(
                    pd.DataFrame(
                        {
                            "المنافس": [c["name"] for c in a["competitors"]],
                            "سعره": [round(c["price"], 2) for c in a["competitors"]],
                            "ربحك لو بعت بسعره": [round(c["unit_profit"], 2) for c in a["competitors"]],
                            "الحالة": ["تحت حدّك الآمن" if c["below_floor"] else "ممكن" for c in a["competitors"]],
                        }
                    ),
                    hide_index=True,
                    width="stretch",
                )

        st.markdown("**ملخص تنسخه وتحتفظ به**")
        st.text_area("ملخص", A.summary_text(a), height=190, label_visibility="collapsed")

    if ss.error:
        st.caption("تنبيه: " + ss.error)
    b1, b2 = st.columns(2)
    if b1.button("✏️ عدّل الأرقام", width="stretch"):
        go("confirm")
    if b2.button("🔄 منتج جديد", width="stretch"):
        for k in ("messages", "case", "stage", "calls", "ver", "result", "error"):
            ss.pop(k, None)
        st.rerun()
    st.caption("التوصية تقدير مبني على أرقامك والافتراضات المذكورة، وليست ضماناً. جرّب التغيير أسبوعين وراقب النتيجة.")
