/** Both languages at once, for scripts and tests (the review sheet, catalog checks). The app uses ./index or ./shell. */
import { addSpanish } from "./es-words";
import { connectCatalogs } from "./connect-catalog";
import { counterCatalogs } from "./counter-catalog";
import { catalogs } from "./index";
import { kpiLiveCatalogs } from "./kpilive-catalog";
import { partsReadCatalogs } from "./partsread-catalog";
import { opHomeCatalogs } from "./ophome-catalog";
import { machineTestCatalogs } from "./machinetest-catalog";
import { identityCatalogs } from "./identity-catalog";
import { apiKeysCatalogs } from "./apikeys-catalog";
import { beforeVisitCatalogs } from "./beforevisit-catalog";
import { sourceCatalogs } from "./source-catalog";
import { settingsNavCatalogs } from "./settingsnav-catalog";
import { rawKeptCatalogs } from "./rawkept-catalog";
import { changeoverValuesCatalogs } from "./changeovervalues-catalog";
import { signinCatalogs } from "./signin-catalog";
import { setupCatalogs } from "./setup-catalog";
import { uploadCatalogs } from "./upload-catalog";
import { spanish } from "./words-es";
import { readingCatalogs } from "./reading-catalog";

addSpanish(spanish);
Object.assign(catalogs.en, connectCatalogs.en, counterCatalogs.en, kpiLiveCatalogs.en, partsReadCatalogs.en, opHomeCatalogs.en, machineTestCatalogs.en, identityCatalogs.en, apiKeysCatalogs.en, sourceCatalogs.en, settingsNavCatalogs.en, rawKeptCatalogs.en, beforeVisitCatalogs.en, changeoverValuesCatalogs.en,
  signinCatalogs.en, setupCatalogs.en, uploadCatalogs.en, readingCatalogs.en);

export * from "./index";
