---
name: tech-nestjs
description: "Check adopted NestJS module, controller, dependency and HTTP runtime boundaries against the scoped implementation. Use only for documented NestJS components."
---

# NestJS runtime constraints

Check the adopted package versions and the component's actual dependency configuration. Verify the functionality through its actual adopted execution boundary and scoped tests; NestJS alone does not imply HTTP, Express, a health endpoint, a particular package manager, or PostgreSQL. For an explicitly selected compatible HTTP profile, verify that the built module initializes with the actual NestFactory and listens on disposable loopback; reuse actual declared version evidence. A dedicated health route, migration, direct pg dependency, npm lock or other adopted technology is not a NestJS requirement. `cat_node_service_technology.py` supplies only the bounded opt-in startup probe and scoped named execution evidence. Non-HTTP/other unsupported configurations remain unverified, not forbidden. Never run it against a production database or endpoint. Authentication, transactions, PI and Process interactions require their own evidence.
