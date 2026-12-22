/** The words of the app shell (brief 319), kept apart from the screens' catalogs: the shell is on every page, so only
 *  its own messages (`shell.*`, `nav.*` in messages/shell/) travel with it. */
import en from "../../messages/shell/en.json" with { type: "json" };
import es from "../../messages/shell/es.json" with { type: "json" };
import { translateFrom, type Catalogs, type Locale, type Translate } from "./locale";

export const shellCatalogs: Catalogs = { en, es };
export const shellTranslator = (locale: Locale): Translate => (key, vars) => translateFrom(shellCatalogs, locale, key, vars);
