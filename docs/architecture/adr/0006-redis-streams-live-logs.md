# 0006: Live logs on Redis Streams, with an object-storage archive

**Status:** accepted

**Context.** A5 asks for build and runtime logs that stream to the dashboard while they are
being produced, from the real build and the real container, not a file replayed after the
fact. Several producers write (the worker for builds, releases and setups; the gateway for
runtime lines shipped by agents) and any API replica must be able to serve a viewer who
opens the page halfway through, or several viewers at once. Writing every line to Postgres
would make the busiest table in the system a log table; pub/sub alone loses everything sent
before a viewer connected.

**Decision.** Each log is a Redis Stream (`d1:logs:<kind>:<id>`, kinds `build`, `release`,
`runtime`, `setup`), appended with `XADD ... MAXLEN ~` in one pipeline per batch, every line
redacted before it is written, the key's TTL refreshed on each append (`LOG_STREAM_TTL_S`,
7 days). The WebSocket endpoint replays the stream from its first entry and follows it with
`XREAD BLOCK`, so a late viewer sees everything and then the live tail, from whichever API
replica it reached. A separate `:done` key ends build, release and setup streams cleanly.
When a build or a server setup finishes, its stream is archived gzipped to object storage
(`logs/<kind>/<id>.log.gz`) and the row keeps the key; history reads Redis first, then the
archive.

**Consequences.** Live logs cost Redis memory bounded by the per-stream caps
(`LOG_STREAM_MAX_LINES`, `RUNTIME_LOG_MAX_LINES`) and the TTL, not Postgres rows. Build and
setup logs outlive Redis; release and runtime logs do not in 0.1.0 (they are kept for the
stream TTL only, and a Redis restart without persistence loses them). Runtime logs are a
rolling window of recent lines, not a log store: shipping to an external log system
(CloudWatch, Loki) is Roadmap. A Redis outage drops lines written during it; the release and
build themselves are unaffected because their outcome lives in Postgres.
