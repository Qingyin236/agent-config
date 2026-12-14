const { test } = require("node:test")
const assert = require("node:assert/strict")
const { createHash } = require("node:crypto")
const { createAuth, METHOD_ID } = require("../auth.cjs")

const jwt = (value) => `header.${Buffer.from(JSON.stringify(value)).toString("base64url")}.signature`
const fakeTokens = {
  access_token: jwt({ "https://api.openai.com/auth": { chatgpt_account_id: "fake-account" } }),
  id_token: jwt({ email: "test@example.com" }),
  refresh_token: "fake-refresh", expires_in: 3600,
}

test("PKCE callback stores a separate credential with model binding, not model account mutation", async () => {
  let form
  const auth = createAuth({
    ports: [0],
    fetch: async (url, init) => {
      assert.equal(url, "https://auth.openai.com/oauth/token")
      assert.equal(init.redirect, "error")
      form = new URLSearchParams(init.body)
      return new Response(JSON.stringify(fakeTokens))
    },
  })
  const attempt = await auth.authorize("model-credential-id")
  try {
    const url = new URL(attempt.url)
    assert.equal(url.origin, "https://auth.openai.com")
    assert.equal(url.searchParams.get("code_challenge_method"), "S256")
    assert.equal(url.searchParams.get("scope"), "openid profile email offline_access")
    const callback = new URL(url.searchParams.get("redirect_uri"))
    callback.searchParams.set("state", url.searchParams.get("state"))
    callback.searchParams.set("code", "fake-code")
    const response = await fetch(callback)
    assert.equal(response.status, 200)
    assert.equal(response.headers.get("referrer-policy"), "no-referrer")
    assert.doesNotMatch(await response.text(), /fake-code|fake-refresh|signature/)
    assert.equal(typeof attempt.callback.then, "function")
    const credential = await attempt.callback
    assert.equal(credential.methodID, METHOD_ID)
    assert.equal(credential.metadata.modelCredentialID, "model-credential-id")
    assert.equal(credential.metadata.email, "test@example.com")
    assert.equal(credential.metadata.accountID, "fake-account")
    assert.equal(form.get("redirect_uri"), url.searchParams.get("redirect_uri"))
    assert.equal(form.get("code"), "fake-code")
    const challenge = createHash("sha256").update(form.get("code_verifier")).digest("base64url")
    assert.equal(challenge, url.searchParams.get("code_challenge"))
  } finally { auth.cancel() }
})

test("wrong OAuth state is rejected without a token exchange", async () => {
  let calls = 0
  const auth = createAuth({ ports: [0], fetch: async () => { calls++; throw Error("Must not call") } })
  const attempt = await auth.authorize("model")
  const callback = new URL(new URL(attempt.url).searchParams.get("redirect_uri"))
  callback.search = "state=wrong&code=not-accepted"
  const response = await fetch(callback)
  assert.equal(response.status, 400)
  await response.text()
  assert.equal(calls, 0)
  auth.cancel()
  await assert.rejects(attempt.callback, /已取消/)
})

test("OAuth cancellation closes the local listener", async () => {
  const auth = createAuth({ ports: [0] })
  const attempt = await auth.authorize("model")
  auth.cancel()
  await assert.rejects(attempt.callback, /已取消/)
  const url = new URL(attempt.url).searchParams.get("redirect_uri")
  await assert.rejects(fetch(url))
})

test("refresh preserves binding/email and an omitted rotated refresh token", async () => {
  const auth = createAuth({
    now: () => 1000000,
    fetch: async (_url, init) => {
      const form = new URLSearchParams(init.body)
      assert.equal(form.get("grant_type"), "refresh_token")
      assert.equal(form.get("refresh_token"), "old-refresh")
      return new Response(JSON.stringify({ access_token: fakeTokens.access_token, expires_in: 3600 }))
    },
  })
  const result = await auth.refresh({
    type: "oauth", methodID: METHOD_ID, refresh: "old-refresh",
    metadata: { modelCredentialID: "model", email: "test@example.com" },
  })
  assert.equal(result.refresh, "old-refresh")
  assert.equal(result.metadata.modelCredentialID, "model")
  assert.equal(result.metadata.email, "test@example.com")
  assert.equal(result.expires, 4600000)
})

test("authorization error text does not echo the provider query or token body", async () => {
  const auth = createAuth({
    ports: [0],
    fetch: async () => new Response("secret-body", { status: 401 }),
  })
  const attempt = await auth.authorize("model")
  const url = new URL(attempt.url)
  const callback = new URL(url.searchParams.get("redirect_uri"))
  callback.search = new URLSearchParams({ state: url.searchParams.get("state"), error: "<script>secret</script>" })
  const response = await fetch(callback)
  assert.equal(response.status, 400)
  assert.doesNotMatch(await response.text(), /script|secret/)
  await assert.rejects(attempt.callback, /未获批准/)
  auth.cancel()
})
