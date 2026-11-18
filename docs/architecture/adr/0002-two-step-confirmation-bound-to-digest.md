# 0002: Production releases need a two-step confirmation bound to a payload digest

**Status:** accepted

**Context.** The product's flagship guarantee (A3) is that nothing reaches a production
environment without a second, explicit, auditable human decision about exactly what will
run, with no override. The common implementations are weaker: a "deploy to production"
button behind a role check (one click, no review), an approval queue where a second person
clicks approve on an id (the id says nothing about what runs by the time it is approved),
or a protected branch on the git host (the platform still deploys whatever the branch
points at). DBPilot, a sibling project in this program, already solved the same shape for
database writes with a one-time token plus a digest (its `confirmations` package).

**Decision.** Production releases reuse that design (`confirmations/`), adapted to releases:

1. Every direct path to production refuses with 409 `confirmation_required`, and production
   environments cannot auto-deploy (a database CHECK).
2. `create` (admins) describes the release as data: image repository, tag and registry
   digest, commit, environment, target server, port and health path, every hostname, the
   release it replaces, and a configuration version (variable and secret names plus a hash
   over row ids and update times, never values). The digest is SHA-256 over its canonical
   JSON. A one-time token is returned once; only its hash is stored. Nothing runs.
3. `begin` must be called by the same person, still an admin, with the token and the digest,
   before expiry. The row is locked. The release is described again from current state and
   must yield the same digest. Then, in one transaction: `executing`, the `*.confirmed` audit
   entry, and the production deployment, bound to the confirmation.
4. The worker refuses a production deployment whose confirmation is not `executing` for
   exactly that deployment, environment and build.

The confirmer is the preparer, not a second approver: the guarantee is "a person reviewed
exactly this and committed to it in a separate step", which holds for a team of one.

**Consequences.** What a person confirms is what runs: a secret re-set, a domain added, the
environment moved, or another release going live between the two steps invalidates the
confirmation (`release_changed`), and the person prepares again and sees the new state.
There is no "deploy anyway" anywhere, including for instance administrators, which is the
intended cost: an urgent production fix still takes two calls. A four-eyes rule (a second
admin must confirm) is not in 0.1.0; it would be a policy on top of this primitive, not a
replacement for it. Production rollbacks go through the same flow (kind `rollback`).
