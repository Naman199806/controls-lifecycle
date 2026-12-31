/** The words of sign-in and the invite (brief 385), kept out of every other page's first load (see ./connect-catalog). */
import en from "../../messages/signin/en.json" with { type: "json" };
import { es } from "./es-words";
import { translateFrom, type Catalogs, type Locale, type Translate } from "./locale";

export const signinCatalogs: Catalogs = { en, es };
export const signinTranslator = (locale: Locale): Translate => (key, vars) => translateFrom(signinCatalogs, locale, key, vars);
