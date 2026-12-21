/** Brief 302: the shapes of the collector fleet routes, from the generated API types. */
import type { components } from "../../lib/api/schema";

type S = components["schemas"];
export type Collector = S["FleetCollectorOut"];
export type CollectorPage = S["FleetCollectorPage"];
export type CollectorDetail = S["FleetDetailOut"];
export type ConfigVersion = S["FleetConfigOut"];
export type DiagnosticsRow = S["FleetDiagnosticsOut"];
export type ReleaseList = S["FleetReleaseList"];
export type Release = S["FleetReleaseOut"];
export type Ring = Collector["ring"];
