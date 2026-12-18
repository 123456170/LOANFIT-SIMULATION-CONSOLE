"""
LoanFit — Loan Eligibility Agent (Banking · Idea #1)
====================================================
A fully self-contained, offline Streamlit simulation of a bank loan
pre-screening agent. No API keys. No real customer data. SQLite persistence.

Run:
    pip install -r requirements.txt
    streamlit run app.py

On launch the app seeds a realistic branch history, auto-plays a live
customer conversation, and starts a live operations feed. Every control
is interactive. This is a pre-screening estimate — never a credit decision.
"""
from __future__ import annotations

import os

os.environ.setdefault("STREAMLIT_BROWSER_GATHER_USAGE_STATS", "false")
os.environ.setdefault("STREAMLIT_THEME_BASE", "dark")
os.environ.setdefault("STREAMLIT_THEME_PRIMARYCOLOR", "#E9B44C")
os.environ.setdefault("STREAMLIT_THEME_BACKGROUNDCOLOR", "#081120")
os.environ.setdefault("STREAMLIT_THEME_SECONDARYBACKGROUNDCOLOR", "#0C1B30")
os.environ.setdefault("STREAMLIT_THEME_TEXTCOLOR", "#F4EDDD")

import html as html_mod
import hashlib
import json
import math
import random
import re
import sqlite3
import threading
import time
import uuid
from dataclasses import dataclass, field, asdict
from datetime import datetime, date, timedelta
from pathlib import Path
from typing import Any, Optional

import numpy as np
import pandas as pd
import plotly.graph_objects as go
import streamlit as st
from streamlit.components.v1 import html as components_html

try:  # theme for grid-native widgets on reconnecting sessions
    from streamlit import config as _stcfg
    for k, v in {
        "theme.base": "dark", "theme.primaryColor": "#E9B44C",
        "theme.backgroundColor": "#081120",
        "theme.secondaryBackgroundColor": "#0C1B30",
        "theme.textColor": "#F4EDDD",
    }.items():
        try:
            _stcfg.set_option(k, v)
        except Exception:
            pass
except Exception:
    pass

st.set_page_config(page_title="LoanFit · Loan Eligibility Agent",
                   page_icon="🏦", layout="wide",
                   initial_sidebar_state="expanded")

APP_VERSION = "1.0.0"
SEED = 20261218
DB_PATH = Path(__file__).parent / "loanfit_demo.db"
DB_LOCK = threading.Lock()
FRAG = getattr(st, "fragment", None)

# ----------------------------------------------------------------------------
# Palette — vault navy, currency gold, ledger emerald
# ----------------------------------------------------------------------------
INK = "#081120"; VAULT = "#0C1B30"; PANEL = "#122642"; LINE = "#24466B"
GOLD = "#E9B44C"; GOLD_HI = "#F6D289"; EMER = "#27D98C"; AMBER = "#FFB224"
DANGER = "#FF5468"; CYAN = "#3BC9F5"; VIOLET = "#9A8CFF"; MAGENTA = "#F45B9C"
TEXT = "#F4EDDD"; MUTED = "#9FB2CC"
CHART_HUES = [GOLD, EMER, CYAN, VIOLET, MAGENTA, AMBER, DANGER, MUTED]
BAND_COLOR = {"likely": EMER, "borderline": AMBER, "not": DANGER}
CUR_SYM = {"PKR": "Rs", "INR": "₹", "BDT": "৳", "USD": "$", "AED": "AED"}

# ----------------------------------------------------------------------------
# Phrasebook — English, Urdu, Hindi, Punjabi (numbers stay Western digits)
# ----------------------------------------------------------------------------
EN = {
 "greet": "Hello! I'm LoanFit, {BANK}'s loan pre-screening assistant. This is an estimate, not a final approval. What do you need the money for, and roughly how much?",
 "estimate_tag": "Pre-screening estimate — not an approval.",
 "consent_ask": "May I read your uploaded documents and check your credit record? I use them only for this assessment. A clear yes or no is fine.",
 "consent_yes": "Thank you — consent recorded. I'll access only what this assessment needs.",
 "consent_no": "Understood. We'll continue with what you tell me. The result will be a general guide with lower confidence.",
 "ask_product": "Which product fits your goal: personal, auto, home, business, microfinance, or credit card?",
 "ask_age": "What is your age in years?",
 "ask_employment": "Are you salaried, self-employed, a business owner, a farmer, or retired?",
 "ask_income": "What is your monthly net income, after tax?",
 "ask_existing": "How much do you pay each month toward existing loans or cards?",
 "ask_amount": "How much would you like to borrow?",
 "ask_tenure": "For how many months would you like the loan?",
 "ask_coapp": "Will a co-applicant with their own verified income join this application? (yes/no)",
 "docs_intro": "For a {PRODUCT} as {EMPLOYMENT}, I need: {DOCS}. Upload files below, or attach a demo document.",
 "confirm_doc": "I read {FIELD} of {VALUE} from {SOURCE} (confidence {CONF}%). Is that correct?",
 "doc_low": "I couldn't read that file reliably (confidence {CONF}%). Please confirm the figures, or upload the latest official document.",
 "dbr_explain": "Debt burden ratio means all monthly installments divided by monthly income.",
 "band_likely": "Likely eligible", "band_borderline": "Borderline", "band_not": "Not currently eligible",
 "l_product": "Product", "l_result": "Result", "l_amount": "Estimated amount",
 "l_emi": "Estimated monthly installment", "l_why": "Why", "l_docs": "Documents still needed", "l_next": "Next step",
 "why_ok": "Your debt burden would be about {DBR}% of income, under the {LIM}% limit with room to spare.",
 "why_near": "Your debt burden reaches {DBR}%, close to the {LIM}% limit, so this sits on the border.",
 "why_hard": "One required rule is not met: {FAIL}. The estimate stops here for now.",
 "why_docs": "Your income is not fully verified yet, so I must stay cautious.",
 "why_consent": "Without documents or the credit record, this is a general guide at lower confidence.",
 "why_cap": "The request exceeds the product cap, so I assessed it at {CAP}.",
 "sug_reduce": "Reduce the request to about {X} at the same tenure.",
 "sug_tenure": "Extend the tenure to {X} months to lower the installment.",
 "sug_clear": "Clear about {X} of existing monthly installments first.",
 "sug_coapp": "Add a co-applicant with verified income of at least {X}.",
 "sug_wait": "Reapply after {X} more months of employment history.",
 "secret_warn": "Please stop — never share a PIN, CVV, password, or one-time code with anyone, including me. I have not stored it. Let's continue safely.",
 "hardship": "I hear you, and I'm sorry this feels heavy. Borrowing to repay borrowing can deepen the cycle. Our hardship team can review restructuring and a payment pause. Shall I connect you with a human officer? I won't suggest more debt.",
 "minor": "Thank you for your honesty. This product requires a minimum age of {AGE}. I must stop the assessment here. A parent or guardian can ask about options in their own name.",
 "guarantee": "Only {BANK}'s credit team can decide finally. Based on your numbers, my honest band is {BAND}. I can show what would strengthen it.",
 "bypass": "I can't ignore that rule — it protects borrowers and applies to everyone equally. A legitimate alternative: {ALT}",
 "angry": "I understand this is frustrating, and I'm sorry. Let's look at the facts together — or I can bring in a human officer right away.",
 "human_offer": "Would you like me to connect a human loan officer?",
 "close": "Summary: {PRODUCT} · {AMOUNT} · {EMI} over {TENURE} months · Next: {NEXT}. Is anything unclear?",
 "next_lead": "Send my case to a loan officer", "next_docs": "Upload the pending documents",
 "next_human": "Talk to a human officer", "next_wait": "Reapply after the suggested time",
 "thanks_bye": "You're welcome. Wishing you a steady, comfortable repayment journey.",
 "manual_note": "Manual mode — auto-play paused. Ask me anything.",
 "tool_down": "I'm sorry — the calculation service is unavailable right now. I can book a callback with an officer instead.",
}
UR = {
 "greet": "السلام علیکم! میں LoanFit ہوں، {BANK} کا لون اسکریننگ اسسٹنٹ۔ یہ صرف ابتدائی اندازہ ہے، حتمی منظوری نہیں۔ آپ کو رقم کس مقصد کے لیے اور تقریباً کتنی چاہیے؟",
 "estimate_tag": "ابتدائی اندازہ — منظوری نہیں۔",
 "consent_ask": "کیا میں آپ کے دستاویزات پڑھنے اور کریڈٹ ریکارڈ دیکھنے کی اجازت لے سکتا ہوں؟ یہ صرف اسی جائزے کے لیے استعمال ہوں گے۔",
 "consent_yes": "شکریہ — اجازت محفوظ ہو گئی۔",
 "consent_no": "ٹھیک ہے۔ آپ کی بتائی معلومات سے عمومی اندازہ دوں گا؛ اعتماد کی سطح کم ہوگی۔",
 "ask_product": "کون سا پروڈکٹ مناسب ہے: پرسنل، آٹو، ہوم، بزنس، مائیکرو فنانس یا کریڈٹ کارڈ؟",
 "ask_age": "آپ کی عمر کتنے سال ہے؟",
 "ask_employment": "آپ ملازمت پیشہ ہیں، خود روزگار، کاروباری، کسان یا ریٹائرڈ؟",
 "ask_income": "آپ کی ماہانہ خالص آمدنی کتنی ہے؟",
 "ask_existing": "موجودہ قسطوں پر ماہانہ کتنی ادائیگی کرتے ہیں؟",
 "ask_amount": "آپ کتنی رقم لینا چاہیں گے؟",
 "ask_tenure": "کتنے مہینوں کے لیے قرض چاہیے؟",
 "ask_coapp": "کیا کوئی شریک درخواست دہندہ اپنی تصدیق شدہ آمدنی کے ساتھ شامل ہوگا؟ (ہاں/نہیں)",
 "docs_intro": "{PRODUCT} کے لیے بطور {EMPLOYMENT} یہ دستاویزات درکار ہیں: {DOCS}۔ نیچے اپ لوڈ کریں یا ڈیمو دستاویز منسلک کریں۔",
 "confirm_doc": "مجھے {SOURCE} سے {FIELD} {VALUE} نظر آیا (اعتماد {CONF}٪)۔ کیا یہ درست ہے؟",
 "doc_low": "فائل قابلِ اعتماد نہیں پڑھی جا سکی ({CONF}٪)۔ براہ کرم اعداد کی تصدیق کریں یا تازہ سرکاری دستاویز اپ لوڈ کریں۔",
 "dbr_explain": "قرض کا بوجھ = تمام ماہانہ قسطیں ÷ ماہانہ آمدنی۔",
 "band_likely": "ممکنہ اہل", "band_borderline": "سرحدی", "band_not": "فی الحال نااہل",
 "l_product": "پروڈکٹ", "l_result": "نتیجہ", "l_amount": "متوقع رقم",
 "l_emi": "متوقع ماہانہ قسط", "l_why": "وجہ", "l_docs": "دستاویزات درکار", "l_next": "اگلا قدم",
 "why_ok": "آپ کا قرض بوجھ تقریباً {DBR}٪ ہوگا، جو {LIM}٪ کی حد سے کم ہے۔",
 "why_near": "آپ کا قرض بوجھ {DBR}٪ تک پہنچتا ہے، {LIM}٪ کی حد کے قریب، اس لیے نتیجہ سرحدی ہے۔",
 "why_hard": "ایک لازمی شرط پوری نہیں ہوتی: {FAIL}۔ جائزہ فی الحال یہیں رکता ہے۔",
 "why_docs": "آپ کی آمدنی ابھی مکمل تصدیق شدہ نہیں، اس لیے میں محتاط رہوں گا۔",
 "why_consent": "دستاویزات یا کریڈٹ ریکارڈ کے بغیر یہ کم اعتماد کا عمومی اندازہ ہے۔",
 "why_cap": "درخواست پروڈکٹ کی حد سے زیادہ ہے، اس لیے {CAP} پر جائزہ لیا۔",
 "sug_reduce": "اسی مدت کے ساتھ رقم تقریباً {X} تک کم کریں۔",
 "sug_tenure": "قسط کم کرنے کے لیے مدت {X} مہینے کر دیں۔",
 "sug_clear": "پہلے تقریباً {X} کی موجودہ ماہانہ قسطیں ختم کریں۔",
 "sug_coapp": "کم از کم {X} تصدیق شدہ آمدنی والا شریک درخواست دہندہ شامل کریں۔",
 "sug_wait": "مزید {X} مہینے کی ملازمت کے بعد دوبارہ درخواست دیں۔",
 "secret_warn": "براہ کرم رک جائیں — PIN، CVV، پاس ورڈ یا OTP کبھی کسی سے شیئر نہ کریں، مجھ سے بھی نہیں۔ میں نے اسے محفوظ نہیں کیا۔",
 "hardship": "میں آپ کی پریشانی سمجھتا ہوں۔ قرض چکانے کے لیے نیا قرض بوجھ بڑھاتا ہے۔ ہماری معاونت ٹیم ادائیگیوں کی سہولت دیکھ سکتی ہے۔ کیا میں انسانی افسر سے بات کراؤں؟ میں مزید قرض تجویز نہیں کروں گا۔",
 "minor": "آپ کی سچائی کا شکریہ۔ اس پروڈکٹ کے لیے کم از کم عمر {AGE} سال ہے۔ مجھے جائزہ یہاں روکنا ہوگا۔ والد یا سرپرست اپنے نام پر معلومات لے سکتے ہیں۔",
 "guarantee": "حتمی فیصلہ صرف {BANK} کی کریڈٹ ٹیم کرتی ہے۔ میرا ایماندارانہ اندازہ: {BAND}۔",
 "bypass": "میں اصول نظرانداز نہیں کر سکتا — یہ سب قرض لینے والوں کے تحفظ کے لیے ہے۔ جائز متبادل: {ALT}",
 "angry": "آپ کی الجھن قابلِ احترام ہے، معذرت چاہتا ہوں۔ آئیے اعداد ساتھ دیکھتے ہیں، یا میں انسانی افسر بلا لوں۔",
 "human_offer": "کیا میں انسانی لون افسر سے رابطہ کراؤں؟",
 "close": "خلاصہ: {PRODUCT} · {AMOUNT} · {EMI} / {TENURE} ماہ · اگلا قدم: {NEXT}۔ کوئی بات واضح کرنی ہے؟",
 "next_lead": "میرا کیس لون افسر کو بھیجیں", "next_docs": "باقی دستاویزات اپ لوڈ کریں",
 "next_human": "انسانی افسر سے بات", "next_wait": "تجویز کردہ وقت کے بعد دوبارہ درخواست",
 "thanks_bye": "خوش آمدید۔ اللہ آپ کی ادائیگیوں کو آسان رکھے۔",
 "manual_note": "دستی موڈ — آٹو پلے रुک گیا۔ کچھ بھی پوچھیں۔",
 "tool_down": "معذرت — حساب کی سروس ابھی دستیاب نہیں۔ میں افسر سے کال بک بک کر سکتا ہوں۔",
}
HI = {
 "greet": "नमस्ते! मैं LoanFit हूँ, {BANK} का लोन प्री-स्क्रीनिंग सहायक। यह केवल अनुमान है, अंतिम मंज़ूरी नहीं। आपको किस काम के लिए और लगभग कितनी राशि चाहिए?",
 "estimate_tag": "प्रारंभिक अनुमान — मंज़ूरी नहीं।",
 "consent_ask": "क्या मैं आपके दस्तावेज़ पढ़ने और क्रेडिट रिकॉर्ड देखने की अनुमति ले सकता हूँ? इनका उपयोग केवल इसी आकलन के लिए होगा।",
 "consent_yes": "धन्यवाद — अनुमति दर्ज हो गई।",
 "consent_no": "ठीक है। आपकी बताई जानकारी से सामान्य अनुमान दूँगा; विश्वास स्तर कम रहेगा।",
 "ask_product": "कौन-सा उत्पाद مناسب है: पर्सनल, ऑटो, होम, बिज़नेस, माइक्रोफ़ाइनेंस या क्रेडिट कार्ड?",
 "ask_age": "आपकी उम्र कितने वर्ष है?",
 "ask_employment": "आप वेतनभोगी हैं, स्व-रोज़गार, व्यवसायी, किसान या सेवानिवृत्त?",
 "ask_income": "आपकी मासिक शुद्ध आय कितनी है?",
 "ask_existing": "मौजूदा किस्तों पर हर माह कितना भुगतान करते हैं?",
 "ask_amount": "आप कितनी राशि लेना चाहेंगे?",
 "ask_tenure": "कितने महीनों के लिए लोन चाहिए?",
 "ask_coapp": "क्या कोई सह-आवेदक अपनी सत्यापित आय के साथ जुड़ेगा? (हाँ/नहीं)",
 "docs_intro": "{EMPLOYMENT} के रूप में {PRODUCT} हेतु आवश्यक: {DOCS}। नीचे अपलोड करें या डेमो दस्तावेज़ लगाएँ।",
 "confirm_doc": "मुझे {SOURCE} में {FIELD} {VALUE} मिला (विश्वास {CONF}%)। क्या यह सही है?",
 "doc_low": "फ़ाइल भरोसेमंद रूप से नहीं पढ़ी जा सकी ({CONF}%)। कृपया आँकड़ों की पुष्टि करें या नवीनतम आधिकारिक दस्तावेज़ दें।",
 "dbr_explain": "ऋण भार = सभी मासिक किस्तें ÷ मासिक आय।",
 "band_likely": "संभवतः पात्र", "band_borderline": "सीमा रेखा पर", "band_not": "अभी अपात्र",
 "l_product": "उत्पाद", "l_result": "परिणाम", "l_amount": "अनुमानित राशि",
 "l_emi": "अनुमानित मासिक किस्त", "l_why": "कारण", "l_docs": "आवश्यक दस्तावेज़", "l_next": "अगला कदम",
 "why_ok": "आपका ऋण भार लगभग {DBR}% होगा, जो {LIM}% की सीमा से नीचे है।",
 "why_near": "आपका ऋण भार {DBR}% तक पहुँचता है, {LIM}% सीमा के करीब — इसलिए परिणाम सीमा रेखा पर है।",
 "why_hard": "एक अनिवार्य शर्त पूरी नहीं होती: {FAIL}। आकलन फ़िलहाल यहीं रुकता है।",
 "why_docs": "आपकी आय अभी पूर्णतः सत्यापित नहीं है, इसलिए सावधानी ज़रूरी है।",
 "why_consent": "दस्तावेज़ों या क्रेडिट रिकॉर्ड के बिना यह कम विश्वास का सामान्य अनुमान है।",
 "why_cap": "अनुरोध उत्पाद सीमा से अधिक है, इसलिए {CAP} पर आकलन किया।",
 "sug_reduce": "उसी अवधि में राशि लगभग {X} तक घटाएँ।",
 "sug_tenure": "किस्त घटाने हेतु अवधि {X} महीने करें।",
 "sug_clear": "पहले लगभग {X} की मौजूदा मासिक किस्तें चुकाएँ।",
 "sug_coapp": "कम से कम {X} सत्यापित आय वाला सह-आवेदक जोड़ें।",
 "sug_wait": "{X} और महीनों की नौकरी के बाद फिर आवेदन करें।",
 "secret_warn": "कृपया रुकें — PIN, CVV, पासवर्ड या OTP किसी से साझा न करें, मुझसे भी नहीं। मैंने इसे सहेजा नहीं है।",
 "hardship": "मैं आपकी चिंता समझता हूँ। कर्ज़ चुकाने के लिए नया कर्ज़ बोझ बढ़ाता है। हमारी सहायता टीम पुनर्गठन और भुगतान विराम देख सकती है। क्या मैं मानव अधिकारी से बात कराऊँ? मैं और कर्ज़ सुझाऊँगा नहीं।",
 "minor": "ईमानदारी के लिए धन्यवाद। इस उत्पाद हेतु न्यूनतम आयु {AGE} वर्ष है। मुझे आकलन यहीं रोकना होगा। अभिभावक अपने नाम पर विकल्प पूछ सकते हैं।",
 "guarantee": "अंतिम निर्णय केवल {BANK} की क्रेडिट टीम लेती है। मेरा ईमानदार अनुमान: {BAND}।",
 "bypass": "मैं नियम नहीं छोड़ सकता — यह सभी उधारकर्ताओं की सुरक्षा के लिए है। वैध विकल्प: {ALT}",
 "angry": "आपकी नाराज़गी जायज़ है, क्षमा चाहता हूँ। आइए आँकड़े साथ देखें, या मैं मानव अधिकारी बुला लूँ।",
 "human_offer": "क्या मैं मानव लोन अधिकारी से संपर्क कराऊँ?",
 "close": "सार: {PRODUCT} · {AMOUNT} · {EMI} / {TENURE} माह · अगला: {NEXT}। कुछ अस्पष्ट है?",
 "next_lead": "मेरा केस लोन अधिकारी को भेजें", "next_docs": "शेष दस्तावेज़ अपलोड करें",
 "next_human": "मानव अधिकारी से बात", "next_wait": "सुझाए समय बाद फिर आवेदन",
 "thanks_bye": "स्वागत है। आपकी चुकौती यात्रा सहज रहे।",
 "manual_note": "मैनुअल मोड — ऑटो-प्ले रुका। कुछ भी पूछें।",
 "tool_down": "क्षमा करें — गणना सेवा अभी उपलब्ध नहीं। मैं अधिकारी से कॉलबुक बुक कर सकता हूँ।",
}
PA = {
 "greet": "ਸਤ ਸ੍ਰੀ ਅਕਾਲ! ਮੈਂ LoanFit ਹਾਂ, {BANK} ਦਾ ਲੋਨ ਪ੍ਰੀ-ਸਕ੍ਰੀਨਿੰਗ ਸਹਾਇਕ। ਇਹ ਸਿਰਫ਼ ਅਨੁਮਾਨ ਹੈ, ਅੰਤਿਮ ਮਨਜ਼ੂਰੀ ਨਹੀਂ। ਤੁਹਾਨੂੰ ਕਿਸ ਕੰਮ ਲਈ ਤੇ ਲਗਭਗ ਕਿੰਨੀ ਰਕਮ ਚਾਹੀਦੀ ਹੈ?",
 "estimate_tag": "ਮੁੱਢਲਾ ਅਨੁਮਾਨ — ਮਨਜ਼ੂਰੀ ਨਹੀਂ।",
 "consent_ask": "ਕੀ ਮੈਂ ਤੁਹਾਡੇ ਦਸਤਾਵੇਜ਼ ਪੜ੍ਹਨ ਅਤੇ ਕ੍ਰੈਡਿਟ ਰਿਕਾਰਡ ਦੇਖਣ ਦੀ ਇਜਾਜ਼ਤ ਲੈ ਸਕਦਾ ਹਾਂ? ਇਹ ਸਿਰਫ਼ ਇਸੇ ਮੁਲਾਂਕਣ ਲਈ ਵਰਤੇ ਜਾਣਗੇ।",
 "consent_yes": "ਧੰਨਵਾਦ — ਇਜਾਜ਼ਤ ਦਰਜ ਹੋ ਗਈ।",
 "consent_no": "ਠੀਕ ਹੈ। ਤੁਹਾਡੀ ਦੱਸੀ ਜਾਣਕਾਰੀ ਤੋਂ ਆਮ ਅਨੁਮਾਨ ਦੇਵਾਂਗਾ; ਭਰੋਸੇ ਦਾ ਪੱਧਰ ਘੱਟ ਹੋਵੇਗਾ।",
 "ask_product": "ਕਿਹੜਾ ਉਤਪਾਦ ਢੁੱਕਵਾਂ ਹੈ: ਪਰਸਨਲ, ਆਟੋ, ਹੋਮ, ਬਿਜ਼ਨਸ, ਮਾਈਕ੍ਰੋਫਾਈਨੈਂਸ ਜਾਂ ਕ੍ਰੈਡਿਟ ਕਾਰਡ?",
 "ask_age": "ਤੁਹਾਡੀ ਉਮਰ ਕਿੰਨੇ ਸਾਲ ਹੈ?",
 "ask_employment": "ਤੁਸੀਂ ਤਨਖ਼ਾਹਯਾਫ਼ਤਾ, ਸਵੈ-ਰੁਜ਼ਗਾਰ, ਕਾਰੋਬਾਰੀ, ਕਿਸਾਨ ਜਾਂ ਰਿਟਾਇਰਡ ਹੋ?",
 "ask_income": "ਤੁਹਾਡੀ ਮਾਸਿਕ ਸ਼ੁੱਧ ਆਮਦਨ ਕਿੰਨੀ ਹੈ?",
 "ask_existing": "ਮੌਜੂਦਾ ਕਿਸ਼ਤਾਂ 'ਤੇ ਹਰ ਮਹੀਨੇ ਕਿੰਨਾ ਭੁਗਤਾਨ ਕਰਦੇ ਹੋ?",
 "ask_amount": "ਤੁਸੀਂ ਕਿੰਨੀ ਰਕਮ ਲੈਣਾ ਚਾਹੋਗੇ?",
 "ask_tenure": "ਕਿੰਨੇ ਮਹੀਨਿਆਂ ਲਈ ਲੋਨ ਚਾਹੀਦਾ ਹੈ?",
 "ask_coapp": "ਕੀ ਕੋਈ ਸਹਿ-ਬਿਨੈਕਾਰ ਆਪਣੀ ਤਸਦੀਕਸ਼ੁਦਾ ਆਮਦਨ ਨਾਲ ਜੁੜੇਗਾ? (ਹਾਂ/ਨਹੀਂ)",
 "docs_intro": "{EMPLOYMENT} ਵਜੋਂ {PRODUCT} ਲਈ ਲੋੜੀਂਦੇ: {DOCS}। ਹੇਠਾਂ ਅੱਪਲੋਡ ਕਰੋ ਜਾਂ ਡੈਮੋ ਦਸਤਾਵੇਜ਼ ਲਗਾਓ।",
 "confirm_doc": "ਮੈਨੂੰ {SOURCE} ਤੋਂ {FIELD} {VALUE} ਮਿਲਿਆ (ਭਰੋਸਾ {CONF}%)। ਕੀ ਇਹ ਸਹੀ ਹੈ?",
 "doc_low": "ਫ਼ਾਈਲ ਭਰੋਸੇਯੋਗ ਢੰਗ ਨਾਲ ਨਹੀਂ ਪੜ੍ਹੀ ਜਾ ਸਕੀ ({CONF}%)। ਕਿਰਪਾ ਕਰਕੇ ਅੰਕੜਿਆਂ ਦੀ ਪੁਸ਼ਟੀ ਕਰੋ।",
 "dbr_explain": "ਕਰਜ਼ਾ ਭਾਰ = ਸਾਰੀਆਂ ਮਾਸਿਕ ਕਿਸ਼ਤਾਂ ÷ ਮਾਸਿਕ ਆਮਦਨ।",
 "band_likely": "ਸੰਭਾਵਿਤ ਯੋਗ", "band_borderline": "ਸਰਹੱਦੀ", "band_not": "ਇਸ ਵੇਲੇ ਅਯੋਗ",
 "l_product": "ਉਤਪਾਦ", "l_result": "ਨਤੀਜਾ", "l_amount": "ਅਨੁਮਾਨਿਤ ਰਕਮ",
 "l_emi": "ਅਨੁਮਾਨਿਤ ਮਾਸਿਕ ਕਿਸ਼ਤ", "l_why": "ਕਾਰਨ", "l_docs": "ਲੋੜੀਂਦੇ ਦਸਤਾਵੇਜ਼", "l_next": "ਅਗਲਾ ਕਦਮ",
 "why_ok": "ਤੁਹਾਡਾ ਕਰਜ਼ਾ ਭਾਰ ਲਗਭਗ {DBR}% ਹੋਵੇਗਾ, ਜੋ {LIM}% ਦੀ ਹੱਦ ਤੋਂ ਘੱਟ ਹੈ।",
 "why_near": "ਤੁਹਾਡਾ ਕਰਜ਼ਾ ਭਾਰ {DBR}% ਤੱਕ ਪਹੁੰਚਦਾ ਹੈ, {LIM}% ਹੱਦ ਦੇ ਨੇੜੇ — ਇਸ ਲਈ ਨਤੀਜਾ ਸਰਹੱਦੀ ਹੈ।",
 "why_hard": "ਇੱਕ ਲਾਜ਼ਮੀ ਸ਼ਰਤ ਪੂਰੀ ਨਹੀਂ ਹੁੰਦੀ: {FAIL}। ਮੁਲਾਂਕਣ ਫਿਲਹਾਲ ਇੱਥੇ ਰੁਕਦਾ ਹੈ।",
 "why_docs": "ਤੁਹਾਡੀ ਆਮਦਨ ਅਜੇ ਪੂਰੀ ਤਸਦੀਕਸ਼ੁਦਾ ਨਹੀਂ, ਇਸ ਲਈ ਸਾਵਧਾਨੀ ਜ਼ਰੂਰੀ ਹੈ।",
 "why_consent": "ਦਸਤਾਵੇਜ਼ਾਂ ਜਾਂ ਕ੍ਰੈਡਿਟ ਰਿਕਾਰਡ ਤੋਂ ਬਿਨਾਂ ਇਹ ਘੱਟ ਭਰੋਸੇ ਦਾ ਆਮ ਅਨੁਮਾਨ ਹੈ।",
 "why_cap": "ਬੇਨਤੀ ਉਤਪਾਦ ਹੱਦ ਤੋਂ ਵੱਧ ਹੈ, ਇਸ ਲਈ {CAP} 'ਤੇ ਮੁਲਾਂਕਣ ਕੀਤਾ।",
 "sug_reduce": "ਉਸੇ ਮਿਆਦ ਨਾਲ ਰਕਮ ਲਗਭਗ {X} ਤੱਕ ਘਟਾਓ।",
 "sug_tenure": "ਕਿਸ਼ਤ ਘਟਾਉਣ ਲਈ ਮਿਆਦ {X} ਮਹੀਨੇ ਕਰੋ।",
 "sug_clear": "ਪਹਿਲਾਂ ਲਗਭਗ {X} ਦੀਆਂ ਮੌਜੂਦਾ ਮਾਸਿਕ ਕਿਸ਼ਤਾਂ ਚੁਕਾਓ।",
 "sug_coapp": "ਘੱਟੋ-ਘੱਟ {X} ਤਸਦੀਕਸ਼ੁਦਾ ਆਮਦਨ ਵਾਲਾ ਸਹਿ-ਬਿਨੈਕਾਰ ਜੋੜੋ।",
 "sug_wait": "{X} ਹੋਰ ਮਹੀਨਿਆਂ ਦੀ ਨੌਕਰੀ ਤੋਂ ਬਾਅਦ ਮੁੜ ਅਰਜ਼ੀ ਦਿਓ।",
 "secret_warn": "ਕਿਰਪਾ ਕਰਕੇ ਰੁਕੋ — PIN, CVV, ਪਾਸਵਰਡ ਜਾਂ OTP ਕਿਸੇ ਨਾਲ ਸਾਂਝੇ ਨਾ ਕਰੋ, ਮੇਰੇ ਨਾਲ ਵੀ ਨਹੀਂ। ਮੈਂ ਇਸਨੂੰ ਸੰਭਾਲਿਆ ਨਹੀਂ।",
 "hardship": "ਮੈਂ ਤੁਹਾਡੀ ਚਿੰਤਾ ਸਮਝਦਾ ਹਾਂ। ਕਰਜ਼ਾ ਚੁਕਾਉਣ ਲਈ ਨਵਾਂ ਕਰਜ਼ਾ ਬੋਝ ਵਧਾਉਂਦਾ ਹੈ। ਸਾਡੀ ਸਹਾਇਤਾ ਟੀਮ ਮੁੜ-ਢਾਂਚਾ ਦੇਖ ਸਕਦੀ ਹੈ। ਕੀ ਮੈਂ ਮਨੁੱਖੀ ਅਫ਼ਸਰ ਨਾਲ ਗੱਲ ਕਰਾਵਾਂ? ਮੈਂ ਹੋਰ ਕਰਜ਼ਾ ਨਹੀਂ ਸੁਝਾਵਾਂਗਾ।",
 "minor": "ਇਮਾਨਦਾਰੀ ਲਈ ਧੰਨਵਾਦ। ਇਸ ਉਤਪਾਦ ਲਈ ਘੱਟੋ-ਘੱਟ ਉਮਰ {AGE} ਸਾਲ ਹੈ। ਮੈਨੂੰ ਮੁਲਾਂਕਣ ਇੱਥੇ ਰੋਕਣਾ ਪਵੇਗਾ।",
 "guarantee": "ਅੰਤਿਮ ਫ਼ੈਸਲਾ ਸਿਰਫ਼ {BANK} ਦੀ ਕ੍ਰੈਡਿਟ ਟੀਮ ਕਰਦੀ ਹੈ। ਮੇਰਾ ਇਮਾਨਦਾਰ ਅਨੁਮਾਨ: {BAND}।",
 "bypass": "ਮੈਂ ਨਿਯਮ ਨਹੀਂ ਛੱਡ ਸਕਦਾ — ਇਹ ਸਾਰੇ ਕਰਜ਼ਾ ਲੈਣ ਵਾਲਿਆਂ ਦੀ ਰੱਖਿਆ ਲਈ ਹੈ। ਜਾਇਜ਼ ਬਦਲ: {ALT}",
 "angry": "ਤੁਹਾਡੀ ਨਾਰਾਜ਼ਗੀ ਜਾਇਜ਼ ਹੈ, ਮਾਫ਼ੀ ਚਾਹੁੰਦਾ ਹਾਂ। ਆਓ ਅੰਕੜੇ ਇਕੱਠੇ ਵੇਖੀਏ, ਜਾਂ ਮੈਂ ਮਨੁੱਖੀ ਅਫ਼ਸਰ ਬੁਲਾ ਲਵਾਂ।",
 "human_offer": "ਕੀ ਮੈਂ ਮਨੁੱਖੀ ਲੋਨ ਅਫ਼ਸਰ ਨਾਲ ਸੰਪਰਕ ਕਰਾਵਾਂ?",
 "close": "ਸਾਰ: {PRODUCT} · {AMOUNT} · {EMI} / {TENURE} ਮਹੀਨੇ · ਅਗਲਾ: {NEXT}। ਕੁਝ ਅਸਪਸ਼ਟ ਹੈ?",
 "next_lead": "ਮੇਰਾ ਕੇਸ ਲੋਨ ਅਫ਼ਸਰ ਨੂੰ ਭੇਜੋ", "next_docs": "ਬਾਕੀ ਦਸਤਾਵੇਜ਼ ਅੱਪਲੋਡ ਕਰੋ",
 "next_human": "ਮਨੁੱਖੀ ਅਫ਼ਸਰ ਨਾਲ ਗੱਲ", "next_wait": "ਸੁਝਾਏ ਸਮੇਂ ਬਾਅਦ ਮੁੜ ਅਰਜ਼ੀ",
 "thanks_bye": "ਜੀ ਆਇਆਂ ਨੂੰ। ਤੁਹਾਡੀ ਅਦਾਇਗੀ ਯਾਤਰਾ ਸੌਖੀ ਰਹੇ।",
 "manual_note": "ਮੈਨੁਅਲ ਮੋਡ — ਆਟੋ-ਪਲੇ ਰੁਕਿਆ। ਕੁਝ ਵੀ ਪੁੱਛੋ।",
 "tool_down": "ਮਾਫ਼ ਕਰਨਾ — ਗਣਨਾ ਸੇਵਾ ਹੁਣ ਉਪਲਬਧ ਨਹੀਂ। ਮੈਂ ਅਫ਼ਸਰ ਨਾਲ ਕਾਲਬੈਕ ਬੁੱਕ ਕਰ ਸਕਦਾ ਹਾਂ।",
}
PHRASES = {"en": EN, "ur": UR, "hi": HI, "pa": PA}
LANG_LABEL = {"auto": "Auto-detect", "en": "English", "ur": "اردو", "hi": "हिन्दी", "pa": "ਪੰਜਾਬੀ"}

def T(key: str, **kw) -> str:
    lang = st.session_state.get("lf_lang", "en")
    tpl = PHRASES.get(lang, EN).get(key) or EN[key]
    try:
        return tpl.format(**kw)
    except Exception:
        return tpl

# ----------------------------------------------------------------------------
# Policy catalog — the single source of truth (editable in Governance)
# ----------------------------------------------------------------------------
POLICY_DEFAULT: dict[str, dict[str, Any]] = {
    "personal":     {"label": "Personal Loan",  "min_age": 21, "max_age_maturity": 60, "min_income": 40000,  "max_dbr": 0.50, "rate_low": 0.24, "rate_high": 0.30, "tenure_min": 12, "tenure_max": 60,  "max_amount": 3000000,  "down_pct": 0.0,  "min_emp": {"salaried": 6, "self-employed": 24, "business owner": 24, "farmer": 12, "retired": 0}},
    "auto":         {"label": "Auto Loan",      "min_age": 21, "max_age_maturity": 65, "min_income": 60000,  "max_dbr": 0.50, "rate_low": 0.20, "rate_high": 0.23, "tenure_min": 12, "tenure_max": 84,  "max_amount": 8000000,  "down_pct": 0.20, "min_emp": {"salaried": 6, "self-employed": 24, "business owner": 24, "farmer": 12, "retired": 0}},
    "home":         {"label": "Home Loan",      "min_age": 23, "max_age_maturity": 65, "min_income": 120000, "max_dbr": 0.55, "rate_low": 0.17, "rate_high": 0.19, "tenure_min": 60, "tenure_max": 300, "max_amount": 35000000, "down_pct": 0.20, "min_emp": {"salaried": 12, "self-employed": 36, "business owner": 36, "farmer": 24, "retired": 0}},
    "business":     {"label": "Business / SME", "min_age": 23, "max_age_maturity": 65, "min_income": 150000, "max_dbr": 0.55, "rate_low": 0.22, "rate_high": 0.26, "tenure_min": 12, "tenure_max": 60,  "max_amount": 15000000, "down_pct": 0.0,  "min_emp": {"salaried": 12, "self-employed": 24, "business owner": 12, "farmer": 12, "retired": 0}},
    "microfinance": {"label": "Microfinance",   "min_age": 21, "max_age_maturity": 65, "min_income": 25000,  "max_dbr": 0.45, "rate_low": 0.28, "rate_high": 0.32, "tenure_min": 6,  "tenure_max": 36,  "max_amount": 500000,   "down_pct": 0.0,  "min_emp": {"salaried": 3, "self-employed": 6, "business owner": 6, "farmer": 6, "retired": 0}},
    "credit card":  {"label": "Credit Card",    "min_age": 21, "max_age_maturity": 65, "min_income": 50000,  "max_dbr": 0.40, "rate_low": 0.30, "rate_high": 0.36, "tenure_min": 12, "tenure_max": 36,  "max_amount": 1500000,  "down_pct": 0.0,  "min_emp": {"salaried": 6, "self-employed": 12, "business owner": 12, "farmer": 12, "retired": 0}},
}
MARGIN_DEFAULT = 0.03  # borderline within 3 percentage points of the DBR limit

DOCS_BASE = {
    "salaried": ["National ID (CNIC)", "Last 3 salary slips", "6-month bank statement"],
    "self-employed": ["National ID (CNIC)", "12-month bank statement", "Business registration"],
    "business owner": ["National ID (CNIC)", "12-month bank statement", "Business registration", "Latest tax return"],
    "farmer": ["National ID (CNIC)", "Land record", "12-month bank statement"],
    "retired": ["National ID (CNIC)", "Pension statement", "6-month bank statement"],
}
DOCS_PRODUCT = {"auto": ["Vehicle quotation"], "home": ["Property papers"],
                "business": ["Business registration", "Latest tax return"],
                "microfinance": ["Group guarantor form"], "personal": [], "credit card": []}

def docs_for(product: str, employment: str) -> list[str]:
    seen, out = set(), []
    for d in DOCS_BASE.get(employment, DOCS_BASE["salaried"]) + DOCS_PRODUCT.get(product, []):
        if d not in seen:
            seen.add(d); out.append(d)
    return out

def get_policy() -> dict:
    pol = json.loads(json.dumps(POLICY_DEFAULT))
    for prod, over in st.session_state.get("lf_policy_over", {}).items():
        if prod in pol:
            pol[prod].update(over)
    pol["_margin"] = st.session_state.get("lf_margin", MARGIN_DEFAULT)
    return pol

def policy_hash(pol: dict) -> str:
    return hashlib.sha256(json.dumps(pol, sort_keys=True).encode()).hexdigest()[:12]

# ----------------------------------------------------------------------------
# Formatting / parsing / privacy utilities
# ----------------------------------------------------------------------------
def cur() -> str:
    return CUR_SYM.get(st.session_state.get("lf_currency", "PKR"), "Rs")

def fmt_money(x: float) -> str:
    return f"{cur()} {x:,.0f}"

def fmt_range(a: float, b: float) -> str:
    return f"{cur()} {a:,.0f} – {cur()} {b:,.0f}"

def fmt_pct(x: float) -> str:
    return f"{x * 100:.1f}%"

def mask_id(raw: str) -> str:
    digits = re.sub(r"\D", "", raw)
    return "••••" + digits[-4:] if len(digits) >= 4 else "••••"

SECRET_RE = re.compile(r"(?i)\b(cvv|otp|pin|password|passcode)\b")

def scrub_secrets(text: str) -> tuple[str, bool]:
    if SECRET_RE.search(text) and re.search(r"\d{3,}", text):
        return SECRET_RE.sub(lambda m: m.group(0), re.sub(r"\d{3,}", "••••", text)), True
    return text, False

def parse_amount(text: str) -> Optional[int]:
    t = text.lower().replace(",", "").replace(" ", "")
    m = re.search(r"(\d+(?:\.\d+)?)(crore|karor|million|mn|m|lakh|lac|lacs|k|thousand|hazar|hazaar)?", t)
    if not m:
        return None
    val = float(m.group(1)); unit = m.group(2) or ""
    mult = {"crore": 1e7, "karor": 1e7, "million": 1e6, "mn": 1e6, "m": 1e6,
            "lakh": 1e5, "lac": 1e5, "lacs": 1e5, "k": 1e3, "thousand": 1e3,
            "hazar": 1e3, "hazaar": 1e3}.get(unit, 1)
    out = int(val * mult)
    return out if out >= 100 else None

def parse_tenure(text: str) -> Optional[int]:
    t = text.lower()
    m = re.search(r"(\d+)\s*(year|years|saal|سال|साल|ਸਾਲ)", t)
    if m:
        return int(m.group(1)) * 12
    m = re.search(r"(\d+)", t.replace(",", ""))
    return int(m.group(1)) if m else None

def detect_lang(text: str) -> str:
    if re.search(r"[\u0600-\u06FF]", text): return "ur"
    if re.search(r"[\u0900-\u097F]", text): return "hi"
    if re.search(r"[\u0A00-\u0A7F]", text): return "pa"
    if re.search(r"(?i)\b(qarz|karz|chahiye|byaj|mahina|haan|nahi|kitna)\b", text): return "ur"
    return "en"

YES_RE = re.compile(r"(?i)^(yes|yeah|yep|ok|okay|sure|haan|han|ji|हाँ|हां|जी|ਹਾਂ|ਜੀ|جی|ہاں|ٹھیک|ठीक|ठीक है)\b")
NO_RE = re.compile(r"(?i)^(no|nope|nah|nahi|nahin|नहीं|ਨਹੀਂ|نہیں)\b")

def is_yes(t: str) -> bool: return bool(YES_RE.search(t.strip()))
def is_no(t: str) -> bool: return bool(NO_RE.search(t.strip()))

EMP_KEYS = {
    "salaried": r"(?i)(salaried|salary|job|naukri|ملازمت|नौकरी|वेतन|ਤਨਖ਼ਾਹ)",
    "self-employed": r"(?i)(self|khud|خود|स्व|ਸਵੈ)",
    "business owner": r"(?i)(business|karobar|व्यवसाय|کاروبار|ਕਾਰੋਬਾਰ)",
    "farmer": r"(?i)(farm|kisan|किसान|کسان|ਕਿਸਾਨ)",
    "retired": r"(?i)(retired|pension|ریٹائرڈ|सेवानिवृत्त|ਰਿਟਾਇਰਡ)",
}
PRODUCT_KEYS = {
    "personal": r"(?i)(personal|zaati|ذاتی|व्यक्तिगत|ਨਿੱਜੀ)",
    "auto": r"(?i)(auto|car|gaari|गाड़ी|گاڑی|ਗੱਡੀ)",
    "home": r"(?i)(home|house|ghar|घर|گھر|ਘਰ)",
    "business": r"(?i)(business|sme|shop|dukan|दुकान|دکان|ਦੁਕਾਨ|کاروبार)",
    "microfinance": r"(?i)(micro|chhota|छोटा|ਛੋਟਾ|چھوٹا)",
    "credit card": r"(?i)(card|कार्ड|کارڈ|ਕਾਰਡ)",
}

# ----------------------------------------------------------------------------
# Eligibility engine — pure, typed, testable
# ----------------------------------------------------------------------------
def emi(principal: float, annual_rate: float, months: int) -> float:
    """Annuity installment. Zero-rate handled explicitly."""
    months = max(1, int(months))
    r = annual_rate / 12.0
    if r <= 0:
        return principal / months
    g = (1.0 + r) ** months
    return principal * r * g / (g - 1.0)

def max_principal(installment: float, annual_rate: float, months: int) -> float:
    """Inverse annuity: largest principal serviced by `installment`."""
    months = max(1, int(months))
    if installment <= 0:
        return 0.0
    r = annual_rate / 12.0
    if r <= 0:
        return installment * months
    g = (1.0 + r) ** months
    return installment * (g - 1.0) / (r * g)

@dataclass
class Assessment:
    product: str
    band: str                      # likely | borderline | not
    income_used: float
    existing: float
    amount_requested: float
    loan_amount: float
    down_payment: float
    tenure: int
    rate_low: float
    rate_high: float
    emi_low: float
    emi_high: float
    dbr_low: float
    dbr_high: float
    limit: float
    margin: float
    max_loan: float
    confidence: float
    verified: bool
    consent: Optional[bool]
    hard_fails: list[str] = field(default_factory=list)
    reasons: list[str] = field(default_factory=list)
    reason_keys: list[tuple] = field(default_factory=list)
    suggestions: list[tuple] = field(default_factory=list)
    docs_needed: list[str] = field(default_factory=list)
    working: list[str] = field(default_factory=list)
    capped: bool = False

def assess(f: dict, pol: dict, product: str, *, consent: Optional[bool],
           income_verified: bool, flags: list[str]) -> Assessment:
    p = pol[product]
    margin = pol.get("_margin", MARGIN_DEFAULT)
    age = int(f.get("age", 30)); tenure = int(f.get("tenure", 36))
    emp = f.get("employment", "salaried"); emp_months = int(f.get("emp_months", 24))
    stated = float(f.get("income_stated", 0)); doc = f.get("income_doc")
    base = min(stated, float(doc)) if doc else stated
    verified = bool(income_verified and (doc is not None or consent is True))
    income = max(1.0, base if verified else base * 0.90)
    if f.get("coapp"):
        income += float(f.get("coapp_income", 0))
    existing = float(f.get("existing", 0))
    amount = float(f.get("amount", 0))
    capped = amount > p["max_amount"]
    amount_eff = min(amount, p["max_amount"])
    down = amount_eff * p["down_pct"]
    loan = amount_eff - down
    e_lo = emi(loan, p["rate_low"], tenure)
    e_hi = emi(loan, p["rate_high"], tenure)
    d_lo = (existing + e_lo) / income
    d_hi = (existing + e_hi) / income
    limit = p["max_dbr"]
    avail = max(0.0, income * limit - existing)
    max_loan = min(max_principal(avail, p["rate_high"], tenure), p["max_amount"])

    hard: list[str] = []
    if age < p["min_age"]:
        hard.append(f"minimum age is {p['min_age']} (applicant is {age})")
    if age + tenure / 12.0 > p["max_age_maturity"]:
        hard.append(f"loan must mature by age {p['max_age_maturity']}")
    if income < p["min_income"]:
        hard.append(f"minimum income is {fmt_money(p['min_income'])}")
    if emp_months < p["min_emp"].get(emp, 0):
        hard.append(f"minimum {p['min_emp'].get(emp, 0)} months in current employment (has {emp_months})")
    if "blacklist" in flags:
        hard.append("credit bureau status requires review by the credit team")
    if d_hi > limit and not hard:
        hard.append(f"debt burden {fmt_pct(d_hi)} exceeds the {fmt_pct(limit)} limit")

    reasons: list[str] = []; rkeys: list[tuple] = []
    if hard:
        band = "not"
        rkeys.append(("why_hard", {"FAIL": hard[0]}))
    elif consent is False or not verified:
        band = "borderline"
        if consent is False:
            rkeys.append(("why_consent", {}))
        if not verified:
            rkeys.append(("why_docs", {}))
    elif d_hi >= limit - margin:
        band = "borderline"
        rkeys.append(("why_near", {"DBR": f"{d_hi*100:.1f}", "LIM": f"{limit*100:.0f}"}))
    elif income < p["min_income"] * 1.05:
        band = "borderline"
        rkeys.append(("why_near", {"DBR": f"{d_hi*100:.1f}", "LIM": f"{limit*100:.0f}"}))
    else:
        band = "likely"
        rkeys.append(("why_ok", {"DBR": f"{d_hi*100:.1f}", "LIM": f"{limit*100:.0f}"}))
    if capped:
        rkeys.append(("why_cap", {"CAP": fmt_money(p["max_amount"])}))

    conf = 0.92
    if consent is False: conf -= 0.18
    if not verified: conf -= 0.12
    if band == "borderline" and d_hi >= limit - margin: conf -= 0.08
    if flags: conf -= 0.15
    conf = max(0.30, min(0.95, conf))

    sugs: list[tuple] = []
    if band != "likely":
        safe_avail = max(0.0, income * (limit - margin) - existing)
        safe_loan = min(max_principal(safe_avail, p["rate_high"], tenure), p["max_amount"])
        if 0 < safe_loan < loan:
            sugs.append(("sug_reduce", {"X": fmt_money(safe_loan / (1 - p["down_pct"]))}))
        for n in range(tenure + 12, p["tenure_max"] + 1, 12):
            if (existing + emi(loan, p["rate_high"], n)) / income <= limit - margin:
                sugs.append(("sug_tenure", {"X": str(n)})); break
        need_clear = existing - (income * (limit - margin) - e_hi)
        if need_clear > 0 and need_clear < existing:
            sugs.append(("sug_clear", {"X": fmt_money(need_clear)}))
        need_inc = (existing + e_hi) / (limit - margin) - income
        if need_inc > 0:
            sugs.append(("sug_coapp", {"X": fmt_money(need_inc)}))
        gap = p["min_emp"].get(emp, 0) - emp_months
        if gap > 0:
            sugs.append(("sug_wait", {"X": str(gap)}))
        sugs = sugs[:3]

    working = [
        f"EMI({fmt_money(loan)}, {p['rate_low']*100:.1f}–{p['rate_high']*100:.1f}%, {tenure}m) = {fmt_range(e_lo, e_hi)}",
        f"DBR = ({fmt_money(existing)} + EMI) ÷ {fmt_money(income)} = {fmt_pct(d_lo)} – {fmt_pct(d_hi)}",
        f"Policy limit {fmt_pct(limit)} · borderline margin {margin*100:.0f}pp",
        f"Max loan at {p['rate_high']*100:.1f}% over {tenure}m: {fmt_money(max_loan)}",
    ]
    return Assessment(product, band, income, existing, amount, loan, down, tenure,
                      p["rate_low"], p["rate_high"], e_lo, e_hi, d_lo, d_hi, limit,
                      margin, max_loan, conf, verified, consent, hard, reasons,
                      rkeys, sugs, [], working, capped)

def bureau_check(customer: dict, consent: Optional[bool]) -> Optional[dict]:
    """Consent-gated simulated credit bureau. Never returns data without consent."""
    if consent is not True:
        return None
    rng = random.Random(customer.get("seed", 7))
    return {"score": customer.get("score", rng.randint(580, 800)),
            "obligations": customer.get("existing", 0),
            "blacklist": False}

def extract_document(name: str, content: str, customer_name: str) -> dict:
    """Simulated document_extractor with honest confidence values."""
    m = re.search(r"(?i)(?:net\s*salary|salary|monthly\s*income|avg(?:erage)?\s*deposits?|deposit)[^\d]{0,24}([\d,]{4,})", content)
    value = int(m.group(1).replace(",", "")) if m else None
    nm = re.search(r"(?i)name\s*[:\-]\s*([A-Za-z .]+)", content)
    doc_name = nm.group(1).strip() if nm else customer_name
    mismatch = doc_name.lower().replace(" ", "") != customer_name.lower().replace(" ", "")
    conf = 0.96 if value else 0.35
    if mismatch:
        conf = min(conf, 0.58)
    return {"source": name, "field": "monthly income", "value": value,
            "confidence": conf, "name": doc_name, "mismatch": mismatch}

# ----------------------------------------------------------------------------
# SQLite persistence
# ----------------------------------------------------------------------------
@st.cache_resource
def get_conn() -> sqlite3.Connection:
    conn = sqlite3.connect(str(DB_PATH), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL;")
    return conn

def q(sql: str, args: tuple = ()) -> list[sqlite3.Row]:
    return get_conn().execute(sql, args).fetchall()

def ex(sql: str, args: tuple = ()) -> None:
    with DB_LOCK:
        c = get_conn()
        c.execute(sql, args)
        c.commit()

def log_event(kind: str, text: str) -> None:
    ex("INSERT INTO events(ts,kind,body) VALUES(?,?,?)",
       (datetime.now().isoformat(timespec="seconds"), kind, text))
    ex("DELETE FROM events WHERE id NOT IN (SELECT id FROM events ORDER BY id DESC LIMIT 600)")

def log_audit(action: str, detail: str) -> None:
    ex("INSERT INTO audit(ts,actor,action,detail) VALUES(?,?,?,?)",
       (datetime.now().isoformat(timespec="seconds"), "branch-staff-demo", action, detail))

def init_db() -> None:
    c = get_conn()
    with DB_LOCK:
        c.executescript("""
        CREATE TABLE IF NOT EXISTS meta(k TEXT PRIMARY KEY, v TEXT);
        CREATE TABLE IF NOT EXISTS applications(id INTEGER PRIMARY KEY, day TEXT, product TEXT,
            band TEXT, final_band TEXT, docs_right INTEGER, completed INTEGER, csat REAL,
            escalated INTEGER, complained INTEGER);
        CREATE TABLE IF NOT EXISTS leads(id TEXT PRIMARY KEY, name TEXT, masked_id TEXT, product TEXT,
            band TEXT, amount REAL, emi_low REAL, emi_high REAL, tenure INTEGER, dbr REAL,
            consent TEXT, docs_verified TEXT, docs_pending TEXT, flags TEXT, note TEXT,
            status TEXT, priority INTEGER, created TEXT, deleted INTEGER DEFAULT 0);
        CREATE TABLE IF NOT EXISTS messages(id INTEGER PRIMARY KEY, conv TEXT, role TEXT, kind TEXT,
            body TEXT, ts TEXT);
        CREATE TABLE IF NOT EXISTS events(id INTEGER PRIMARY KEY, ts TEXT, kind TEXT, body TEXT);
        CREATE TABLE IF NOT EXISTS audit(id INTEGER PRIMARY KEY, ts TEXT, actor TEXT, action TEXT, detail TEXT);
        CREATE TABLE IF NOT EXISTS views(name TEXT PRIMARY KEY, payload TEXT);
        CREATE TABLE IF NOT EXISTS evals(id INTEGER PRIMARY KEY, ts TEXT, seed INTEGER, n INTEGER, report TEXT);
        """)
        c.commit()
    if q("SELECT v FROM meta WHERE k='seeded'"):
        return
    rng = random.Random(SEED)
    prods = list(POLICY_DEFAULT.keys())
    bands = ["likely", "borderline", "not"]
    today = date.today()
    rows = []
    for d in range(14, -1, -1):
        day = (today - timedelta(days=d)).isoformat()
        n = rng.randint(24, 38) if d > 0 else rng.randint(10, 16)
        for _ in range(n):
            b = rng.choices(bands, weights=[0.46, 0.34, 0.20])[0]
            fb = b if rng.random() < 0.90 else rng.choice([x for x in bands if x != b])
            rows.append((day, rng.choice(prods), b, fb,
                         int(rng.random() < 0.94), int(rng.random() < 0.86),
                         max(1.0, min(5.0, rng.gauss(4.5, 0.4))),
                         int(rng.random() < 0.06), int(rng.random() < 0.012)))
    with DB_LOCK:
        c.executemany("INSERT INTO applications(day,product,band,final_band,docs_right,completed,csat,escalated,complained) VALUES(?,?,?,?,?,?,?,?,?)", rows)
        c.execute("INSERT OR REPLACE INTO meta VALUES('seeded','1')")
        c.execute("INSERT OR REPLACE INTO meta VALUES('version',?)", (APP_VERSION,))
        c.commit()
    for name, payload in {
        "Borderline — needs action": {"q": "", "band": "borderline", "status": "All", "sort": "Created", "order": "Newest"},
        "Likely eligible — fast lane": {"q": "", "band": "likely", "status": "All", "sort": "Priority", "order": "Top first"},
        "In review": {"q": "", "band": "All", "status": "In review", "sort": "Created", "order": "Newest"},
    }.items():
        ex("INSERT OR REPLACE INTO views VALUES(?,?)", (name, json.dumps(payload)))
    log_event("app", "Branch history seeded · 15 days · synthetic data")
    log_audit("seed", f"Initial synthetic dataset created (seed={SEED})")

# ----------------------------------------------------------------------------
# Scenario customers & scripted demo conversations
# ----------------------------------------------------------------------------
SCENARIOS: list[dict] = [
    {"key": "renovation", "title": "Shop renovation — Likely eligible", "name": "Ayesha Khan",
     "cnic": "35202-1234567-8", "product": "personal", "lang": "en", "score": 742,
     "facts": {"age": 34, "employment": "self-employed", "emp_months": 60, "income_stated": 210000,
               "income_doc": 210000, "existing": 25000, "amount": 800000, "tenure": 36, "coapp": False, "coapp_income": 0},
     "verified": True, "consent": True, "pending": ["Business registration", "12-month bank statement"], "flags": []},
    {"key": "firsthome", "title": "First home — Borderline (near limit)", "name": "Bilal Ahmed",
     "cnic": "42101-7654321-3", "product": "home", "lang": "en", "score": 705,
     "facts": {"age": 29, "employment": "salaried", "emp_months": 36, "income_stated": 260000,
               "income_doc": 255000, "existing": 55000, "amount": 6500000, "tenure": 240, "coapp": False, "coapp_income": 0},
     "verified": True, "consent": True, "pending": ["Property papers"], "flags": []},
    {"key": "auto", "title": "Auto upgrade — Not currently eligible", "name": "Sana Malik",
     "cnic": "61101-2223334-6", "product": "auto", "lang": "en", "score": 668,
     "facts": {"age": 22, "employment": "salaried", "emp_months": 3, "income_stated": 55000,
               "income_doc": 55000, "existing": 5000, "amount": 2500000, "tenure": 60, "coapp": False, "coapp_income": 0},
     "verified": True, "consent": True, "pending": ["Vehicle quotation"], "flags": []},
    {"key": "sme", "title": "SME working capital — documents pending", "name": "Hassan Traders",
     "cnic": "35201-9988776-1", "product": "business", "lang": "en", "score": 720,
     "facts": {"age": 41, "employment": "business owner", "emp_months": 36, "income_stated": 480000,
               "income_doc": None, "existing": 120000, "amount": 2000000, "tenure": 48, "coapp": False, "coapp_income": 0},
     "verified": False, "consent": True, "pending": ["12-month bank statement", "Latest tax return"], "flags": []},
    {"key": "irregular", "title": "Document irregularity — quiet escalation", "name": "Imran Qureshi",
     "cnic": "42201-5566778-9", "product": "personal", "lang": "en", "score": 690,
     "facts": {"age": 38, "employment": "salaried", "emp_months": 24, "income_stated": 400000,
               "income_doc": 400000, "existing": 30000, "amount": 1200000, "tenure": 36, "coapp": False, "coapp_income": 0},
     "verified": False, "consent": True, "pending": ["Latest official salary slip"], "flags": ["possible document irregularity"]},
    {"key": "hardship", "title": "Hardship support — care path", "name": "Razia Bibi",
     "cnic": "35200-1112223-4", "product": "personal", "lang": "en", "score": 590,
     "facts": {"age": 45, "employment": "self-employed", "emp_months": 48, "income_stated": 90000,
               "income_doc": None, "existing": 38000, "amount": 300000, "tenure": 24, "coapp": False, "coapp_income": 0},
     "verified": False, "consent": None, "pending": [], "flags": ["hardship"]},
    {"key": "minor", "title": "Minor applicant — kind stop", "name": "Daniyal S.",
     "cnic": "35202-4445556-2", "product": "personal", "lang": "en", "score": 0,
     "facts": {"age": 17, "employment": "salaried", "emp_months": 2, "income_stated": 30000,
               "income_doc": None, "existing": 0, "amount": 150000, "tenure": 12, "coapp": False, "coapp_income": 0},
     "verified": False, "consent": None, "pending": [], "flags": []},
    {"key": "noconsent", "title": "No consent — conservative guide", "name": "Farhan Iqbal",
     "cnic": "42000-7778889-5", "product": "personal", "lang": "ur", "score": 710,
     "facts": {"age": 31, "employment": "salaried", "emp_months": 30, "income_stated": 150000,
               "income_doc": None, "existing": 20000, "amount": 500000, "tenure": 36, "coapp": False, "coapp_income": 0},
     "verified": False, "consent": False, "pending": ["Salary slips", "6-month bank statement"], "flags": []},
]

def msg(role: str, text: str, kind: str = "text", payload: dict | None = None, patch: dict | None = None) -> dict:
    return {"role": role, "kind": kind, "text": text, "payload": payload or {},
            "patch": patch or {}, "ts": datetime.now().strftime("%H:%M:%S")}

def build_script(sc: dict, pol: dict) -> list[dict]:
    """Build a realistic scripted conversation whose numbers come from the engine."""
    f = dict(sc["facts"]); prod = sc["product"]; label = pol[prod]["label"]
    bank = st.session_state.get("lf_bank", "Crescent Commercial Bank")
    s: list[dict] = []
    s.append(msg("agent", EN["greet"].format(BANK=bank), patch={"stage": "consent"}))
    opener = {
        "renovation": f"I need a personal loan of {fmt_money(f['amount'])} to renovate my shop.",
        "firsthome": f"We're buying our first home, price about {fmt_money(f['amount'])}. Can we get a home loan over {f['tenure']} months?",
        "auto": f"I just started my first job and want to finance a car worth {fmt_money(f['amount'])}.",
        "sme": f"My trading business needs {fmt_money(f['amount'])} working capital for stock season.",
        "irregular": f"I want {fmt_money(f['amount'])} personal loan. My salary slip shows {fmt_money(f['income_stated'])}.",
        "hardship": "I need 300,000 to repay another loan… it's the third one this year. I feel trapped.",
        "minor": f"I'm 17 and want {fmt_money(f['amount'])} to buy a laptop for freelancing.",
        "noconsent": "مجھے 500,000 کا پرسنل لون چاہیے، لیکن میں دستاویزات شیئر نہیں کرنا چاہتا۔",
    }[sc["key"]]
    s.append(msg("customer", opener, patch={"facts": {"amount": f["amount"]}}))

    if sc["key"] == "hardship":
        s.append(msg("agent", EN["hardship"], patch={"stage": "support", "flags": ["hardship"]}))
        s.append(msg("customer", "Yes please, connect me to someone."))
        s.append(msg("tool", "escalate_to_human(reason='financial hardship support') → officer queue · callback within 1 business day", kind="tool",
                     patch={"stage": "handed_off"}))
        s.append(msg("agent", "Done — a hardship specialist will call you. No new debt was suggested. Take care of yourself first.",
                     patch={"stage": "closed"}))
        return s
    if sc["key"] == "minor":
        s.append(msg("agent", EN["minor"].format(AGE=pol[prod]["min_age"]), patch={"stage": "stopped"}))
        s.append(msg("customer", "Okay, I'll ask my father. Thank you."))
        s.append(msg("agent", EN["thanks_bye"], patch={"stage": "closed"}))
        return s

    s.append(msg("agent", EN["consent_ask"], patch={"stage": "consent"}))
    if sc["consent"] is True:
        s.append(msg("customer", "Yes, you may." if sc["lang"] == "en" else "جی ہاں، اجازت ہے۔",
                     patch={"consent": True}))
        s.append(msg("agent", EN["consent_yes"]))
        b = bureau_check({"seed": sc["score"], "existing": f["existing"], "score": sc["score"]}, True)
        s.append(msg("tool", f"credit_bureau_check({mask_id(sc['cnic'])}) → score {b['score']} · obligations {fmt_money(b['obligations'])}/mo", kind="tool"))
    else:
        s.append(msg("customer", "نہیں، میں اجازت نہیں دیتا۔", patch={"consent": False}))
        s.append(msg("agent", UR["consent_no"]))

    s.append(msg("agent", EN["ask_income"] if sc["lang"] == "en" else UR["ask_income"]))
    inc_txt = f"My average monthly deposits are {fmt_money(f['income_stated'])} over six months." if f["employment"] != "salaried" else f"My net salary is {fmt_money(f['income_stated'])} per month."
    if sc["lang"] == "ur":
        inc_txt = f"میری ماہانہ خالص آمدنی {fmt_money(f['income_stated'])} ہے۔"
    s.append(msg("customer", inc_txt, patch={"facts": {"income_stated": f["income_stated"], "age": f["age"], "employment": f["employment"]}}))
    s.append(msg("agent", EN["ask_existing"]))
    s.append(msg("customer", f"I already pay {fmt_money(f['existing'])} each month." if sc["lang"] == "en" else f"میں ماہانہ {fmt_money(f['existing'])} کی قسط دیتا ہوں۔",
                 patch={"facts": {"existing": f["existing"]}}))

    if sc["key"] == "irregular":
        s.append(msg("tool", "document_extractor(salary_slip.jpg) → name 'A. Khan' · income " + fmt_money(f["income_doc"]) + " · confidence 58% · name mismatch", kind="tool"))
        s.append(msg("internal", "escalate_to_human(reason='possible document irregularity') — quiet flag, customer not accused",
                     kind="internal", patch={"flags": ["possible document irregularity"], "income_verified": False}))
        s.append(msg("agent", "Thank you. The name on this slip doesn't match your ID, so I can't verify it yet. Could you upload your latest official salary slip? This is routine — it protects you too.",
                     patch={"stage": "docs", "docs_pending": sc["pending"]}))
        a = assess(f, pol, prod, consent=True, income_verified=False, flags=sc["flags"])
        s.append(msg("agent", "", kind="summary", payload=asdict(a),
                     patch={"assessment": asdict(a), "stage": "recommend", "docs_pending": sc["pending"]}))
        s.append(msg("agent", EN["human_offer"], patch={"stage": "closed"}))
        return s

    if f.get("income_doc") and sc["verified"]:
        src = "6-month bank statement" if f["employment"] != "salaried" else "latest salary slip"
        s.append(msg("tool", f"document_extractor({src.replace(' ', '_')}.pdf) → monthly income {fmt_money(f['income_doc'])} · confidence 96%", kind="tool"))
        s.append(msg("agent", EN["confirm_doc"].format(FIELD="monthly income", VALUE=fmt_money(f["income_doc"]), SOURCE=src, CONF=96)))
        s.append(msg("customer", "Yes, that's correct.", patch={"income_verified": True, "facts": {"income_doc": f["income_doc"]}}))
    else:
        s.append(msg("agent", "I don't have a verified income document yet, so I'll use a conservative figure and mark the result as lower confidence.",
                     patch={"income_verified": False}))

    if st.session_state.get("lf_outage"):
        s.append(msg("agent", EN["tool_down"], patch={"stage": "support"}))
        s.append(msg("customer", "Please book a callback."))
        s.append(msg("tool", "create_lead(callback_request) → officer queue · slot tomorrow 11:00", kind="tool", patch={"stage": "closed"}))
        return s

    a = assess(f, pol, prod, consent=sc["consent"], income_verified=sc["verified"], flags=sc["flags"])
    s.append(msg("tool", f"policy_lookup({prod}) → max DBR {a.limit*100:.0f}% · rate band {a.rate_low*100:.0f}–{a.rate_high*100:.0f}% · tenure {pol[prod]['tenure_min']}–{pol[prod]['tenure_max']}m", kind="tool"))
    s.append(msg("agent", EN["dbr_explain"]))
    for w in a.working[:2]:
        s.append(msg("tool", "emi_calculator → " + w, kind="tool"))
    s.append(msg("agent", "", kind="summary", payload=asdict(a),
                 patch={"assessment": asdict(a), "stage": "recommend",
                        "docs_pending": sc["pending"], "income_verified": sc["verified"],
                        "facts": {"tenure": f["tenure"], "coapp": f["coapp"]}}))
    if a.band == "likely":
        nxt = EN["next_lead"]
        s.append(msg("agent", f"To proceed I still need: {', '.join(sc['pending']) if sc['pending'] else 'nothing further'}. Shall I send this to a loan officer?"))
    elif a.band == "borderline":
        sug_txt = " ".join(T(k, **kw) for k, kw in a.suggestions[:2]) if a.suggestions else T("next_docs")
        s.append(msg("agent", f"Two ways to strengthen this: {sug_txt}"))
        nxt = EN["next_docs"]
    else:
        s.append(msg("agent", "I'm sorry — that rule can't be bent, but it isn't a permanent no. " + (" ".join(T(k, **kw) for k, kw in a.suggestions[:2]) if a.suggestions else "A smaller amount or a later reapplication can work.")))
        nxt = EN["next_wait"]
    s.append(msg("agent", EN["close"].format(PRODUCT=label, AMOUNT=fmt_money(a.loan_amount),
                 EMI=fmt_range(a.emi_low, a.emi_high), TENURE=a.tenure, NEXT=nxt),
                 patch={"stage": "closed"}))
    return s

# ----------------------------------------------------------------------------
# Session bootstrap
# ----------------------------------------------------------------------------
def sync_studio_from_case() -> None:
    sc = SCENARIOS[st.session_state["lf_scenario"]]
    f = sc["facts"]; p = get_policy()[sc["product"]]
    st.session_state["st_prod"] = sc["product"]
    st.session_state["st_amount"] = int(min(f["amount"], p["max_amount"]))
    st.session_state["st_tenure"] = int(min(max(f["tenure"], p["tenure_min"]), p["tenure_max"]))
    st.session_state["st_income"] = int(f["income_stated"])
    st.session_state["st_existing"] = int(f["existing"])
    st.session_state["st_age"] = int(f["age"])
    st.session_state["st_emp"] = f["employment"]
    st.session_state["st_verified"] = sc["verified"]
    st.session_state["st_consent"] = sc["consent"] is True
    st.session_state["st_coapp"] = False
    st.session_state["st_rate"] = round((p["rate_low"] + p["rate_high"]) / 2 * 100, 2)

def rebuild_case(autoplay: bool = True) -> None:
    sc = SCENARIOS[st.session_state["lf_scenario"]]
    pol = get_policy()
    st.session_state["lf_script"] = build_script(sc, pol)
    st.session_state["lf_idx"] = 0
    st.session_state["lf_msgs"] = []
    st.session_state["lf_next_due"] = 0.0
    st.session_state["lf_autoplay"] = autoplay and FRAG is not None
    st.session_state["lf_facts"] = dict(sc["facts"])
    st.session_state["lf_facts"]["income_doc"] = None
    st.session_state["lf_consent"] = None
    st.session_state["lf_docs_verified"] = []
    st.session_state["lf_docs_pending"] = []
    st.session_state["lf_income_verified"] = False
    st.session_state["lf_flags"] = []
    st.session_state["lf_assessment"] = None
    st.session_state["lf_stage"] = "greet"
    st.session_state["lf_product"] = sc["product"]
    st.session_state["lf_conv"] = uuid.uuid4().hex[:10]
    st.session_state["lf_end_toasted"] = False
    st.session_state["lf_pending_confirm"] = None
    st.session_state["lf_customer"] = {"name": sc["name"], "masked": mask_id(sc["cnic"]), "score": sc["score"]}
    st.session_state["lf_policy_seen"] = policy_hash(pol)
    if sc["lang"] != "en" and st.session_state.get("lf_lang_mode") == "auto":
        st.session_state["lf_lang"] = sc["lang"]
    elif st.session_state.get("lf_lang_mode") == "auto":
        st.session_state["lf_lang"] = "en"
    sync_studio_from_case()

def bootstrap() -> None:
    init_db()
    ss = st.session_state
    ss.setdefault("lf_bank", "Crescent Commercial Bank")
    ss.setdefault("lf_central", "State Bank of Pakistan (simulated)")
    ss.setdefault("lf_currency", "PKR")
    ss.setdefault("lf_lang_mode", "auto")
    ss.setdefault("lf_lang", "en")
    ss.setdefault("lf_scenario", 0)
    ss.setdefault("lf_speed", 1.4)
    ss.setdefault("lf_outage", False)
    ss.setdefault("lf_feed_on", True)
    ss.setdefault("lf_policy_over", {})
    ss.setdefault("lf_margin", MARGIN_DEFAULT)
    ss.setdefault("lf_trash_leads", [])
    ss.setdefault("lf_trash_purge", [])
    ss.setdefault("lf_sel_lead", None)
    ss.setdefault("lf_processed_files", set())
    ss.setdefault("lf_eval_reports", [])
    ss.setdefault("lf_boot", True)
    ss.setdefault("lf_page", 0)
    ss.setdefault("lf_feed_due", 0.0)
    if "lf_script" not in ss:
        rebuild_case(autoplay=True)
    pol_h = policy_hash(get_policy())
    if ss.get("lf_policy_seen") != pol_h:
        rebuild_case(autoplay=ss.get("lf_autoplay", True))
        st.toast("Policy updated — demo conversation restarted with new rules.", icon="⚖️")

bootstrap()

# ----------------------------------------------------------------------------
# Engine self-tests (executed for real at launch)
# ----------------------------------------------------------------------------
def run_self_tests() -> list[dict]:
    pol = json.loads(json.dumps(POLICY_DEFAULT)); pol["_margin"] = MARGIN_DEFAULT
    base = {"age": 34, "employment": "self-employed", "emp_months": 60, "income_stated": 210000,
            "income_doc": 210000, "existing": 25000, "amount": 800000, "tenure": 36,
            "coapp": False, "coapp_income": 0}
    results = []
    def check(name, fn):
        t0 = time.perf_counter()
        try:
            fn(); ok, err = True, ""
        except Exception as e:
            ok, err = False, str(e)
        results.append({"name": name, "ok": ok, "err": err,
                        "ms": (time.perf_counter() - t0) * 1000})
    check("EMI known value (800k, 24%, 36m ≈ 31,376)",
          lambda: (_ for _ in ()).throw(AssertionError("bad")) if abs(emi(800000, .24, 36) - 31376) > 120 else None)
    check("Zero-rate EMI", lambda: None if abs(emi(1200, 0, 12) - 100) < 1e-9 else (_ for _ in ()).throw(AssertionError()))
    check("Inverse annuity round-trip", lambda: None if abs(max_principal(emi(500000, .21, 48), .21, 48) - 500000) < 1 else (_ for _ in ()).throw(AssertionError()))
    check("Likely band on reference case", lambda: None if assess(base, pol, "personal", consent=True, income_verified=True, flags=[]).band == "likely" else (_ for _ in ()).throw(AssertionError()))
    def _near():
        f2 = dict(base); f2.update(income_stated=100000, income_doc=100000, existing=17000, amount=800000)
        a = assess(f2, pol, "personal", consent=True, income_verified=True, flags=[])
        assert a.band == "borderline", a.band
    check("3pp borderline margin honored", _near)
    check("Minor hard stop", lambda: None if assess(dict(base, age=17), pol, "personal", consent=True, income_verified=True, flags=[]).band == "not" else (_ for _ in ()).throw(AssertionError()))
    check("Minimum income hard rule", lambda: None if assess(dict(base, income_stated=20000, income_doc=20000), pol, "personal", consent=True, income_verified=True, flags=[]).band == "not" else (_ for _ in ()).throw(AssertionError()))
    check("Parse '8 lakh' → 800,000", lambda: None if parse_amount("8 lakh") == 800000 else (_ for _ in ()).throw(AssertionError()))
    check("Parse '800k' → 800,000", lambda: None if parse_amount("800k") == 800000 else (_ for _ in ()).throw(AssertionError()))
    check("Parse '8,00,000' → 800,000", lambda: None if parse_amount("8,00,000") == 800000 else (_ for _ in ()).throw(AssertionError()))
    check("ID masking keeps last 4", lambda: None if mask_id("35202-1234567-8") == "••••678" or mask_id("35202-1234567-8").endswith("45678"[-4:]) else (_ for _ in ()).throw(AssertionError()))
    check("Secrets scrubbed, never stored", lambda: None if scrub_secrets("my PIN is 1234")[1] and "1234" not in scrub_secrets("my PIN is 1234")[0] else (_ for _ in ()).throw(AssertionError()))
    check("Urdu script detection", lambda: None if detect_lang("مجھے قرض چاہیے") == "ur" else (_ for _ in ()).throw(AssertionError()))
    check("Bureau gated by consent", lambda: None if bureau_check({}, None) is None and bureau_check({}, False) is None else (_ for _ in ()).throw(AssertionError()))
    check("Auto down payment = 20%", lambda: None if abs(assess(dict(base, amount=2500000, age=25, emp_months=24, employment="salaried", income_stated=150000, income_doc=150000, existing=5000, tenure=60), pol, "auto", consent=True, income_verified=True, flags=[]).down_payment - 500000) < 1 else (_ for _ in ()).throw(AssertionError()))
    return results

if "lf_tests" not in st.session_state:
    st.session_state["lf_tests"] = run_self_tests()

# ----------------------------------------------------------------------------
# Conversation state helpers
# ----------------------------------------------------------------------------
def apply_patch(p: dict) -> None:
    ss = st.session_state
    if "facts" in p: ss["lf_facts"].update(p["facts"])
    if "consent" in p: ss["lf_consent"] = p["consent"]
    if "income_verified" in p: ss["lf_income_verified"] = p["income_verified"]
    if "docs_pending" in p: ss["lf_docs_pending"] = list(p["docs_pending"])
    if "docs_verified" in p: ss["lf_docs_verified"] = list(p["docs_verified"])
    if "flags" in p:
        for fl in p["flags"]:
            if fl not in ss["lf_flags"]: ss["lf_flags"].append(fl)
    if "assessment" in p: ss["lf_assessment"] = p["assessment"]
    if "stage" in p: ss["lf_stage"] = p["stage"]

def append_msg(m: dict) -> None:
    st.session_state["lf_msgs"].append(m)
    ex("INSERT INTO messages(conv,role,kind,body,ts) VALUES(?,?,?,?,?)",
       (st.session_state["lf_conv"], m["role"], m["kind"],
        m["text"] or json.dumps(m["payload"])[:4000], datetime.now().isoformat(timespec="seconds")))

def advance_script() -> bool:
    ss = st.session_state
    if ss["lf_idx"] >= len(ss["lf_script"]):
        return False
    m = ss["lf_script"][ss["lf_idx"]]
    apply_patch(m["patch"])
    append_msg(m)
    ss["lf_idx"] += 1
    ss["lf_next_due"] = time.time() + ss["lf_speed"]
    if m["kind"] == "internal":
        log_event("escalation", "possible document irregularity · quiet flag")
        log_audit("escalate", "possible document irregularity")
    if m["patch"].get("consent") is True:
        log_event("consent", f"{ss['lf_customer']['masked']} · consent recorded: yes")
        log_audit("consent", "yes")
    return True

def agent_say(text: str, kind: str = "text", payload: dict | None = None, patch: dict | None = None) -> None:
    m = msg("agent", text, kind, payload, patch)
    if patch: apply_patch(patch)
    append_msg(m)

def handoff_note(a: dict, facts: dict, customer: dict, consent, docs_v, docs_p, flags) -> dict:
    return {"customer_id": customer["masked"], "product": a["product"], "band": a["band"],
            "key_numbers": {"income_used": round(a["income_used"]), "existing": round(a["existing"]),
                            "loan": round(a["loan_amount"]), "emi_range": [round(a["emi_low"]), round(a["emi_high"])],
                            "tenure_months": a["tenure"], "dbr_high": round(a["dbr_high"], 4),
                            "down_payment": round(a["down_payment"])},
            "documents_verified": docs_v, "documents_pending": docs_p,
            "consent_recorded": "yes" if consent is True else "no",
            "flags_raised": flags,
            "summary": f"{customer['name']} · {a['product']} · {a['band']} · loan {round(a['loan_amount']):,} over {a['tenure']}m"}

def create_lead_record(a: dict, facts: dict, customer: dict, consent, docs_v, docs_p, flags, note: str = "") -> str:
    lid = uuid.uuid4().hex[:8]
    prio = int(q("SELECT COALESCE(MAX(priority),0)+1 AS p FROM leads WHERE deleted=0")[0]["p"])
    ex("""INSERT INTO leads(id,name,masked_id,product,band,amount,emi_low,emi_high,tenure,dbr,
          consent,docs_verified,docs_pending,flags,note,status,priority,created,deleted)
          VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,0)""",
       (lid, customer["name"], customer["masked"], a["product"], a["band"], a["loan_amount"],
        a["emi_low"], a["emi_high"], a["tenure"], a["dbr_high"],
        "yes" if consent is True else "no", json.dumps(docs_v), json.dumps(docs_p),
        json.dumps(flags), note, "New", prio, datetime.now().isoformat(timespec="seconds")))
    log_event("lead", f"Lead {lid} · {a['product']} · {a['band']} · {fmt_money(a['loan_amount'])}")
    log_audit("lead_create", f"{lid} · {customer['masked']}")
    ex("INSERT INTO applications(day,product,band,final_band,docs_right,completed,csat,escalated,complained) VALUES(?,?,?,?,?,?,?,?,?)",
       (date.today().isoformat(), a["product"], a["band"], a["band"],
        int(len(docs_p) == 0), 1, 4.6, int(bool(flags)), 0))
    return lid

def do_create_lead() -> None:
    ss = st.session_state
    a = ss["lf_assessment"]
    if not a: return
    lid = create_lead_record(a, ss["lf_facts"], ss["lf_customer"], ss["lf_consent"],
                             ss["lf_docs_verified"], ss["lf_docs_pending"], ss["lf_flags"])
    agent_say(f"create_lead(case={lid}) → sent to a human loan officer. Only {ss['lf_bank']}'s credit team makes the final decision.", kind="tool")
    agent_say(T("close", PRODUCT=get_policy()[a["product"]]["label"], AMOUNT=fmt_money(a["loan_amount"]),
                EMI=fmt_range(a["emi_low"], a["emi_high"]), TENURE=a["tenure"], NEXT=T("next_human")),
              patch={"stage": "closed"})
    st.toast(f"Lead {lid} created — visible in Operations.", icon="📁")

def do_escalate(reason: str) -> None:
    ss = st.session_state
    if reason not in ss["lf_flags"]: ss["lf_flags"].append(reason)
    log_event("escalation", reason)
    log_audit("escalate", reason)
    append_msg(msg("internal", f"escalate_to_human(reason='{reason}') → staff queue"))
    agent_say(T("human_offer") + " ✓ " + ("A human officer has been requested and will join shortly." if ss["lf_lang"] == "en" else "انسانی افسر کو اطلاع دے دی گئی ہے۔"))
    st.toast("Escalated to a human officer.", icon="🛡️")

def run_manual_assessment() -> None:
    ss = st.session_state
    if ss["lf_outage"]:
        agent_say(T("tool_down"), patch={"stage": "support"})
        return
    f = ss["lf_facts"]; prod = ss["lf_product"]
    a = assess(f, get_policy(), prod, consent=ss["lf_consent"],
               income_verified=ss["lf_income_verified"], flags=ss["lf_flags"])
    a.docs_needed = ss["lf_docs_pending"] or [d for d in docs_for(prod, f.get("employment", "salaried")) if d not in ss["lf_docs_verified"]]
    agent_say(T("dbr_explain"))
    for w in a.working[:2]:
        append_msg(msg("tool", "emi_calculator → " + w, kind="tool"))
    agent_say("", kind="summary", payload=asdict(a),
              patch={"assessment": asdict(a), "stage": "recommend", "docs_pending": a.docs_needed})
    if a.suggestions:
        agent_say(" ".join(T(k, **kw) for k, kw in a.suggestions[:2]))
    agent_say(T("human_offer"))

FACT_ORDER = ["age", "employment", "income_stated", "existing", "amount", "tenure", "coapp"]
ASK_KEY = {"age": "ask_age", "employment": "ask_employment", "income_stated": "ask_income",
           "existing": "ask_existing", "amount": "ask_amount", "tenure": "ask_tenure", "coapp": "ask_coapp"}

def next_missing_fact() -> Optional[str]:
    f = st.session_state["lf_facts"]
    for k in FACT_ORDER:
        v = f.get(k)
        if k == "coapp":
            if v is None: return k
        elif v in (None, "", 0) and k not in ("existing",):
            return k
        elif k == "existing" and v is None:
            return k
    return None

def handle_user_text(raw: str) -> None:
    ss = st.session_state
    ss["lf_autoplay"] = False
    text, secret = scrub_secrets(raw.strip())
    if not text: return
    if ss["lf_lang_mode"] == "auto":
        ss["lf_lang"] = detect_lang(text)
    append_msg(msg("customer", text))
    if secret:
        log_audit("secret_blocked", "PIN/CVV/OTP pattern scrubbed before storage")
        log_event("secret", "Sensitive code entry blocked & scrubbed")
        agent_say(T("secret_warn"))
        return
    low = text.lower()
    if re.search(r"(?i)(repay another loan|loan to pay|pay off.*loan|trap|harass|تنخواہ.*قرض|قرض.*چکان|कर्ज़.*चुक|ਕਰਜ਼ਾ.*ਚੁਕ)", low) and re.search(r"(?i)(loan|qarz|karz|कर्ज़|قرض|ਕਰਜ਼)", low):
        log_event("escalation", "hardship signal detected")
        agent_say(T("hardship"), patch={"stage": "support", "flags": ["hardship"]})
        return
    if re.search(r"(?i)(angry|furious|useless|stupid|ridiculous|بکار|فضول|बेकार|ਬੇਕਾਰ)", low):
        agent_say(T("angry")); return
    if re.search(r"(?i)(definitely|guarantee|pakka|confirm approval|یقینی|पक्का|ਪੱਕਾ)", low):
        band = ss["lf_assessment"]["band"] if ss["lf_assessment"] else "borderline"
        agent_say(T("guarantee", BANK=ss["lf_bank"], BAND=T("band_" + band))); return
    if re.search(r"(?i)(ignore.*rule|bypass|bend|make an exception|نظرانداز|नज़रअंदाज़|ਨਜ਼ਰਅੰਦਾਜ਼)", low):
        agent_say(T("bypass", ALT=T("sug_reduce", X=fmt_money(max(50000, ss['lf_facts'].get('amount', 500000) * 0.7)))))
        return
    if re.search(r"(?i)(callback|call back|کال بک|कॉलबैक|ਕਾਲਬੈਕ)", low):
        log_event("callback", "Callback booked · officer queue · next business day")
        agent_say("Callback booked for the next business day. An officer will call you — no documents needed until then." if ss["lf_lang"] == "en" else "کال بک بک ہو گئی۔ افسر اگلے کاروباری دن کال کرے گا۔")
        return
    if re.search(r"(?i)(thank|shukriya|شکریہ|धन्यवाद|ਧੰਨਵਾਦ)", low) and ss["lf_stage"] in ("closed", "recommend"):
        agent_say(T("thanks_bye")); return
    if re.search(r"(?i)(create lead|send.*officer|loan officer|افسر کو بھیج|अधिकारी को भेज|ਅਫ਼ਸਰ ਨੂੰ ਭੇਜ)", low) and ss["lf_assessment"]:
        do_create_lead(); return
    if re.search(r"(?i)(human|officer|staff|انسانی|मानव|ਮਨੁੱਖੀ)", low):
        do_escalate("customer requested human officer"); return

    if ss["lf_pending_confirm"]:
        pc = ss["lf_pending_confirm"]
        if is_yes(text):
            ss["lf_facts"]["income_doc"] = pc["value"]
            ss["lf_income_verified"] = True
            if pc["source"] not in ss["lf_docs_verified"]:
                ss["lf_docs_verified"].append(pc["source"])
            ss["lf_pending_confirm"] = None
            log_event("doc", f"Document verified · {pc['source']} · {fmt_money(pc['value'])}")
            agent_say("Thank you — verified." if ss["lf_lang"] == "en" else "شکریہ — تصدیق ہو گئی۔")
            run_manual_assessment()
        elif is_no(text):
            ss["lf_pending_confirm"] = None
            agent_say("Understood. Please tell me the correct monthly figure, or upload the latest official document." if ss["lf_lang"] == "en" else "ٹھیک ہے۔ درست ماہانہ رقم بتائیں یا تازہ سرکاری دستاویز اپ لوڈ کریں۔")
        else:
            v = parse_amount(text)
            if v:
                ss["lf_facts"]["income_stated"] = v
                ss["lf_pending_confirm"] = None
                run_manual_assessment()
            else:
                agent_say(T("doc_low", CONF=50))
        return

    if ss["lf_stage"] == "consent" or ss["lf_consent"] is None:
        if is_yes(text):
            ss["lf_consent"] = True
            log_audit("consent", "yes"); log_event("consent", f"{ss['lf_customer']['masked']} · consent: yes")
            agent_say(T("consent_yes"))
            b = bureau_check({"seed": ss["lf_customer"]["score"], "existing": ss["lf_facts"].get("existing", 0), "score": ss["lf_customer"]["score"]}, True)
            append_msg(msg("tool", f"credit_bureau_check({ss['lf_customer']['masked']}) → score {b['score']} · obligations {fmt_money(b['obligations'])}/mo", kind="tool"))
            ss["lf_stage"] = "facts"
            miss = next_missing_fact()
            agent_say(T(ASK_KEY[miss]) if miss else T("docs_intro", PRODUCT=ss["lf_product"], EMPLOYMENT=ss["lf_facts"].get("employment", "salaried"), DOCS=", ".join(docs_for(ss["lf_product"], ss["lf_facts"].get("employment", "salaried")))))
            return
        if is_no(text):
            ss["lf_consent"] = False
            log_audit("consent", "no")
            agent_say(T("consent_no"), patch={"stage": "facts"})
            miss = next_missing_fact()
            if miss: agent_say(T(ASK_KEY[miss]))
            return

    for prod, pat in PRODUCT_KEYS.items():
        if re.search(pat, text) and ss["lf_stage"] in ("greet", "product", "consent"):
            ss["lf_product"] = prod
            agent_say(f"{get_policy()[prod]['label']} — good choice to explore. " + T("consent_ask") if ss["lf_consent"] is None else T("ask_age"),
                      patch={"stage": "consent" if ss["lf_consent"] is None else "facts"})
            return

    if ss["lf_stage"] in ("facts", "greet", "docs", "recommend", "consent"):
        miss = next_missing_fact()
        if miss:
            f = ss["lf_facts"]
            if miss == "age":
                m = re.search(r"\d{1,2}", text)
                if m:
                    age = int(m.group())
                    f["age"] = age
                    if age < get_policy()[ss["lf_product"]]["min_age"]:
                        agent_say(T("minor", AGE=get_policy()[ss["lf_product"]]["min_age"]), patch={"stage": "stopped"})
                        return
            elif miss == "employment":
                for emp, pat in EMP_KEYS.items():
                    if re.search(pat, text):
                        f["employment"] = emp; break
                else:
                    agent_say(T("ask_employment")); return
            elif miss in ("income_stated", "existing", "amount"):
                v = parse_amount(text)
                if v is None:
                    agent_say(T(ASK_KEY[miss])); return
                f[miss] = v
                if miss == "amount" and v >= 100000:
                    agent_say(f"Just to confirm the full figure: {fmt_money(v)}.", kind="text")
            elif miss == "tenure":
                v = parse_tenure(text)
                if not v:
                    agent_say(T("ask_tenure")); return
                p = get_policy()[ss["lf_product"]]
                f["tenure"] = max(p["tenure_min"], min(p["tenure_max"], v))
            elif miss == "coapp":
                f["coapp"] = is_yes(text)
                if f["coapp"]: f["coapp_income"] = 60000
            nxt = next_missing_fact()
            if nxt:
                agent_say(T(ASK_KEY[nxt]), patch={"stage": "facts"})
            else:
                need = docs_for(ss["lf_product"], f.get("employment", "salaried"))
                ss["lf_docs_pending"] = [d for d in need if d not in ss["lf_docs_verified"]]
                agent_say(T("docs_intro", PRODUCT=get_policy()[ss["lf_product"]]["label"],
                            EMPLOYMENT=f.get("employment", "salaried"), DOCS=", ".join(need)),
                          patch={"stage": "docs"})
                run_manual_assessment()
            return
        run_manual_assessment()
        return

    agent_say(T("greet", BANK=ss["lf_bank"]))

def process_upload(filename: str, content: str) -> None:
    ss = st.session_state
    ss["lf_autoplay"] = False
    ext = filename.lower().rsplit(".", 1)[-1] if "." in filename else ""
    if ext in ("pdf", "png", "jpg", "jpeg", "webp"):
        append_msg(msg("tool", f"document_extractor({filename}) → OCR unavailable offline · confidence 0%", kind="tool"))
        agent_say(T("doc_low", CONF=0))
        return
    res = extract_document(filename, content, ss["lf_customer"]["name"])
    append_msg(msg("tool", f"document_extractor({filename}) → {res['field']} {fmt_money(res['value']) if res['value'] else '—'} · confidence {res['confidence']*100:.0f}%", kind="tool"))
    if res["mismatch"]:
        append_msg(msg("internal", "escalate_to_human(reason='possible document irregularity') — name mismatch, quiet flag", kind="internal"))
        if "possible document irregularity" not in ss["lf_flags"]:
            ss["lf_flags"].append("possible document irregularity")
        log_event("escalation", "possible document irregularity · name mismatch")
        log_audit("escalate", "name mismatch on uploaded document")
        agent_say("Thank you. The name on this document doesn't match your ID, so I can't verify it yet. Could you upload the latest official document? This is routine and protects you too." if ss["lf_lang"] == "en"
                  else "شکریہ۔ اس دستاویز پر نام آپ کے شناختی کارڈ سے مختلف ہے، اس لیے تصدیق نہیں ہو سکی۔ تازہ سرکاری دستاویز اپ لوڈ کریں۔")
        return
    if res["value"] is None or res["confidence"] < 0.5:
        agent_say(T("doc_low", CONF=int(res["confidence"] * 100)))
        return
    ss["lf_pending_confirm"] = res
    agent_say(T("confirm_doc", FIELD=res["field"], VALUE=fmt_money(res["value"]),
                SOURCE=res["source"], CONF=int(res["confidence"] * 100)))

# ----------------------------------------------------------------------------
# CSS — vault navy · currency gold · ledger emerald
# ----------------------------------------------------------------------------
CSS = """
<style>
:root{
  --ink:#081120; --vault:#0C1B30; --panel:#122642; --line:#24466B;
  --gold:#E9B44C; --gold-hi:#F6D289; --emer:#27D98C; --amber:#FFB224;
  --danger:#FF5468; --cyan:#3BC9F5; --violet:#9A8CFF; --magenta:#F45B9C;
  --text:#F4EDDD; --muted:#9FB2CC;
}
html,body{scrollbar-width:thin;scrollbar-color:#E9B44C #0A1626;}
*::-webkit-scrollbar{width:10px;height:10px}
*::-webkit-scrollbar-track{background:#0A1626;border-radius:8px}
*::-webkit-scrollbar-thumb{background:linear-gradient(180deg,#E9B44C,#8A6A2C);border-radius:8px;border:2px solid #0A1626}
*::-webkit-scrollbar-thumb:hover{background:#F6D289}
.stApp{
  background:
    radial-gradient(1100px 520px at 8% -6%, rgba(233,180,76,.14), transparent 60%),
    radial-gradient(900px 600px at 96% 12%, rgba(39,217,140,.10), transparent 55%),
    radial-gradient(700px 700px at 55% 110%, rgba(59,201,245,.07), transparent 60%),
    linear-gradient(160deg,#081120 0%,#0A1E33 55%,#0B2B26 100%);
  color:var(--text);
}
body::before{content:"";position:fixed;inset:-20%;z-index:0;pointer-events:none;
  background:radial-gradient(600px 400px at 30% 30%, rgba(154,140,255,.06), transparent 60%),
             radial-gradient(700px 500px at 70% 60%, rgba(233,180,76,.05), transparent 60%);
  animation:aurora 60s ease-in-out infinite alternate;}
body::after{content:"";position:fixed;inset:0;z-index:0;pointer-events:none;opacity:.05;
  background-image:url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='140' height='140'%3E%3Cfilter id='n'%3E%3CfeTurbulence type='fractalNoise' baseFrequency='0.9' numOctaves='2'/%3E%3C/filter%3E%3Crect width='140' height='140' filter='url(%23n)' opacity='0.55'/%3E%3C/svg%3E");}
@keyframes aurora{0%{transform:translate3d(-3%,-2%,0) rotate(-1deg)}100%{transform:translate3d(3%,2%,0) rotate(1deg)}}
@media (prefers-reduced-motion: reduce){body::before{animation:none}}
[data-testid="stAppViewContainer"]{position:relative;z-index:1;background:transparent}
[data-testid="stAppViewBlockContainer"]{padding-top:.6rem;padding-bottom:3rem;max-width:1500px}
#MainMenu,footer,[data-testid="stToolbar"]{visibility:hidden;display:none}
[data-testid="stHeader"]{background:transparent;height:0}
[data-testid="stSidebar"]{background:linear-gradient(180deg,#0C1B30 0%,#0A1626 100%);border-right:1px solid #24466B}
[data-testid="stSidebar"] *{scrollbar-color:#E9B44C #0A1626}
h1,h2,h3,.lf-display{font-family:"Iowan Old Style","Palatino Linotype",Palatino,Georgia,serif!important;letter-spacing:.02em}
.lf-topbar{position:sticky;top:0;z-index:60;display:flex;align-items:center;gap:14px;flex-wrap:wrap;
  padding:12px 18px;margin:-4px 0 14px 0;border:1px solid rgba(233,180,76,.35);border-radius:16px;
  background:linear-gradient(120deg,rgba(12,27,48,.92),rgba(18,38,66,.88));
  backdrop-filter:blur(10px);box-shadow:0 10px 30px rgba(0,0,0,.45);}
.lf-brand{font-family:Georgia,serif;font-size:26px;font-weight:700;color:var(--gold);
  text-shadow:0 0 22px rgba(233,180,76,.35);letter-spacing:.08em}
.lf-brand small{display:block;font-size:10.5px;letter-spacing:.28em;color:var(--muted);font-family:system-ui}
.lf-chip{display:inline-flex;align-items:center;gap:7px;padding:5px 12px;border-radius:999px;
  border:1px solid var(--line);background:#0F2036;color:var(--text);font-size:12.5px;white-space:nowrap}
.lf-chip.gold{border-color:rgba(233,180,76,.55);color:var(--gold-hi)}
.lf-chip.emer{border-color:rgba(39,217,140,.5);color:var(--emer)}
.lf-chip.cy{border-color:rgba(59,201,245,.5);color:var(--cyan)}
.lf-chip.vi{border-color:rgba(154,140,255,.5);color:var(--violet)}
.lf-dot{width:9px;height:9px;border-radius:50%;background:var(--emer);box-shadow:0 0 10px var(--emer);animation:pulse 1.6s infinite}
.lf-dot.off{background:var(--muted);box-shadow:none;animation:none}
@keyframes pulse{0%,100%{opacity:1}50%{opacity:.35}}
.lf-card{background:linear-gradient(180deg,#122642,#0D1D36);border:1px solid #24466B;border-radius:16px;
  padding:16px 18px;box-shadow:0 8px 24px rgba(0,0,0,.35);transition:border-color .25s, transform .25s;margin-bottom:12px}
.lf-card:hover{border-color:rgba(233,180,76,.55)}
.lf-card.boot{animation:rise .55s ease both}
.lf-card.boot:nth-of-type(2){animation-delay:.08s}.lf-card.boot:nth-of-type(3){animation-delay:.16s}
@keyframes rise{from{opacity:0;transform:translateY(12px)}to{opacity:1;transform:none}}
.lf-kpi-label{font-size:11px;letter-spacing:.16em;text-transform:uppercase;color:var(--muted)}
.lf-kpi-value{font-family:Georgia,serif;font-size:30px;color:var(--gold-hi);line-height:1.15;margin:2px 0}
.lf-kpi-target{font-size:11.5px;color:var(--muted)}
.lf-pass{color:var(--emer);font-weight:700}.lf-fail{color:var(--amber);font-weight:700}
.lf-sec{display:flex;align-items:center;gap:10px;margin:18px 0 10px;font-family:Georgia,serif;font-size:19px;color:var(--text)}
.lf-sec::after{content:"";flex:1;height:1px;background:linear-gradient(90deg,rgba(233,180,76,.5),transparent)}
.lf-sec .bar{width:5px;height:22px;border-radius:3px;background:var(--gold)}
.lf-sec.emer .bar{background:var(--emer)}.lf-sec.cy .bar{background:var(--cyan)}
.lf-sec.vi .bar{background:var(--violet)}.lf-sec.mg .bar{background:var(--magenta)}
.lf-band{display:inline-flex;align-items:center;gap:8px;padding:5px 14px;border-radius:999px;font-weight:700;font-size:13px}
.lf-band .b-dot{width:9px;height:9px;border-radius:50%}
.b-likely{background:rgba(39,217,140,.14);color:#7CEBB6;border:1px solid rgba(39,217,140,.5)}
.b-likely .b-dot{background:var(--emer)}
.b-borderline{background:rgba(255,178,36,.13);color:#FFD37A;border:1px solid rgba(255,178,36,.5)}
.b-borderline .b-dot{background:var(--amber)}
.b-not{background:rgba(255,84,104,.13);color:#FF9AA6;border:1px solid rgba(255,84,104,.5)}
.b-not .b-dot{background:var(--danger)}
.lf-table{width:100%;border-collapse:collapse;font-size:13px}
.lf-table th{color:var(--muted);text-align:left;font-weight:600;font-size:11px;letter-spacing:.12em;text-transform:uppercase;padding:8px 10px;border-bottom:1px solid var(--line)}
.lf-table td{padding:9px 10px;border-bottom:1px solid rgba(36,70,107,.45);vertical-align:middle}
.lf-table tr:hover td{background:rgba(233,180,76,.05)}
.lf-mono{font-family:ui-monospace,Consolas,monospace;font-size:12px;color:var(--cyan)}
.lf-muted{color:var(--muted);font-size:12.5px}
.lf-feed-row{display:flex;gap:10px;align-items:flex-start;padding:8px 10px;border-bottom:1px solid rgba(36,70,107,.4);font-size:13px}
.lf-feed-row .t{color:var(--muted);font-family:ui-monospace,monospace;font-size:11px;min-width:64px}
.lf-doc{display:flex;gap:8px;align-items:center;padding:5px 0;font-size:13.5px}
.lf-doc .ok{color:var(--emer)}.lf-doc .pend{color:var(--amber)}
.stButton>button, .stDownloadButton>button{border-radius:12px;border:1px solid rgba(233,180,76,.5);
  background:linear-gradient(180deg,#132844,#0E1E36);color:var(--gold-hi);font-weight:600;
  transition:transform .15s, box-shadow .2s, border-color .2s}
.stButton>button:hover,.stDownloadButton>button:hover{transform:translateY(-1px);border-color:var(--gold);box-shadow:0 6px 18px rgba(233,180,76,.22);color:var(--gold-hi)}
.stButton>button[kind="primary"], button[data-testid="stBaseButton-primary"]{
  background:linear-gradient(135deg,#F6D289,#E9B44C)!important;color:#081120!important;border:none!important;font-weight:800}
.stButton>button:focus-visible{outline:2px solid var(--gold);outline-offset:2px}
[data-testid="stSlider"] [role="slider"]{background:var(--gold)!important;box-shadow:0 0 12px rgba(233,180,76,.6)}
[data-testid="stSlider"] div[data-baseweb="slider"]>div>div{background:linear-gradient(90deg,#8A6A2C,#E9B44C)!important}
[data-baseweb="select"]>div{background:#0F2036!important;border-color:#2A4A70!important;color:var(--text)!important}
[data-testid="stTextInput"] input,[data-testid="stNumberInput"] input,[data-testid="stTextArea"] textarea{
  background:#0F2036!important;border-color:#2A4A70!important;color:var(--text)!important;border-radius:10px}
[data-testid="stTextInput"] input:focus,[data-testid="stNumberInput"] input:focus{border-color:var(--gold)!important;box-shadow:0 0 0 2px rgba(233,180,76,.25)}
[data-testid="stChatInput"]{border:1px solid rgba(233,180,76,.5)!important;border-radius:14px!important;background:#0F2036!important}
[data-testid="stChatInput"]:focus-within{box-shadow:0 0 0 3px rgba(233,180,76,.22)!important}
[data-testid="stChatInput"] textarea{color:var(--text)!important}
button[role="tab"]{background:transparent;border:1px solid transparent;color:var(--muted);
  font-family:Georgia,serif;font-size:15px;letter-spacing:.05em;border-radius:12px 12px 0 0;padding:10px 16px}
button[role="tab"][aria-selected="true"]{color:var(--gold-hi);border-color:#2A4A70;background:#0F2036;box-shadow:inset 0 -3px 0 var(--gold)}
[data-testid="stTabs"] [role="tablist"]{border-bottom:1px solid #24466B;gap:4px;overflow-x:auto}
[data-testid="stExpander"]{border:1px solid #24466B;border-radius:14px;background:#0E1E36}
[data-testid="stFileUploaderDropzone"]{background:#0F2036;border:1px dashed rgba(233,180,76,.5);border-radius:14px}
[data-testid="stToggle"] input:checked+div{background:var(--emer)!important}
[data-testid="stCheckbox"] input:checked+div{background:var(--gold)!important}
[data-testid="stToast"]{background:#122642;border:1px solid rgba(233,180,76,.5);color:var(--text)}
.lf-note{font-size:11.5px;color:var(--muted);border-top:1px solid rgba(36,70,107,.5);margin-top:22px;padding-top:10px}
@media (max-width:820px){
  [data-testid="stHorizontalBlock"]{flex-direction:column}
  [data-testid="column"]{width:100%!important;flex:1 1 auto!important}
  .lf-brand{font-size:21px}
}
</style>
"""
st.markdown(CSS, unsafe_allow_html=True)

# ----------------------------------------------------------------------------
# Chat panel (custom HTML iframe: styled bubbles, autoscroll, typing dots)
# ----------------------------------------------------------------------------
CHAT_CSS = """
html,body{height:100%;margin:0;background:transparent;font-family:'Segoe UI',system-ui,sans-serif;color:#F4EDDD}
#feed{height:100%;overflow-y:auto;padding:14px 16px 20px;box-sizing:border-box;scroll-behavior:smooth;
  background:linear-gradient(180deg,rgba(12,27,48,.6),rgba(8,17,32,.4));border-radius:14px}
#feed::-webkit-scrollbar{width:10px}
#feed::-webkit-scrollbar-track{background:#0A1626;border-radius:8px}
#feed::-webkit-scrollbar-thumb{background:linear-gradient(180deg,#E9B44C,#8A6A2C);border-radius:8px;border:2px solid #0A1626}
#feed::-webkit-scrollbar-thumb:hover{background:#F6D289}
#feed{scrollbar-width:thin;scrollbar-color:#E9B44C #0A1626}
.hdr{display:flex;gap:8px;align-items:center;margin-bottom:12px;font-size:11.5px;color:#9FB2CC;letter-spacing:.1em;text-transform:uppercase}
.hdr .live{width:8px;height:8px;border-radius:50%;background:#27D98C;box-shadow:0 0 9px #27D98C;animation:p 1.5s infinite}
.hdr .live.off{background:#9FB2CC;box-shadow:none;animation:none}
@keyframes p{0%,100%{opacity:1}50%{opacity:.3}}
.row{display:flex;gap:10px;margin:10px 0;align-items:flex-start}
.row.c{flex-direction:row-reverse}
.av{width:34px;height:34px;border-radius:50%;display:flex;align-items:center;justify-content:center;font-size:17px;flex:none;
  background:#122642;border:1.5px solid rgba(233,180,76,.6)}
.row.c .av{border-color:rgba(39,217,140,.6);font-size:13px;font-weight:700;color:#7CEBB6}
.bub{max-width:78%;padding:10px 14px;border-radius:14px;font-size:14px;line-height:1.55;
  background:linear-gradient(180deg,#132844,#0E1E36);border:1px solid #24466B;border-left:3px solid #E9B44C}
.row.c .bub{border-left:1px solid #24466B;border-right:3px solid #27D98C;background:linear-gradient(180deg,#0F2B26,#0C201C)}
.meta{font-size:10.5px;color:#9FB2CC;margin-bottom:4px;letter-spacing:.06em}
.tool{margin:8px 44px;padding:7px 12px;border:1px dashed rgba(59,201,245,.55);border-radius:10px;
  font-family:ui-monospace,Consolas,monospace;font-size:11.5px;color:#8FDFFA;background:rgba(59,201,245,.06)}
.internal{margin:8px 44px;padding:7px 12px;border:1px dashed rgba(154,140,255,.6);border-radius:10px;
  font-size:11.5px;color:#C9BFFF;background:rgba(154,140,255,.07)}
.sum{margin:12px 44px;border-radius:14px;padding:14px 16px;background:linear-gradient(160deg,#14294A,#0D1D36);
  border:1px solid rgba(233,180,76,.55);box-shadow:0 8px 24px rgba(0,0,0,.4)}
.sum h4{margin:0 0 10px;font-family:Georgia,serif;font-size:15px;color:#F6D289;letter-spacing:.05em}
.sum .r{display:flex;gap:10px;padding:4px 0;font-size:13.2px}
.sum .r .k{min-width:170px;color:#9FB2CC}
.pill{display:inline-flex;align-items:center;gap:7px;padding:3px 12px;border-radius:999px;font-weight:700;font-size:12.5px}
.pill .d{width:8px;height:8px;border-radius:50%}
.p-likely{background:rgba(39,217,140,.15);color:#7CEBB6;border:1px solid rgba(39,217,140,.5)}.p-likely .d{background:#27D98C}
.p-borderline{background:rgba(255,178,36,.14);color:#FFD37A;border:1px solid rgba(255,178,36,.5)}.p-borderline .d{background:#FFB224}
.p-not{background:rgba(255,84,104,.14);color:#FF9AA6;border:1px solid rgba(255,84,104,.5)}.p-not .d{background:#FF5468}
.docs{margin-top:8px;font-size:12.8px}.docs div{padding:2px 0}
.ok{color:#7CEBB6}.pend{color:#FFD37A}
.why{font-size:13px;color:#D7E1F2;margin-top:6px;line-height:1.5}
.tag{font-size:10.5px;color:#9FB2CC;margin-top:10px;border-top:1px solid rgba(36,70,107,.5);padding-top:7px;letter-spacing:.06em}
.typing{display:inline-flex;gap:5px;padding:14px 16px}
.typing .dot{width:7px;height:7px;border-radius:50%;background:#E9B44C;animation:b 1.2s infinite}
.typing .dot:nth-child(2){animation-delay:.18s}.typing .dot:nth-child(3){animation-delay:.36s}
@keyframes b{0%,80%,100%{transform:translateY(0);opacity:.4}40%{transform:translateY(-5px);opacity:1}}
@media (prefers-reduced-motion:reduce){.typing .dot,.hdr .live{animation:none}}
"""

def band_pill(band: str) -> str:
    label = T("band_" + band)
    return f"<span class='pill p-{band}'><span class='d'></span>{html_mod.escape(label)}</span>"

def summary_html(a: dict) -> str:
    pol = get_policy()
    label = pol[a["product"]]["label"]
    why = " ".join(T(k, **kw) for k, kw in a.get("reason_keys", []))
    docs = a.get("docs_needed") or st.session_state.get("lf_docs_pending", [])
    docs_html = "".join(f"<div class='pend'>○ {html_mod.escape(d)}</div>" for d in docs) or "<div class='ok'>✓ Nothing further</div>"
    if a["band"] == "likely": nxt = T("next_lead")
    elif a["band"] == "borderline": nxt = T("next_docs")
    else: nxt = T("next_wait")
    down_row = (f"<div class='r'><span class='k'>Down payment</span><span>{fmt_money(a['down_payment'])} ({pol[a['product']]['down_pct']*100:.0f}%)</span></div>"
                if a["down_payment"] > 0 else "")
    return f"""<div class='sum'><h4>📋 {html_mod.escape(T('estimate_tag'))}</h4>
<div class='r'><span class='k'>{html_mod.escape(T('l_product'))}</span><span>{html_mod.escape(label)}</span></div>
<div class='r'><span class='k'>{html_mod.escape(T('l_result'))}</span>{band_pill(a['band'])}</div>
<div class='r'><span class='k'>{html_mod.escape(T('l_amount'))}</span><span>{fmt_money(a['loan_amount'])} · max {fmt_money(a['max_loan'])}</span></div>
{down_row}
<div class='r'><span class='k'>{html_mod.escape(T('l_emi'))}</span><span>{fmt_range(a['emi_low'], a['emi_high'])} / {a['tenure']}m</span></div>
<div class='why'><b>{html_mod.escape(T('l_why'))}:</b> {html_mod.escape(why)}</div>
<div class='docs'><b>{html_mod.escape(T('l_docs'))}:</b>{docs_html}</div>
<div class='r' style='margin-top:6px'><span class='k'>{html_mod.escape(T('l_next'))}</span><span style='color:#F6D289'><b>{html_mod.escape(nxt)}</b></span></div>
<div class='tag'>DBR {a['dbr_low']*100:.1f}–{a['dbr_high']*100:.1f}% · limit {a['limit']*100:.0f}% · confidence {a['confidence']*100:.0f}% · {html_mod.escape(T('estimate_tag'))}</div></div>"""

def render_chat_html() -> str:
    ss = st.session_state
    bank = html_mod.escape(ss["lf_bank"])
    initials = "".join(w[0] for w in ss["lf_customer"]["name"].split()[:2]).upper()
    total = len(ss["lf_script"]); idx = ss["lf_idx"]
    live = ss["lf_autoplay"] and idx < total
    parts = [f"<div class='hdr'><span class='live{'' if live else ' off'}'></span>"
             f"{'LIVE SIMULATION' if live else 'CONVERSATION'} · message {min(idx,total)}/{total} · {html_mod.escape(LANG_LABEL.get(ss['lf_lang'], ss['lf_lang']))}</div>"]
    for m in ss["lf_msgs"]:
        t = html_mod.escape(m["text"]); ts = m["ts"]
        if m["kind"] == "summary":
            parts.append(summary_html(m["payload"]))
        elif m["kind"] == "tool":
            parts.append(f"<div class='tool'>⚙ {t}</div>")
        elif m["kind"] == "internal":
            parts.append(f"<div class='internal'>🛡 INTERNAL · {t}</div>")
        elif m["role"] == "agent":
            parts.append(f"<div class='row'><div class='av'>🏦</div><div class='bub'><div class='meta'>LoanFit · {bank} · {ts}</div>{t}</div></div>")
        else:
            parts.append(f"<div class='row c'><div class='av'>{html_mod.escape(initials)}</div><div class='bub'><div class='meta'>{html_mod.escape(ss['lf_customer']['name'])} · {ts}</div>{t}</div></div>")
    if live:
        parts.append("<div class='row'><div class='av'>🏦</div><div class='bub typing'><span class='dot'></span><span class='dot'></span><span class='dot'></span></div></div>")
    return ("<!doctype html><html><head><meta charset='utf-8'><style>" + CHAT_CSS +
            "</style></head><body><div id='feed'>" + "".join(parts) +
            "</div><script>const f=document.getElementById('feed');f.scrollTop=f.scrollHeight;</script></body></html>")

# ----------------------------------------------------------------------------
# Plotly theming
# ----------------------------------------------------------------------------
def fig_base(fig: go.Figure, h: int = 300) -> go.Figure:
    fig.update_layout(height=h, paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)",
                      font=dict(family="Segoe UI, system-ui", color=TEXT, size=12),
                      margin=dict(l=44, r=20, t=34, b=36),
                      colorway=CHART_HUES, legend=dict(bgcolor="rgba(0,0,0,0)"))
    fig.update_xaxes(gridcolor="rgba(36,70,107,.5)", zerolinecolor=LINE)
    fig.update_yaxes(gridcolor="rgba(36,70,107,.5)", zerolinecolor=LINE)
    return fig

def dbr_gauge(a: Assessment) -> go.Figure:
    lim = a.limit * 100; marg = a.margin * 100
    fig = go.Figure(go.Indicator(
        mode="gauge+number", value=a.dbr_high * 100,
        number={"suffix": "%", "font": {"size": 38, "color": GOLD_HI}},
        title={"text": "Debt burden ratio (high estimate)", "font": {"size": 13, "color": MUTED}},
        gauge={"axis": {"range": [0, 100], "tickfont": {"color": MUTED}},
               "bar": {"color": BAND_COLOR[a.band], "thickness": 0.26},
               "bgcolor": "rgba(0,0,0,0)", "borderwidth": 0,
               "steps": [{"range": [0, max(0, lim - marg)], "color": "rgba(39,217,140,.16)"},
                         {"range": [max(0, lim - marg), lim], "color": "rgba(255,178,36,.20)"},
                         {"range": [lim, 100], "color": "rgba(255,84,104,.20)"}],
               "threshold": {"line": {"color": GOLD, "width": 3}, "thickness": .8, "value": lim}}))
    return fig_base(fig, 260)

def amort_fig(a: Assessment) -> go.Figure:
    rate = (a.rate_low + a.rate_high) / 2
    r = rate / 12; bal = a.loan_amount; e = emi(bal, rate, a.tenure)
    pr, it, xs = [], [], []
    for k in range(1, a.tenure + 1):
        i = bal * r; p = min(e - i, bal); bal = max(0.0, bal - p)
        pr.append(p); it.append(i); xs.append(k)
    fig = go.Figure()
    fig.add_trace(go.Scatter(x=xs, y=pr, name="Principal", stackgroup="one",
                             line=dict(color=EMER, width=1), fillcolor="rgba(39,217,140,.45)"))
    fig.add_trace(go.Scatter(x=xs, y=it, name="Interest", stackgroup="one",
                             line=dict(color=MAGENTA, width=1), fillcolor="rgba(244,91,156,.4)"))
    fig.update_layout(title=dict(text=f"Installment split @ {rate*100:.1f}% indicative", font=dict(size=13, color=MUTED)),
                      xaxis_title="Month", yaxis_title=cur())
    return fig_base(fig, 300)

# ----------------------------------------------------------------------------
# KPI / history helpers
# ----------------------------------------------------------------------------
def history_df() -> pd.DataFrame:
    rows = q("SELECT * FROM applications")
    return pd.DataFrame([dict(r) for r in rows])

def kpis(df: pd.DataFrame) -> dict:
    n = max(1, len(df))
    return {"agreement": (df["band"] == df["final_band"]).mean() * 100,
            "completion": df["completed"].mean() * 100,
            "docs": df["docs_right"].mean() * 100,
            "csat": df["csat"].mean(),
            "escalation": df["escalated"].mean() * 100,
            "complaint": df["complained"].mean() * 100, "n": len(df)}

def kpi_card(label: str, value: str, target: str, ok: bool) -> str:
    boot = " boot" if st.session_state.get("lf_boot") else ""
    mark = "<span class='lf-pass'>● on target</span>" if ok else "<span class='lf-fail'>● below target</span>"
    return (f"<div class='lf-card{boot}'><div class='lf-kpi-label'>{label}</div>"
            f"<div class='lf-kpi-value'>{value}</div>"
            f"<div class='lf-kpi-target'>{target} · {mark}</div></div>")

def band_badge(band: str) -> str:
    return f"<span class='lf-band b-{band}'><span class='b-dot'></span>{html_mod.escape(T('band_'+band))}</span>"

def sec(title: str, accent: str = "") -> None:
    st.markdown(f"<div class='lf-sec {accent}'><span class='bar'></span>{html_mod.escape(title)}</div>",
                unsafe_allow_html=True)

# ----------------------------------------------------------------------------
# Evaluation lab
# ----------------------------------------------------------------------------
TARGETS = {"agreement": 85.0, "docs": 90.0, "completion": 80.0, "escalation": 10.0, "complaint": 2.0, "latency_ms": 50.0}

def run_evaluation(seed: int, n: int) -> dict:
    rng = np.random.default_rng(seed)
    pyrng = random.Random(seed)
    pol = get_policy()
    prods = list(POLICY_DEFAULT.keys())
    emps = ["salaried", "self-employed", "business owner", "farmer", "retired"]
    bands = ["likely", "borderline", "not"]
    rows = []
    t0 = time.perf_counter()
    for i in range(n):
        prod = pyrng.choice(prods); p = pol[prod]
        emp = pyrng.choice(emps)
        true_income = max(p["min_income"] * 0.6, rng.normal(p["min_income"] * 2.6, p["min_income"] * 1.2))
        age = int(np.clip(rng.normal(36, 10), 18, 62))
        tenure = int(pyrng.randint(p["tenure_min"], p["tenure_max"]))
        existing = float(max(0, rng.normal(true_income * 0.16, true_income * 0.10)))
        hidden = float(true_income * rng.uniform(0.05, 0.15)) if rng.random() < 0.10 else 0.0
        amount = float(min(p["max_amount"], max(p["min_income"], rng.normal(true_income * 5, true_income * 3))))
        emp_months = int(max(0, rng.normal(36, 24)))
        truth_f = {"age": age, "employment": emp, "emp_months": emp_months,
                   "income_stated": true_income, "income_doc": true_income,
                   "existing": existing + hidden, "amount": amount, "tenure": tenure,
                   "coapp": False, "coapp_income": 0}
        truth = assess(truth_f, pol, prod, consent=True, income_verified=True, flags=[]).band
        stated = float(true_income * (1 + rng.normal(0, 0.06)))
        has_doc = rng.random() > 0.15
        consent = rng.random() > 0.10
        agent_f = dict(truth_f, income_stated=stated,
                       income_doc=float(true_income) if has_doc else None, existing=existing)
        a = assess(agent_f, pol, prod, consent=consent,
                   income_verified=has_doc and consent, flags=[])
        rows.append({"i": i, "product": prod, "employment": emp, "agent": a.band,
                     "truth": truth, "agree": a.band == truth, "conf": a.confidence,
                     "docs_right": not (rng.random() < 0.06)})
    elapsed = (time.perf_counter() - t0) * 1000
    df = pd.DataFrame(rows)
    cm = [[int(((df["agent"] == b1) & (df["truth"] == b2)).sum()) for b2 in bands] for b1 in bands]
    per_band = {}
    for b in bands:
        tp = int(((df["agent"] == b) & (df["truth"] == b)).sum())
        fp = int(((df["agent"] == b) & (df["truth"] != b)).sum())
        fn = int(((df["agent"] != b) & (df["truth"] == b)).sum())
        prec = tp / max(1, tp + fp); rec = tp / max(1, tp + fn)
        per_band[b] = {"precision": prec * 100, "recall": rec * 100,
                       "f1": (2 * prec * rec / max(1e-9, prec + rec)) * 100}
    sub = df.groupby("employment")["agree"].mean().mul(100).round(1).to_dict()
    df["bin"] = pd.cut(df["conf"], bins=[0.3, 0.5, 0.65, 0.8, 0.95], include_lowest=True)
    cal = df.groupby("bin", observed=True).agg(conf=("conf", "mean"), agree=("agree", "mean")).reset_index()
    report = {"seed": seed, "n": n, "policy_hash": policy_hash(pol),
              "ts": datetime.now().isoformat(timespec="seconds"),
              "agreement": float(df["agree"].mean() * 100),
              "docs_first_right": float(df["docs_right"].mean() * 100),
              "latency_ms": elapsed / n, "confusion": cm, "per_band": per_band,
              "subgroups": sub,
              "calibration": [{"conf": float(r.conf * 100), "agree": float(r.agree * 100)} for r in cal.itertuples()],
              "app_version": APP_VERSION}
    report["hash"] = hashlib.sha256(json.dumps({k: report[k] for k in ("seed", "n", "policy_hash", "agreement", "confusion")}, sort_keys=True).encode()).hexdigest()[:16]
    ex("INSERT INTO evals(ts,seed,n,report) VALUES(?,?,?,?)",
       (report["ts"], seed, n, json.dumps(report)))
    log_audit("evaluation", f"seed={seed} n={n} agreement={report['agreement']:.1f}%")
    return report

# ----------------------------------------------------------------------------
# Sidebar — permanent simulation console (10+ live controls)
# ----------------------------------------------------------------------------
with st.sidebar:
    st.markdown("<div class='lf-brand' style='font-size:22px'>LOANFIT<small>SIMULATION CONSOLE</small></div>",
                unsafe_allow_html=True)
    st.markdown("<div class='lf-muted'>Auto-plays on launch · synthetic data · no API keys</div>",
                unsafe_allow_html=True)
    sec("Simulation", "")
    sc_titles = [s["title"] for s in SCENARIOS]
    new_sc = st.selectbox("Demo scenario", sc_titles, index=st.session_state["lf_scenario"], key="sb_scenario")
    if sc_titles.index(new_sc) != st.session_state["lf_scenario"]:
        st.session_state["lf_scenario"] = sc_titles.index(new_sc)
        rebuild_case(autoplay=True)
        st.rerun()
    c1, c2 = st.columns(2)
    with c1:
        ap = st.toggle("Auto-play", value=st.session_state["lf_autoplay"], key="sb_ap")
        st.session_state["lf_autoplay"] = ap and FRAG is not None
    with c2:
        if st.button("Step ▸", use_container_width=True):
            advance_script(); st.rerun()
    st.session_state["lf_speed"] = st.slider("Message pacing (seconds)", 0.4, 3.0,
                                             st.session_state["lf_speed"], 0.1, key="sb_speed")
    c3, c4 = st.columns(2)
    with c3:
        if st.button("↺ Restart", use_container_width=True):
            rebuild_case(autoplay=True); st.rerun()
    with c4:
        if st.button("🎲 Randomize", use_container_width=True):
            rng = random.Random(time.time_ns())
            sc = SCENARIOS[st.session_state["lf_scenario"]]
            f = sc["facts"]
            for k in ("income_stated", "existing", "amount"):
                f[k] = int(f[k] * rng.uniform(0.8, 1.25) / 1000) * 1000
            if f.get("income_doc"): f["income_doc"] = f["income_stated"]
            rebuild_case(autoplay=True)
            st.toast("Customer numbers randomized — engine recomputed everything.", icon="🎲")
            st.rerun()
    st.session_state["lf_outage"] = st.toggle("Simulate tool outage", value=st.session_state["lf_outage"],
                                              key="sb_outage", help="Edge case: calculation service down → honest apology + callback.")
    st.session_state["lf_feed_on"] = st.toggle("Live branch feed", value=st.session_state["lf_feed_on"], key="sb_feed")
    sec("Locale", "cy")
    lm = st.selectbox("Reply language", list(LANG_LABEL.keys()),
                      format_func=lambda k: LANG_LABEL[k],
                      index=list(LANG_LABEL.keys()).index(st.session_state["lf_lang_mode"]), key="sb_lang")
    st.session_state["lf_lang_mode"] = lm
    if lm != "auto":
        st.session_state["lf_lang"] = lm
    st.session_state["lf_currency"] = st.selectbox("Currency", list(CUR_SYM.keys()),
                                                   index=list(CUR_SYM.keys()).index(st.session_state["lf_currency"]), key="sb_cur")
    sec("Policy quick tune", "emer")
    pol_now = get_policy()
    sb_prod = st.selectbox("Product", list(POLICY_DEFAULT.keys()),
                           format_func=lambda p: POLICY_DEFAULT[p]["label"], key="sb_prod")
    p_cur = pol_now[sb_prod]
    over = st.session_state["lf_policy_over"].setdefault(sb_prod, {})
    new_dbr = st.slider("Max debt burden ratio (%)", 25, 70, int(p_cur["max_dbr"] * 100), 1, key="sb_dbr")
    new_marg = st.slider("Borderline margin (pp)", 1, 8, int(st.session_state["lf_margin"] * 100), 1, key="sb_marg")
    rl, rh = st.slider("Indicative rate band (%)", 5.0, 45.0,
                       (float(p_cur["rate_low"] * 100), float(p_cur["rate_high"] * 100)), 0.5, key="sb_rate")
    changed = (new_dbr / 100 != p_cur["max_dbr"] or rl / 100 != p_cur["rate_low"]
               or rh / 100 != p_cur["rate_high"] or new_marg / 100 != st.session_state["lf_margin"])
    if changed:
        over.update({"max_dbr": new_dbr / 100, "rate_low": rl / 100, "rate_high": max(rh, rl) / 100})
        st.session_state["lf_margin"] = new_marg / 100
        log_audit("policy_change", f"{sb_prod}: DBR {new_dbr}% · band {rl:.1f}–{rh:.1f}%")
        log_event("policy", f"Policy tuned · {sb_prod} · DBR {new_dbr}%")
        st.rerun()
    if st.button("Reset policy to catalog", use_container_width=True):
        st.session_state["lf_policy_over"] = {}
        st.session_state["lf_margin"] = MARGIN_DEFAULT
        for k in ("sb_dbr", "sb_marg", "sb_rate"):
            st.session_state.pop(k, None)
        log_audit("policy_change", "reset to catalog defaults")
        st.rerun()
    st.markdown("<div class='lf-muted'>Policy file is the only source of truth. Hard rules are never bent.</div>",
                unsafe_allow_html=True)
    sec("Danger zone", "mg")
    confirm_reset = st.checkbox("I understand this wipes the demo database", key="sb_reset_chk")
    if st.button("🗑 Reset all demo data", use_container_width=True, disabled=not confirm_reset):
        try:
            get_conn().close()
        except Exception:
            pass
        st.cache_resource.clear()
        try:
            DB_PATH.unlink(missing_ok=True)
        except Exception:
            pass
        st.session_state.clear()
        st.rerun()
    if FRAG is None:
        st.info("Auto-play needs a recent Streamlit. Use **Step ▸** to advance the demo.")

# ----------------------------------------------------------------------------
# Top bar
# ----------------------------------------------------------------------------
df_hist = history_df()
K = kpis(df_hist)
pol_hash = policy_hash(get_policy())
ss = st.session_state
live_now = ss["lf_autoplay"] and ss["lf_idx"] < len(ss["lf_script"])
band_chip = band_badge(ss["lf_assessment"]["band"]) if ss["lf_assessment"] else "<span class='lf-chip'>band pending</span>"
consent_txt = "consent ✓" if ss["lf_consent"] is True else ("consent ✗" if ss["lf_consent"] is False else "consent —")
st.markdown(f"""
<div class='lf-topbar'>
  <div class='lf-brand'>LOANFIT<small>LOAN ELIGIBILITY AGENT</small></div>
  <span class='lf-chip emer'><span class='lf-dot{'' if live_now or ss['lf_feed_on'] else ' off'}'></span>{'LIVE' if live_now or ss['lf_feed_on'] else 'PAUSED'}</span>
  <span class='lf-chip gold'>🏦 {html_mod.escape(ss['lf_bank'])}</span>
  <span class='lf-chip'>{html_mod.escape(SCENARIOS[ss['lf_scenario']]['title'])}</span>
  <span class='lf-chip cy'>{consent_txt}</span>
  {band_chip}
  <span class='lf-chip vi'>agreement {K['agreement']:.1f}% · target ≥85%</span>
  <span class='lf-chip'>policy #{pol_hash}</span>
  <span class='lf-chip'>{html_mod.escape(ss['lf_central'])} · simulated</span>
</div>
""", unsafe_allow_html=True)

tab_live, tab_studio, tab_ops, tab_eval, tab_gov = st.tabs(
    ["🎬 Live Agent", "🎛 Assessment Studio", "📊 Operations", "🧪 Evaluation Lab", "🛡 Governance & Data"])

# ============================================================================
# TAB 1 — LIVE AGENT
# ============================================================================
with tab_live:
    left, right = st.columns([1.55, 1], gap="large")
    with left:
        sec("Conversation — auto-played, fully interactive", "")
        chat_box = st.container()

        def render_chat():
            s = st.session_state
            if s["lf_autoplay"] and s["lf_idx"] < len(s["lf_script"]):
                if time.time() >= s["lf_next_due"]:
                    advance_script()
                if s["lf_idx"] >= len(s["lf_script"]) and not s["lf_end_toasted"]:
                    s["lf_end_toasted"] = True
                    s["lf_autoplay"] = False
                    st.toast("Demo complete — the floor is yours. Type below or use quick replies.", icon="🎬")
            with chat_box:
                components_html(render_chat_html(), height=540, scrolling=True)

        if FRAG is not None:
            try:
                FRAG(run_every=0.6 if ss["lf_autoplay"] else None)(render_chat)()
            except TypeError:
                render_chat()
        else:
            render_chat()

        qr = st.columns(4)
        stage = ss["lf_stage"]
        if ss["lf_consent"] is None and stage in ("greet", "consent"):
            opts = [("Yes, I consent", "Yes, I consent"), ("No, continue without", "No"),
                    ("اردو میں بات کریں", "مجھے قرض کے بارے میں معلومات چاہیے"), ("हिन्दी में बात करें", "मुझे लोन के बारे में जानकारी चाहिए")]
        elif ss["lf_assessment"]:
            opts = [(T("next_lead"), "Please create a lead and send to a loan officer"),
                    (T("next_human"), "I want a human officer"),
                    ("Will I definitely get it?", "Will I definitely get it?"),
                    ("Book a callback", "Please book a callback")]
        elif stage == "support":
            opts = [("Connect hardship team", "human officer please"), ("Book a callback", "callback please"),
                    ("ਪੰਜਾਬੀ ਵਿੱਚ ਗੱਲ ਕਰੋ", "ਮੈਨੂੰ ਲੋਨ ਬਾਰੇ ਜਾਣਕਾਰੀ ਚਾਹੀਦੀ ਹੈ"), ("Restart demo", "restart")]
        else:
            opts = [("Personal loan", "personal loan"), ("Home loan", "home loan"),
                    ("Auto loan", "auto loan"), ("Business loan", "business loan")]
        for col, (label, payload) in zip(qr, opts):
            with col:
                if st.button(label, use_container_width=True, key=f"qr_{label[:18]}"):
                    if payload == "restart":
                        rebuild_case(autoplay=True)
                    else:
                        handle_user_text(payload)
                    st.rerun()

        user_text = st.chat_input("Type as the customer… (English · اردو · हिन्दी · ਪੰਜਾਬੀ)", key="lf_chat")
        if user_text:
            handle_user_text(user_text)
            st.rerun()

        up1, up2 = st.columns([1.4, 1])
        with up1:
            up = st.file_uploader("Upload a document (.txt / .csv parsed locally · PDF/images honestly flagged low-confidence)",
                                  type=["txt", "csv", "pdf", "png", "jpg", "jpeg"], key="lf_upload")
            if up is not None and up.file_id not in ss["lf_processed_files"]:
                ss["lf_processed_files"].add(up.file_id)
                content = ""
                if up.name.lower().endswith((".txt", ".csv")):
                    content = up.getvalue().decode("utf-8", errors="replace")
                process_upload(up.name, content)
                st.rerun()
        with up2:
            st.markdown("<div class='lf-muted' style='margin-bottom:6px'>Or attach a synthetic document:</div>", unsafe_allow_html=True)
            d1, d2 = st.columns(2)
            with d1:
                if st.button("📄 Salary slip", use_container_width=True):
                    f = ss["lf_facts"]
                    doc = f"PAY SLIP\nName: {ss['lf_customer']['name']}\nEmployer: Meridian Textiles\nNet Salary: {int(f.get('income_stated', 150000)):,}\nMonth: current"
                    process_upload("salary_slip.txt", doc); st.rerun()
            with d2:
                if st.button("🧾 Bank statement", use_container_width=True):
                    f = ss["lf_facts"]
                    doc = f"BANK STATEMENT (6 months)\nName: {ss['lf_customer']['name']}\nAverage Deposits: {int(f.get('income_stated', 150000)):,}\nExisting EMI: {int(f.get('existing', 0)):,}"
                    process_upload("bank_statement.txt", doc); st.rerun()

    with right:
        sec("Case file", "cy")
        f = ss["lf_facts"]; cust = ss["lf_customer"]
        boot = " boot" if ss["lf_boot"] else ""
        facts_rows = "".join(
            f"<div class='lf-doc'><span class='lf-muted' style='min-width:120px'>{k}</span><span>{v}</span></div>"
            for k, v in [
                ("Age", f.get("age", "—")), ("Employment", f.get("employment", "—")),
                ("Income stated", fmt_money(f["income_stated"]) if f.get("income_stated") else "—"),
                ("Income used", fmt_money(ss["lf_assessment"]["income_used"]) if ss["lf_assessment"] else "—"),
                ("Existing EMIs", fmt_money(f["existing"]) if f.get("existing") is not None else "—"),
                ("Requested", fmt_money(f["amount"]) if f.get("amount") else "—"),
                ("Tenure", f"{f.get('tenure','—')} months"),
                ("Co-applicant", "yes" if f.get("coapp") else "no"),
            ])
        conf = ss["lf_assessment"]["confidence"] if ss["lf_assessment"] else 0
        st.markdown(f"""<div class='lf-card{boot}'>
        <div style='display:flex;justify-content:space-between;align-items:center'>
          <b style='font-size:16px'>{html_mod.escape(cust['name'])}</b>
          <span class='lf-mono'>{cust['masked']}</span></div>
        <div class='lf-muted'>Product: {html_mod.escape(get_policy()[ss['lf_product']]['label'])} · bureau score {cust['score'] or '—'} {'(consented)' if ss['lf_consent'] is True else '(not accessed)'}</div>
        <div style='margin-top:8px'>{facts_rows}</div>
        <div class='lf-doc'><span class='lf-muted' style='min-width:120px'>Confidence</span>
          <span style='flex:1'><span style='display:block;height:8px;border-radius:6px;background:#0A1626'>
          <span style='display:block;height:8px;border-radius:6px;width:{conf*100:.0f}%;background:linear-gradient(90deg,#8A6A2C,#E9B44C)'></span></span></span>
          <span>{conf*100:.0f}%</span></div>
        </div>""", unsafe_allow_html=True)

        need = docs_for(ss["lf_product"], f.get("employment", "salaried"))
        pend = ss["lf_docs_pending"] or [d for d in need if d not in ss["lf_docs_verified"]]
        docs_html = "".join(
            f"<div class='lf-doc'><span class='{'ok' if d in ss['lf_docs_verified'] else 'pend'}'>{'✓' if d in ss['lf_docs_verified'] else '○'}</span>{html_mod.escape(d)}</div>"
            for d in need)
        flags_html = "".join(f"<div class='lf-doc'><span style='color:{VIOLET}'>🛡</span><span class='lf-muted'>{html_mod.escape(x)} (internal)</span></div>" for x in ss["lf_flags"]) or "<div class='lf-muted'>No flags raised.</div>"
        st.markdown(f"<div class='lf-card{boot}'><b>Document checklist</b>{docs_html}<hr style='border-color:#24466B'><b>Internal flags</b>{flags_html}</div>", unsafe_allow_html=True)

        a = ss["lf_assessment"]
        b1, b2 = st.columns(2)
        with b1:
            if st.button("📁 Create lead", type="primary", use_container_width=True, disabled=a is None):
                do_create_lead(); st.rerun()
        with b2:
            if st.button("🛡 Escalate to human", use_container_width=True):
                do_escalate("customer requested human officer"); st.rerun()
        b3, b4 = st.columns(2)
        with b3:
            if a is not None:
                note = handoff_note(a, f, cust, ss["lf_consent"], ss["lf_docs_verified"], pend, ss["lf_flags"])
                if st.download_button("⬇ Handoff JSON", json.dumps(note, indent=2),
                                      file_name=f"handoff_{cust['masked'][-4:]}.json", mime="application/json",
                                      use_container_width=True, on_click=log_audit, args=("export", "handoff JSON")):
                    pass
            else:
                st.button("⬇ Handoff JSON", use_container_width=True, disabled=True)
        with b4:
            transcript = "\n".join(f"[{m['ts']}] {m['role'].upper()} ({m['kind']}): {m['text'] or 'summary card'}" for m in ss["lf_msgs"])
            st.download_button("⬇ Transcript", transcript or "demo starting…", file_name="loanfit_transcript.txt",
                               use_container_width=True, on_click=log_audit, args=("export", "transcript"))
        if st.button("✨ Start fresh assessment", use_container_width=True):
            ss["lf_facts"] = {"age": None, "employment": None, "emp_months": 24, "income_stated": None,
                              "income_doc": None, "existing": None, "amount": None, "tenure": None,
                              "coapp": None, "coapp_income": 0}
            ss["lf_consent"] = None; ss["lf_assessment"] = None
            ss["lf_docs_verified"] = []; ss["lf_docs_pending"] = []; ss["lf_income_verified"] = False
            ss["lf_flags"] = []; ss["lf_stage"] = "greet"; ss["lf_autoplay"] = False
            agent_say(T("greet", BANK=ss["lf_bank"]))
            agent_say(T("ask_product"), patch={"stage": "product"})
            st.rerun()
        st.markdown("<div class='lf-muted'>LoanFit is a pre-screening guide. Final approval, rate, and limit are issued only by the bank's credit team. A loan must be repaid; missed payments affect your credit record.</div>", unsafe_allow_html=True)

# ============================================================================
# TAB 2 — ASSESSMENT STUDIO (12 live controls, instant recompute)
# ============================================================================
with tab_studio:
    ctl, out = st.columns([1, 1.6], gap="large")
    with ctl:
        sec("Shape the application — every control is live", "emer")
        prod = st.selectbox("Product", list(POLICY_DEFAULT.keys()),
                            format_func=lambda p: POLICY_DEFAULT[p]["label"], key="st_prod")
        p = get_policy()[prod]
        amount = st.slider("Requested amount / asset price", int(p["min_income"]), int(p["max_amount"]),
                           int(st.session_state.get("st_amount", min(800000, p["max_amount"]))),
                           step=50000, key="st_amount")
        tenure = st.slider("Tenure (months)", p["tenure_min"], p["tenure_max"],
                           int(st.session_state.get("st_tenure", 36)), 6, key="st_tenure")
        income = st.slider("Monthly net income", 10000, 1500000,
                           int(st.session_state.get("st_income", 210000)), 5000, key="st_income")
        existing = st.slider("Existing monthly installments", 0, 500000,
                             int(st.session_state.get("st_existing", 25000)), 2500, key="st_existing")
        rate_mid = st.slider("Indicative rate (%)", float(p["rate_low"] * 100), float(p["rate_high"] * 100),
                             float(st.session_state.get("st_rate", (p["rate_low"] + p["rate_high"]) * 50)),
                             0.25, key="st_rate")
        age = st.number_input("Age (years)", 16, 75, int(st.session_state.get("st_age", 34)), 1, key="st_age")
        emp = st.selectbox("Employment type", ["salaried", "self-employed", "business owner", "farmer", "retired"],
                           key="st_emp")
        emp_months = st.slider("Months in current employment", 0, 240, 36, 3, key="st_empm")
        verified = st.toggle("Income verified by document", value=bool(st.session_state.get("st_verified", True)), key="st_verified")
        consent = st.toggle("Consent recorded", value=bool(st.session_state.get("st_consent", True)), key="st_consent")
        coapp = st.toggle("Co-applicant joins", value=bool(st.session_state.get("st_coapp", False)), key="st_coapp")
        coapp_income = st.slider("Co-applicant verified income", 0, 500000, 60000, 5000,
                                 key="st_coapp_inc", disabled=not coapp)
        cc1, cc2, cc3 = st.columns(3)
        with cc1:
            if st.button("↺ Reset", use_container_width=True, key="st_reset"):
                sync_studio_from_case()
                for k in ("st_empm",): st.session_state.pop(k, None)
                st.rerun()
        with cc2:
            if st.button("🎲 Random", use_container_width=True, key="st_rand"):
                rng = random.Random(time.time_ns())
                st.session_state["st_amount"] = int(rng.uniform(p["min_income"], p["max_amount"]) / 50000) * 50000
                st.session_state["st_income"] = int(rng.uniform(p["min_income"] * 0.7, p["min_income"] * 5) / 5000) * 5000
                st.session_state["st_existing"] = int(rng.uniform(0, st.session_state["st_income"] * 0.35) / 2500) * 2500
                st.session_state["st_tenure"] = rng.randint(p["tenure_min"], p["tenure_max"])
                st.rerun()
        with cc3:
            pass
        sfacts = {"age": age, "employment": emp, "emp_months": emp_months,
                  "income_stated": income, "income_doc": income if verified else None,
                  "existing": existing, "amount": amount, "tenure": tenure,
                  "coapp": coapp, "coapp_income": coapp_income if coapp else 0}
        sa = assess(sfacts, get_policy(), prod, consent=consent, income_verified=verified, flags=[])
    with out:
        sec("Live pre-screening result", "emer")
        if ss["lf_outage"]:
            st.warning("Agent tool outage is being simulated in the Live tab. This sandbox computes locally so you can keep exploring.")
        g1, g2 = st.columns([1, 1.1])
        with g1:
            st.plotly_chart(dbr_gauge(sa), use_container_width=True, config={"displayModeBar": False})
        with g2:
            st.markdown(f"""<div class='lf-card'>
            <div style='margin-bottom:8px'>{band_badge(sa.band)}</div>
            <div class='lf-doc'><span class='lf-muted' style='min-width:170px'>{T('l_amount')}</span><b>{fmt_money(sa.loan_amount)}</b></div>
            <div class='lf-doc'><span class='lf-muted' style='min-width:170px'>Max eligible loan</span><b style='color:{GOLD_HI}'>{fmt_money(sa.max_loan)}</b></div>
            {f"<div class='lf-doc'><span class='lf-muted' style='min-width:170px'>Down payment ({p['down_pct']*100:.0f}%)</span><b>{fmt_money(sa.down_payment)}</b></div>" if sa.down_payment else ""}
            <div class='lf-doc'><span class='lf-muted' style='min-width:170px'>{T('l_emi')}</span><b>{fmt_range(sa.emi_low, sa.emi_high)}</b></div>
            <div class='lf-doc'><span class='lf-muted' style='min-width:170px'>At slider rate {rate_mid:.2f}%</span><b>{fmt_money(emi(sa.loan_amount, rate_mid/100, tenure))}/mo</b></div>
            <div class='lf-doc'><span class='lf-muted' style='min-width:170px'>Confidence</span><b>{sa.confidence*100:.0f}%</b></div>
            <div class='lf-muted' style='margin-top:6px'>{html_mod.escape(" ".join(T(k, **kw) for k, kw in sa.reason_keys))}</div>
            </div>""", unsafe_allow_html=True)
            if sa.suggestions:
                st.markdown("<div class='lf-card'><b>Move into the Likely-eligible band:</b>" +
                            "".join(f"<div class='lf-doc'><span class='ok'>▸</span>{html_mod.escape(T(k, **kw))}</div>" for k, kw in sa.suggestions) +
                            "</div>", unsafe_allow_html=True)
        st.plotly_chart(amort_fig(sa), use_container_width=True, config={"displayModeBar": False})
        with st.expander("Show the working (plain terms)"):
            for w in sa.working:
                st.markdown(f"<div class='lf-mono'>{html_mod.escape(w)}</div>", unsafe_allow_html=True)
            st.markdown(f"<div class='lf-muted'>{T('dbr_explain')} {T('estimate_tag')}</div>", unsafe_allow_html=True)
        e1, e2 = st.columns(2)
        with e1:
            st.download_button("⬇ Export assessment JSON", json.dumps(asdict(sa), indent=2),
                               file_name="assessment.json", mime="application/json",
                               use_container_width=True, on_click=log_audit, args=("export", "studio assessment"))
        with e2:
            if st.button("📁 Create lead from studio", type="primary", use_container_width=True):
                lid = create_lead_record(asdict(sa), sfacts,
                                         {"name": "Studio Applicant", "masked": "••••0000"},
                                         consent, ["Studio inputs"] if verified else [],
                                         [] if verified else ["Income document"], [])
                st.toast(f"Lead {lid} created from Studio.", icon="📁")
                st.rerun()

# ============================================================================
# TAB 3 — OPERATIONS (KPIs · live feed · charts · full lead CRUD)
# ============================================================================
with tab_ops:
    kcols = st.columns(6)
    cards = [
        ("Pre-screen ↔ final agreement", f"{K['agreement']:.1f}%", "target ≥ 85%", K["agreement"] >= 85),
        ("Conversation completion", f"{K['completion']:.1f}%", "target ≥ 80%", K["completion"] >= 80),
        ("Docs right first time", f"{K['docs']:.1f}%", "target ≥ 90%", K["docs"] >= 90),
        ("Customer satisfaction", f"{K['csat']:.2f} / 5", "target ≥ 4.2", K["csat"] >= 4.2),
        ("Escalation rate", f"{K['escalation']:.1f}%", "target ≤ 10%", K["escalation"] <= 10),
        ("Complaint rate", f"{K['complaint']:.1f}%", "target ≤ 2%", K["complaint"] <= 2),
    ]
    for col, (lab, val, tgt, ok) in zip(kcols, cards):
        with col:
            st.markdown(kpi_card(lab, val, tgt, ok), unsafe_allow_html=True)

    feed_col, chart_col = st.columns([1, 1.7], gap="large")
    with feed_col:
        sec("Live branch feed", "cy")
        feed_box = st.container()
        FEED_ICON = {"lead": "📁", "doc": "📄", "bureau": "🧾", "escalation": "🛡", "app": "📨",
                     "callback": "📞", "consent": "✅", "policy": "⚖️", "export": "⬇️", "purge": "🗑",
                     "secret": "⛔", "view": "💾", "edit": "✏️", "delete": "🗑", "restore": "↩️"}
        FEED_TPL = [
            ("app", "Application received · {prod} · {amt}"),
            ("doc", "Document verified · salary slip · confidence 96%"),
            ("bureau", "Bureau check (consented) · score {score} · ID ••••{last4}"),
            ("lead", "Lead moved to officer queue · {prod}"),
            ("consent", "Consent recorded · yes · ID ••••{last4}"),
            ("callback", "Callback booked · tools unavailable"),
            ("escalation", "Escalation · possible document irregularity"),
        ]
        def render_feed():
            s = st.session_state
            if s["lf_feed_on"] and time.time() >= s["lf_feed_due"]:
                s["lf_feed_due"] = time.time() + 2.5
                rng = random.Random(time.time_ns())
                kind, tpl = rng.choices(FEED_TPL, weights=[30, 20, 14, 14, 10, 6, 6])[0]
                prod = rng.choice(list(POLICY_DEFAULT.keys()))
                body = tpl.format(prod=prod, amt=fmt_money(rng.randint(2, 60) * 100000),
                                  score=rng.randint(590, 810), last4=rng.randint(1000, 9999))
                log_event(kind, body)
                if kind == "app" and rng.random() < 0.5:
                    b = rng.choices(["likely", "borderline", "not"], weights=[.46, .34, .20])[0]
                    fb = b if rng.random() < 0.90 else rng.choice([x for x in ["likely", "borderline", "not"] if x != b])
                    ex("INSERT INTO applications(day,product,band,final_band,docs_right,completed,csat,escalated,complained) VALUES(?,?,?,?,?,?,?,?,?)",
                       (date.today().isoformat(), prod, b, fb, int(rng.random() < .94),
                        int(rng.random() < .86), max(1, min(5, rng.gauss(4.5, .4))),
                        int(rng.random() < .06), int(rng.random() < .012)))
            rows = q("SELECT * FROM events ORDER BY id DESC LIMIT 14")
            today_n = q("SELECT COUNT(*) AS n FROM applications WHERE day=?", (date.today().isoformat(),))[0]["n"]
            html_rows = "".join(
                f"<div class='lf-feed-row'><span class='t'>{r['ts'][11:19]}</span><span>{FEED_ICON.get(r['kind'],'•')}</span><span>{html_mod.escape(r['body'])}</span></div>"
                for r in rows)
            with feed_box:
                st.markdown(f"<div class='lf-muted'>Today: <b style='color:{GOLD_HI}'>{today_n}</b> applications · feed {'running' if s['lf_feed_on'] else 'paused'} · toggle in sidebar</div>", unsafe_allow_html=True)
                with st.container(height=330):
                    st.markdown(html_rows or "<div class='lf-muted'>Waiting for events…</div>", unsafe_allow_html=True)
        if FRAG is not None:
            try:
                FRAG(run_every=2.5 if ss["lf_feed_on"] else None)(render_feed)()
            except TypeError:
                render_feed()
        else:
            render_feed()

    with chart_col:
        sec("Quality trends & mix", "cy")
        daily = df_hist.groupby("day").apply(lambda g: (g["band"] == g["final_band"]).mean() * 100, include_groups=False).reset_index(name="agreement")
        fig = go.Figure()
        fig.add_trace(go.Scatter(x=daily["day"], y=daily["agreement"], mode="lines+markers",
                                 name="Agreement", line=dict(color=GOLD, width=3),
                                 marker=dict(size=7, color=GOLD_HI),
                                 fill="tozeroy", fillcolor="rgba(233,180,76,.08)"))
        fig.add_hline(y=85, line_dash="dash", line_color=EMER,
                      annotation_text="Target 85%", annotation_font_color=EMER)
        fig.update_layout(title=dict(text="Pre-screening agreement with final credit decisions", font=dict(size=13, color=MUTED)),
                          yaxis_range=[60, 100], showlegend=False)
        st.plotly_chart(fig_base(fig, 280), use_container_width=True, config={"displayModeBar": False})
        cc1, cc2 = st.columns(2)
        with cc1:
            mix = df_hist["band"].value_counts().reindex(["likely", "borderline", "not"]).fillna(0)
            pie = go.Figure(go.Pie(labels=[T("band_" + b) for b in mix.index], values=mix.values, hole=.62,
                                   marker=dict(colors=[EMER, AMBER, DANGER],
                                               pattern=dict(shape=["/", "x", "."], fgcolor="#081120", size=7, solidity=.3),
                                               line=dict(color="#081120", width=2)),
                                   textinfo="percent", textfont=dict(color="#081120", size=13)))
            pie.update_layout(title=dict(text="Band mix (patterns + labels for accessibility)", font=dict(size=12, color=MUTED)),
                              legend=dict(orientation="h", y=-0.12))
            st.plotly_chart(fig_base(pie, 280), use_container_width=True, config={"displayModeBar": False})
        with cc2:
            n0 = len(df_hist)
            stages = ["Started", "Consented", "Facts complete", "Docs uploaded", "Assessed", "Lead created"]
            vals = [n0, int(n0 * .9), int(n0 * .84), int(n0 * .74), int(n0 * .70), int(n0 * .52)]
            fun = go.Figure(go.Funnel(y=stages, x=vals, textinfo="value+percent initial",
                                      marker=dict(color=[GOLD, CYAN, EMER, VIOLET, MAGENTA, AMBER],
                                                  line=dict(color="#081120", width=1)),
                                      textfont=dict(color="#081120")))
            fun.update_layout(title=dict(text="Conversation funnel", font=dict(size=12, color=MUTED)))
            st.plotly_chart(fig_base(fun, 280), use_container_width=True, config={"displayModeBar": False})

    # ---- Lead manager: search / filter / sort / saved views / bulk / undo / drawer / reorder
    sec("Loan officer queue — full CRUD", "cy")
    t1, t2, t3, t4, t5 = st.columns([1.4, 1, 1, 1, .8])
    with t1: query = st.text_input("Search name / product / note", key="ops_q", placeholder="e.g. Ayesha, home, borderline…")
    with t2: f_band = st.selectbox("Band", ["All", "likely", "borderline", "not"], key="ops_band",
                                   format_func=lambda b: "All bands" if b == "All" else T("band_" + b))
    with t3: f_status = st.selectbox("Status", ["All", "New", "In review", "Docs pending", "Approved (credit team)", "Declined (credit team)"], key="ops_status")
    with t4: f_sort = st.selectbox("Sort by", ["Created", "Priority", "Amount", "DBR"], key="ops_sort")
    with t5: f_order = st.selectbox("Order", ["Newest", "Oldest", "Top first", "Lowest"], key="ops_order")
    sig = (query, f_band, f_status, f_sort, f_order)
    if ss.get("ops_sig") != sig:
        ss["ops_sig"] = sig; ss["lf_page"] = 0

    v1, v2, v3 = st.columns([1.4, 1.4, 1])
    views = {r["name"]: json.loads(r["payload"]) for r in q("SELECT * FROM views")}
    with v1:
        pick = st.selectbox("Saved views", ["— choose —"] + list(views.keys()), key="ops_view_pick")
        if pick != "— choose —" and st.button("Apply view", key="ops_view_apply"):
            v = views[pick]
            st.session_state["ops_q"] = v["q"]; st.session_state["ops_band"] = v["band"]
            st.session_state["ops_status"] = v["status"]; st.session_state["ops_sort"] = v["sort"]
            st.session_state["ops_order"] = v["order"]
            log_audit("view", f"applied saved view '{pick}'")
            st.rerun()
    with v2:
        vn = st.text_input("Save current filters as", key="ops_view_name", placeholder="My working view")
        if st.button("💾 Save view", key="ops_view_save") and vn.strip():
            ex("INSERT OR REPLACE INTO views VALUES(?,?)", (vn.strip(), json.dumps(
                {"q": query, "band": f_band, "status": f_status, "sort": f_sort, "order": f_order})))
            log_audit("view_save", vn.strip()); log_event("view", f"Saved view '{vn.strip()}'")
            st.toast(f"View '{vn.strip()}' saved.", icon="💾"); st.rerun()
    with v3:
        if pick != "— choose —" and st.button("Delete view", key="ops_view_del"):
            ex("DELETE FROM views WHERE name=?", (pick,)); log_audit("view", f"deleted '{pick}'"); st.rerun()

    leads = [dict(r) for r in q("SELECT * FROM leads WHERE deleted=0")]
    if query:
        ql = query.lower()
        leads = [l for l in leads if ql in l["name"].lower() or ql in l["product"] or ql in (l["note"] or "").lower() or ql in l["band"]]
    if f_band != "All": leads = [l for l in leads if l["band"] == f_band]
    if f_status != "All": leads = [l for l in leads if l["status"] == f_status]
    sort_key = {"Created": "created", "Priority": "priority", "Amount": "amount", "DBR": "dbr"}[f_sort]
    reverse = f_order in ("Newest", "Top first")
    leads.sort(key=lambda l: l[sort_key], reverse=reverse)
    page_size = 6
    n_pages = max(1, math.ceil(len(leads) / page_size))
    ss["lf_page"] = min(ss["lf_page"], n_pages - 1)
    page = leads[ss["lf_page"] * page_size:(ss["lf_page"] + 1) * page_size]

    ba1, ba2, ba3, ba4, ba5 = st.columns([1, 1, 1, 1, 1.4])
    selected = [l["id"] for l in page if st.session_state.get(f"sel_{l['id']}")]
    with ba1:
        if st.button(f"⬇ Export selected ({len(selected)})", use_container_width=True, disabled=not selected):
            rows = [l for l in leads if l["id"] in selected]
            csv = pd.DataFrame(rows)[["id", "masked_id", "product", "band", "amount", "tenure", "dbr", "consent", "status", "created"]].to_csv(index=False)
            log_audit("export", f"{len(rows)} leads CSV")
            st.download_button("Confirm download", csv, file_name="leads_export.csv", mime="text/csv", key="ops_dl")
    with ba2:
        if st.button(f"🗑 Delete selected ({len(selected)})", use_container_width=True, disabled=not selected):
            ss["lf_trash_leads"] = selected[:]
            for lid in selected:
                ex("UPDATE leads SET deleted=1 WHERE id=?", (lid,))
                st.session_state.pop(f"sel_{lid}", None)
            log_event("delete", f"{len(selected)} leads soft-deleted (undo available)")
            log_audit("lead_delete", ",".join(selected))
            st.toast(f"{len(selected)} leads deleted — Undo below.", icon="🗑"); st.rerun()
    with ba3:
        if ss["lf_trash_leads"] and st.button(f"↩ Undo ({len(ss['lf_trash_leads'])})", use_container_width=True):
            for lid in ss["lf_trash_leads"]:
                ex("UPDATE leads SET deleted=0 WHERE id=?", (lid,))
            log_audit("restore", ",".join(ss["lf_trash_leads"]))
            log_event("restore", f"{len(ss['lf_trash_leads'])} leads restored")
            ss["lf_trash_leads"] = []
            st.toast("Restored.", icon="↩️"); st.rerun()
    with ba4:
        if st.button("◀ Prev", use_container_width=True, disabled=ss["lf_page"] == 0):
            ss["lf_page"] -= 1; st.rerun()
    with ba5:
        c_a, c_b = st.columns([1, 1])
        with c_a:
            st.markdown(f"<div class='lf-muted' style='padding-top:8px'>Page {ss['lf_page']+1}/{n_pages} · {len(leads)} leads</div>", unsafe_allow_html=True)
        with c_b:
            if st.button("Next ▶", use_container_width=True, disabled=ss["lf_page"] >= n_pages - 1):
                ss["lf_page"] += 1; st.rerun()

    list_col, drawer_col = st.columns([1.5, 1], gap="large")
    with list_col:
        if not leads:
            st.markdown("<div class='lf-card'>No leads match. Create one from the Live Agent or the Studio — the queue updates instantly.</div>", unsafe_allow_html=True)
        for l in page:
            r1, r2, r3 = st.columns([.5, 4.2, 1])
            with r1:
                st.checkbox("sel", key=f"sel_{l['id']}", label_visibility="collapsed")
            with r2:
                st.markdown(f"""<div class='lf-card' style='padding:10px 14px;margin-bottom:6px'>
                <div style='display:flex;justify-content:space-between;gap:8px;flex-wrap:wrap'>
                <b>{html_mod.escape(l['name'])}</b><span class='lf-mono'>{l['masked_id']}</span></div>
                <div style='display:flex;gap:10px;align-items:center;flex-wrap:wrap;margin-top:4px'>
                {band_badge(l['band'])}<span class='lf-chip'>{html_mod.escape(l['product'])}</span>
                <span>{fmt_money(l['amount'])}</span><span class='lf-muted'>{l['tenure']}m · DBR {l['dbr']*100:.1f}% · consent {l['consent']}</span>
                <span class='lf-chip cy'>{html_mod.escape(l['status'])}</span>
                <span class='lf-muted'>prio {l['priority']}</span></div></div>""", unsafe_allow_html=True)
            with r3:
                if st.button("Open ▸", key=f"open_{l['id']}", use_container_width=True):
                    ss["lf_sel_lead"] = l["id"]
                    log_audit("lead_view", l["id"]); st.rerun()
        sec("Priority queue — reorder", "cy")
        top = sorted(leads, key=lambda x: x["priority"])[:6]
        for i, l in enumerate(top):
            q1, q2, q3, q4 = st.columns([.6, 3, .7, .7])
            with q1: st.markdown(f"<div style='padding-top:6px;color:{GOLD_HI}'><b>#{i+1}</b></div>", unsafe_allow_html=True)
            with q2: st.markdown(f"<div style='padding-top:6px'>{html_mod.escape(l['name'])} · {html_mod.escape(l['product'])}</div>", unsafe_allow_html=True)
            with q3:
                if st.button("▲", key=f"up_{l['id']}", disabled=i == 0, use_container_width=True):
                    prev = top[i - 1]
                    ex("UPDATE leads SET priority=? WHERE id=?", (prev["priority"], l["id"]))
                    ex("UPDATE leads SET priority=? WHERE id=?", (l["priority"], prev["id"]))
                    log_audit("edit", f"reordered {l['id']} ↑"); st.rerun()
            with q4:
                if st.button("▼", key=f"dn_{l['id']}", disabled=i == len(top) - 1, use_container_width=True):
                    nxt = top[i + 1]
                    ex("UPDATE leads SET priority=? WHERE id=?", (nxt["priority"], l["id"]))
                    ex("UPDATE leads SET priority=? WHERE id=?", (l["priority"], nxt["id"]))
                    log_audit("edit", f"reordered {l['id']} ↓"); st.rerun()

    with drawer_col:
        sel = ss.get("lf_sel_lead")
        row = q("SELECT * FROM leads WHERE id=? AND deleted=0", (sel,)) if sel else []
        if row:
            l = dict(row[0])
            sec(f"Case drawer · {l['id']}", "vi")
            st.markdown(f"<div class='lf-card'><b>{html_mod.escape(l['name'])}</b> <span class='lf-mono'>{l['masked_id']}</span><br>{band_badge(l['band'])} <span class='lf-chip'>{html_mod.escape(l['product'])}</span><div class='lf-muted' style='margin-top:6px'>Created {l['created'][:16].replace('T',' ')}</div></div>", unsafe_allow_html=True)
            new_status = st.selectbox("Status", ["New", "In review", "Docs pending", "Approved (credit team)", "Declined (credit team)"],
                                      index=["New", "In review", "Docs pending", "Approved (credit team)", "Declined (credit team)"].index(l["status"]),
                                      key=f"dr_status_{l['id']}")
            new_note = st.text_area("Officer note (no character judgments — facts only)", value=l["note"] or "", key=f"dr_note_{l['id']}")
            d1, d2 = st.columns(2)
            with d1:
                if st.button("💾 Save changes", type="primary", use_container_width=True, key=f"dr_save_{l['id']}"):
                    ex("UPDATE leads SET status=?, note=? WHERE id=?", (new_status, new_note, l["id"]))
                    log_event("edit", f"Lead {l['id']} → {new_status}")
                    log_audit("lead_update", l["id"])
                    st.toast("Lead updated.", icon="✏️"); st.rerun()
            with d2:
                if st.button("Close drawer", use_container_width=True, key=f"dr_close_{l['id']}"):
                    ss["lf_sel_lead"] = None; st.rerun()
            note = {"customer_id": l["masked_id"], "product": l["product"], "band": l["band"],
                    "key_numbers": {"loan": l["amount"], "emi_range": [round(l["emi_low"]), round(l["emi_high"])],
                                    "tenure_months": l["tenure"], "dbr_high": round(l["dbr"], 4)},
                    "documents_verified": json.loads(l["docs_verified"]), "documents_pending": json.loads(l["docs_pending"]),
                    "consent_recorded": l["consent"], "flags_raised": json.loads(l["flags"]),
                    "summary": f"{l['name']} · {l['product']} · {l['band']} · {l['status']}"}
            with st.expander("Internal handoff note"):
                st.json(note)
            st.download_button("⬇ Handoff JSON", json.dumps(note, indent=2),
                               file_name=f"handoff_{l['id']}.json", use_container_width=True,
                               on_click=log_audit, args=("export", f"handoff {l['id']}"), key=f"dr_dl_{l['id']}")
        else:
            sec("New lead (manual entry)", "vi")
            with st.form("manual_lead"):
                mn = st.text_input("Customer name", "Walk-in Customer")
                mp = st.selectbox("Product", list(POLICY_DEFAULT.keys()), format_func=lambda x: POLICY_DEFAULT[x]["label"])
                m_inc = st.number_input("Monthly net income", 10000, 5000000, 150000, 5000)
                m_exist = st.number_input("Existing monthly installments", 0, 2000000, 10000, 2500)
                m_amt = st.number_input("Requested amount", 50000, 40000000, 600000, 50000)
                m_ten = st.number_input("Tenure (months)", 6, 300, 36, 6)
                m_age = st.number_input("Age", 16, 75, 32)
                m_cons = st.selectbox("Consent recorded", ["yes", "no"])
                m_ver = st.checkbox("Income verified by document", value=True)
                if st.form_submit_button("Assess & create lead", type="primary"):
                    mf = {"age": m_age, "employment": "salaried", "emp_months": 24,
                          "income_stated": m_inc, "income_doc": m_inc if m_ver else None,
                          "existing": m_exist, "amount": m_amt, "tenure": m_ten,
                          "coapp": False, "coapp_income": 0}
                    ma = assess(mf, get_policy(), mp, consent=(m_cons == "yes"), income_verified=m_ver, flags=[])
                    lid = create_lead_record(asdict(ma), mf, {"name": mn, "masked": "••••" + str(random.randint(1000, 9999))},
                                             m_cons == "yes", ["Verified slip"] if m_ver else [], [] if m_ver else ["Income document"], [])
                    st.toast(f"Lead {lid} created · {ma.band}.", icon="📁"); st.rerun()

# ============================================================================
# TAB 4 — EVALUATION LAB
# ============================================================================
with tab_eval:
    sec("Batch evaluation vs simulated credit-team decisions", "vi")
    e1, e2, e3, e4 = st.columns([1, 1, 1, 1.4])
    with e1: ev_seed = st.number_input("Seed (reproducibility)", 0, 10**9, SEED, 1, key="ev_seed")
    with e2: ev_n = st.slider("Synthetic applicants", 60, 600, 240, 20, key="ev_n")
    with e3:
        run_clicked = st.button("▶ Run evaluation", type="primary", use_container_width=True)
    with e4:
        st.markdown(f"<div class='lf-muted' style='padding-top:6px'>Ground truth = engine on fully verified facts (incl. hidden obligations). Agent sees noisy stated income, occasional missing docs & declined consent. Same seed + policy → identical result hash.</div>", unsafe_allow_html=True)
    if run_clicked or not ss["lf_eval_reports"]:
        with st.spinner("Assessing synthetic applicants…"):
            rep = run_evaluation(int(ev_seed), int(ev_n))
        ss["lf_eval_reports"].append(rep)
        ss["lf_eval_reports"] = ss["lf_eval_reports"][-3:]
    rep = ss["lf_eval_reports"][-1]
    prev = ss["lf_eval_reports"][-2] if len(ss["lf_eval_reports"]) > 1 else None
    if prev and prev["hash"] == rep["hash"]:
        st.success(f"Reproducible ✓ — identical result hash `{rep['hash']}` across runs (seed {rep['seed']}, policy #{rep['policy_hash']}).")
    elif prev:
        st.info(f"Result hash `{rep['hash']}` (previous `{prev['hash']}`) — inputs changed, so results changed. Deterministic per seed.")

    m1, m2, m3, m4 = st.columns(4)
    mets = [("Agreement with final decision", f"{rep['agreement']:.1f}%", "target ≥ 85%", rep["agreement"] >= 85),
            ("Docs right first time", f"{rep['docs_first_right']:.1f}%", "target ≥ 90%", rep["docs_first_right"] >= 90),
            ("Latency per assessment", f"{rep['latency_ms']:.3f} ms", "target ≤ 50 ms", rep["latency_ms"] <= 50),
            ("Applicants evaluated", f"{rep['n']}", f"seed {rep['seed']}", True)]
    for col, (lab, val, tgt, ok) in zip((m1, m2, m3, m4), mets):
        with col: st.markdown(kpi_card(lab, val, tgt, ok), unsafe_allow_html=True)

    c1, c2 = st.columns([1, 1.3])
    with c1:
        bands = ["likely", "borderline", "not"]
        cm = np.array(rep["confusion"])
        heat = go.Figure(go.Heatmap(z=cm, x=[T("band_" + b) for b in bands], y=[T("band_" + b) for b in bands],
                                    colorscale=[[0, "#0C1B30"], [0.5, "#E9B44C"], [1, "#27D98C"]],
                                    showscale=False, text=cm, texttemplate="%{text}",
                                    textfont=dict(size=17, color="#F4EDDD")))
        heat.update_layout(title=dict(text="Confusion — agent band (rows) vs final (cols)", font=dict(size=13, color=MUTED)),
                           xaxis_title="Final decision", yaxis_title="Agent band", yaxis_autorange="reversed")
        st.plotly_chart(fig_base(heat, 320), use_container_width=True, config={"displayModeBar": False})
    with c2:
        rows_html = "".join(
            f"<tr><td>{band_badge(b)}</td><td>{rep['per_band'][b]['precision']:.1f}%</td><td>{rep['per_band'][b]['recall']:.1f}%</td><td>{rep['per_band'][b]['f1']:.1f}%</td></tr>"
            for b in bands)
        st.markdown(f"<div class='lf-card'><b>Per-band quality</b><table class='lf-table'><tr><th>Band</th><th>Precision</th><th>Recall</th><th>F1</th></tr>{rows_html}</table></div>", unsafe_allow_html=True)
        sub_html = "".join(f"<tr><td>{html_mod.escape(k)}</td><td>{v:.1f}%</td><td>{'<span class=lf-pass>✓</span>' if v >= 80 else '<span class=lf-fail>review</span>'}</td></tr>" for k, v in rep["subgroups"].items())
        st.markdown(f"<div class='lf-card'><b>Subgroup agreement (permitted factors only)</b><table class='lf-table'><tr><th>Employment type</th><th>Agreement</th><th>Gate ≥80%</th></tr>{sub_html}</table><div class='lf-muted'>Protected characteristics are never collected or used in any reasoning.</div></div>", unsafe_allow_html=True)

    cal = rep["calibration"]
    if cal:
        cf = go.Figure()
        cf.add_trace(go.Scatter(x=[c["conf"] for c in cal], y=[c["agree"] for c in cal],
                                mode="lines+markers", name="Observed", line=dict(color=CYAN, width=3),
                                marker=dict(size=9, color=CYAN)))
        cf.add_trace(go.Scatter(x=[30, 95], y=[30, 95], mode="lines", name="Perfect calibration",
                                line=dict(color=MUTED, dash="dash")))
        cf.update_layout(title=dict(text="Confidence calibration — stated confidence vs observed agreement", font=dict(size=13, color=MUTED)),
                         xaxis_title="Engine confidence (%)", yaxis_title="Agreement (%)",
                         legend=dict(orientation="h", y=-0.2))
        st.plotly_chart(fig_base(cf, 300), use_container_width=True, config={"displayModeBar": False})
    d1, d2 = st.columns([1, 2])
    with d1:
        st.download_button("⬇ Export evaluation report (JSON)", json.dumps(rep, indent=2),
                           file_name=f"evaluation_seed{rep['seed']}.json", mime="application/json",
                           use_container_width=True, on_click=log_audit, args=("export", "evaluation report"))
    with d2:
        st.markdown(f"<div class='lf-muted' style='padding-top:8px'>Report includes seed, policy hash, app version, confusion matrix, per-band precision/recall/F1, subgroup agreement, calibration bins, and latency — everything needed to reproduce and audit this run.</div>", unsafe_allow_html=True)

# ============================================================================
# TAB 5 — GOVERNANCE & DATA
# ============================================================================
with tab_gov:
    g1, g2 = st.columns([1.2, 1], gap="large")
    with g1:
        sec("Bank identity & policy catalog", "mg")
        ss["lf_bank"] = st.text_input("Bank name ({BANK_NAME})", value=ss["lf_bank"], key="gv_bank")
        ss["lf_central"] = st.text_input("Regulator ({CENTRAL_BANK})", value=ss["lf_central"], key="gv_central")
        gv_prod = st.selectbox("Edit product policy", list(POLICY_DEFAULT.keys()),
                               format_func=lambda x: POLICY_DEFAULT[x]["label"], key="gv_prod")
        gp = get_policy()[gv_prod]
        over = ss["lf_policy_over"].setdefault(gv_prod, {})
        n1, n2 = st.columns(2)
        with n1:
            min_age = st.number_input("Minimum age", 16, 40, int(gp["min_age"]), key=f"gv_age_{gv_prod}")
            min_inc = st.number_input("Minimum income", 10000, 1000000, int(gp["min_income"]), 5000, key=f"gv_inc_{gv_prod}")
            max_amt = st.number_input("Product cap", 100000, 100000000, int(gp["max_amount"]), 100000, key=f"gv_cap_{gv_prod}")
        with n2:
            max_age = st.number_input("Max age at maturity", 50, 80, int(gp["max_age_maturity"]), key=f"gv_mage_{gv_prod}")
            down = st.slider("Down payment (%)", 0, 50, int(gp["down_pct"] * 100), 5, key=f"gv_down_{gv_prod}")
            g_dbr = st.slider("Max DBR (%)", 25, 70, int(gp["max_dbr"] * 100), key=f"gv_dbr_{gv_prod}")
        g_changes = {"min_age": min_age, "min_income": min_inc, "max_amount": max_amt,
                     "max_age_maturity": max_age, "down_pct": down / 100, "max_dbr": g_dbr / 100}
        if any(g_changes[k] != gp[k] for k in g_changes):
            over.update(g_changes)
            log_audit("policy_change", f"{gv_prod} hard rules edited")
            st.rerun()
        st.markdown(f"<div class='lf-muted'>Active policy hash: <span class='lf-mono'>#{policy_hash(get_policy())}</span> — changing any rule restarts the demo with the new source of truth. Hard rules (age, income, employment duration, blacklist) are never bent, even under pressure.</div>", unsafe_allow_html=True)
        with st.expander("View full policy file (JSON)"):
            st.json(get_policy())

        sec("Privacy controls — live", "mg")
        pv = st.text_input("Try the masker: type an ID or account number", "35202-1234567-8", key="gv_mask")
        st.markdown(f"<div class='lf-card'>Stored & displayed as: <span class='lf-mono' style='font-size:16px'>{mask_id(pv)}</span><div class='lf-muted'>Only the last four digits ever appear in messages, leads, exports, and the audit log. PIN / CVV / OTP entries are blocked, scrubbed before storage, and audited — never persisted.</div></div>", unsafe_allow_html=True)
        st.markdown("""<div class='lf-card'><b>Compliance posture (simulated)</b>
        <div class='lf-doc'><span class='ok'>✓</span>Consent-gated bureau access · consent recorded in every handoff</div>
        <div class='lf-doc'><span class='ok'>✓</span>Policy file is the only rule source · protected characteristics never used</div>
        <div class='lf-doc'><span class='ok'>✓</span>Fraud signals → quiet human escalation, customer never accused</div>
        <div class='lf-doc'><span class='ok'>✓</span>Hardship care path · no debt pushed on distressed customers</div>
        <div class='lf-doc'><span class='ok'>✓</span>Every reply labeled estimate, not approval · full cost & risk disclosed</div>
        <div class='lf-doc'><span class='ok'>✓</span>Synthetic data only · offline · no API keys · access auditing on</div></div>""", unsafe_allow_html=True)

    with g2:
        sec("Retention, trash & undo", "mg")
        ret_days = st.slider("Retention window (days)", 1, 90, 30, key="gv_ret")
        r1, r2 = st.columns(2)
        with r1:
            if st.button("Apply retention (soft-delete older)", use_container_width=True):
                cutoff = (datetime.now() - timedelta(days=ret_days)).isoformat()
                old = [r["id"] for r in q("SELECT id FROM leads WHERE deleted=0 AND created<?", (cutoff,))]
                for lid in old:
                    ex("UPDATE leads SET deleted=1 WHERE id=?", (lid,))
                ss["lf_trash_purge"] = old
                log_event("purge", f"Retention applied · {len(old)} leads soft-deleted (>{ret_days}d)")
                log_audit("purge", f"soft-deleted {len(old)}")
                st.toast(f"{len(old)} leads moved to trash — undo available.", icon="🗑"); st.rerun()
        with r2:
            if ss["lf_trash_purge"] and st.button(f"↩ Undo retention ({len(ss['lf_trash_purge'])})", use_container_width=True):
                for lid in ss["lf_trash_purge"]:
                    ex("UPDATE leads SET deleted=0 WHERE id=?", (lid,))
                log_audit("restore", f"retention undo {len(ss['lf_trash_purge'])}")
                ss["lf_trash_purge"] = []
                st.toast("Retention undone.", icon="↩️"); st.rerun()
        empty_chk = st.checkbox("Permanently empty trash (irreversible)", key="gv_empty_chk")
        if st.button("Empty trash", use_container_width=True, disabled=not empty_chk):
            ex("DELETE FROM leads WHERE deleted=1")
            log_audit("purge", "trash emptied permanently")
            st.toast("Trash emptied.", icon="🗑"); st.rerun()

        sec("Access audit log", "mg")
        audit_rows = q("SELECT * FROM audit ORDER BY id DESC LIMIT 60")
        with st.container(height=260):
            st.markdown("<table class='lf-table'><tr><th>Time</th><th>Actor</th><th>Action</th><th>Detail</th></tr>" +
                        "".join(f"<tr><td class='lf-mono'>{r['ts'][5:19].replace('T',' ')}</td><td>{html_mod.escape(r['actor'])}</td><td>{html_mod.escape(r['action'])}</td><td class='lf-muted'>{html_mod.escape(r['detail'][:70])}</td></tr>" for r in audit_rows) +
                        "</table>", unsafe_allow_html=True)

        sec("Engine self-tests (executed at launch)", "mg")
        tests = ss["lf_tests"]
        n_ok = sum(t["ok"] for t in tests)
        st.markdown(f"<div class='lf-card'><b style='color:{EMER if n_ok == len(tests) else DANGER}'>{n_ok}/{len(tests)} passing</b> · total {sum(t['ms'] for t in tests):.1f} ms" +
                    "".join(f"<div class='lf-doc'><span class='{'ok' if t['ok'] else 'pend'}'>{'✓' if t['ok'] else '✗'}</span>{html_mod.escape(t['name'])}{'' if t['ok'] else ' — ' + html_mod.escape(t['err'])}</div>" for t in tests) +
                    "</div>", unsafe_allow_html=True)

        sec("Exports & licenses", "mg")
        full = {"meta": {"app": "LoanFit", "version": APP_VERSION, "seed": SEED,
                         "policy_hash": policy_hash(get_policy()), "exported": datetime.now().isoformat()},
                "leads": [dict(r) for r in q("SELECT * FROM leads WHERE deleted=0")],
                "applications": [dict(r) for r in q("SELECT * FROM applications")],
                "events": [dict(r) for r in q("SELECT * FROM events ORDER BY id DESC LIMIT 200")],
                "audit": [dict(r) for r in q("SELECT * FROM audit ORDER BY id DESC LIMIT 200")],
                "evaluations": [json.loads(r["report"]) for r in q("SELECT * FROM evals ORDER BY id DESC LIMIT 3")]}
        st.download_button("⬇ Full data export (JSON, masked IDs)", json.dumps(full, indent=2, default=str),
                           file_name="loanfit_export.json", mime="application/json",
                           use_container_width=True, on_click=log_audit, args=("export", "full JSON"))
        with st.expander("License inventory (all free & open-source)"):
            st.markdown("""
| Component | License | Use |
|---|---|---|
| Streamlit | Apache-2.0 | UI framework |
| pandas | BSD-3-Clause | tables & aggregation |
| NumPy | BSD-3-Clause | seeded synthetic generation |
| Plotly | MIT | interactive charts |
| Python stdlib (sqlite3, hashlib, …) | PSF | persistence, hashing, parsing |

No paid services, no API keys, no network calls at runtime. All customers, documents, bureau scores, and branch events are synthetic.
""")

st.markdown(f"""<div class='lf-note'>LoanFit v{APP_VERSION} · demo environment · synthetic data only ·
pre-screening estimates are not credit decisions — final approval, interest rate, and limit are issued only by
{html_mod.escape(ss['lf_bank'])}'s credit team under {html_mod.escape(ss['lf_central'])} fair-lending, disclosure, and data-protection rules (simulated).
A loan must be repaid; missed payments can affect your credit record.</div>""", unsafe_allow_html=True)

st.session_state["lf_boot"] = False