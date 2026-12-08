"""Words that pick an intent, per language (brief 96). Fixed lists, no model: the same words always pick the
same action. Entries are written folded (see ``languages.fold``): lower case, no Latin accents.

The parser looks at every language's words, not only the one picked in the UI, because technicians mix
languages ("revisé el sensor del capper 2"). The picked language decides the language of the reply.
"""
from __future__ import annotations

# Intent words. Order inside a list does not matter; the parser matches whole words / phrases.
HANDOVER: dict[str, tuple[str, ...]] = {
    "en": ("hand over", "handover", "hand off", "handoff", "next shift", "for the next shift", "pass on to"),
    "es": ("entrega de turno", "relevo", "proximo turno", "siguiente turno", "pasar el turno"),
    "pt": ("passagem de turno", "proximo turno", "passar o turno", "entregar o turno"),
    "hi": ("हैंडओवर", "अगली शिफ्ट", "शिफ्ट हैंडओवर", "शिफ्ट सौंप"),
    "vi": ("ban giao", "ca sau", "giao ca"),
    "zh": ("交接", "交班", "下一班"),
}

OPEN_INCIDENT: dict[str, tuple[str, ...]] = {
    "en": ("open an incident", "open incident", "open a new incident", "new incident", "start an incident",
           "start incident", "create an incident", "log a breakdown", "raise an incident"),
    "es": ("abrir incidente", "abre un incidente", "abrir un incidente", "nuevo incidente", "crear incidente",
           "abre incidente"),
    "pt": ("abrir incidente", "abra um incidente", "abrir um incidente", "novo incidente", "abrir ocorrencia",
           "abra uma ocorrencia", "nova ocorrencia"),
    "hi": ("इंसिडेंट खोलो", "इंसिडेंट खोलें", "नया इंसिडेंट", "घटना खोलो", "घटना दर्ज करो", "ब्रेकडाउन दर्ज करो"),
    "vi": ("mo su co", "tao su co", "su co moi", "ghi su co"),
    "zh": ("新建事件", "打开事件", "开一个事件", "创建事件", "开事件", "报故障单"),
}

# Logged events (brief 88 kinds). "worked" / "didn't work" are results on a tried step.
PART_USED: dict[str, tuple[str, ...]] = {
    "en": ("replaced", "swapped", "changed out", "installed a new", "put in a new", "fitted a new", "used a",
           "used part", "part used"),
    "es": ("cambie", "reemplace", "sustitui", "instale", "use un repuesto", "repuesto usado"),
    "pt": ("troquei", "substitui", "instalei", "usei uma peca", "peca usada"),
    "hi": ("बदल दिया", "बदला", "बदली", "नया लगाया", "लगा दिया"),
    "vi": ("da thay", "thay moi", "da lap", "thay the"),
    "zh": ("更换了", "换了", "换上", "装了新"),
}
CHECK: dict[str, tuple[str, ...]] = {
    "en": ("checked", "inspected", "verified", "looked at", "check done"),
    "es": ("revise", "verifique", "comprobe", "inspeccione", "chequee"),
    "pt": ("verifiquei", "conferi", "chequei", "inspecionei"),
    "hi": ("चेक किया", "जांचा", "जाँचा", "जांच की", "जाँच की"),
    "vi": ("da kiem tra", "kiem tra roi", "da xem"),
    "zh": ("检查了", "查过", "检查过"),
}
TRIED: dict[str, tuple[str, ...]] = {
    "en": ("tried", "reset", "cleaned", "adjusted", "tightened", "reseated", "cleared", "restarted", "power cycled"),
    "es": ("intente", "probe", "reinicie", "limpie", "ajuste", "apriete"),
    "pt": ("tentei", "testei", "reiniciei", "limpei", "ajustei", "apertei"),
    "hi": ("कोशिश की", "आज़माया", "आजमाया", "रीसेट किया", "साफ किया", "साफ़ किया"),
    "vi": ("da thu", "thu roi", "da reset", "da lau", "da chinh"),
    "zh": ("试了", "尝试了", "复位了", "清理了", "调整了"),
}
MEASURED: dict[str, tuple[str, ...]] = {
    "en": ("measured", "measurement", "reading is", "reads", "it's reading", "meter shows"),
    "es": ("medi", "medicion", "la lectura es", "marca"),
    "pt": ("medi", "medicao", "a leitura e", "marcando"),
    "hi": ("मापा", "रीडिंग", "नापा"),
    "vi": ("da do", "do duoc", "so do"),
    "zh": ("测量", "测得", "读数"),
}
WORKED: dict[str, tuple[str, ...]] = {
    "en": ("worked", "that fixed it", "fixed it", "it's running now", "running again", "back up"),
    "es": ("funciono", "lo arreglo", "ya funciona", "ya arranco"),
    "pt": ("funcionou", "resolveu", "ja esta rodando", "voltou a rodar"),
    "hi": ("काम किया", "ठीक हो गया", "चल पड़ी", "चलने लगी"),
    "vi": ("da hoat dong", "duoc roi", "on roi", "chay lai roi"),
    "zh": ("好了", "有效", "修好了", "恢复了"),
}
DID_NOT_WORK: dict[str, tuple[str, ...]] = {
    "en": ("didn't work", "did not work", "didnt work", "no luck", "still faulting", "still faulted",
           "still down", "no change", "didn't help", "did not help"),
    "es": ("no funciono", "sigue fallando", "sigue parado", "no sirvio"),
    "pt": ("nao funcionou", "continua falhando", "continua parado", "nao resolveu"),
    "hi": ("काम नहीं किया", "ठीक नहीं हुआ", "अभी भी बंद", "फर्क नहीं"),
    "vi": ("khong duoc", "khong hoat dong", "van loi", "van dung"),
    "zh": ("没用", "没有效果", "不行", "还是故障", "还是停"),
}

STOCK: dict[str, tuple[str, ...]] = {
    "en": ("do we have", "how many", "in stock", "on the shelf", "stock of", "any spare", "spares of",
           "is there a spare", "got any"),
    "es": ("tenemos", "cuantos", "cuantas", "en stock", "existencia", "en almacen", "hay repuesto"),
    "pt": ("temos", "quantos", "quantas", "em estoque", "estoque", "no almoxarifado", "tem reserva"),
    "hi": ("स्टॉक", "कितने", "है क्या", "स्पेयर"),
    "vi": ("con bao nhieu", "ton kho", "trong kho", "con khong", "co hang"),
    "zh": ("库存", "有没有", "还有几个", "备件"),
}
CURRENT_FAULT: dict[str, tuple[str, ...]] = {
    "en": ("current fault", "active fault", "what's wrong with", "what is wrong with", "why is", "is it running",
           "status of", "right now", "what fault is", "what's the fault on", "what is the fault on"),
    "es": ("falla actual", "que falla tiene", "que le pasa", "por que esta parado", "esta parado", "esta parada",
           "se paro", "esta en falla", "estado de", "ahora mismo"),
    "pt": ("falha atual", "qual a falha", "o que tem", "por que parou", "parou", "esta parado", "esta parada",
           "esta em falha", "status da", "status do", "agora"),
    "hi": ("अभी कौन सा फ़ॉल्ट", "अभी कौन सा फॉल्ट", "करंट फ़ॉल्ट", "करंट फॉल्ट", "क्या खराबी है", "क्यों बंद है"),
    "vi": ("loi hien tai", "dang loi gi", "tai sao", "dang dung", "bi dung", "trang thai"),
    "zh": ("当前故障", "现在什么故障", "为什么停", "什么状态", "现在怎么了"),
}
ASK_FAULT: dict[str, tuple[str, ...]] = {
    "en": ("what's", "what is", "whats", "mean", "means", "how do i fix", "how to fix", "troubleshoot", "explain"),
    "es": ("que es", "que significa", "significa", "como arreglo", "como reparo"),
    "pt": ("o que e", "o que significa", "significa", "como conserto", "como resolvo"),
    "hi": ("क्या है", "मतलब", "कैसे ठीक"),
    "vi": ("la gi", "nghia la", "sua the nao", "cach sua"),
    "zh": ("是什么", "什么意思", "怎么修", "怎么处理"),
}
# Words that only make a code a fault code ("fault 104", "alarm 23").
FAULT_WORDS: tuple[str, ...] = ("fault", "alarm", "error", "code", "falla", "alarma", "codigo", "falha", "alarme",
                                "erro", "फ़ॉल्ट", "फॉल्ट", "अलार्म", "एरर", "loi", "ma loi", "bao dong", "故障",
                                "报警", "代码", "错误")

# Spoken numbers 0-10 for machine names ("capper two" -> "capper 2"). Folded.
NUMBER_WORDS: dict[str, str] = {
    "one": "1", "two": "2", "three": "3", "four": "4", "five": "5", "six": "6", "seven": "7", "eight": "8",
    "nine": "9", "ten": "10",
    "uno": "1", "una": "1", "dos": "2", "tres": "3", "cuatro": "4", "cinco": "5", "seis": "6", "siete": "7",
    "ocho": "8", "nueve": "9", "diez": "10",
    "um": "1", "dois": "2", "duas": "2", "tres": "3", "quatro": "4", "sete": "7", "oito": "8", "nove": "9",
    "dez": "10",
    "mot": "1", "hai": "2", "ba": "3", "bon": "4", "nam": "5", "sau": "6", "bay": "7", "tam": "8", "chin": "9",
    "muoi": "10",
    "एक": "1", "दो": "2", "तीन": "3", "चार": "4", "पांच": "5", "पाँच": "5", "छह": "6", "सात": "7", "आठ": "8",
    "नौ": "9", "दस": "10",
    "一": "1", "二": "2", "两": "2", "三": "3", "四": "4", "五": "5", "六": "6", "七": "7", "八": "8", "九": "9",
    "十": "10", "号": "",
}

# Handover recipient ("to Maria", "para María", "cho anh Minh", "给王工").
HANDOVER_TO: tuple[str, ...] = ("to", "para", "pra", "cho", "给", "को")

INTENT_WORDS: dict[str, dict[str, tuple[str, ...]]] = {
    "handover": HANDOVER, "open_incident": OPEN_INCIDENT, "part_used": PART_USED, "check": CHECK, "tried": TRIED,
    "measured": MEASURED, "worked": WORKED, "did_not_work": DID_NOT_WORK, "stock": STOCK,
    "current_fault": CURRENT_FAULT, "ask_fault": ASK_FAULT,
}

__all__ = ["FAULT_WORDS", "HANDOVER_TO", "INTENT_WORDS", "NUMBER_WORDS"]
