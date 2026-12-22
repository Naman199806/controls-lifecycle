/** Can this device draw the 3D view (brief 312)? "none": no WebGL2 at all. "weak": WebGL2 only in software, or very
 *  little memory or processor; the 2D map is shown, with the choice to open 3D anyway. */
export type Support = "ok" | "weak" | "none";

export function supportOf(probe: { context: boolean; caveatContext?: boolean; memoryGb?: number; cores?: number }): Support {
  if (!probe.context) return "none";
  if (probe.caveatContext === false) return "weak";
  return (probe.memoryGb ?? 8) <= 2 || (probe.cores ?? 8) <= 2 ? "weak" : "ok";
}

function contextOk(attributes: WebGLContextAttributes): boolean {
  const gl = document.createElement("canvas").getContext("webgl2", attributes);
  gl?.getExtension("WEBGL_lose_context")?.loseContext();
  return gl != null;
}

export function detectSupport(): Support {
  const nav = navigator as Navigator & { deviceMemory?: number };
  const context = contextOk({});
  return supportOf({
    context, caveatContext: context && contextOk({ failIfMajorPerformanceCaveat: true }),
    memoryGb: nav.deviceMemory, cores: nav.hardwareConcurrency,
  });
}
