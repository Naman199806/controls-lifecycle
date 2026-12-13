import { redirect } from "next/navigation";

/** /import used to be a stop on the way to the asset importer; every way in now starts at the Data hub. */
export default function ImportRedirect() {
  redirect("/add-data");
}
