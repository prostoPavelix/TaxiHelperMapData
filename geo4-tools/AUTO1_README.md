# AUTO1 monthly adapter

Trusted main only for cycle/readiness/publish/status; pull requests run11small contracts +3publication gates without secrets or mutation. Build is read-only; only protected production signing step sees existing key. Separate status writer never touches stable. Source compiler/algorithms remain locked by SOURCE_LOCK.json. Full fallback and compact exact reconstruction are required.

Manual default `rehearse` validates existing signed r1 and a distinct-domain readiness signature, without PBF/components, build or release/stable mutation. `cycle` requires allow_build=true if inputs changed; scheduled cycles allow one natural build. `resume` requires exact current executable SHA, trusted current workflow/main build origin, exact source/compiler/config/manifest/components and current predecessor CAS; no rebuild. Verified bundles21days. No forced overwrite or fake releases.

Monthly schedule43 17 2 * * enabled after protected-main and unattended readiness/status PASS in run39864379272; old workflows341250408/392064586 disabled, Environment main-only, same key and no required reviewer. Useful geo4-status commits are an audit record, not guaranteed prevention of GitHub60day scheduled-workflow inactivity disable. Stale cloud status is informational; Android has no token or remote workflow control. Production changed-source/compact evidence remains due on the first natural cycle, not proven by rehearsal.

## Source transport and failed builds

Geofabrik metadata and dated PBF requests are restricted to the canonical HTTPS Ukraine directory. The client rejects redirects before following them. Temporary HTTP responses, DNS failures, socket failures and truncated downloads can be retried within the same job. Metadata waits 10, 30 and 60 seconds. A PBF transfer waits 30, 120 and 300 seconds and starts over with a fresh staging file. The verified size and MD5 are required before the PBF is promoted and its SHA-256 is sealed. Origin, encoding, checksum and snapshot validation failures stop the cycle.

Plan and acquisition failures record whether the retry budget was exhausted or review is required. Build artifacts include compiler phase receipts. Supplement failures report the unresolved OSM member edges before and after the phase, with bounded examples and the full count. The artifacts contain no raw map database. An incomplete graph still prevents Verify, Sidecar and publication.

The December incident used the 2026-12-02 Geofabrik file with replication time 2026-12-01T20:58:13Z. Extract, Master and Mobile completed. The old job reported only SUPPLEMENT_STILL_INCOMPLETE. The diagnostic run 47302991482 reproduces that input and checks whether each unresolved reference is absent from the country file or lost during selection. It uses a separate branch without the production publish job.
