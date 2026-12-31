/** The refusals the role walk (z-role-walk) accepts, each with why it is right that the question is asked. */
export const ALLOWED_REFUSALS: { status: number; method: string; path: RegExp; reason: string; roles?: string[] }[] = [
  {
    status: 404, method: "GET", path: /^\/my-team\/one-on-one\/\{id\}$/, roles: ["technician"],
    reason: "The walk opens /team/<id> with the technician's own id: nobody has a one-to-one with themselves. No link leads there.",
  },
];
