# Handoff log

Newest entry first. Each entry is written when the owner says `handoff`. The template is below. Copy it, fill it in, and put it above the previous entry.

```
## YYYY-MM-DD, short title (commit abcdef1)

Done: what was finished, one line per item.
Verified: what was tested and how (for example, server suite 169 passing).
Not verified: what could not be checked here (for example, Android build, device tests).
Pending: what is still open, with the Roadmap item if there is one.
Next step: the first thing the next session should do.
Open question: anything the owner must decide, or "none".
```

---

## 2026-12-21, guard refactor, setup and handoff workflow (commit 22e1978)

Done: accounts, groups and sessions on the server; footage watermark on the server; in-app server update through the admin panel; continuous recording on the phone; picture rotation; one app title; three-step phone setup; setup guide updated.
Verified: server suite 169 passing; pure JVM Guard tests 27 passing; Guard sources compile with only missing Android classes reported.
Not verified: the Android app has never been compiled (no SDK in the sandbox); no device tests on the Poco yet; the admin update button has not been run on the Dell.
Pending: device tests from the Roadmap (rotation, sensitivity change with the new server, clip-free recording on the Poco, camera accepting three outputs); Phase 7 phone actions; the viewer refresh of the open view only; the viewer and admin redesign owner items; AI chat after Phase 6.
Next step: decide whether to add event-gated watermarking on the server (stamp only segments that overlap a confirmed motion event).
Open question: whether to add event-gated watermarking, and how the watermark should behave for footage without motion.
