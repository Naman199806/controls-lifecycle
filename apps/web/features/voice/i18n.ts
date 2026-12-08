/** Voice mode UI strings in its six languages (brief 96). Only voice mode is translated; answers come from the
 *  API already in the person's language. Pure: unit-tested (every key has every language). */
import type { VoiceLang } from "./types";

export const VOICE_LANGS: { code: VoiceLang; name: string; locale: string }[] = [
  { code: "en", name: "English", locale: "en-US" },
  { code: "es", name: "Español", locale: "es-ES" },
  { code: "pt", name: "Português", locale: "pt-BR" },
  { code: "hi", name: "हिन्दी", locale: "hi-IN" },
  { code: "vi", name: "Tiếng Việt", locale: "vi-VN" },
  { code: "zh", name: "中文", locale: "zh-CN" },
];

type Strings = Record<VoiceLang, string>;

export const UI = {
  title: { en: "Voice", es: "Voz", pt: "Voz", hi: "वॉइस", vi: "Giọng nói", zh: "语音" },
  pickLine: {
    en: "Pick your line", es: "Elija su línea", pt: "Escolha sua linha", hi: "अपनी लाइन चुनें",
    vi: "Chọn dây chuyền của bạn", zh: "选择你的产线",
  },
  pickLineBody: {
    en: "Voice mode works on one line at a time. It only acts on that line's machines.",
    es: "El modo voz trabaja en una línea a la vez. Solo actúa en las máquinas de esa línea.",
    pt: "O modo voz trabalha em uma linha por vez. Só age nas máquinas dessa linha.",
    hi: "वॉइस मोड एक समय में एक लाइन पर काम करता है। सिर्फ़ उसी लाइन की मशीनों पर।",
    vi: "Chế độ giọng nói làm việc trên một dây chuyền mỗi lần, chỉ với máy của dây chuyền đó.",
    zh: "语音模式一次只针对一条产线，只操作该产线的设备。",
  },
  hold: { en: "Hold to talk", es: "Mantenga para hablar", pt: "Segure para falar", hi: "बोलने के लिए दबाए रखें",
    vi: "Giữ để nói", zh: "按住说话" },
  tap: { en: "Tap to talk", es: "Toque para hablar", pt: "Toque para falar", hi: "बोलने के लिए टैप करें",
    vi: "Chạm để nói", zh: "点按说话" },
  listening: { en: "Listening… release to send", es: "Escuchando… suelte para enviar", pt: "Ouvindo… solte para enviar",
    hi: "सुन रहा है… भेजने के लिए छोड़ें", vi: "Đang nghe… thả ra để gửi", zh: "正在听…松开发送" },
  working: { en: "Working…", es: "Procesando…", pt: "Processando…", hi: "काम चल रहा है…", vi: "Đang xử lý…", zh: "处理中…" },
  typeInstead: { en: "Or type it", es: "O escríbalo", pt: "Ou digite", hi: "या लिखें", vi: "Hoặc gõ", zh: "或输入文字" },
  placeholder: { en: "What's E-415 on the cap press?", es: "¿Qué es E-415 en la cap press?",
    pt: "O que é E-415 na cap press?", hi: "cap press पर E-415 क्या है?", vi: "E-415 trên cap press là gì?",
    zh: "cap press 的 E-415 是什么意思？" },
  send: { en: "Send", es: "Enviar", pt: "Enviar", hi: "भेजें", vi: "Gửi", zh: "发送" },
  youSaid: { en: "You said", es: "Usted dijo", pt: "Você disse", hi: "आपने कहा", vi: "Bạn đã nói", zh: "你说的是" },
  machine: { en: "Machine", es: "Máquina", pt: "Máquina", hi: "मशीन", vi: "Máy", zh: "设备" },
  anyMachine: { en: "Whole line", es: "Toda la línea", pt: "Linha inteira", hi: "पूरी लाइन", vi: "Cả dây chuyền",
    zh: "整条产线" },
  language: { en: "Language", es: "Idioma", pt: "Idioma", hi: "भाषा", vi: "Ngôn ngữ", zh: "语言" },
  readAloud: { en: "Read answers aloud", es: "Leer respuestas en voz alta", pt: "Ler respostas em voz alta",
    hi: "जवाब ज़ोर से पढ़ें", vi: "Đọc to câu trả lời", zh: "朗读回答" },
  confirm: { en: "Confirm", es: "Confirmar", pt: "Confirmar", hi: "कन्फर्म", vi: "Xác nhận", zh: "确认" },
  cancel: { en: "Cancel", es: "Cancelar", pt: "Cancelar", hi: "कैंसल", vi: "Hủy", zh: "取消" },
  saving: { en: "Saving…", es: "Guardando…", pt: "Salvando…", hi: "सेव हो रहा है…", vi: "Đang lưu…", zh: "保存中…" },
  saved: { en: "Saved.", es: "Guardado.", pt: "Salvo.", hi: "सेव हो गया।", vi: "Đã lưu.", zh: "已保存。" },
  cancelled: { en: "Cancelled. Nothing was saved.", es: "Cancelado. No se guardó nada.", pt: "Cancelado. Nada foi salvo.",
    hi: "कैंसल। कुछ भी सेव नहीं हुआ।", vi: "Đã hủy. Không lưu gì.", zh: "已取消，未保存任何内容。" },
  checkBeforeSave: { en: "Check before saving", es: "Revise antes de guardar", pt: "Confira antes de salvar",
    hi: "सेव करने से पहले जाँचें", vi: "Kiểm tra trước khi lưu", zh: "保存前请核对" },
  sayConfirm: { en: "You can also say “confirm” or “cancel”.", es: "También puede decir “confirmar” o “cancelar”.",
    pt: "Você também pode dizer “confirmar” ou “cancelar”.", hi: "आप “कन्फर्म” या “कैंसल” भी बोल सकते हैं।",
    vi: "Bạn cũng có thể nói “xác nhận” hoặc “hủy”.", zh: "也可以说“确认”或“取消”。" },
  refused: { en: "Not done", es: "No realizado", pt: "Não feito", hi: "नहीं किया गया", vi: "Không thực hiện", zh: "未执行" },
  pickOne: { en: "Pick the machine", es: "Elija la máquina", pt: "Escolha a máquina", hi: "मशीन चुनें", vi: "Chọn máy",
    zh: "选择设备" },
  examples: { en: "Try saying", es: "Pruebe decir", pt: "Tente dizer", hi: "ऐसे बोलकर देखें", vi: "Thử nói", zh: "可以试着说" },
  noSpeech: {
    en: "This browser has no speech recognition. Type instead; everything else works the same.",
    es: "Este navegador no tiene reconocimiento de voz. Escriba; todo lo demás funciona igual.",
    pt: "Este navegador não tem reconhecimento de voz. Digite; o resto funciona igual.",
    hi: "इस ब्राउज़र में स्पीच रिकग्निशन नहीं है। टाइप करें; बाकी सब वैसा ही काम करता है।",
    vi: "Trình duyệt này không nhận dạng giọng nói. Hãy gõ; mọi thứ khác vẫn như cũ.",
    zh: "此浏览器不支持语音识别。请输入文字，其余功能相同。",
  },
  micError: {
    en: "The microphone did not start. Check the browser's microphone permission, or type.",
    es: "El micrófono no arrancó. Revise el permiso del micrófono del navegador, o escriba.",
    pt: "O microfone não iniciou. Verifique a permissão do microfone no navegador, ou digite.",
    hi: "माइक्रोफ़ोन शुरू नहीं हुआ। ब्राउज़र की माइक अनुमति जाँचें, या टाइप करें।",
    vi: "Micro không bật được. Kiểm tra quyền micro của trình duyệt, hoặc gõ.",
    zh: "麦克风未能启动。请检查浏览器的麦克风权限，或改为输入。",
  },
  privacy: {
    en: "Speech is turned into text in your browser. Only the words are sent; no audio is stored.",
    es: "La voz se convierte en texto en su navegador. Solo se envían las palabras; no se guarda audio.",
    pt: "A voz vira texto no seu navegador. Só as palavras são enviadas; nenhum áudio é guardado.",
    hi: "आवाज़ आपके ब्राउज़र में टेक्स्ट बनती है। सिर्फ़ शब्द भेजे जाते हैं; कोई ऑडियो सेव नहीं होता।",
    vi: "Giọng nói được chuyển thành chữ trong trình duyệt. Chỉ gửi chữ; không lưu âm thanh.",
    zh: "语音在浏览器中转成文字，只发送文字，不保存任何音频。",
  },
  tipsTitle: { en: "Noisy floor tips", es: "Consejos para planta ruidosa", pt: "Dicas para chão de fábrica barulhento",
    hi: "शोर वाले फ़्लोर के लिए सुझाव", vi: "Mẹo khi xưởng ồn", zh: "嘈杂车间小贴士" },
  tip1: { en: "Hold the phone close and speak across the mic, not into it.",
    es: "Acerque el teléfono y hable de lado al micrófono, no directo.",
    pt: "Segure o telefone perto e fale de lado para o microfone, não direto.",
    hi: "फ़ोन पास रखें और माइक के सामने नहीं, बगल से बोलें।",
    vi: "Giữ điện thoại gần và nói chéo qua micro, không nói thẳng vào.",
    zh: "手机靠近，侧着对麦克风说话，不要正对着吹。" },
  tip2: { en: "Say codes one character at a time: “E, one, zero, four”.",
    es: "Diga los códigos carácter por carácter: “E, uno, cero, cuatro”.",
    pt: "Diga os códigos um caractere por vez: “E, um, zero, quatro”.",
    hi: "कोड एक-एक अक्षर बोलें: “E, एक, शून्य, चार”।",
    vi: "Đọc mã từng ký tự: “E, một, không, bốn”.",
    zh: "逐个字符说代码：“E、一、零、四”。" },
  tip3: { en: "Check the read-back before you confirm. Numbers are read digit by digit.",
    es: "Revise la lectura antes de confirmar. Los números se leen dígito por dígito.",
    pt: "Confira a leitura antes de confirmar. Os números são lidos dígito por dígito.",
    hi: "कन्फर्म करने से पहले रीड-बैक जाँचें। नंबर अंक-दर-अंक पढ़े जाते हैं।",
    vi: "Kiểm tra phần đọc lại trước khi xác nhận. Số được đọc từng chữ số.",
    zh: "确认前请核对复述内容，数字会逐位读出。" },
  tip4: { en: "Too loud? Type it. The text box does everything the button does.",
    es: "¿Demasiado ruido? Escríbalo. El cuadro de texto hace lo mismo que el botón.",
    pt: "Muito barulho? Digite. A caixa de texto faz o mesmo que o botão.",
    hi: "बहुत शोर? टाइप करें। टेक्स्ट बॉक्स बटन जैसा ही काम करता है।",
    vi: "Quá ồn? Hãy gõ. Ô nhập chữ làm được mọi thứ như nút bấm.",
    zh: "太吵？直接输入。文本框和按钮功能相同。" },
  lotoTitle: { en: "Safety", es: "Seguridad", pt: "Segurança", hi: "सुरक्षा", vi: "An toàn", zh: "安全" },
  openLine: { en: "Open voice mode", es: "Abrir modo voz", pt: "Abrir modo voz", hi: "वॉइस मोड खोलें",
    vi: "Mở chế độ giọng nói", zh: "打开语音模式" },
  noLines: { en: "No lines yet", es: "Aún no hay líneas", pt: "Ainda não há linhas", hi: "अभी कोई लाइन नहीं",
    vi: "Chưa có dây chuyền", zh: "还没有产线" },
  noLinesBody: { en: "Add a plant and a line first; voice mode then works on that line's machines.",
    es: "Agregue primero una planta y una línea; luego el modo voz trabaja con sus máquinas.",
    pt: "Adicione primeiro uma planta e uma linha; depois o modo voz trabalha com as máquinas dela.",
    hi: "पहले प्लांट और लाइन जोड़ें; फिर वॉइस मोड उस लाइन की मशीनों पर काम करेगा।",
    vi: "Hãy thêm nhà máy và dây chuyền trước; sau đó chế độ giọng nói làm việc với máy của dây chuyền đó.",
    zh: "请先添加工厂和产线，语音模式随后会针对该产线的设备。" },
  changeLine: { en: "Change line", es: "Cambiar línea", pt: "Trocar linha", hi: "लाइन बदलें", vi: "Đổi dây chuyền",
    zh: "切换产线" },
  lineHub: { en: "Line page", es: "Página de la línea", pt: "Página da linha", hi: "लाइन पेज", vi: "Trang dây chuyền",
    zh: "产线页面" },
  history: { en: "This session", es: "Esta sesión", pt: "Esta sessão", hi: "यह सेशन", vi: "Phiên này", zh: "本次会话" },
} satisfies Record<string, Strings>;

export type UiKey = keyof typeof UI;

export function t(key: UiKey, lang: VoiceLang): string {
  return UI[key][lang] ?? UI[key].en;
}

/** Example requests for a live line, built on one of its machine names. Each is understood by the server's rules. */
const EXAMPLE_PATTERNS: Record<VoiceLang, string[]> = {
  en: ["What's the current fault?", "Why is {m} down?", "Open an incident on {m}"],
  es: ["¿Cuál es la falla actual?", "¿Por qué está parada {m}?", "Abrir incidente en {m}"],
  pt: ["Qual a falha atual?", "Por que {m} parou?", "Abrir incidente em {m}"],
  hi: ["अभी कौन सा फ़ॉल्ट है?", "{m} क्यों बंद है?", "{m} पर इंसिडेंट खोलो"],
  vi: ["Lỗi hiện tại là gì?", "Tại sao {m} dừng?", "Mở sự cố trên {m}"],
  zh: ["当前故障是什么？", "{m} 当前故障", "{m} 新建事件"],
};

export function lineExamples(lang: VoiceLang, machineName: string | null): string[] {
  const all = EXAMPLE_PATTERNS[lang] ?? EXAMPLE_PATTERNS.en;
  return machineName ? all.map((p) => p.split("{m}").join(machineName)) : all.filter((p) => !p.includes("{m}"));
}
