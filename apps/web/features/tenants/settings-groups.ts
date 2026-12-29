/**
 * Brief 375: the settings menu. Groups with plain names, the everyday ones first. `key` names the words in
 * messages/settingsnav. Pure data: unit-tested.
 */
export const SETTINGS_GROUPS = [
  { key: "people", items: [
    { key: "team", href: "/settings/team" },
    { key: "lines", href: "/settings/lines" },
    { key: "org", href: "/settings/org" },
    { key: "permissions", href: "/settings/permissions" },
    { key: "access", href: "/settings/access" },
  ] },
  { key: "plant", items: [
    { key: "guide", href: "/settings/guide" },
    { key: "loss_tree", href: "/settings/loss-tree" },
    { key: "kpis", href: "/settings/kpis" },
    { key: "notifications", href: "/settings/notifications" },
    { key: "focus", href: "/settings/focus" },
  ] },
  { key: "connections", items: [
    { key: "integrations", href: "/settings/integrations" },
    { key: "live", href: "/settings/integrations/connections" },
    { key: "partners", href: "/settings/integrations/partners" },
    { key: "api_keys", href: "/settings/api-keys" },
    { key: "developers", href: "/settings/developers" },
    { key: "links", href: "/settings/links" },
  ] },
  { key: "company", items: [
    { key: "company", href: "/settings/company" },
    { key: "plan", href: "/settings/plan" },
    { key: "security", href: "/settings/security" },
    { key: "audit", href: "/settings/audit" },
    { key: "ai_usage", href: "/settings/ai-usage" },
  ] },
] as const;

/** Ours, not the customer's: linked from the Admin pages. Their addresses keep working. */
export const STAFF_PAGES = [
  { href: "/settings/references", label: "References" },
  { href: "/settings/case-studies", label: "Case studies" },
  { href: "/settings/product-analytics", label: "Product analytics" },
] as const;
