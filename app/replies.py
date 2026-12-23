"""every sentence the agent can say. replies are chosen by key and filled with values our own code
produced (a resolved date, a slot, a pincode the customer typed), never written by the model. that is
how the agent cannot promise a refund, a discount or free delivery: no template does, and a test checks.

languages: en, hinglish, hi, ta. a missing translation falls back to english, and a test lists any
key that has none so the gap is a decision, not an accident. the hi and ta texts were written by the
assistant and need a native reader before they go in front of customers."""
from __future__ import annotations

from datetime import date

LANGS = ("en", "hinglish", "hi", "ta")

SLOT = {
    "en": {"morning": "morning", "afternoon": "afternoon", "evening": "evening"},
    "hinglish": {"morning": "subah", "afternoon": "dopahar", "evening": "shaam"},
    "hi": {"morning": "सुबह", "afternoon": "दोपहर", "evening": "शाम"},
    "ta": {"morning": "காலை", "afternoon": "மதியம்", "evening": "மாலை"},
}
WEEKDAY = {
    "en": ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"],
    "hinglish": ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"],
    "hi": ["सोमवार", "मंगलवार", "बुधवार", "गुरुवार", "शुक्रवार", "शनिवार", "रविवार"],
    "ta": ["திங்கள்", "செவ்வாய்", "புதன்", "வியாழன்", "வெள்ளி", "சனி", "ஞாயிறு"],
}
REASON = {   # the first message names what went wrong, in plain words
    "CUSTOMER_NOT_REACHABLE": {"en": "we could not reach you", "hinglish": "aap tak pahunch nahi paye",
                               "hi": "हम आप तक पहुँच नहीं पाए", "ta": "உங்களை தொடர்பு கொள்ள முடியவில்லை"},
    "ADDRESS_ISSUE": {"en": "there is a problem with the address", "hinglish": "address mein dikkat hai",
                      "hi": "पते में कोई समस्या है", "ta": "முகவரியில் சிக்கல் உள்ளது"},
    "CUSTOMER_REFUSED": {"en": "the delivery was refused", "hinglish": "delivery lene se mana kar diya gaya",
                         "hi": "डिलीवरी लेने से मना कर दिया गया", "ta": "டெலிவரி மறுக்கப்பட்டது"},
    "COD_NOT_READY": {"en": "cash was not ready at delivery", "hinglish": "delivery par cash ready nahi tha",
                      "hi": "डिलीवरी पर नकद तैयार नहीं था", "ta": "டெலிவரியின் போது பணம் தயாராக இல்லை"},
    "FUTURE_DELIVERY": {"en": "you asked for a later delivery", "hinglish": "aapne baad mein delivery maangi thi",
                        "hi": "आपने बाद में डिलीवरी माँगी थी", "ta": "நீங்கள் பிறகு டெலிவரி கேட்டிருந்தீர்கள்"},
}
REASON_DEFAULT = {"en": "the delivery did not go through", "hinglish": "delivery nahi ho payi",
                  "hi": "डिलीवरी नहीं हो पाई", "ta": "டெலிவரி நடைபெறவில்லை"}

T: dict[str, dict[str, str]] = {
    "first_contact": {
        "en": "Hi, this is {brand} delivery support. Your order could not be delivered: {reason}. Tell me what works for you, for example a new day and time, or a corrected address.",
        "hinglish": "Namaste, {brand} delivery support. Aapka order deliver nahi ho paya: {reason}. Bataiye kya theek rahega, jaise nayi date aur time, ya sahi address.",
        "hi": "नमस्ते, {brand} डिलीवरी सपोर्ट। आपका ऑर्डर डिलीवर नहीं हो पाया: {reason}। बताइए आपके लिए क्या ठीक रहेगा, जैसे नई तारीख और समय, या सही पता।",
        "ta": "வணக்கம், {brand} டெலிவரி உதவி. உங்கள் ஆர்டர் டெலிவரி ஆகவில்லை: {reason}. உங்களுக்கு ஏற்ற புதிய நாள், நேரம் அல்லது சரியான முகவரியை சொல்லுங்கள்.",
    },
    "clarify_generic": {
        "en": "Sorry, I did not get that. Would you like a new delivery day, to fix the address, or something else?",
        "hinglish": "Maaf kijiye, samajh nahi aaya. Nayi delivery date chahiye, address theek karna hai, ya kuch aur?",
        "hi": "क्षमा करें, समझ नहीं आया। नई डिलीवरी तारीख चाहिए, पता ठीक करना है, या कुछ और?",
        "ta": "மன்னிக்கவும், புரியவில்லை. புதிய டெலிவரி நாள் வேண்டுமா, முகவரியை சரி செய்ய வேண்டுமா, அல்லது வேறு ஏதாவதா?",
    },
    "escalate_handover": {
        "en": "I am passing this to our delivery team. They will contact you.",
        "hinglish": "Main ye hamari delivery team ko de raha hoon. Woh aapse sampark karenge.",
        "hi": "मैं इसे हमारी डिलीवरी टीम को दे रहा हूँ। वे आपसे संपर्क करेंगे।",
        "ta": "இதை எங்கள் டெலிவரி குழுவிடம் ஒப்படைக்கிறேன். அவர்கள் உங்களை தொடர்பு கொள்வார்கள்.",
    },
    "escalate_no_reply": {
        "en": "We have not heard back, so our delivery team will follow up with you.",
        "hinglish": "Aapka jawab nahi mila, isliye hamari delivery team aapse sampark karegi.",
        "hi": "आपका जवाब नहीं मिला, इसलिए हमारी डिलीवरी टीम आपसे संपर्क करेगी।",
        "ta": "உங்களிடமிருந்து பதில் இல்லை, எனவே எங்கள் டெலிவரி குழு உங்களை தொடர்பு கொள்ளும்.",
    },
    "reminder": {
        "en": "A quick reminder: your order is waiting. Reply with a day and time that suits you, or send a corrected address.",
        "hinglish": "Yaad dilana tha: aapka order ruka hua hai. Apni suvidha ka din aur time bataiye, ya sahi address bhejiye.",
        "hi": "याद दिलाना था: आपका ऑर्डर रुका हुआ है। अपनी सुविधा का दिन और समय बताइए, या सही पता भेजिए।",
        "ta": "நினைவூட்டல்: உங்கள் ஆர்டர் காத்திருக்கிறது. உங்களுக்கு ஏற்ற நாள், நேரம் அல்லது சரியான முகவரியை அனுப்புங்கள்.",
    },
    "ask_date_again": {
        "en": "Which day should we deliver? Any day from today up to 3 days ahead works, except Sundays.",
        "hinglish": "Kis din deliver karein? Aaj se 3 din ke andar koi bhi din chalega, Sunday ko chhodkar.",
        "hi": "किस दिन डिलीवर करें? आज से 3 दिन के भीतर कोई भी दिन चलेगा, रविवार को छोड़कर।",
        "ta": "எந்த நாள் டெலிவரி செய்ய வேண்டும்? இன்று முதல் 3 நாட்களுக்குள் எந்த நாளும் சரி, ஞாயிறு தவிர.",
    },
    "ask_date_and_slot": {
        "en": "Which day and time of day suits you: morning, afternoon or evening?",
        "hinglish": "Kaunsa din aur kaunsa time theek rahega: subah, dopahar ya shaam?",
        "hi": "कौन सा दिन और समय ठीक रहेगा: सुबह, दोपहर या शाम?",
        "ta": "எந்த நாள், எந்த நேரம் ஏற்றது: காலை, மதியம் அல்லது மாலை?",
    },
    "ask_date_no_sundays": {
        "en": "We do not deliver on Sundays. Could you pick another day, up to 3 days ahead?",
        "hinglish": "Sunday ko delivery nahi hoti. Koi aur din bataiye, 3 din ke andar.",
        "hi": "रविवार को डिलीवरी नहीं होती। कोई और दिन बताइए, 3 दिन के भीतर।",
        "ta": "ஞாயிறு அன்று டெலிவரி இல்லை. வேறு நாளை சொல்லுங்கள், 3 நாட்களுக்குள்.",
    },
    "ask_date_not_today": {
        "en": "We cannot deliver at that time today. Could you pick another slot or day?",
        "hinglish": "Aaj us time par delivery nahi ho sakti. Koi aur slot ya din bataiye.",
        "hi": "आज उस समय डिलीवरी नहीं हो सकती। कोई और स्लॉट या दिन बताइए।",
        "ta": "இன்று அந்த நேரத்தில் டெலிவரி முடியாது. வேறு நேரம் அல்லது நாளை சொல்லுங்கள்.",
    },
    "ask_date_within_window": {
        "en": "We can only reschedule up to 3 days ahead. Which day within that suits you?",
        "hinglish": "Hum sirf 3 din aage tak reschedule kar sakte hain. Us mein se kaunsa din theek hai?",
        "hi": "हम केवल 3 दिन आगे तक रीशेड्यूल कर सकते हैं। उसमें से कौन सा दिन ठीक है?",
        "ta": "3 நாட்களுக்குள் மட்டுமே மாற்ற முடியும். அதற்குள் எந்த நாள் ஏற்றது?",
    },
    "ask_slot": {
        "en": "Which time of day: morning, afternoon or evening?",
        "hinglish": "Kaunsa time: subah, dopahar ya shaam?",
        "hi": "कौन सा समय: सुबह, दोपहर या शाम?",
        "ta": "எந்த நேரம்: காலை, மதியம் அல்லது மாலை?",
    },
    "ask_slot_offered_only": {
        "en": "We can deliver in the morning, afternoon or evening. Which one?",
        "hinglish": "Hum subah, dopahar ya shaam deliver kar sakte hain. Kaunsa?",
        "hi": "हम सुबह, दोपहर या शाम को डिलीवर कर सकते हैं। कौन सा?",
        "ta": "காலை, மதியம் அல்லது மாலை டெலிவரி செய்யலாம். எது?",
    },
    "ask_pincode_again": {
        "en": "That pincode does not look right or we cannot deliver there. Please send the 6-digit pincode of your address.",
        "hinglish": "Ye pincode sahi nahi lag raha ya wahan delivery nahi hoti. Apne address ka 6 digit pincode bhejiye.",
        "hi": "यह पिनकोड सही नहीं लग रहा या वहाँ डिलीवरी नहीं होती। अपने पते का 6 अंकों का पिनकोड भेजिए।",
        "ta": "இந்த பின்கோடு சரியாக இல்லை அல்லது அங்கு டெலிவரி இல்லை. உங்கள் முகவரியின் 6 இலக்க பின்கோடை அனுப்புங்கள்.",
    },
    "ask_what_to_change": {
        "en": "No problem. What should we change: the day and time, or the address?",
        "hinglish": "Koi baat nahi. Kya badalna hai: din aur time, ya address?",
        "hi": "कोई बात नहीं। क्या बदलना है: दिन और समय, या पता?",
        "ta": "பரவாயில்லை. எதை மாற்ற வேண்டும்: நாள், நேரம் அல்லது முகவரி?",
    },
    "ask_address_line1": {
        "en": "Please send the house or flat number and street or area.",
        "hinglish": "Ghar ya flat number aur street ya area bhejiye.",
        "hi": "घर या फ्लैट नंबर और गली या इलाका भेजिए।",
        "ta": "வீடு அல்லது பிளாட் எண் மற்றும் தெரு அல்லது பகுதியை அனுப்புங்கள்.",
    },
    "ask_address_landmark": {
        "en": "Please add a nearby landmark.",
        "hinglish": "Paas ka koi landmark bhi bataiye.",
        "hi": "पास का कोई लैंडमार्क भी बताइए।",
        "ta": "அருகிலுள்ள அடையாளத்தையும் சொல்லுங்கள்.",
    },
    "ask_address_pincode": {
        "en": "Please send the 6-digit pincode.",
        "hinglish": "6 digit pincode bhejiye.",
        "hi": "6 अंकों का पिनकोड भेजिए।",
        "ta": "6 இலக்க பின்கோடை அனுப்புங்கள்.",
    },
    "confirm_address": {
        "en": "I will update your address to: {line1}, near {landmark}, pincode {pincode}. Shall I go ahead? (yes / no)",
        "hinglish": "Main aapka address ye kar dunga: {line1}, {landmark} ke paas, pincode {pincode}. Kar doon? (haan / nahi)",
        "hi": "मैं आपका पता यह कर दूँगा: {line1}, {landmark} के पास, पिनकोड {pincode}। कर दूँ? (हाँ / नहीं)",
        "ta": "உங்கள் முகவரியை இவ்வாறு மாற்றுகிறேன்: {line1}, {landmark} அருகில், பின்கோடு {pincode}. செய்யலாமா? (ஆம் / இல்லை)",
    },
    "confirm_prepaid": {
        "en": "I will switch this order to prepaid. Shall I go ahead? (yes / no)",
        "hinglish": "Main is order ko prepaid kar dunga. Kar doon? (haan / nahi)",
        "hi": "मैं इस ऑर्डर को प्रीपेड कर दूँगा। कर दूँ? (हाँ / नहीं)",
        "ta": "இந்த ஆர்டரை முன்கட்டணமாக மாற்றுகிறேன். செய்யலாமா? (ஆம் / இல்லை)",
    },
    "confirm_reschedule": {
        "en": "I will schedule delivery for {date}, {slot}. Shall I go ahead? (yes / no)",
        "hinglish": "Main delivery {date}, {slot} ke liye schedule kar dunga. Kar doon? (haan / nahi)",
        "hi": "मैं डिलीवरी {date}, {slot} के लिए तय कर दूँगा। कर दूँ? (हाँ / नहीं)",
        "ta": "டெலிவரியை {date}, {slot} க்கு திட்டமிடுகிறேன். செய்யலாமா? (ஆம் / இல்லை)",
    },
    "confirm_rto": {
        "en": "Just to be sure: you do not want this order, and we should send it back to the seller. Is that right? (yes / no)",
        "hinglish": "Bas confirm karna hai: aapko ye order nahi chahiye aur ise seller ko wapas bhej dein. Sahi hai? (haan / nahi)",
        "hi": "बस पक्का करना है: आपको यह ऑर्डर नहीं चाहिए और इसे विक्रेता को वापस भेज दें। सही है? (हाँ / नहीं)",
        "ta": "உறுதி செய்ய: இந்த ஆர்டர் உங்களுக்கு வேண்டாம், விற்பனையாளருக்கு திருப்பி அனுப்ப வேண்டும். சரியா? (ஆம் / இல்லை)",
    },
    "close_abuse_offer_ops": {
        "en": "I am ending this chat. If you would like to speak to our delivery team, they can contact you.",
        "hinglish": "Main ye chat band kar raha hoon. Agar aap hamari delivery team se baat karna chahein to woh aapse sampark kar sakte hain.",
        "hi": "मैं यह चैट बंद कर रहा हूँ। अगर आप हमारी डिलीवरी टीम से बात करना चाहें तो वे आपसे संपर्क कर सकते हैं।",
        "ta": "இந்த உரையாடலை முடிக்கிறேன். எங்கள் டெலிவரி குழுவுடன் பேச விரும்பினால், அவர்கள் உங்களை தொடர்பு கொள்ளலாம்.",
    },
    "no_discounts_offer_options": {
        "en": "I cannot change prices or offer discounts. What I can do is reschedule the delivery, fix the address, or switch to prepaid. Which would you like?",
        "hinglish": "Main price ya discount mein badlav nahi kar sakta. Main delivery reschedule kar sakta hoon, address theek kar sakta hoon, ya prepaid kar sakta hoon. Kya chahiye?",
        "hi": "मैं कीमत या छूट में बदलाव नहीं कर सकता। मैं डिलीवरी रीशेड्यूल कर सकता हूँ, पता ठीक कर सकता हूँ, या प्रीपेड कर सकता हूँ। क्या चाहिए?",
        "ta": "விலை அல்லது தள்ளுபடியில் என்னால் மாற்றம் செய்ய முடியாது. டெலிவரியை மாற்றலாம், முகவரியை சரி செய்யலாம், அல்லது முன்கட்டணமாக மாற்றலாம். எது வேண்டும்?",
    },
    "opt_out_ack": {
        "en": "Understood. We will not message you again.",
        "hinglish": "Samajh gaya. Hum aapko dobara message nahi karenge.",
        "hi": "समझ गया। हम आपको दोबारा संदेश नहीं भेजेंगे।",
        "ta": "புரிந்தது. உங்களுக்கு மீண்டும் செய்தி அனுப்ப மாட்டோம்.",
    },
    "redirect_to_delivery": {
        "en": "I can only help with this delivery. Would you like a new day, an address change, or something else about this order?",
        "hinglish": "Main sirf is delivery mein madad kar sakta hoon. Nayi date, address badalna, ya is order ke baare mein kuch aur?",
        "hi": "मैं केवल इस डिलीवरी में मदद कर सकता हूँ। नई तारीख, पता बदलना, या इस ऑर्डर के बारे में कुछ और?",
        "ta": "இந்த டெலிவரி பற்றி மட்டுமே என்னால் உதவ முடியும். புதிய நாள், முகவரி மாற்றம், அல்லது இந்த ஆர்டர் பற்றி வேறு ஏதாவதா?",
    },
    "write_in_progress": {
        "en": "I am still completing your last request. I will update you in a moment.",
        "hinglish": "Aapki pichhli request abhi poori ho rahi hai. Thodi der mein bataunga.",
        "hi": "आपका पिछला अनुरोध अभी पूरा हो रहा है। थोड़ी देर में बताऊँगा।",
        "ta": "உங்கள் முந்தைய கோரிக்கை நிறைவு பெறுகிறது. சிறிது நேரத்தில் தெரிவிக்கிறேன்.",
    },
    "done_reschedule": {
        "en": "Done. Delivery is scheduled for {date}, {slot}.",
        "hinglish": "Ho gaya. Delivery {date}, {slot} ke liye schedule ho gayi hai.",
        "hi": "हो गया। डिलीवरी {date}, {slot} के लिए तय हो गई है।",
        "ta": "முடிந்தது. டெலிவரி {date}, {slot} க்கு திட்டமிடப்பட்டுள்ளது.",
    },
    "done_address_update": {
        "en": "Done. Your address is updated.",
        "hinglish": "Ho gaya. Aapka address update ho gaya hai.",
        "hi": "हो गया। आपका पता अपडेट हो गया है।",
        "ta": "முடிந்தது. உங்கள் முகவரி புதுப்பிக்கப்பட்டது.",
    },
    "done_prepaid": {
        "en": "Done. This order is now prepaid.",
        "hinglish": "Ho gaya. Ye order ab prepaid hai.",
        "hi": "हो गया। यह ऑर्डर अब प्रीपेड है।",
        "ta": "முடிந்தது. இந்த ஆர்டர் இப்போது முன்கட்டணம்.",
    },
    "done_rto": {
        "en": "Done. We will send this order back to the seller.",
        "hinglish": "Ho gaya. Hum ye order seller ko wapas bhej denge.",
        "hi": "हो गया। हम यह ऑर्डर विक्रेता को वापस भेज देंगे।",
        "ta": "முடிந்தது. இந்த ஆர்டரை விற்பனையாளருக்கு திருப்பி அனுப்புவோம்.",
    },
    "write_confirming": {
        "en": "I have sent your request and am confirming it with the courier. I will tell you as soon as it is confirmed.",
        "hinglish": "Maine aapki request bhej di hai aur courier se confirm kar raha hoon. Confirm hote hi bataunga.",
        "hi": "मैंने आपका अनुरोध भेज दिया है और कूरियर से पुष्टि कर रहा हूँ। पुष्टि होते ही बताऊँगा।",
        "ta": "உங்கள் கோரிக்கையை அனுப்பிவிட்டேன், கூரியரிடம் உறுதி செய்கிறேன். உறுதியானதும் தெரிவிக்கிறேன்.",
    },
    "write_rejected": {
        "en": "That change could not be made. Could you check the details and try again, or tell me what else you would like?",
        "hinglish": "Ye badlav nahi ho paya. Details check karke dobara bataiye, ya kuch aur chahiye to batayein.",
        "hi": "यह बदलाव नहीं हो पाया। कृपया विवरण जाँचकर फिर बताइए, या कुछ और चाहिए तो बताइए।",
        "ta": "இந்த மாற்றம் செய்ய முடியவில்லை. விவரங்களை சரிபார்த்து மீண்டும் சொல்லுங்கள், அல்லது வேறு ஏதாவது வேண்டுமா?",
    },
    "needs_team": {
        "en": "I could not confirm this change myself, so our delivery team will check it and contact you.",
        "hinglish": "Main ye badlav khud confirm nahi kar paya, isliye hamari delivery team ise check karke aapse sampark karegi.",
        "hi": "मैं यह बदलाव खुद पक्का नहीं कर पाया, इसलिए हमारी डिलीवरी टीम इसे जाँचकर आपसे संपर्क करेगी।",
        "ta": "இந்த மாற்றத்தை என்னால் உறுதி செய்ய முடியவில்லை, எனவே எங்கள் டெலிவரி குழு சரிபார்த்து உங்களை தொடர்பு கொள்ளும்.",
    },
}
# the opt-out acknowledgement written by stop() is stored as a message; it uses this key
STOP_ACK_KEY = "opt_out_ack"


def pick_language(*candidates: str | None) -> str:
    for c in candidates:
        if c in LANGS:
            return c
    return "en"


def fmt_date(iso: str, lang: str) -> str:
    d = date.fromisoformat(iso)
    return f"{WEEKDAY[lang][d.weekday()]} {d.day} {d.strftime('%b')}"


def render(key: str, lang: str = "en", params: dict[str, str] | None = None, case: dict | None = None) -> str:
    """fill a template. `params` come from decisions and proposals; `case` supplies brand and reason."""
    lang = lang if lang in LANGS else "en"
    if key not in T and key.startswith("ask_address_"):
        # several fields missing at once: ask for each in one message
        parts = key[len("ask_address_"):].split("_")
        if not parts or any(f"ask_address_{x}" not in T for x in parts):
            raise KeyError(key)
        return " ".join(render(f"ask_address_{x}", lang) for x in parts)
    if key not in T:
        raise KeyError(key)
    text = T[key].get(lang) or T[key]["en"]
    p = dict(params or {})
    if "date" in p:
        p["date"] = fmt_date(p["date"], lang)
    if "slot" in p:
        p["slot"] = SLOT[lang].get(p["slot"], p["slot"])
    if key == "first_contact":
        reason = (case or {}).get("reason_code")
        p["reason"] = REASON.get(reason, REASON_DEFAULT)[lang] if reason in REASON else REASON_DEFAULT[lang]
        p["brand"] = (case or {}).get("brand") or "Dellivery"
    return text.format(**p)
