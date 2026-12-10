# Changelog

## [0.2.0](https://github.com/devghule/faultline/compare/v0.1.0...v0.2.0) (2026-12-10)


### Features

* AI investigation runs, hypotheses UI and record/replay evals (M3) ([#69](https://github.com/devghule/faultline/issues/69)) ([b4c2bdf](https://github.com/devghule/faultline/commit/b4c2bdf3492b4ac9b8972756ca74868f3832f3c6))
* **api:** Alertmanager webhook, deduplicated ingestion and grouping engine ([#54](https://github.com/devghule/faultline/issues/54)) ([be60239](https://github.com/devghule/faultline/commit/be60239c3a022008e7334b528f64956bb8b82957)), closes [#44](https://github.com/devghule/faultline/issues/44) [#45](https://github.com/devghule/faultline/issues/45)
* **api:** evidence, timeline, incident API, SSE and GitHub OAuth ([#55](https://github.com/devghule/faultline/issues/55)) ([9125f0a](https://github.com/devghule/faultline/commit/9125f0a56c1fa2afc71f8c994a3d372657936494))
* **api:** Faultline database schema, Alembic migrations and compose wiring ([#53](https://github.com/devghule/faultline/issues/53)) ([6b8963a](https://github.com/devghule/faultline/commit/6b8963a8752d2879c7e070c2a067925cf5899b55)), closes [#43](https://github.com/devghule/faultline/issues/43)
* Chaos Lab captures, rule baseline, eval gate and benchmark report ([#79](https://github.com/devghule/faultline/issues/79)) ([5493bf6](https://github.com/devghule/faultline/commit/5493bf6e3cfd3d1e47adba8067199c2af33ccdc4))
* **chaos:** add bad_deploy, cache_outage, queue_backlog, memory_leak and network_loss faults ([c8b8439](https://github.com/devghule/faultline/commit/c8b84399453b982a6f64889d6c84a104b84bf016)), closes [#72](https://github.com/devghule/faultline/issues/72)
* **chaos:** add five new faults for the Chaos Lab ([#78](https://github.com/devghule/faultline/issues/78)) ([c8b8439](https://github.com/devghule/faultline/commit/c8b84399453b982a6f64889d6c84a104b84bf016))
* **chaos:** fault-switch API with the core 5 faults in every target service ([#36](https://github.com/devghule/faultline/issues/36)) ([baedfad](https://github.com/devghule/faultline/commit/baedfadfe9bb8b13bdcfb3e46863b63fde65de9c)), closes [#26](https://github.com/devghule/faultline/issues/26)
* cloud platform on k3s with GitOps, canaries and Chaos Mesh (M5) ([#92](https://github.com/devghule/faultline/issues/92)) ([24701df](https://github.com/devghule/faultline/commit/24701dfa9b04a6cf305383740cea54cb1f846ef1))
* **investigator:** LLM layer and investigation graph ([#68](https://github.com/devghule/faultline/issues/68)) ([bc9080a](https://github.com/devghule/faultline/commit/bc9080aeca992a6d78ccbecf49f2efe05e7ea3af))
* **m6:** public demo, Break it, costs page, load tests, launch docs ([#101](https://github.com/devghule/faultline/issues/101)) ([2a6f486](https://github.com/devghule/faultline/commit/2a6f4868ede674b02cce31699c66470b1e6fe214))
* **obs:** deploy events as Grafana annotations ([#39](https://github.com/devghule/faultline/issues/39)) ([52ecd8f](https://github.com/devghule/faultline/commit/52ecd8f1a24e5088a75dd2650dd2cba0b697c42a)), closes [#29](https://github.com/devghule/faultline/issues/29)
* **obs:** observability stack with OTel Collector, Prometheus, Loki, Tempo and Grafana ([#31](https://github.com/devghule/faultline/issues/31)) ([ba7a7f7](https://github.com/devghule/faultline/commit/ba7a7f7e88c352823c982a2871ff9376751fc80f))
* **obs:** RED dashboards, SLO recording rules, burn-rate and symptom alerts ([#38](https://github.com/devghule/faultline/issues/38)) ([84c7850](https://github.com/devghule/faultline/commit/84c78502999f5e9ad2033f9780f5f889eb64afa2))
* **target:** always-on k6 load generator ([#37](https://github.com/devghule/faultline/issues/37)) ([feb9aa4](https://github.com/devghule/faultline/commit/feb9aa4f6b73ed5691067c00fc994762ff6d4cbd)), closes [#27](https://github.com/devghule/faultline/issues/27)
* **target:** order-service with transactional outbox and Python notification-worker ([#35](https://github.com/devghule/faultline/issues/35)) ([dcf6c49](https://github.com/devghule/faultline/commit/dcf6c492aaf031c4a278b1c5f0ba1d1ed1ef2c6a)), closes [#22](https://github.com/devghule/faultline/issues/22) [#25](https://github.com/devghule/faultline/issues/25)
* **target:** payment-service and payment-gateway-mock ([#34](https://github.com/devghule/faultline/issues/34)) ([821344f](https://github.com/devghule/faultline/commit/821344fe5154c6fede6a1722004ea4982e8becc9)), closes [#23](https://github.com/devghule/faultline/issues/23)
* **target:** shared service kit and inventory-service with Postgres and Redis cache ([#33](https://github.com/devghule/faultline/issues/33)) ([9ec2272](https://github.com/devghule/faultline/commit/9ec22720f36ae4eab93433cb18f2c21d26f06919))
* **web:** incident UI and Faultline end-to-end CI test ([#56](https://github.com/devghule/faultline/issues/56)) ([0a422b0](https://github.com/devghule/faultline/commit/0a422b0c5aa7a0e3f3cf648e69e5fc0a090fbe43))


### Bug Fixes

* **api:** strip whitespace from settings so a CRLF .env cannot break OAuth ([#58](https://github.com/devghule/faultline/issues/58)) ([2dc794d](https://github.com/devghule/faultline/commit/2dc794da432efc7e113788b510c0b3da2cf77b46))
* **chaos:** keep capture batches running and publishing after a stuck scenario ([#80](https://github.com/devghule/faultline/issues/80)) ([ffd177d](https://github.com/devghule/faultline/commit/ffd177d227a150bc15519d3ca634910399721dcf))
* **chaos:** reliable network_loss, stable quiet check, multi-fault incidents ([#83](https://github.com/devghule/faultline/issues/83)) ([ab7bcf7](https://github.com/devghule/faultline/commit/ab7bcf735e9f40118d3f253f35b63e14e4d0e7ba)), closes [#81](https://github.com/devghule/faultline/issues/81)
* **evals:** stay inside free-tier rate limits and add GitHub Models ([#111](https://github.com/devghule/faultline/issues/111)) ([4e313bc](https://github.com/devghule/faultline/commit/4e313bc13eea787aa3010a9b6bb61d5b2f9c4adb))
* **obs:** count timed-out upstream calls so UpstreamCallsFailing fires ([#40](https://github.com/devghule/faultline/issues/40)) ([cd2c3a0](https://github.com/devghule/faultline/commit/cd2c3a0dfee39c8843e02077a2450aa25a34ab37))

## 0.1.0 (2026-11-30)


### Features

* **api:** set up uv workspace with api and investigator packages ([#8](https://github.com/devghule/faultline/issues/8)) ([d01547a](https://github.com/devghule/faultline/commit/d01547a6855a52260fbd5c5873b1dadf3765947c)), closes [#2](https://github.com/devghule/faultline/issues/2)
* **ci:** pre-commit hooks with lefthook, secret scanning and commit-msg checks ([#12](https://github.com/devghule/faultline/issues/12)) ([15c0c78](https://github.com/devghule/faultline/commit/15c0c78610edc67a7e5132c1b87dae53c49c1ca5))
* **infra:** local stack with pgvector Postgres and containerised API ([#10](https://github.com/devghule/faultline/issues/10)) ([af154a8](https://github.com/devghule/faultline/commit/af154a8f66c0782ed7df1988867f328490a8c692)), closes [#4](https://github.com/devghule/faultline/issues/4)
* **web:** pnpm + Turborepo workspace and React UI skeleton ([#11](https://github.com/devghule/faultline/issues/11)) ([ee84c5d](https://github.com/devghule/faultline/commit/ee84c5d4d7e5489ac883f74f092dfa6d67e62e8f)), closes [#3](https://github.com/devghule/faultline/issues/3)


### Bug Fixes

* **ci:** let setup script allow Actions to open release PRs ([0a1a957](https://github.com/devghule/faultline/commit/0a1a9579a085e396b95980376b305429e85af788))
* **ci:** make GitHub setup script skip blocked calls and use REST for issues ([890eb6b](https://github.com/devghule/faultline/commit/890eb6b27ef735d0af3bbe66348446ea9649dee8))
