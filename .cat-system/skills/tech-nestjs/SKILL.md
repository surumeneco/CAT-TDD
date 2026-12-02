---
name: tech-nestjs
description: "Check adopted NestJS module, controller, dependency and HTTP runtime boundaries against the scoped implementation. Use only for documented NestJS components."
---

# NestJS runtime constraints

Check the adopted package versions and the component's actual dependency configuration. Verify the functionality through its actual adopted execution boundary and scoped tests; NestJS alone does not imply HTTP, Express, a health endpoint, a particular package manager, or PostgreSQL. For an explicitly selected compatible HTTP profile, verify the built module can initialize with the actual NestFactory, listen on disposable loopback and dispatch the bound route. Do not treat successful compilation, package presence or a health response alone as application conformance. `cat_node_service_technology.py` supplies the limited live module/route probe together with source-bound named service-test evidence. Never run it against a production database or endpoint. Authentication, transactions, PI and Process interactions require their own evidence.
