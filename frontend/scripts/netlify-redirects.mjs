// Writes dist/_redirects so Netlify forwards /api/* to the PAF-CPS API server.
// Without PAFCPS_API_URL the home page still works, but sign-in cannot reach a server.
import { writeFileSync } from "node:fs";

const url = (process.env.PAFCPS_API_URL || "").trim().replace(/\/+$/, "");
if (url && !/^https:\/\//.test(url)) {
  console.error(`PAFCPS_API_URL must start with https:// (got "${url}")`);
  process.exit(1);
}
const lines = url
  ? [`/api/*  ${url}/api/:splat  200!`]
  : ["# PAFCPS_API_URL is not set: the home page works, sign-in has no server to reach."];
lines.push("/*  /index.html  200");
writeFileSync("dist/_redirects", lines.join("\n") + "\n");
console.log(url ? `Forwarding /api/* to ${url}` : "PAFCPS_API_URL not set; API forwarding skipped");
