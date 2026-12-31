import type { Switched } from "./notes";

/** The multipart fields a switched reading adds to an import. */
export function addReading(form: FormData, pick?: Switched): FormData {
  if (pick?.decimal) form.append("decimal", pick.decimal);
  if (pick?.dateOrder) form.append("day_first", String(pick.dateOrder === "day_first"));
  return form;
}
