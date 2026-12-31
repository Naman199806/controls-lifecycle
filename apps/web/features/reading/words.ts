/** A number or a date said in words, so "1,250" cannot be misread twice (brief 394). */
const EN = ["zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "eleven", "twelve", "thirteen", "fourteen", "fifteen", "sixteen", "seventeen", "eighteen", "nineteen"];
const EN_TENS = ["twenty", "thirty", "forty", "fifty", "sixty", "seventy", "eighty", "ninety"];
const ES = ["cero", "uno", "dos", "tres", "cuatro", "cinco", "seis", "siete", "ocho", "nueve", "diez", "once", "doce", "trece", "catorce", "quince", "dieciséis", "diecisiete", "dieciocho", "diecinueve", "veinte", "veintiuno", "veintidós", "veintitrés", "veinticuatro", "veinticinco", "veintiséis", "veintisiete", "veintiocho", "veintinueve"];
const ES_TENS = ["treinta", "cuarenta", "cincuenta", "sesenta", "setenta", "ochenta", "noventa"];
const ES_HUNDREDS = ["ciento", "doscientos", "trescientos", "cuatrocientos", "quinientos", "seiscientos", "setecientos", "ochocientos", "novecientos"];

function english(n: number): string {
  if (n < 20) return EN[n];
  if (n < 100) return EN_TENS[Math.floor(n / 10) - 2] + (n % 10 ? `-${EN[n % 10]}` : "");
  const [size, word] = n < 1000 ? [100, "hundred"] : n < 1e6 ? [1000, "thousand"] : [1e6, "million"];
  return `${english(Math.floor(n / size))} ${word}${n % size ? ` ${english(n % size)}` : ""}`;
}

function spanish(n: number): string {
  if (n < 30) return ES[n];
  if (n < 100) return ES_TENS[Math.floor(n / 10) - 3] + (n % 10 ? ` y ${ES[n % 10]}` : "");
  if (n === 100) return "cien";
  if (n < 1000) return ES_HUNDREDS[Math.floor(n / 100) - 1] + (n % 100 ? ` ${spanish(n % 100)}` : "");
  // "veintiuno mil" is said "veintiún mil"
  const short = (w: string) => w.replace(/veintiuno$/, "veintiún").replace(/uno$/, "un");
  const rest = (size: number) => (n % size ? ` ${spanish(n % size)}` : "");
  if (n < 1e6) return `${n < 2000 ? "" : `${short(spanish(Math.floor(n / 1000)))} `}mil${rest(1000)}`;
  return `${n < 2e6 ? "un millón" : `${short(spanish(Math.floor(n / 1e6)))} millones`}${rest(1e6)}`;
}

/** "1250" -> "one thousand two hundred fifty"; "1.25" -> "one point two five". Very large values stay digits. */
export function numberWords(value: string, locale: string): string {
  const m = value.match(/^(-?)(\d+)(?:\.(\d+))?$/);
  if (!m || Number(m[2]) >= 1e9) return value;
  const es = locale.startsWith("es"), say = es ? spanish : english;
  const whole = `${m[1] ? (es ? "menos " : "minus ") : ""}${say(Number(m[2]))}`;
  return m[3] ? `${whole} ${es ? "coma" : "point"} ${[...m[3]].map((d) => say(Number(d))).join(" ")}` : whole;
}

export const dateWords = (iso: string, locale: string) =>
  new Date(`${iso}T00:00:00Z`).toLocaleDateString(locale.startsWith("es") ? "es" : "en-US", { day: "numeric", month: "long", year: "numeric", timeZone: "UTC" });
