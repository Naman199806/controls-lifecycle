/** The words of the file upload and report export (brief 385), kept out of every other page's first load (see ./connect-catalog). */
import en from "../../messages/upload/en.json" with { type: "json" };
import { es } from "./es-words";
import { translateFrom, type Catalogs, type Locale, type Translate } from "./locale";

export const uploadCatalogs: Catalogs = { en, es };
export const uploadTranslator = (locale: Locale): Translate => (key, vars) => translateFrom(uploadCatalogs, locale, key, vars);
