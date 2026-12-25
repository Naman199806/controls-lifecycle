/** Inline in <head> (app/layout.tsx): a Spanish reader's words are asked for while the page is still being read, before
 *  the app's scripts, so Spanish shows no later than when those scripts start. The same rule as resolveLocale. */
import { ES_URL } from "./es-words";

export const EARLY_SPANISH = `try{var s=localStorage.getItem("rl.locale"),b=function(v){v=(v||"").replace("_","-").split("-")[0].trim().toLowerCase();return v==="en"||v==="es"?v:null};if((b(s)||b(navigator.language))==="es")window.__rlEs=fetch("${ES_URL}").then(function(r){return r.ok?r.json():null}).then(function(w){if(w)window.__rlEsWords=w;return w}).catch(function(){return null})}catch(e){}`;
