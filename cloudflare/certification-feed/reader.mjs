// Read-only relay. GitHub identity authorizes reading, never certifying or writing.
const issuer = "https://token.actions.githubusercontent.com";
const repository = "frederickwalker66-cmyk/Freddy-s-sports-data";
const workflow = repository + "/.github/workflows/live-sharp-edge-certification.yml@refs/heads/main";
const audience = "https://freddys-certification-reader.frederickwalker66.workers.dev";
const schema = "signed-certification-candidates-v1";
const reply = (status, body, code="ok") => Response.json(body, {
  status, headers: {"X-Reader-Status":code, "cache-control": "no-store", "x-content-type-options": "nosniff"}
});
const decode = s => Uint8Array.from(atob(s.replaceAll("-", "+").replaceAll("_", "/")), c => c.charCodeAt(0));
const parse = s => JSON.parse(new TextDecoder("utf-8", {fatal:true}).decode(decode(s)));

async function authenticated(token) {
  if (token.length > 16384 || !/^[\w-]+\.[\w-]+\.[\w-]+$/.test(token)) return "format";
  const [h, p, signature] = token.split(".");
  const header = parse(h), claims = parse(p);
  const now = Date.now() / 1000;
  if (header.alg !== "RS256" || header.crit || !header.kid) return "format";
  if (claims.iss !== issuer) return "issuer";
  if (claims.aud !== audience) return "audience";
  if (String(claims.repository_id) !== "1435924540" || claims.repository !== repository) return "repository";
  if (claims.ref !== "refs/heads/main" || claims.workflow_ref !== workflow) return "workflow";
  if (!["push","schedule","workflow_dispatch"].includes(claims.event_name)) return "event";
  if (![claims.iat,claims.exp,claims.nbf].every(Number.isFinite) ||
      claims.iat > now + 15 || claims.nbf > now + 15 || claims.exp <= now ||
      claims.exp - claims.iat > 900 || claims.exp <= claims.iat) return "time";
  const response = await fetch(issuer + "/.well-known/jwks", {redirect:"error", cf:{cacheTtl:300}});
  if (!response.ok) return "key";
  const {keys} = await response.json();
  const match = keys.filter(k => k.kid === header.kid && k.kty === "RSA" &&
    (!k.use || k.use === "sig") && (!k.alg || k.alg === "RS256"));
  if (match.length !== 1) return "key";
  const algorithm = {name:"RSASSA-PKCS1-v1_5", hash:"SHA-256"};
  const key = await crypto.subtle.importKey("jwk", match[0], algorithm, false, ["verify"]);
  const valid = await crypto.subtle.verify(algorithm, key, decode(signature), new TextEncoder().encode(h+"."+p));
  return valid ? "ok" : "signature";
}

export default {
  async fetch(request, env) {
    const url = new URL(request.url);
    if (url.origin !== audience || url.pathname !== "/v1/candidates" || url.search)
      return reply(404, {error:"NOT_FOUND"});
    if (request.method !== "GET") return reply(405, {error:"READ_ONLY"});
    const bearer = request.headers.get("authorization") || "";
    const code = bearer.startsWith("Bearer ") ? await authenticated(bearer.slice(7)).catch(() => "validation") : "format";
    if (code !== "ok") return reply(401, {error:"UNAUTHORIZED"}, code);
    try {
      const raw = await env.CERTIFICATION_EVIDENCE.get("current");
      if (raw === null) return reply(200, {schema, candidates:[]});
      if (new TextEncoder().encode(raw).length > 1_000_000) throw Error();
      const batch = JSON.parse(raw);
      if (batch?.schema !== schema || !Array.isArray(batch.candidates) ||
          batch.candidates.length > 500 || batch.candidates.some(c =>
            !c?.model_attestation || !c.odds_attestation || !c.release_attestation)) throw Error();
      return reply(200, {schema, candidates:batch.candidates});
    } catch {
      return reply(503, {error:"EVIDENCE_UNAVAILABLE"}, "storage");
    }
  }
};
