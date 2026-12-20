import reader from "./reader.mjs";
import assert from "node:assert/strict";
import {test} from "node:test";
const alg = {name:"RSASSA-PKCS1-v1_5", hash:"SHA-256", modulusLength:2048, publicExponent:new Uint8Array([1,0,1])};
const keys = await crypto.subtle.generateKey(alg, true, ["sign","verify"]);
const jwk = await crypto.subtle.exportKey("jwk", keys.publicKey);
const repo = "frederickwalker66-cmyk/Freddy-s-sports-data";
const aud = "https://freddys-certification-reader.frederickwalker66.workers.dev";
const now = Math.floor(Date.now()/1000);
const base = {iss:"https://token.actions.githubusercontent.com",aud,iat:now,nbf:now,exp:now+300,
  repository_id:"1435924540",repository:repo,ref:"refs/heads/main",event_name:"schedule",
  workflow_ref:repo+"/.github/workflows/live-sharp-edge-certification.yml@refs/heads/main"};
globalThis.fetch = async url => {
  assert.equal(url,base.iss+"/.well-known/jwks");
  return Response.json({keys:[{...jwk,kid:"test"}]});
};
async function token(overrides = {}) {
  const enc = x => Buffer.from(JSON.stringify(x)).toString("base64url");
  const data = enc({alg:"RS256",kid:"test"})+"."+enc({...base,...overrides});
  const sig = await crypto.subtle.sign(alg,keys.privateKey,Buffer.from(data));
  return data+"."+Buffer.from(sig).toString("base64url");
}
let reads = 0;
const call = (jwt, raw = null, method = "GET") => reader.fetch(
  new Request(aud+"/v1/candidates",{method,headers:{authorization:"Bearer "+jwt}}),
  {CERTIFICATION_EVIDENCE:{get: async key => {reads++; assert.equal(key,"current");return raw;}}});
test("unauthorized requests never reach the evidence store",async()=>{
  for(const change of [{aud:"other"},{ref:"refs/heads/dev"},{repository_id:"9"},{exp:now-10},
    {event_name:"pull_request"},{workflow_ref:"untrusted"},{iss:"other"}])
    assert.equal((await call(await token(change))).status,401);
  assert.equal((await call((await token())+"x")).status,401);
  assert.equal((await call(await token(),null,"POST")).status,405);
  assert.equal(reads,0);
});
test("empty and invalid storage are different outcomes",async()=>{
  const jwt = await token();
  assert.deepEqual((await (await call(jwt)).json()).candidates,[]);
  assert.equal((await call(jwt,"{}")).status,503);
  const batch = {schema:"signed-certification-candidates-v1",candidates:[{
    model_attestation:{},odds_attestation:{},release_attestation:{}}]};
  assert.deepEqual(await (await call(jwt,JSON.stringify(batch))).json(),batch);
});
