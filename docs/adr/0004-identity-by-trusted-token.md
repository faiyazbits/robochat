# Identity by trusted token from the host app

Robochat is embedded inside Robogebra and must not run its own login. The host
app passes a **signed identity token** (a JWT) with each session; the backend
verifies the signature and trusts the `user_id` claim within it. That `user_id`
scopes conversations and history so users only ever see their own records. We
chose this over a standalone auth system (would duplicate Robogebra's login and
add friction) — the trade-off is that Robochat's security depends on the host
app's signing key, which is acceptable for an in-product embedded widget. JWT
verification lands in issue 02.
