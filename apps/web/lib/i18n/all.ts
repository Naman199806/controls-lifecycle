/** Both languages at once, for scripts and tests (the review sheet, catalog checks). The app uses ./index or ./shell. */
import { addSpanish } from "./es-words";
import { spanish } from "./words-es";

addSpanish(spanish);

export * from "./index";
