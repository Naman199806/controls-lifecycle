/** Browser speech: recognition (Web Speech API, where the browser has it) and speech synthesis.
 *  Audio never leaves the browser through this app and nothing is recorded: recognition hands back text only.
 *  Where either is missing, voice mode falls back to typing and reading. */

interface RecognitionResultEvent {
  resultIndex: number;
  results: ArrayLike<ArrayLike<{ transcript: string; confidence: number }> & { isFinal: boolean }>;
}
interface Recognition {
  lang: string;
  interimResults: boolean;
  continuous: boolean;
  maxAlternatives: number;
  onresult: ((e: RecognitionResultEvent) => void) | null;
  onerror: ((e: { error: string }) => void) | null;
  onend: (() => void) | null;
  start(): void;
  stop(): void;
  abort(): void;
}
type RecognitionCtor = new () => Recognition;

function recognitionCtor(): RecognitionCtor | null {
  if (typeof window === "undefined") return null;
  const w = window as unknown as { SpeechRecognition?: RecognitionCtor; webkitSpeechRecognition?: RecognitionCtor };
  return w.SpeechRecognition ?? w.webkitSpeechRecognition ?? null;
}

export function canRecognize(): boolean {
  return recognitionCtor() !== null;
}

export function canSpeak(): boolean {
  return typeof window !== "undefined" && "speechSynthesis" in window;
}

export interface Listening {
  /** Stop listening; the final text arrives through onFinal. */
  stop(): void;
  /** Stop and drop what was heard. */
  abort(): void;
}

/** Start listening in `locale`. onPartial gets the words so far; onFinal the whole utterance (maybe empty). */
export function listen(locale: string, h: { onPartial(text: string): void; onFinal(text: string): void;
  onError(code: string): void }): Listening | null {
  const Ctor = recognitionCtor();
  if (!Ctor) return null;
  const r = new Ctor();
  r.lang = locale;
  r.interimResults = true;
  r.continuous = true;
  r.maxAlternatives = 1;
  let text = "";
  let dropped = false;
  r.onresult = (e) => {
    let all = "";
    for (let i = 0; i < e.results.length; i++) all += e.results[i][0]?.transcript ?? "";
    text = all.trim();
    h.onPartial(text);
  };
  r.onerror = (e) => { if (e.error !== "aborted" && e.error !== "no-speech") h.onError(e.error); };
  r.onend = () => { if (!dropped) h.onFinal(text); };
  try {
    r.start();
  } catch {
    h.onError("start-failed");
    return null;
  }
  return {
    stop: () => { try { r.stop(); } catch { /* already stopped */ } },
    abort: () => { dropped = true; try { r.abort(); } catch { /* already stopped */ } },
  };
}

/** Read `text` aloud in `locale`, a little slower than default for a noisy floor. Resolves when done. */
export function speak(text: string, locale: string): Promise<void> {
  if (!canSpeak() || !text.trim()) return Promise.resolve();
  const synth = window.speechSynthesis;
  synth.cancel();
  return new Promise((resolve) => {
    const u = new SpeechSynthesisUtterance(text);
    u.lang = locale;
    u.rate = 0.92;
    const base = locale.split("-")[0];
    const voice = synth.getVoices().find((v) => v.lang === locale) ?? synth.getVoices().find((v) => v.lang.startsWith(base));
    if (voice) u.voice = voice;
    u.onend = () => resolve();
    u.onerror = () => resolve();
    synth.speak(u);
  });
}

export function stopSpeaking(): void {
  if (canSpeak()) window.speechSynthesis.cancel();
}
