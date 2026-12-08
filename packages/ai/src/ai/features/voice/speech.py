"""What voice mode says back, in the person's language (brief 96). Fixed templates, no model.

Numbers, fault codes and catalog numbers are read back digit by digit ("E dash one zero four"): on a noisy
floor "thirteen" and "thirty" sound alike, and a wrong digit in a catalog number is a wrong part.
Data (machine names, fault-table text from a manual, storeroom names) is inserted as it is on file.
"""
from __future__ import annotations

import re

from ai.features.voice.languages import DEFAULT, normalize_language

DIGITS: dict[str, tuple[str, ...]] = {
    "en": ("zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine"),
    "es": ("cero", "uno", "dos", "tres", "cuatro", "cinco", "seis", "siete", "ocho", "nueve"),
    "pt": ("zero", "um", "dois", "três", "quatro", "cinco", "seis", "sete", "oito", "nove"),
    "hi": ("शून्य", "एक", "दो", "तीन", "चार", "पाँच", "छह", "सात", "आठ", "नौ"),
    "vi": ("không", "một", "hai", "ba", "bốn", "năm", "sáu", "bảy", "tám", "chín"),
    "zh": ("零", "一", "二", "三", "四", "五", "六", "七", "八", "九"),
}
SYMBOLS: dict[str, dict[str, str]] = {
    "en": {"-": "dash", ".": "point", ",": "point", "/": "slash"},
    "es": {"-": "guion", ".": "coma", ",": "coma", "/": "barra"},
    "pt": {"-": "traço", ".": "vírgula", ",": "vírgula", "/": "barra"},
    "hi": {"-": "डैश", ".": "दशमलव", ",": "दशमलव", "/": "स्लैश"},
    "vi": {"-": "gạch", ".": "phẩy", ",": "phẩy", "/": "xuyệt"},
    "zh": {"-": "杠", ".": "点", ",": "点", "/": "斜杠"},
}

# One entry per thing voice mode says. Every key has every language (tested).
TEMPLATES: dict[str, dict[str, str]] = {
    "confirm_hint": {
        "en": "Say confirm to save, or cancel.",
        "es": "Diga confirmar para guardar, o cancelar.",
        "pt": "Diga confirmar para salvar, ou cancelar.",
        "hi": "सेव करने के लिए कन्फर्म बोलें, या कैंसल।",
        "vi": "Nói xác nhận để lưu, hoặc hủy.",
        "zh": "说“确认”保存，或说“取消”。",
    },
    "confirm_open_incident": {
        "en": "Open an incident on {machine}{code}?",
        "es": "¿Abrir un incidente en {machine}{code}?",
        "pt": "Abrir um incidente em {machine}{code}?",
        "hi": "{machine} पर इंसिडेंट खोलें{code}?",
        "vi": "Mở sự cố trên {machine}{code}?",
        "zh": "在 {machine} 上新建事件{code}？",
    },
    "code_suffix": {
        "en": ", fault {code}", "es": ", falla {code}", "pt": ", falha {code}", "hi": ", फ़ॉल्ट {code}",
        "vi": ", lỗi {code}", "zh": "，故障 {code}",
    },
    "confirm_event": {
        "en": "Log on {machine}, {kind}: {text}",
        "es": "Registrar en {machine}, {kind}: {text}",
        "pt": "Registrar em {machine}, {kind}: {text}",
        "hi": "{machine} पर दर्ज करें, {kind}: {text}",
        "vi": "Ghi vào {machine}, {kind}: {text}",
        "zh": "记录到 {machine}，{kind}：{text}",
    },
    "confirm_result": {
        "en": "Result: {result}.", "es": "Resultado: {result}.", "pt": "Resultado: {result}.",
        "hi": "नतीजा: {result}।", "vi": "Kết quả: {result}.", "zh": "结果：{result}。",
    },
    "confirm_part": {
        "en": "Part used: {catalog}.", "es": "Repuesto usado: {catalog}.", "pt": "Peça usada: {catalog}.",
        "hi": "लगाया गया पार्ट: {catalog}।", "vi": "Phụ tùng đã dùng: {catalog}.", "zh": "使用备件：{catalog}。",
    },
    "confirm_value": {
        "en": "Value: {value} {unit}.", "es": "Valor: {value} {unit}.", "pt": "Valor: {value} {unit}.",
        "hi": "मान: {value} {unit}।", "vi": "Giá trị: {value} {unit}.", "zh": "数值：{value} {unit}。",
    },
    "confirm_handover": {
        "en": "Hand over {machine} to {to}: {text}",
        "es": "Entrega de {machine} para {to}: {text}",
        "pt": "Passar {machine} para {to}: {text}",
        "hi": "{machine} {to} को सौंपें: {text}",
        "vi": "Bàn giao {machine} cho {to}: {text}",
        "zh": "将 {machine} 交接给 {to}：{text}",
    },
    "next_shift": {
        "en": "the next shift", "es": "el siguiente turno", "pt": "o próximo turno", "hi": "अगली शिफ्ट",
        "vi": "ca sau", "zh": "下一班",
    },
    "kind_action": {"en": "tried", "es": "intentado", "pt": "tentado", "hi": "आज़माया", "vi": "đã thử", "zh": "尝试"},
    "kind_check": {"en": "checked", "es": "revisado", "pt": "verificado", "hi": "जांचा", "vi": "đã kiểm tra",
                   "zh": "检查"},
    "kind_part_used": {"en": "part used", "es": "repuesto usado", "pt": "peça usada", "hi": "पार्ट लगाया",
                       "vi": "dùng phụ tùng", "zh": "使用备件"},
    "kind_measurement": {"en": "measurement", "es": "medición", "pt": "medição", "hi": "माप", "vi": "số đo",
                         "zh": "测量"},
    "kind_note": {"en": "note", "es": "nota", "pt": "nota", "hi": "नोट", "vi": "ghi chú", "zh": "备注"},
    "result_worked": {"en": "worked", "es": "funcionó", "pt": "funcionou", "hi": "काम किया", "vi": "đã được",
                      "zh": "有效"},
    "result_did_not_work": {"en": "did not work", "es": "no funcionó", "pt": "não funcionou",
                            "hi": "काम नहीं किया", "vi": "không được", "zh": "无效"},
    "no_open_incident": {
        "en": "No open incident on {machine}. Saving this opens one first.",
        "es": "No hay incidente abierto en {machine}. Al guardar se abre uno primero.",
        "pt": "Não há incidente aberto em {machine}. Ao salvar, um é aberto primeiro.",
        "hi": "{machine} पर कोई खुला इंसिडेंट नहीं है। सेव करने पर पहले एक खुलेगा।",
        "vi": "Không có sự cố đang mở trên {machine}. Khi lưu sẽ mở một sự cố trước.",
        "zh": "{machine} 没有未关闭的事件。保存时会先新建一个。",
    },
    "fault_answer": {
        "en": "{code} on {machine}: {meaning}.",
        "es": "{code} en {machine}: {meaning}.",
        "pt": "{code} em {machine}: {meaning}.",
        "hi": "{machine} पर {code}: {meaning}।",
        "vi": "{code} trên {machine}: {meaning}.",
        "zh": "{machine} 的 {code}：{meaning}。",
    },
    "fault_causes": {
        "en": "Likely causes: {causes}.", "es": "Causas probables: {causes}.", "pt": "Causas prováveis: {causes}.",
        "hi": "संभावित कारण: {causes}।", "vi": "Nguyên nhân có thể: {causes}.", "zh": "可能原因：{causes}。",
    },
    "fault_remedy": {
        "en": "Manual says: {remedy}.", "es": "El manual dice: {remedy}.", "pt": "O manual diz: {remedy}.",
        "hi": "मैनुअल कहता है: {remedy}।", "vi": "Sổ tay ghi: {remedy}.", "zh": "手册说明：{remedy}。",
    },
    "fault_source": {
        "en": "Source: {document}, page {page}.", "es": "Fuente: {document}, página {page}.",
        "pt": "Fonte: {document}, página {page}.", "hi": "स्रोत: {document}, पेज {page}।",
        "vi": "Nguồn: {document}, trang {page}.", "zh": "来源：{document}，第 {page} 页。",
    },
    "fault_unknown": {
        "en": "{code} is not in the fault library for {machine}. Open troubleshoot to ask about it.",
        "es": "{code} no está en la biblioteca de fallas de {machine}. Abra diagnóstico para preguntar.",
        "pt": "{code} não está na biblioteca de falhas de {machine}. Abra o diagnóstico para perguntar.",
        "hi": "{code} {machine} की फ़ॉल्ट लाइब्रेरी में नहीं है। पूछने के लिए ट्रबलशूट खोलें।",
        "vi": "{code} không có trong thư viện lỗi của {machine}. Mở chẩn đoán để hỏi.",
        "zh": "{machine} 的故障库中没有 {code}。请打开故障排查进行询问。",
    },
    "live_state": {
        "en": "{machine} is {state}", "es": "{machine} está {state}", "pt": "{machine} está {state}",
        "hi": "{machine} {state} है", "vi": "{machine} đang {state}", "zh": "{machine} {state}",
    },
    "live_reason": {
        "en": ": {reason}", "es": ": {reason}", "pt": ": {reason}", "hi": ": {reason}", "vi": ": {reason}",
        "zh": "：{reason}",
    },
    "live_for": {
        "en": ", for {minutes} minutes.", "es": ", desde hace {minutes} minutos.", "pt": ", há {minutes} minutos.",
        "hi": ", {minutes} मिनट से।", "vi": ", trong {minutes} phút.", "zh": "，已持续 {minutes} 分钟。",
    },
    "live_all_running": {
        "en": "All {count} machines on {line} are running.",
        "es": "Las {count} máquinas de {line} están en marcha.",
        "pt": "As {count} máquinas de {line} estão rodando.",
        "hi": "{line} की सभी {count} मशीनें चल रही हैं।",
        "vi": "Tất cả {count} máy trên {line} đang chạy.",
        "zh": "{line} 的 {count} 台设备都在运行。",
    },
    "live_none": {
        "en": "No live data for {line}.", "es": "No hay datos en vivo de {line}.",
        "pt": "Sem dados ao vivo de {line}.", "hi": "{line} का लाइव डेटा नहीं है।",
        "vi": "Không có dữ liệu trực tiếp của {line}.", "zh": "{line} 没有实时数据。",
    },
    "state_running": {"en": "running", "es": "en marcha", "pt": "rodando", "hi": "चल रही", "vi": "chạy",
                      "zh": "运行中"},
    "state_stopped": {"en": "stopped", "es": "parada", "pt": "parada", "hi": "रुकी हुई", "vi": "dừng",
                      "zh": "已停止"},
    "state_faulted": {"en": "faulted", "es": "en falla", "pt": "em falha", "hi": "फ़ॉल्ट में", "vi": "lỗi",
                      "zh": "故障中"},
    "state_idle": {"en": "idle", "es": "en espera", "pt": "ociosa", "hi": "खाली", "vi": "chờ", "zh": "空闲"},
    "state_unknown": {"en": "unknown", "es": "desconocido", "pt": "desconhecido", "hi": "अज्ञात",
                      "vi": "không rõ", "zh": "未知"},
    "stock_some": {
        "en": "{part}: {count} on the shelf. {where}.",
        "es": "{part}: {count} en almacén. {where}.",
        "pt": "{part}: {count} no estoque. {where}.",
        "hi": "{part}: {count} स्टॉक में। {where}।",
        "vi": "{part}: còn {count} trong kho. {where}.",
        "zh": "{part}：库存 {count} 个。{where}。",
    },
    "stock_where": {
        "en": "{qty} in {room}", "es": "{qty} en {room}", "pt": "{qty} em {room}", "hi": "{room} में {qty}",
        "vi": "{qty} ở {room}", "zh": "{room} {qty} 个",
    },
    "stock_bin": {"en": "bin {bin}", "es": "ubicación {bin}", "pt": "posição {bin}", "hi": "बिन {bin}",
                  "vi": "ngăn {bin}", "zh": "货位 {bin}"},
    "stock_none": {
        "en": "{part}: none on the shelf.", "es": "{part}: no hay en almacén.", "pt": "{part}: nenhum no estoque.",
        "hi": "{part}: स्टॉक में नहीं है।", "vi": "{part}: hết hàng trong kho.", "zh": "{part}：没有库存。",
    },
    "stock_lead": {
        "en": "Lead time {days} days.", "es": "Plazo de entrega {days} días.", "pt": "Prazo de entrega {days} dias.",
        "hi": "लीड टाइम {days} दिन।", "vi": "Thời gian giao {days} ngày.", "zh": "交货期 {days} 天。",
    },
    "stock_other": {
        "en": "Other plants: {other}.", "es": "Otras plantas: {other}.", "pt": "Outras plantas: {other}.",
        "hi": "दूसरे प्लांट: {other}।", "vi": "Nhà máy khác: {other}.", "zh": "其他工厂：{other}。",
    },
    "stock_rule": {
        "en": "On hand only. A rule verdict decides any replacement.",
        "es": "Solo existencias. Un veredicto de reglas decide cualquier reemplazo.",
        "pt": "Somente estoque. Um veredito de regras decide qualquer substituição.",
        "hi": "सिर्फ़ स्टॉक। किसी भी बदलाव का फ़ैसला नियम-आधारित निर्णय करता है।",
        "vi": "Chỉ là tồn kho. Việc thay thế do kết luận theo quy tắc quyết định.",
        "zh": "仅为库存信息。是否可替换由规则判定决定。",
    },
    "saved": {
        "en": "Saved.", "es": "Guardado.", "pt": "Salvo.", "hi": "सेव हो गया।", "vi": "Đã lưu.", "zh": "已保存。",
    },
    "cancelled": {
        "en": "Cancelled. Nothing was saved.", "es": "Cancelado. No se guardó nada.",
        "pt": "Cancelado. Nada foi salvo.", "hi": "कैंसल। कुछ भी सेव नहीं हुआ।", "vi": "Đã hủy. Không lưu gì.",
        "zh": "已取消，未保存任何内容。",
    },
    "needs_machine": {
        "en": "Which machine? Say its name.", "es": "¿Qué máquina? Diga su nombre.",
        "pt": "Qual máquina? Diga o nome.", "hi": "कौन सी मशीन? उसका नाम बोलें।",
        "vi": "Máy nào? Hãy nói tên máy.", "zh": "哪台设备？请说出名称。",
    },
    "ambiguous_machine": {
        "en": "Which one: {names}?", "es": "¿Cuál: {names}?", "pt": "Qual: {names}?", "hi": "कौन सी: {names}?",
        "vi": "Máy nào: {names}?", "zh": "哪一台：{names}？",
    },
    "outside_line": {
        "en": "{machine} is not on {line}. Voice mode only acts on machines of the line you picked.",
        "es": "{machine} no está en {line}. El modo voz solo actúa en máquinas de la línea elegida.",
        "pt": "{machine} não está em {line}. O modo voz só age em máquinas da linha escolhida.",
        "hi": "{machine} {line} पर नहीं है। वॉइस मोड सिर्फ़ चुनी हुई लाइन की मशीनों पर काम करता है।",
        "vi": "{machine} không thuộc {line}. Chế độ giọng nói chỉ thao tác trên máy của dây chuyền đã chọn.",
        "zh": "{machine} 不在 {line}。语音模式只对所选产线的设备操作。",
    },
    "needs_catalog": {
        "en": "Which part? Say or type the catalog number.", "es": "¿Qué repuesto? Diga o escriba el número de catálogo.",
        "pt": "Qual peça? Diga ou digite o número de catálogo.", "hi": "कौन सा पार्ट? कैटलॉग नंबर बोलें या लिखें।",
        "vi": "Phụ tùng nào? Hãy nói hoặc gõ mã catalog.", "zh": "哪个备件？请说出或输入目录号。",
    },
    "needs_code": {
        "en": "Which fault code?", "es": "¿Qué código de falla?", "pt": "Qual código de falha?",
        "hi": "कौन सा फ़ॉल्ट कोड?", "vi": "Mã lỗi nào?", "zh": "哪个故障代码？",
    },
    "needs_value": {
        "en": "What was the reading? Say the number and unit.", "es": "¿Cuál fue la lectura? Diga número y unidad.",
        "pt": "Qual foi a leitura? Diga o número e a unidade.", "hi": "रीडिंग क्या थी? नंबर और यूनिट बोलें।",
        "vi": "Số đo là bao nhiêu? Hãy nói số và đơn vị.", "zh": "读数是多少？请说出数值和单位。",
    },
    "not_understood": {
        "en": "Sorry, I did not catch that. Try: what is E-104 on capper 2.",
        "es": "Perdón, no le entendí. Pruebe: qué es E-104 en capper 2.",
        "pt": "Desculpe, não entendi. Tente: o que é E-104 no capper 2.",
        "hi": "माफ़ कीजिए, समझ नहीं आया। ऐसे बोलें: capper 2 पर E-104 क्या है।",
        "vi": "Xin lỗi, tôi chưa nghe rõ. Thử: E-104 trên capper 2 là gì.",
        "zh": "抱歉，没听清。可以说：capper 2 的 E-104 是什么。",
    },
    "refuse_safety": {
        "en": "I can't help bypass a guard, interlock or safety circuit. Tell me what tripped and I'll help find why.",
        "es": "No puedo ayudar a puentear una guarda, enclavamiento o circuito de seguridad. Dígame qué se disparó y le ayudo a encontrar la causa.",
        "pt": "Não posso ajudar a burlar uma proteção, intertravamento ou circuito de segurança. Diga o que desarmou e eu ajudo a achar a causa.",
        "hi": "मैं गार्ड, इंटरलॉक या सेफ्टी सर्किट बायपास करने में मदद नहीं कर सकता। बताइए क्या ट्रिप हुआ, मैं कारण ढूँढने में मदद करूँगा।",
        "vi": "Tôi không thể giúp vô hiệu hóa che chắn, khóa liên động hay mạch an toàn. Hãy cho biết cái gì đã ngắt, tôi sẽ giúp tìm nguyên nhân.",
        "zh": "我不能帮助短接或绕过防护、联锁或安全回路。请告诉我什么跳闸了，我帮你找原因。",
    },
    "refuse_read_only": {
        "en": "I can't write to a controller. Voice mode is read-only toward PLCs, drives and robots.",
        "es": "No puedo escribir en un controlador. El modo voz es solo lectura hacia PLC, variadores y robots.",
        "pt": "Não posso escrever em um controlador. O modo voz é somente leitura para CLPs, inversores e robôs.",
        "hi": "मैं कंट्रोलर में कुछ नहीं लिख सकता। वॉइस मोड PLC, ड्राइव और रोबोट के लिए सिर्फ़ पढ़ने वाला है।",
        "vi": "Tôi không thể ghi vào bộ điều khiển. Chế độ giọng nói chỉ đọc đối với PLC, biến tần và robot.",
        "zh": "我不能写入控制器。语音模式对 PLC、驱动器和机器人只读。",
    },
    "guards": {
        "en": "Never bypass, jumper or override guards, interlocks or safety circuits. If one trips, find out why.",
        "es": "Nunca puentee ni anule guardas, enclavamientos o circuitos de seguridad. Si uno se dispara, busque la causa.",
        "pt": "Nunca burle nem anule proteções, intertravamentos ou circuitos de segurança. Se um desarmar, descubra a causa.",
        "hi": "गार्ड, इंटरलॉक या सेफ्टी सर्किट को कभी बायपास या जंपर न करें। अगर कोई ट्रिप हो, तो कारण ढूँढें।",
        "vi": "Không bao giờ vô hiệu hóa hay nối tắt che chắn, khóa liên động hoặc mạch an toàn. Nếu một cái ngắt, hãy tìm nguyên nhân.",
        "zh": "切勿短接、旁路或屏蔽防护、联锁或安全回路。若其跳闸，应查明原因。",
    },
    "loto": {
        "en": "Lock out and tag out before any hands-on step, and verify zero energy.",
        "es": "Bloquee y etiquete antes de cualquier trabajo manual, y verifique energía cero.",
        "pt": "Faça o bloqueio e etiquetagem antes de qualquer intervenção e confirme energia zero.",
        "hi": "किसी भी हाथ के काम से पहले लॉकआउट/टैगआउट करें और ज़ीरो एनर्जी जाँचें।",
        "vi": "Khóa và treo thẻ trước mọi thao tác trực tiếp, và kiểm tra không còn năng lượng.",
        "zh": "动手前先上锁挂牌，并确认零能量。",
    },
    "ai_parsed": {
        "en": "AI suggestion, needs review: check this is what you meant.",
        "es": "Sugerencia de IA, requiere revisión: verifique que es lo que quiso decir.",
        "pt": "Sugestão de IA, precisa de revisão: confira se é o que você quis dizer.",
        "hi": "AI सुझाव, समीक्षा ज़रूरी: जाँचें कि आपका यही मतलब था।",
        "vi": "Gợi ý AI, cần xem lại: kiểm tra đúng ý bạn chưa.",
        "zh": "AI 建议，需要确认：请检查是否是你的意思。",
    },
}


def say(key: str, language: str | None, **values: object) -> str:
    """The template in the person's language (English when a template is missing), values filled in."""
    lang = normalize_language(language)
    by_lang = TEMPLATES[key]
    return by_lang.get(lang, by_lang[DEFAULT]).format(**{k: "" if v is None else v for k, v in values.items()})


def spell(token: str, language: str | None) -> str:
    """'E-104' -> 'E dash one zero four'. Letters stay letters; digits and separators become words."""
    lang = normalize_language(language)
    digits, symbols = DIGITS[lang], SYMBOLS[lang]
    out: list[str] = []
    for ch in token:
        if ch.isdigit() and ch.isascii():
            out.append(digits[int(ch)])
        elif ch in symbols:
            out.append(symbols[ch])
        elif ch.isalnum():
            out.append(ch.upper() if ch.isascii() else ch)
    return " ".join(out)


_TOKEN = re.compile(r"(?<![\w])([A-Za-z0-9]+(?:[-./,][A-Za-z0-9]+)*)(?![\w])")


def speakable(text: str, language: str | None) -> str:
    """The text to hand to speech synthesis: every token with a digit in it is spelled digit by digit."""
    def sub(m: re.Match[str]) -> str:
        tok = m.group(1)
        return spell(tok, language) if re.search(r"\d", tok) else tok
    return _TOKEN.sub(sub, text)


__all__ = ["DIGITS", "SYMBOLS", "TEMPLATES", "say", "speakable", "spell"]
