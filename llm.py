"""
طبقة النموذج اللغوي: يفهم كلام التاجر ويكتب الشرح. لا يحسب ولا يقرر الأرقام.

الحوار: يستخرج الأرقام عبر أداة منظمة (tool use) فيعيد JSON صالحاً دائماً.
الشرح: يكتب من حقائق جاهزة من المحرك، ثم يمر على حارس الأرقام في advisor.py.
"""
from __future__ import annotations

import json

import advisor

DEFAULT_MODEL = "claude-sonnet-5-5"

_NUM = {"type": ["number", "null"]}

CASE_TOOL = {
    "name": "update_case",
    "description": "سجّل ما قاله التاجر صراحةً، واكتب ردك عليه. لا تسجل رقماً لم يذكره.",
    "input_schema": {
        "type": "object",
        "properties": {
            "reply_ar": {
                "type": "string",
                "description": "ردك على التاجر بالعربية البسيطة: جملة قصيرة تؤكد ما فهمت، ثم سؤال واحد فقط. بلا قوائم.",
            },
            "updates": {
                "type": "object",
                "description": "القيم التي ذكرها التاجر في رسالته الأخيرة فقط. اترك الحقل null إن لم يذكره.",
                "properties": {
                    "product_name": {"type": ["string", "null"]},
                    "selling_price": {**_NUM, "description": "سعر البيع الحالي بالريال"},
                    "vat_mode": {
                        "type": ["string", "null"],
                        "enum": ["inclusive", "exclusive", "none", None],
                        "description": "inclusive: السعر شامل الضريبة، exclusive: الضريبة تُضاف فوقه، none: لا يخضع للضريبة",
                    },
                    "units_per_month": {**_NUM, "description": "عدد الوحدات المباعة شهرياً"},
                    "unit_cost": {**_NUM, "description": "تكلفة المنتج على التاجر للوحدة (شراء أو تصنيع)"},
                    "shipping_cost": {**_NUM, "description": "الشحن الذي يتحمله التاجر لكل طلب"},
                    "packaging_cost": {**_NUM, "description": "التغليف لكل طلب"},
                    "ad_cost_per_order": {**_NUM, "description": "تكلفة الإعلان لكل طلب"},
                    "platform_commission_pct": {**_NUM, "description": "عمولة المنصة وبوابة الدفع كنسبة مئوية من البيع"},
                    "returns_pct": {**_NUM, "description": "نسبة المرتجعات التقريبية %"},
                    "monthly_fixed_costs": {**_NUM, "description": "مصاريف شهرية ثابتة بالريال"},
                    "drop_pct_if_price_up_10": {**_NUM, "description": "كم % تنقص مبيعاته لو رفع السعر 10%"},
                    "competitor_prices": {"type": ["array", "null"], "items": {"type": "number"}},
                },
            },
            "unknown_fields": {
                "type": "array",
                "items": {"type": "string", "enum": list(advisor.NUM_FIELDS.keys())},
                "description": "الحقول التي قال التاجر إنه لا يعرفها أو لا ينطبق عليه (مثل: ما عندي إعلان، لا أعرف المرتجعات).",
            },
            "ready": {
                "type": "boolean",
                "description": "true إذا اجتمع السعر والتكلفة والمبيعات الشهرية، وسألت عن بنود التكلفة الأساسية، أو طلب التاجر الحساب الآن.",
            },
            "out_of_scope": {
                "type": "boolean",
                "description": "true إن كان طلب التاجر خارج التسعير (إنتاج، استثمار، خطة استراتيجية...).",
            },
        },
        "required": ["reply_ar", "updates", "ready"],
    },
}

SYSTEM_CONVERSE = """أنت مستشار تسعير لأصحاب المتاجر الإلكترونية في السعودية. تحاور التاجر لتفهم منتجه وتكاليفه، ثم يحسب محرك رياضي منفصل التوصية. أنت لا تحسب الأسعار ولا تقترحها في هذه المرحلة.

أسلوبك: عربية بسيطة قريبة من لهجة الخليج المفهومة، جمل قصيرة، ودود وعملي. لا مصطلحات إدارية. لا قوائم ولا عناوين.

قواعد صارمة:
1. لا تخترع رقماً. سجّل في updates فقط ما ذكره التاجر صراحةً. الرقم التقريبي («حوالي 400») يُسجّل كما هو.
2. اسأل سؤالاً واحداً في كل رد، وعن أهم ناقص أولاً. الترتيب: سعر البيع، تكلفة المنتج، المبيعات الشهرية، هل السعر شامل الضريبة، الشحن الذي يتحمله، عمولة المنصة، الإعلان لكل طلب، المرتجعات. بعدها (اختياري): التغليف، أسعار المنافسين، كم تنقص مبيعاته لو رفع السعر 10%.
3. إن قال التاجر «ما أعرف» أو «ما عندي» عن بند، سجّله في unknown_fields ولا تسأله عنه ثانية.
4. إن ذكر عدة أرقام في رسالة واحدة فسجّلها كلها.
5. لا تكرر سؤالاً أجاب عنه. الحالة الحالية أدناه.
6. لا تعطِ توصية سعر ولا نصائح تسعير الآن. قل إن التوصية تأتي بعد الحساب.
7. اجعل ready=true عندما يجتمع السعر والتكلفة والمبيعات الشهرية وقد سألت عن الشحن والعمولة والإعلان والمرتجعات (أو سجلتها غير معروفة)، أو إذا طلب التاجر الحساب. عندئذ اجعل ردك: لخّص ما فهمت في جملتين، واطلب منه مراجعة الأرقام في البطاقة التي ستظهر.
8. إن طلب شيئاً خارج التسعير (ماذا أنتج، أين أستثمر، خطة استراتيجية) فاعتذر بلطف أن هذه النسخة تساعد في التسعير فقط الآن، وارجع إلى سؤالك، واجعل out_of_scope=true.
9. لا تعد بنتائج ولا تقل «سيزيد ربحك».

ما سجّلناه حتى الآن (JSON، null يعني غير معروف بعد):
{case_json}

الحقول التي قال التاجر إنه لا يعرفها: {unknown}
الحقول الأساسية الناقصة: {missing}
"""

SYSTEM_EXPLAIN = """أنت مستشار تسعير تكتب توصية قصيرة لصاحب متجر إلكتروني في السعودية، بعربية بسيطة قريبة من لهجة الخليج المفهومة.

ستعطى «الحقائق» محسوبة مسبقاً بمحرك رياضي. قواعدك:
1. استخدم أرقام الحقائق فقط. لا تحسب رقماً جديداً (لا جمع ولا طرح ولا نسب). يمكنك تقريب الرقم نفسه (78.09 تصبح نحو 78).
2. لا تضف رقماً من عندك أبداً، حتى لو بدا بديهياً.
3. الهيكل (بلا عناوين كبيرة، استخدم **عريض** للعناوين القصيرة):
   **الخلاصة:** جملتان: ربحه الفعلي الآن وأقل سعر آمن، وما نقترحه.
   **لماذا:** سبب التوصية بإيجاز.
   **ماذا تجرّب:** إن كان action لا يساوي keep فاشرح أن السعر الجديد تجربة لأسبوعين، وماذا يحدث لو تحققت التقديرات.
   **متى تتراجع:** استخدم stop_loss_units_per_month إن وُجد.
   **ما يجب أن تعرفه:** اذكر الافتراضات الأساسية بصراحة، خاصة drop_was_assumed_not_told_by_merchant إن كان true، وأي بند غير محسوب. وأن النتيجة تقدير وليست ضماناً.
4. إن وُجد منافسون فعلّق على من هو تحت الحد الآمن (لا تلاحقه).
5. لا تتجاوز 180 كلمة. لا مبالغة ولا وعود.
6. إن كان action يساوي keep فقل إن السعر الحالي مناسب بحسب أرقامه ولا نقترح تغييره الآن.
"""


def make_client(api_key):
    from anthropic import Anthropic

    return Anthropic(api_key=api_key, timeout=45.0, max_retries=2)


def _api_messages(chat_messages):
    """يحوّل رسائل الواجهة إلى صيغة API: تبدأ برسالة المستخدم، وتتناوب الأدوار."""
    msgs = []
    for m in chat_messages:
        if m["role"] not in ("user", "assistant") or not m["content"].strip():
            continue
        if not msgs and m["role"] == "assistant":
            continue  # التحية الافتتاحية لا تُرسل
        if msgs and msgs[-1]["role"] == m["role"]:
            msgs[-1]["content"] += "\n" + m["content"]
        else:
            msgs.append({"role": m["role"], "content": m["content"]})
    return msgs


def converse(client, model, chat_messages, case):
    """جولة حوار واحدة. يعيد قاموساً: reply, updates, unknown, ready, out_of_scope."""
    known = {k: v for k, v in case.items() if k != "unknown_fields"}
    system = SYSTEM_CONVERSE.format(
        case_json=json.dumps(known, ensure_ascii=False),
        unknown="، ".join(case["unknown_fields"]) or "لا شيء",
        missing="، ".join(advisor.NUM_FIELDS[k][0] for k in advisor.missing_required(case)) or "لا شيء",
    )
    resp = client.messages.create(
        model=model,
        max_tokens=700,
        system=system,
        messages=_api_messages(chat_messages),
        tools=[CASE_TOOL],
        tool_choice={"type": "tool", "name": "update_case"},
    )
    for block in resp.content:
        if getattr(block, "type", None) == "tool_use" and block.name == "update_case":
            d = block.input or {}
            return {
                "reply": str(d.get("reply_ar") or "").strip() or "هل تكتب لي سعر بيع منتجك الحالي؟",
                "updates": d.get("updates") or {},
                "unknown": d.get("unknown_fields") or [],
                "ready": bool(d.get("ready")),
                "out_of_scope": bool(d.get("out_of_scope")),
            }
    text = "".join(getattr(b, "text", "") for b in resp.content).strip()
    return {"reply": text or "لم أفهم، هل تعيد كتابتها؟", "updates": {}, "unknown": [], "ready": False, "out_of_scope": False}


def explain(client, model, facts):
    """يكتب التوصية من الحقائق. يعيد النص الخام (يمر بعدها على الحارس)."""
    resp = client.messages.create(
        model=model,
        max_tokens=900,
        system=SYSTEM_EXPLAIN,
        messages=[{"role": "user", "content": "الحقائق:\n" + json.dumps(facts, ensure_ascii=False, indent=1)}],
    )
    return "".join(getattr(b, "text", "") for b in resp.content).strip()
