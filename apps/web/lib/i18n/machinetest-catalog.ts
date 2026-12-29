/** The words of "Test on one machine" (brief 374), kept out of every other page's first load (see ./connect-catalog). */
import en from "../../messages/machinetest/en.json" with { type: "json" };
import { es } from "./es-words";
import { translateFrom, type Catalogs, type Locale, type Translate } from "./locale";

export const machineTestCatalogs: Catalogs = { en, es };
export const machineTestTranslator = (locale: Locale): Translate => (key, vars) => translateFrom(machineTestCatalogs, locale, key, vars);
