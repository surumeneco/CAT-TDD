---
name: tech-node
description: "Check adopted Node.js runtime, package engine constraints, executable entrypoints and scoped service tests. Use only for a documented Node.js component."
---

# Node.js runtime constraints

Confirm the adopted Node runtime and package engine requirement from the current technical configuration. Run the actual supported runtime against the scoped implementation and test command; do not equate package installation or TypeScript compilation with runtime success. Verify the named execution report, source and toolchain identity. Use a disposable environment for service/DB tests. `cat_node_service_technology.py` can independently check the bounded `>=major[.minor[.patch]]` engine contract against an actual scoped named execution receipt. It does not require PostgreSQL, NestJS, npm, HTTP, or a disposable DB for a Node-only check. Unsupported engine expressions or unavailable execution evidence remain inconclusive; do not force a different project runner. This does not prove PI, capability closure, arbitrary Node behavior or provider authenticity.
