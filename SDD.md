# Enterprise Document Intelligence Platform
## Software Design Document (SDD)

> **Status:** v0.1 — Engineering Blueprint (pre-implementation)
> **Owner:** Core Engineering / Architecture
> **Last updated:** 2026-06-27
> **Audience:** Engineering, Product, Security, DevOps, Hiring

---

## Document Control

| Field | Value |
|---|---|
| Project codename | **DocIntel** (working name) |
| Document type | Software Design Document + Engineering Blueprint |
| Classification | Internal |
| Compliance targets | SOC 2 Type II, GDPR, HIPAA-ready, ISO 27001-aligned |
| Primary differentiator | Multi-source MCP ingestion + production-grade agentic RAG with verifiable citations |
| ⚠️ Explicitly out of scope (this doc) | Writing application code. All code is deferred until this document is reviewed. |

### How to read this document
This SDD follows 18 sequential steps. Sections marked **⚠️ Missing / Open Question** flag requirements where information is unavailable and a decision is required before implementation. Sections marked **⚖️ Trade-off** contain a comparison table and a justified recommendation.

---

## Table of Contents

1. [Product Brainstorming](#step-1--product-brainstorming)
2. [Feature Brainstorm](#step-2--feature-brainstorm)
3. [System Requirements](#step-3--system-requirements)
4. [Software Architecture](#step-4--software-architecture)
5. [Tech Stack Selection](#step-5--tech-stack-selection)
6. [Database Design](#step-6--database-design)
7. [RAG Architecture](#step-7--rag-architecture)
8. [OCR Pipeline](#step-8--ocr-pipeline)
9. [MCP Integration](#step-9--mcp-integration)
10. [AI Features](#step-10--ai-features)
11. [Security](#step-11--security)
12. [DevOps](#step-12--devops)
13. [Testing Strategy](#step-13--testing-strategy)
14. [API Design](#step-14--api-design)
15. [UI/UX](#step-15--uiux)
16. [Project Structure](#step-16--project-structure)
17. [Roadmap](#step-17--roadmap)
18. [Interview Value](#step-18--interview-value)
19. [Open Questions & Missing Information](#step-19--open-questions--missing-information)

---

## Step 1 — Product Brainstorming

### 1.1 Problem Statement

Enterprises generate and receive thousands of documents daily — contracts, invoices, policies, RFPs, research, meeting notes, emails, spreadsheets — stored across **dozens of disconnected silos** (Google Drive, SharePoint, Notion, Confluence, Slack, email, on-prem file shares). Knowledge workers spend an estimated **20–30% of their workweek searching for information** that already exists inside their organization. Traditional enterprise search (keyword-based) returns documents but cannot:

- **Answer questions** by synthesizing information across many documents.
- **Reason** over tables, charts, scanned PDFs, and images.
- **Provide verifiable citations** so answers are trustworthy.
- **Act** — draft, summarize, extract, classify, or trigger workflows.

Generative AI can solve this, but naively feeding documents to an LLM is impossible at enterprise scale (context limits, cost, staleness, no permissions). The platform must combine **document intelligence (OCR + parsing)**, **retrieval-augmented generation (RAG)**, **enterprise security (RBAC/ABAC + tenant isolation)**, and **broad connectivity (MCP)** into one trustworthy system.

### 1.2 Target Users

| Segment | Size | Description |
|---|---|---|
| Mid-market & Enterprise (primary) | 500–50,000 employees | Knowledge-heavy orgs: legal, finance, consulting, healthcare, engineering, research. |
| Regulated industries | varies | Healthcare (HIPAA), finance (SOX), legal (privilege), government. |
| SMB / teams (secondary, growth) | 10–500 | Smaller teams that want "ChatGPT for our docs" without IT overhead. |
| Individual professionals (PLG funnel) | 1–50 | Freelancers, researchers, analysts using the free tier to evaluate. |

### 1.3 User Personas

1. **"Priya" — Knowledge Worker / Business Analyst.** Needs answers fast, hates context-switching between 6 tools. Wants cited answers, not link lists.
2. **"Marcus" — In-house Counsel.** Reviews contracts, needs precise clause extraction, redlining, and bulletproof confidentiality. Cannot tolerate hallucinated clauses.
3. **"Dr. Okafor" — Clinical Researcher.** Ingests medical literature + internal studies; needs cross-document synthesis and PII redaction.
4. **"Sofia" — IT / Platform Admin.** Owns SSO, permissions, audit, cost controls, data residency. Fear: data leakage between departments.
5. **"Raj" — Engineering Lead.** Wants an API + MCP to embed intelligence into internal apps and build custom agents.
6. **"Elena" — CISO / Compliance Officer.** Demands encryption, audit trails, DLP, tenant isolation, and SOC 2 evidence.

### 1.4 Business Goals

- **G1:** Reach product-market fit with 50 paying enterprise logos within 18 months.
- **G2:** Demonstrate **measurable ROI** — reduce document search time by ≥70% (instrumented metric).
- **G3:** Achieve **SOC 2 Type II** within 12 months and HIPAA-ready infrastructure.
- **G4:** Maintain **≥99.9% uptime** SLA and **P95 query latency < 2.5s** (including LLM generation).
- **G5:** Land-and-expand: PLG entry (free/single-user) → team → enterprise.
- **G6:** Gross margin ≥ 70% — meaning LLM/vector/OCR costs must be aggressively cached, tiered, and batched.

### 1.5 Value Proposition

> *"Every document in your enterprise, finally answerable — with citations you can trust, permissions you control, and sources you already use."*

- **Trust:** Every answer links to the exact source span (page, bounding box, table cell).
- **Breadth:** 20+ document types; 20+ data sources via MCP — no manual migration.
- **Security:** Per-document RBAC/ABAC, tenant isolation, PII detection, full audit.
- **Control:** Bring-your-own-model (BYOM), on-prem/self-host options, data residency.

### 1.6 Competitor Analysis

| Product | Strength | Weakness | Our Edge |
|---|---|---|---|
| **Glean** | Deep enterprise connectors, fast search | Weaker generative reasoning; limited document OCR | Superior agentic RAG + OCR over complex docs |
| **Microsoft Copilot for M365** | Bundled w/ Office, deep M365 embed | Locked to MS ecosystem; citations weak; expensive | Source-agnostic (MCP), transparent citations, lower TCO |
| **Google NotebookLM (Enterprise)** | Excellent synthesis & audio; Gemini | Limited connectors; fewer enterprise controls | Enterprise RBAC, MCP ecosystem, self-host option |
| **ChatPDF** | Simple, cheap, viral | Single-doc only; not enterprise; no governance | Multi-doc, cross-doc reasoning, enterprise grade |
| **AWS Q / Bedrock KB** | Cloud-native, scalable | AWS-locked; DIY UX; weak out-of-box RAG tuning | Opinionated UX + advanced RAG (rerank, eval) |
| **Coveo / Elastic Enterprise Search** | Mature search/relevance | Pre-gen-AI; bolt-on AI; expensive licensing | Native agentic RAG, modern stack, transparent |

### 1.7 Pain Points (the real reasons people switch)

- "Search returns a list; I wanted an answer."
- "The AI quoted a clause that didn't exist." (hallucination risk)
- "I can't give the AI access because it ignores permissions."
- "Half our knowledge is in scanned PDFs/images the AI can't read."
- "Our data is everywhere — moving it into one tool is a 2-year migration."
- "LLM costs spiked and I can't attribute or cap them."

### 1.8 Possible Monetization

| Model | Detail | When |
|---|---|---|
| **Tiered SaaS subscription** | Free / Pro / Team / Enterprise — by seats + documents + queries | Primary |
| **Usage-based add-ons** | Per million tokens (LLM), per page (OCR), per GB (storage/vectors) | Overage & power users |
| **Enterprise license (self-host)** | Annual license + support; air-gapped option | Regulated/Gov |
| **BYOM pass-through** | Customer connects own OpenAI/Anthropic/Bedrock keys → platform fee only | Cost-sensitive enterprises |
| **Marketplace (future)** | Take rate on third-party MCP servers / agents / templates | Phase 5 |
| **Professional services** | Implementation, custom connectors, custom evals | Enterprise deals |

### 1.9 Enterprise Use Cases

- **Legal:** Contract review (clauses, obligations, risks), e-discovery triage, policy Q&A.
- **Finance:** Invoice/PO matching, earnings-call synthesis, FP&A narrative generation.
- **HR:** Policy bot, onboarding assistant, compliance training Q&A.
- **R&D / Engineering:** Spec search, incident postmortem synthesis, RFC summarization.
- **Customer Support:** Crawl KB + tickets → answer agent; deflection + agent assist.
- **Sales:** RFP response drafting from win/loss library.

### 1.10 B2B Use Cases

- **OEM / white-label:** Embedded document Q&A inside a vertical SaaS (e.g., legal tech, health tech).
- **Marketplace apps:** Pre-built agents for "Contract analyzer", "Invoice extractor" sold to tenants.
- **Managed connectors:** Resell MCP connector packs per data source.

### 1.11 Legal Considerations

- **Customer data ownership:** Customer retains 100% ownership; platform is a processor (DPA required).
- **Training on customer data:** **Default OFF.** Never train shared/base models on customer content without explicit, auditable opt-in. ⚠️ Must be configurable per-tenant.
- **Model provider DPAs:** Sub-processor agreements with OpenAI/Anthropic/Google (must support zero-retention / no-training modes).
- **Copyright/IP:** Extracted text & generated answers must not reproduce large verbatim copyrighted passages; generation has length/temperature guardrails.
- **Liability / ToS:** Disclaimers on AI outputs; SLAs; indemnification tiers.

### 1.12 Compliance

- **SOC 2 Type II** (security, availability, confidentiality) — primary.
- **GDPR** (EU data subjects; right to erasure = cascade delete incl. vectors/index; DPA; SCCs).
- **HIPAA** (PHI handling, BAA with sub-processors, encryption at rest/in transit) — for healthcare tier.
- **ISO 27001** (ISMS) — align controls.
- **CCPA/CPRA, PIPL, DPDP (India), LGPD** — regional privacy.
- **FINRA / SOX / MiFID** (financial record retention & audit).
- **FedRAMP / StateRAMP** (future, government tier).

### 1.13 Data Privacy

- **Encryption:** TLS 1.2+ in transit; AES-256 at rest (KMS-managed; per-tenant keys option).
- **Data residency:** Region pinning (US/EU/IN/AU) for storage, vectors, and processing.
- **PII/PHI detection & redaction** at ingestion (configurable: redact, mask, tag-only).
- **Retention & deletion:** Configurable TTLs; verified cascade delete across Postgres, object storage, vector DB, caches, backups.
- **Telemetry separation:** Product analytics stripped of document content; only metadata.
- **No third-party tracking** on document content.

### 1.14 Future Expansion

- **Audio/video ingestion** (meetings, calls, webinars) with diarized transcripts.
- **Real-time co-editing** with AI copilot inside the document viewer.
- **Autonomous agents** that monitor sources and proactively notify/act.
- **Vertical packs:** Legal, Healthcare, Finance, Education.
- **On-device / edge model** for air-gapped and ultra-low-latency.
- **Marketplace** for third-party connectors, agents, eval harnesses, prompt packs.

---

## Step 2 — Feature Brainstorm

Features are grouped, then each is tagged with MoSCoW priority: **M**ust / **S**hould / **C**ould (Nice) / **F**uture. Tags appear in the right column. The phase column maps to [Step 17 Roadmap](#step-17--roadmap).

### 2.1 Core Features

| # | Feature | Phase | Priority |
|---|---|---|---|
| C1 | User & organization signup/onboarding | 1 | M |
| C2 | Document upload (drag-drop, multi-file, ZIP) | 1 | M |
| C3 | Supported types: PDF, DOCX, PPTX, XLSX, CSV, MD, TXT, images, EML/MSG, ZIP | 1 | M |
| C4 | OCR + structured parsing pipeline | 1 | M |
| C5 | Chunking, embedding, vector index | 1 | M |
| C6 | Document Q&A chat with streaming + citations | 1 | M |
| C7 | Hybrid search (BM25 + dense) UI | 1 | M |
| C8 | Document library with metadata, filters, tags | 1 | M |
| C9 | RBAC: org, workspace, document-level permissions | 1 | M |
| C10 | SSO (SAML, OIDC) + Google/Microsoft login | 2 | S |
| C11 | Folder/collection organization | 1 | M |
| C12 | Answer feedback (👍/👎, correction) | 1 | M |

### 2.2 Advanced Features

| # | Feature | Phase | Priority |
|---|---|---|---|
| A1 | Cross-document reasoning / multi-doc synthesis | 1 | M |
| A2 | Reranking + context compression | 2 | S |
| A3 | Citation deep-link to source span (page/box/cell) | 2 | S |
| A4 | Conversation memory & multi-turn | 1 | M |
| A5 | Table & figure extraction with grounding | 2 | S |
| A6 | Document versioning & delta re-index | 2 | S |
| A7 | Custom metadata schemas per workspace | 3 | C |
| A8 | Batch ingest API + resumable uploads | 2 | S |
| A9 | Saved questions / "Ask templates" | 3 | C |
| A10 | Document comparison / diff Q&A | 3 | C |

### 2.3 Enterprise Features

| # | Feature | Phase | Priority |
|---|---|---|---|
| E1 | Multi-tenancy with strict isolation | 1 | M |
| E2 | SSO/SAML/OIDC, SCIM provisioning | 2 | M |
| E3 | SCIM user lifecycle (joiner/mover/leaver) | 3 | S |
| E4 | ABAC (attribute-based) policy engine | 3 | S |
| E5 | Audit logs (immutable, exportable) | 2 | M |
| E6 | Data residency / region pinning | 3 | S |
| E7 | BYO encryption keys (BYOK / HYOK) | 4 | C |
| E8 | Self-host / air-gapped deployment | 4 | C |
| E9 | DLP integration & egress policies | 3 | S |
| E10 | Admin cost dashboards & budgets | 3 | S |

### 2.4 AI Features

| # | Feature | Phase | Priority |
|---|---|---|---|
| AI1 | Enterprise assistant (general Q&A) | 1 | M |
| AI2 | Summarization (doc, section, meeting) | 1 | S |
| AI3 | Structured extraction (JSON schema) | 2 | S |
| AI4 | Classification & tagging (auto) | 2 | S |
| AI5 | Contract analysis (clauses/risks/obligations) | 3 | C |
| AI6 | Invoice/receipt understanding | 3 | C |
| AI7 | Email & report drafting from KB | 3 | C |
| AI8 | Multi-agent orchestration (planner/worker) | 4 | F |
| AI9 | Hallucination detection + confidence scoring | 2 | M |
| AI10 | Agentic workflows (tool-calling, autonomous) | 4 | F |

### 2.5 Security Features

| # | Feature | Phase | Priority |
|---|---|---|---|
| S1 | RBAC roles & permissions | 1 | M |
| S2 | ABAC policy engine | 3 | S |
| S3 | Prompt-injection guardrails | 2 | M |
| S4 | PII/PHI detection & redaction | 2 | S |
| S5 | Content moderation / egress filtering | 2 | S |
| S6 | Rate limiting & abuse protection | 1 | M |
| S7 | Secret scanning of ingested docs | 3 | C |
| S8 | Per-tenant key isolation | 3 | S |
| S9 | Watermarking (display/download) | 4 | C |
| S10 | Session & device management | 3 | S |

### 2.6 Admin Features

| # | Feature | Phase | Priority |
|---|---|---|---|
| AD1 | Org/workspace/user management | 1 | M |
| AD2 | Role & policy editor | 2 | S |
| AD3 | Connector (MCP) management UI | 2 | S |
| AD4 | Usage & cost analytics | 3 | S |
| AD5 | Retention policy editor | 3 | S |
| AD6 | Feature flags & model config | 3 | S |
| AD7 | Impersonation (audited) for support | 3 | C |

### 2.7 Developer Features

| # | Feature | Phase | Priority |
|---|---|---|---|
| D1 | REST API + OpenAPI spec | 2 | M |
| D2 | Webhooks (ingest done, extraction events) | 3 | S |
| D3 | SDKs (Python, TypeScript) | 3 | C |
| D4 | Streaming API (SSE/WebSocket) | 2 | M |
| D5 | Custom MCP server SDK | 3 | S |
| D6 | Prompt/agent playground | 4 | F |
| D7 | Sandboxed eval harness API | 4 | F |

### 2.8 Analytics

| # | Feature | Phase | Priority |
|---|---|---|---|
| AN1 | Query analytics (latency, sources, feedback) | 2 | S |
| AN2 | Ingestion analytics (throughput, failure) | 2 | S |
| AN3 | Cost analytics per model/source | 3 | S |
| AN4 | Adoption analytics (DAU/MAU, retention) | 3 | S |
| AN5 | RAG quality metrics (retrieval recall, faithfulness) | 3 | S |

### 2.9 Collaboration

| # | Feature | Phase | Priority |
|---|---|---|---|
| CO1 | Shared workspaces & collections | 1 | M |
| CO2 | Shared conversations/threads | 2 | S |
| CO3 | Comments & @mention on documents | 3 | C |
| CO4 | Role-based sharing links | 2 | S |
| CO5 | Real-time presence (optional) | 4 | F |

### 2.10 Automation

| # | Feature | Phase | Priority |
|---|---|---|---|
| AU1 | Scheduled source sync (MCP crawls) | 2 | S |
| AU2 | Event-driven workflows (webhook → action) | 4 | F |
| AU3 | Auto-classification on ingest | 2 | S |
| AU4 | Auto-tagging & summarization on ingest | 3 | C |
| AU5 | Trigger pipelines (e.g., new contract → risk analysis) | 4 | F |

### 2.11 Knowledge Management

| # | Feature | Phase | Priority |
|---|---|---|---|
| KM1 | Knowledge graph (entity-centric) | 4 | F |
| KM2 | Concept clustering & taxonomy | 4 | F |
| KM3 | Stale-content detection | 4 | C |
| KM4 | Curated "trusted answers" / golden set | 3 | S |
| KM5 | Versioned knowledge snapshots | 4 | C |

### 2.12 Search

| # | Feature | Phase | Priority |
|---|---|---|---|
| SE1 | Hybrid (BM25 + dense) search | 1 | M |
| SE2 | Faceted filtering (type, date, source, tag) | 2 | S |
| SE3 | Semantic similarity search | 1 | M |
| SE4 | Search within results / refine | 2 | S |
| SE5 | Saved searches & alerts | 3 | C |
| SE6 | Multi-modal search (image → text) | 4 | F |

### 2.13 Audit

| # | Feature | Phase | Priority |
|---|---|---|---|
| AUx1 | Immutable audit log | 2 | M |
| AUx2 | Audit log search & export | 2 | S |
| AUx3 | SIEM integration (Splunk, Datadog) | 3 | S |
| AUx4 | Data access lineage | 3 | C |

### 2.14 Monitoring

| # | Feature | Phase | Priority |
|---|---|---|---|
| MO1 | Health/status page (internal + public) | 2 | S |
| MO2 | Metrics dashboards (Prometheus/Grafana) | 2 | S |
| MO3 | Distributed tracing (OpenTelemetry) | 2 | S |
| MO4 | Alerting (PagerDuty/Opsgenie) | 2 | S |
| MO5 | LLM observability (tokens, latency, cost) | 2 | S |

### 2.15 Accessibility

| # | Feature | Phase | Priority |
|---|---|---|---|
| AC1 | WCAG 2.2 AA compliance | 2 | M |
| AC2 | Keyboard navigation & screen reader | 2 | M |
| AC3 | High-contrast theme | 2 | S |
| AC4 | Adjustable text size | 2 | S |

### 2.16 Offline & Mobile Features

| # | Feature | Phase | Priority |
|---|---|---|---|
| MB1 | Responsive web (mobile) | 2 | S |
| MB2 | Offline cache of recent conversations/docs | 4 | C |
| MB3 | Native mobile app (iOS/Android) | 5 | F |
| MB4 | Push notifications | 3 | C |

### 2.17 Future Features

| # | Feature | Phase | Priority |
|---|---|---|---|
| F1 | Audio/video ingestion (meetings) | 4 | F |
| F2 | On-device edge model | 5 | F |
| F3 | Marketplace (connectors/agents) | 5 | F |
| F4 | Real-time doc co-editing + copilot | 5 | F |
| F5 | Knowledge graph reasoning | 5 | F |

### 2.18 Priority Summary (MoSCoW roll-up)

- **Must Have (MVP/Phase 1):** C1–C9, C11, C12, A1, A4, AI1, AI9, S1, S6, E1, E5, CO1, SE1, SE3, AD1, D4 — the minimum to deliver *trustworthy cited Q&A over uploaded documents*.
- **Should Have (Phase 2–3):** SSO/SCIM, reranking, versioning, batch API, PII guardrails, analytics, mobile, ABAC.
- **Could Have (Phase 3):** verticals (contract/invoice), collaboration depth, saved searches.
- **Future (Phase 4–5):** agents, marketplace, multi-modal, knowledge graph, native apps.

---

## Step 3 — System Requirements

### 3.1 Functional Requirements

**Authentication & Identity**
- FR-AUTH-1: Email/password, magic link, Google, Microsoft, SAML SSO, OIDC, MFA.
- FR-AUTH-2: SCIM 2.0 user provisioning/deprovisioning.
- FR-AUTH-3: Session management with configurable timeout; refresh-token rotation.

**Multi-tenancy & Organizations**
- FR-TEN-1: Hierarchical model: Organization → (Workspaces/Folders) → Documents.
- FR-TEN-2: Strict logical tenant isolation; per-tenant encryption keys option.
- FR-TEN-3: Multiple roles: Owner, Admin, Editor, Viewer, API-only, Guest.

**Document Lifecycle**
- FR-DOC-1: Upload up to 250 MB/file (100 MB default); ZIP auto-extract (max 1 GB/10k files).
- FR-DOC-2: Parse/OCR supported types: PDF, DOCX, PPTX, XLSX, CSV, MD, TXT, PNG/JPG/TIFF/WEBP, EML/MSG, ZIP.
- FR-DOC-3: Status pipeline: `queued → parsing → ocr → chunking → embedding → indexing → ready | failed` (with retry).
- FR-DOC-4: Versioning: new version re-indexes incrementally; old versions retained per policy.
- FR-DOC-5: Delete = soft-delete then verified hard-delete across DB, object store, vectors, caches, backups (GDPR erasure).

**Retrieval & Generation**
- FR-RAG-1: Hybrid search (BM25 + dense) with optional reranker.
- FR-RAG-2: Streaming responses (token-by-token) over SSE/WebSocket.
- FR-RAG-3: Every answer includes citations to source spans (page + bounding box / cell / line).
- FR-RAG-4: Multi-turn conversation memory with configurable window.
- FR-RAG-5: Confidence score + (optional) self-verification flag.

**Connectivity (MCP)**
- FR-MCP-1: Connect external sources; scheduled & incremental sync.
- FR-MCP-2: Per-connection auth (OAuth, API key, service account), stored encrypted.

**AI Capabilities**
- FR-AI-1: Summarize, extract (JSON), classify, draft, compare.
- FR-AI-2: Guardrails: prompt-injection detection, PII redaction, content filter.

**Admin & Governance**
- FR-ADMIN-1: Audit log of every read/write/admin action (immutable).
- FR-ADMIN-2: Usage & cost dashboards; per-tenant budgets/alerts.
- FR-ADMIN-3: Retention policies; data export & delete.

**Developer/API**
- FR-API-1: REST API + OpenAPI; streaming endpoints; webhooks.

### 3.2 Non-Functional Requirements

| Category | Requirement | Target |
|---|---|---|
| **Performance** | Hybrid search latency (retrieval only) | P50 < 400 ms, P95 < 800 ms |
| | End-to-end answer latency (with streaming first token) | P50 < 1.5 s, P95 < 2.5 s (first token) |
| | Document parsing throughput | ≥ 20 pages/s per worker (horizontally scalable) |
| | Embedding/indexing | 1 GB text in < 10 min at base capacity |
| **Availability** | Uptime SLA | 99.9% (99.95% Enterprise) |
| | RTO / RPO | RTO < 1 h, RPO < 15 min (Enterprise RPO < 5 min) |
| **Scalability** | Documents per tenant | up to 10M |
| | Concurrent users per tenant | up to 10k |
| | Ingestion burst | 50k documents/day/tenant |
| **Security** | Encryption | TLS 1.2+, AES-256 at rest, KMS |
| | Compliance | SOC 2, GDPR, HIPAA-ready, ISO 27001-aligned |
| **Maintainability** | Deployment | Zero-downtime via blue/green + canary |
| | Test coverage | ≥ 80% unit on core services |
| **Localization** | UI languages | EN (MVP), then EU/IN/APAC locales |
| **Accessibility** | Standard | WCAG 2.2 AA |
| **Reliability** | Failure handling | Idempotent ingestion; DLQ for poison messages |

### 3.3 Performance, Latency, Scalability, Maintainability
Covered above. Key scaling levers: stateless API tier behind LB; horizontally-scaled OCR/embedding workers; read replicas for search; sharded vector DB; semantic & exact caching to cut LLM cost and latency.

### 3.4 Security (summary)
Deep treatment in [Step 11](#step-11--security). Highlights: RBAC+ABAC, tenant isolation, prompt-injection guard, PII detection, full audit, secrets via vault, least-privilege IAM.

### 3.5 Reliability
- Idempotent job IDs; at-least-once delivery with dedup.
- Circuit breakers around external model APIs (LLM, embedding, OCR).
- Bulkheads: separate worker pools for OCR vs embedding vs LLM so one slow stage doesn't starve others.
- DLQ + alerting on poison messages; auto-retry with exponential backoff.

---

## Step 4 — Software Architecture

### 4.1 Architectural Style Decision — ⚖️ Modular Monolith → Evolutionary Microservices

| Criterion | Modular Monolith | Microservices | Serverless |
|---|---|---|---|
| Speed of MVP delivery | ⭐⭐⭐⭐⭐ | ⭐⭐ | ⭐⭐⭐ |
| Operational complexity | ⭐⭐⭐⭐⭐ (low) | ⭐⭐ (high) | ⭐⭐⭐ |
| Independent scaling of OCR/LLM | ⭐⭐ | ⭐⭐⭐⭐⭐ | ⭐⭐⭐⭐ |
| Fault isolation | ⭐⭐⭐ | ⭐⭐⭐⭐⭐ | ⭐⭐⭐⭐ |
| Team scalability | ⭐⭐⭐ | ⭐⭐⭐⭐⭐ | ⭐⭐⭐ |
| Cost efficiency (early) | ⭐⭐⭐⭐⭐ | ⭐⭐ | ⭐⭐⭐ |
| Interview value | ⭐⭐⭐⭐ | ⭐⭐⭐⭐⭐ | ⭐⭐⭐⭐ |

**Recommendation: Hybrid — a *Modular Monolith* core with a few *extracted worker microservices*.**
- The API/identity/chat/search services start as **well-bounded modules** inside one deployable (fast iteration, single DB, transactional consistency).
- The **document-processing pipeline** (OCR, parsing, embedding) and **LLM gateway** are **separately scalable worker services** from day one — because they have fundamentally different scaling, runtime, and resource profiles (CPU/GPU-heavy, long-running).
- As load grows, modules are split into services along already-clean seams (DDD bounded contexts). This is the "modular monolith done right" — a strong interview narrative.

### 4.2 High-Level Architecture (Mermaid)

```mermaid
flowchart LR
    subgraph Clients
        WEB[Web App<br/>Next.js]
        MOBILE[Mobile / PWA]
        API_CLIENT[Customer API Clients]
    end

    LB[CDN + WAF + Load Balancer]

    subgraph API Tier
        GW[API Gateway<br/>AuthN/Z, Rate Limit, Routing]
        CORE[Core Monolith<br/>Identity, Orgs, Chat, Search, MCP Client]
    end

    subgraph Async Pipeline
        Q[((Queue<br/>Kafka/RabbitMQ/SQS)]
        INGEST[Ingestion Workers]
        OCR[OCR + Parsing Workers]
        EMB[Embedding Workers]
        INDEX[Index Workers]
    end

    subgraph AI
        LLMG[LLM Gateway<br/>Routing, Caching, Guardrails]
        RERANK[Reranker]
    end

    subgraph Data
        PG[(PostgreSQL<br/>multi-tenant)]
        VDB[(Vector DB<br/>pgvector/Qdrant)]
        OBJ[(Object Storage<br/>S3)]
        SEARCH[(Search Engine<br/>OpenSearch/Elastic)]
        REDIS[(Redis<br/>Cache + Sessions)]
    end

    subgraph MCP
        MCPS[MCP Server Manager]
        CONN[Connectors: Drive, Notion, Jira...]
    end

    subgraph Observability
        OBS[OpenTelemetry → Prometheus/Grafana/Loki]
        SENTRY[Sentry]
    end

    WEB --> LB
    MOBILE --> LB
    API_CLIENT --> LB
    LB --> GW
    GW --> CORE
    CORE --> PG
    CORE --> REDIS
    CORE --> SEARCH
    CORE --> VDB
    CORE --> LLMG
    CORE --> Q
    CORE --> MCPS
    MCPS --> CONN
    Q --> INGEST --> OCR --> EMB --> INDEX
    OCR --> OBJ
    INDEX --> VDB
    INDEX --> SEARCH
    LLMG --> RERANK
    CORE -.telemetry.-> OBS
    LLMG -.telemetry.-> OBS
    INGEST -.telemetry.-> OBS
```

### 4.3 Component Responsibilities

| Component | Responsibility | Tech (detail in Step 5) |
|---|---|---|
| **Web App** | UI: chat, library, admin, MCP manager | Next.js (App Router), React, TypeScript, Tailwind |
| **API Gateway** | TLS termination, auth, rate limit, routing, quota | Kong / Envoy / cloud-native (ALB+Lambda-auth) |
| **Core Monolith** | Identity, orgs, RBAC/ABAC, chat orchestration, MCP client, search API | Python (FastAPI) or Node (NestJS) |
| **Queue** | Decouple ingestion from API; backpressure | Kafka (event backbone) / RabbitMQ (task) / SQS |
| **Ingestion/OCR/Embedding/Index Workers** | CPU/GPU-heavy document processing | Python workers; scale on K8s HPA/KEDA |
| **LLM Gateway** | Model routing, fallback, caching, token metering, guardrails | Custom service + LiteLLM/Portkey |
| **PostgreSQL** | Source of truth: tenants, users, docs, permissions, audit | Postgres 16 + Row-Level Security |
| **Vector DB** | Dense embeddings + metadata filtering | pgvector (start) → Qdrant/Milvus (scale) |
| **Search Engine** | BM25/hybrid + facets | OpenSearch (preferred) / Elasticsearch |
| **Object Storage** | Raw files, rendered previews, thumbnails | S3 / GCS / Azure Blob |
| **Redis** | Semantic+exact cache, sessions, rate-limit counters, pub/sub | Redis 7 + Redis Sentinel/Cluster |
| **MCP Server Manager** | Connection lifecycle, tool discovery, sandboxing | Custom + MCP SDK |
| **Observability** | Metrics, logs, traces, errors | OpenTelemetry → Prometheus/Grafana/Loki + Sentry |

### 4.4 Key Architectural Decisions

1. **Event-driven ingestion:** Upload → API writes DB row + enqueues job → workers process asynchronously → status updated via DB + (optional) WebSocket push. Keeps API fast and ingestion resilient.
2. **Retrieval via vector DB + search engine:** Dense vectors in pgvector/Qdrant; BM25 in OpenSearch; results fused (RRF) in core. Rationale: each store does what it's best at.
3. **LLM Gateway as the single choke point:** All model calls route through it → enables caching, cost attribution, fallback, guardrails, and provider swap.
4. **Multi-tenancy = shared DB + RLS + tenant_id everywhere.** Cheaper than DB-per-tenant; isolates via Postgres Row-Level Security. Tenant-specific keys + optional dedicated schemas for large tenants.
5. **CQRS-lite for search:** Writes go to Postgres (source of truth) + projected to OpenSearch/vector DB (read-optimized). Eventual consistency (< seconds).

### 4.5 Service Communication & Data Flow

- **Sync:** Client ↔ API Gateway ↔ Core (REST/gRPC). Core ↔ LLM Gateway (gRPC/streaming).
- **Async:** Core → Queue → Workers (Kafka/SQS). Workers emit status events.
- **Real-time:** Core → Client via SSE (chat streaming) / WebSocket (notifications).
- **Internal service-to-service:** gRPC for hot paths (core↔LLM gateway), REST/async elsewhere.

### 4.6 Microservices vs Modular Monolith (final position)
Start monolith for stateless business logic; extract (a) **document pipeline workers**, (b) **LLM gateway**, (c) **MCP manager** as services from day one. Migrate further only when a module hits an independent scale/fault boundary. Document the seams with DDD bounded contexts so future extraction is mechanical.

---

## Step 5 — Tech Stack Selection

Each major decision shows options compared on **Adv / Disadv / Cost / Complexity / Scalability / Interview Value**, then a recommendation.

### 5.1 Frontend

| Option | Adv | Disadv | Cost | Complexity | Scale | Interview |
|---|---|---|---|---|---|---|
| **Next.js (App Router) + TS + Tailwind + shadcn/ui** | SSR/ISR, streaming, RSC, huge ecosystem, SEO for landing | Vendor coupling to Vercel (mitigated: self-host) | Low | Med | High | High |
| Remix | Excellent data loading, web-standards | Smaller ecosystem | Low | Med | High | Med |
| SPA (Vite + React) | Simple | No SSR/streaming ecosystem baked-in | Low | Low | Med | Low |

**→ Next.js (App Router)** with React Server Components for the library/viewer, streaming for chat, TanStack Query for client cache, Zustand for UI state.

### 5.2 Backend

| Option | Adv | Disadv | Cost | Complexity | Scale | Interview |
|---|---|---|---|---|---|---|
| **Python + FastAPI** | First-class AI libs (LangChain/LlamaIndex, embeddings, OCR), async, OpenAPI auto | GIL for CPU; need workers for heavy tasks | Low | Med | High | High |
| Node.js + NestJS | One language FE/BE; great streaming | Weaker AI/OCR ecosystem | Low | Med | High | Med |
| Go | Best perf/concurrency | Sparse AI libs; more glue code | Low | Med-High | Very High | High |
| Java/Kotlin (Spring) | Enterprise-grade, mature | Heavier; slower iteration | Med | High | Very High | Med |

**→ Python (FastAPI)** for core + AI services (AI ecosystem dominance is decisive). Consider a thin **Go** sidecar for high-throughput ingestion later. ⚠️ *Open: confirm team Python fluency; if absent, NestJS is the pragmatic fallback.*

### 5.3 Database (relational)

| Option | Adv | Disadv | Cost | Complexity | Scale | Interview |
|---|---|---|---|---|---|---|
| **PostgreSQL** | RLS for multi-tenancy, JSONB, pgvector, mature | Single-region primary (mitigate via replicas/logical sharding) | Low | Med | High | High |
| MySQL | Ubiquitous | Weaker RLS/JSON/vector | Low | Med | High | Med |
| CockroachDB | Global multi-active | Cost, complexity, fewer managed features | High | High | Very High | High |

**→ PostgreSQL 16** with Row-Level Security for tenant isolation, JSONB for flexible metadata, partitioning for audit logs.

### 5.4 ORM

| Option | Adv | Disadv |
|---|---|---|
| **SQLAlchemy 2.0** | Powerful, async, mature, Alembic migrations | Verbose |
| Prisma | DX, type-safe | Python support is alpha |
| Tortoise ORM | Async-simple | Less mature |

**→ SQLAlchemy 2.0 (async) + Alembic.** Pydantic v2 for validation (FastAPI-native).

### 5.5 Queue / Eventing

| Option | Adv | Disadv | Cost | Complexity | Scale | Interview |
|---|---|---|---|---|---|---|
| **Kafka** | Replay, event backbone, high throughput | Ops weight | Med | High | Very High | High |
| RabbitMQ | Easy, task-oriented | Less replay | Low | Med | High | Med |
| AWS SQS+SNS/EventBridge | Managed, zero ops | Cloud lock-in | Pay/use | Low | High | Med |
| Redis Streams | Simple, co-located with cache | Durability/ops caveats | Low | Low | Med | Med |

**→ Kafka** as the event backbone (replayability + future event-sourcing), with a thin abstraction so SQS can be used in managed deployments. For MVP, **RabbitMQ or SQS** may suffice to cut ops; Kafka introduced at Phase 2 scale. ⚠️ *Open: managed Kafka (Confluent/MSK) vs self-hosted — affects cost.*

### 5.6 Cache (Redis)

**→ Redis 7** for: semantic + exact response cache, session store, rate-limit token buckets, pub/sub for live status, BullMQ/Celery broker option. Redis Sentinel→Cluster for HA.

### 5.7 Vector Database

| Option | Adv | Disadv | Cost | Complexity | Scale | Interview |
|---|---|---|---|---|---|---|
| **pgvector** | One DB, transactions, RLS reuse | Not as fast as dedicated at very high scale | Low (reuse PG) | Low | Med-High | High |
| **Qdrant** | Fast, Rust, great filtering, payload metadata | Separate system | Med | Med | Very High | High |
| Milvus | Billion-scale | Ops heavy | Med | High | Very High | Med |
| Pinecone | Fully managed | Vendor lock-in, cost at scale | High | Low | Very High | Med |
| Weaviate | Hybrid built-in, GraphQL | Smaller community | Med | Med | High | Med |

**→ pgvector for MVP** (operational simplicity, reuse RLS/transactions, strong interview story for "pragmatic scaling"). **→ Qdrant when >~50M vectors/tenant** or HNSW memory pressure. Abstract behind a `VectorStore` port.

### 5.8 Search Engine (BM25/Hybrid)

| Option | Adv | Disadv | Cost | Complexity | Interview |
|---|---|---|---|---|---|
| **OpenSearch** | Apache 2.0 license, scalable, hybrid vector+knn plugins | Slightly behind ES features | Med | Med | High |
| Elasticsearch | Mature, rich features | Elastic license concerns | Med | Med | High |
| Typesense/Meilisearch | Simple, fast, typo-tolerant | Less enterprise features | Low | Low | Med |

**→ OpenSearch** for BM25 + facets + hybrid knn; avoids Elastic license entanglement and is enterprise-friendly.

### 5.9 Embedding Model

| Option | Adv | Disadv | Cost | Lang | Interview |
|---|---|---|---|---|---|
| **OpenAI text-embedding-3-large (or -small)** | Quality, simple API | Cost, vendor lock-in, egress | Pay/use | Multilingual | Med |
| **Cohere embed-v3** | Multilingual, strong | Cost | Pay/use | Multilingual | Med |
| **BGE / E5 / GTE (open)** | Free, self-host, strong on benchmarks | Ops/GPU | Self-host | Multi | High |
| Voyage AI | State-of-the-art retrieval | Cost | Pay/use | EN-focused | Med |

**→ Pluggable; default OpenAI embedding-3-small for quality/price, with BGE-M3 (multilingual, 1024-dim) self-hosted option for cost/privacy.** Store in a normalized dimension to allow swaps. ⚠️ *Open: dimension migration strategy if model changes (re-embed job).*

### 5.10 OCR & Document Parsing

| Option | Adv | Disadv | Cost | Interview |
|---|---|---|---|---|
| **Unstructured.io / LlamaParse** | Best-in-class layout + table parsing | API cost (LlamaParse) | Pay/use | High |
| **Tesseract + pdfplumber** | Free, open | Weak on complex layout/tables | Self-host | Med |
| **PaddleOCR** | Multilingual, table, handwriting, free | Chinese-centric docs, ops | Self-host | High |
| AWS Textract / Google Document AI | Managed tables, forms, signature | Cost, cloud lock-in | Pay/use | Med |
| Azure Document Intelligence (DI) | Strong layout/tables | Cost, cloud | Pay/use | Med |

**→ Tiered pipeline:** pdfplumber/python-docx/python-pptx/openpyxl for native digital docs (free, fast); **PaddleOCR + layout model** for scanned/images (self-host, multilingual); **cloud OCR (Textract/Google DI/LlamaParse)** as premium fallback for complex tables/handwriting. ⚠️ *Open: handwriting accuracy SLA — set realistic expectations; treat as best-effort.*

### 5.11 LLM

| Provider | Adv | Disadv | Cost |
|---|---|---|---|
| **OpenAI (GPT-4o/4.1, o-series)** | Quality, tool-calling, streaming | Vendor, cost | High |
| Anthropic Claude 3.5/4 | Long context, strong reasoning, low hallucination | Cost | High |
| Google Gemini 2.x | Long context, multimodal, price | Quality variance | Med |
| Open (Llama 3/Mistral via vLLM) | Self-host, privacy, cost control | Ops/GPU, slight quality gap | Self-host |

**→ LLM Gateway with multi-provider routing; default Anthropic Claude / GPT-4o-class for chat; open models self-hosted for privacy tiers & batch tasks.** Routing by: capability, cost, latency, tenant preference, residency.

### 5.12 Authentication & Identity

**→ WorkOS or Auth0/Clerk** for SSO/SAML/OIDC/SCIM (faster than building), OR **Keycloak** for self-host/enterprise control. JWT (short-lived access + rotating refresh) + RBAC/ABAC in app. ⚠️ *Open: build vs buy — buying (WorkOS/Auth0) accelerates MVP but adds cost & lock-in.*

### 5.13 Cloud

| Option | Adv | Disadv | Interview |
|---|---|---|---|
| **AWS** | Broadest services, market standard | Complexity, cost | High |
| GCP | AI-native (Vertex, BigQuery), good pricing | Smaller enterprise footprint | High |
| Azure | Enterprise trust, M365 synergy | AI ecosystem slightly behind | Med |

**→ AWS as primary** (S3, EKS, RDS, OpenSearch, MSK, Bedrock), **multi-cloud-ready** via Terraform + abstractions (object storage port). Offer **Azure for M365-heavy** and **GCP for AI-heavy** tenants later.

### 5.14 Containerization & Orchestration

**→ Docker** images; **Kubernetes (EKS)** for orchestration; **KEDA** for event-driven autoscaling of workers (scale OCR workers on queue depth); **Argo CD** for GitOps.

### 5.15 CI/CD

**→ GitHub Actions** (build/test/scan) → **Argo CD** (GitOps deploy) → **blue/green + canary** (Flagger). Container scanning with Trivy; SBOM with Syft.

### 5.16 Monitoring & Observability

**→ OpenTelemetry** instrumentation → **Prometheus** (metrics) + **Grafana** (dashboards) + **Loki** (logs) + **Tempo/Jaeger** (traces); **Sentry** (errors); **Langfuse** (LLM tracing/eval); **PagerDuty** (alerting).

### 5.17 Testing

**→ pytest** (unit/integration), **Vitest/Playwright** (frontend/E2E), **Locust/k6** (load), **Ragas/DeepEval** (RAG eval). Detail in [Step 13](#step-13--testing-strategy).

### 5.18 Infrastructure as Code

**→ Terraform** (with modules) for cloud resources; **Helm/Kustomize** for K8s manifests. State in remote backend (S3+DynamoDB lock) per environment.

### 5.19 Tech-Stack Summary Table

| Layer | Choice | Rationale |
|---|---|---|
| Frontend | Next.js 14 + TS + Tailwind + shadcn/ui | SSR/streaming/DX |
| Backend core | Python 3.12 + FastAPI + SQLAlchemy 2 + Pydantic v2 | AI ecosystem |
| Workers | Python + Celery/Ray + Kubernetes HPA/KEDA | CPU/GPU scaling |
| Queue | Kafka (backbone) / RabbitMQ or SQS (tasks) | Replay + scale |
| Relational DB | PostgreSQL 16 + RLS + JSONB + partitioning | Multi-tenant SOR |
| Vector DB | pgvector (MVP) → Qdrant (scale) | Pragmatic→elastic |
| Search | OpenSearch | BM25 + hybrid + license |
| Cache | Redis 7 | Cache/session/rate-limit |
| Object storage | S3 (multi-cloud port) | Durable, cheap |
| Embeddings | OpenAI 3-small (default) / BGE-M3 (self-host) | Pluggable |
| OCR/Parsing | pdfplumber/docx/pptx/openpyxl + PaddleOCR + cloud fallback | Tiered cost/quality |
| LLM | LLM Gateway → Anthropic/GPT-4o/open(vLLM) | Multi-provider |
| Auth | WorkOS/Auth0/Keycloak + JWT + RBAC/ABAC | Enterprise SSO fast |
| Cloud | AWS (multi-cloud-ready) | Breadth |
| Containers | Docker + EKS + KEDA + Argo CD | Scalable GitOps |
| CI/CD | GitHub Actions + Trivy + Flagger | Secure delivery |
| Observability | OTel + Prometheus + Grafana + Loki + Tempoj + Sentry + Langfuse | Full-stack insight |
| IaC | Terraform + Helm | Reproducible infra |

---

## Step 6 — Database Design

### 6.1 ER Diagram (Mermaid)

```mermaid
erDiagram
    ORGANIZATION ||--o{ WORKSPACE : owns
    ORGANIZATION ||--o{ USER_MEMBERSHIP : has
    USER ||--o{ USER_MEMBERSHIP : belongs
    USER ||--o{ API_KEY : owns
    USER ||--o{ AUDIT_LOG : performs
    WORKSPACE ||--o{ FOLDER : contains
    FOLDER ||--o{ FOLDER : "parent of"
    WORKSPACE ||--o{ DOCUMENT : contains
    FOLDER ||--o{ DOCUMENT : contains
    DOCUMENT ||--o{ DOCUMENT_VERSION : "versioned by"
    DOCUMENT ||--o{ CHUNK : "indexed as"
    DOCUMENT ||--o{ DOCUMENT_PERMISSION : "secured by"
    DOCUMENT ||--o{ DOCUMENT_TAG : "tagged"
    CHUNK ||--o{ CHUNK : "parent/overlap"
    DOCUMENT_VERSION ||--o{ CHUNK : "produces"
    CONVERSATION ||--o{ MESSAGE : contains
    CONVERSATION ||--o{ MESSAGE_CITATION : "grounds"
    MESSAGE ||--o{ MESSAGE_CITATION : "cites"
    MESSAGE_CITATION }o--|| CHUNK : references
    MCP_CONNECTION ||--o{ DOCUMENT : "sources"
    ORGANIZATION ||--o{ MCP_CONNECTION : "owns"
    ORGANIZATION ||--o{ RETENTION_POLICY : "governed"
    ROLE ||--o{ USER_MEMBERSHIP : "assigned"
    ROLE ||--o{ POLICY : "enforces"
```

### 6.2 Core Tables (DDL sketch)

```sql
-- Multi-tenancy: every row carries tenant_id; enforced by Postgres RLS policies.
-- All PKs: UUID v7 (time-ordered for index locality).

organizations (
  id PK, name, slug, plan, region, status, created_at, updated_at,
  encryption_key_ref, settings jsonb, deleted_at
)

users (
  id PK, email UNIQUE, name, status, mfa_enabled,
  identity_provider, external_id, last_login_at, created_at
)

user_memberships (           -- user × org × role
  id PK, org_id FK, user_id FK, role_id FK,
  workspace_ids uuid[],      -- optional scope
  status, invited_by FK, created_at
)

roles (
  id PK, org_id FK, name,           -- owner/admin/editor/viewer/api/guest
  permissions jsonb,                -- granular permission matrix
  is_system bool
)

policies (                  -- ABAC rules
  id PK, org_id FK, role_id FK,
  effect,                   -- allow/deny
  action,                   -- e.g. "document:read"
  resource_pattern text,    -- "workspace:finance:folder:contracts:*"
  condition jsonb           -- attribute predicates
)

workspaces (
  id PK, org_id FK, name, slug, parent_workspace_id FK, settings jsonb,
  created_at, deleted_at
)

folders (
  id PK, org_id FK, workspace_id FK, parent_folder_id FK,
  name, path ltree, created_at, deleted_at    -- ltree for fast subtree queries
)

documents (
  id PK, org_id FK, workspace_id FK, folder_id FK,
  mcp_connection_id FK NULL, source_uri text,
  title, mime_type, size_bytes, checksum sha256,
  language, page_count, status,            -- queued|parsing|...|ready|failed
  current_version_id FK NULL,
  metadata jsonb,                          -- extracted + custom
  pii_detected bool, pii_policy text,
  created_by FK, created_at, updated_at, deleted_at
)

document_versions (
  id PK, document_id FK, version int,
  object_key text,                        -- S3 key of raw file
  checksum, size_bytes, mime_type,
  parsed_text_object_key text,            -- normalized text/markdown artifact
  page_count, ocr_engine, parsed_at,
  created_by FK, created_at
)

chunks (                                   -- one row per semantic chunk
  id PK, org_id FK, document_id FK, version_id FK,
  ordinal int, parent_chunk_id FK NULL,
  text text,
  embedding vector(1024),                  -- pgvector; or external id for Qdrant
  page int, bbox jsonb,                    -- grounding for citations
  section_path text[], chunk_type text,    -- paragraph|table|heading|list|figure_caption
  token_count int,
  metadata jsonb,
  created_at
)

document_permissions (                     -- ACL entries
  id PK, document_id FK, principal_type,   -- user|role|group
  principal_id uuid, access                -- read|comment|edit|manage
)

document_tags (
  document_id FK, tag text, namespace text, confidence real, source text,  -- auto|user
  PRIMARY KEY (document_id, tag)
)

mcp_connections (
  id PK, org_id FK, server_type,           -- drive|notion|jira|custom
  name, status, auth_ref text,             -- vault ref, never the secret
  sync_schedule text, last_sync_at,
  config jsonb, created_at
)

conversations (
  id PK, org_id FK, user_id FK, workspace_id FK,
  title, scope jsonb,                      -- document/folder/filter scope
  created_at, updated_at
)

messages (
  id PK, conversation_id FK, role,         -- user|assistant|system|tool
  content jsonb, model, token_in, token_out, cost_cents,
  created_at
)

message_citations (
  id PK, message_id FK, chunk_id FK, span_start int, span_end int,
  score real, snippet text
)

audit_log (                                 -- partitioned monthly; append-only
  id PK, org_id FK, actor_id FK, actor_type,
  action, resource_type, resource_id,
  detail jsonb, ip, user_agent, request_id,
  created_at
) PARTITION BY RANGE (created_at);

api_keys (
  id PK, org_id FK, user_id FK, name,
  hash text,                               -- store hash only
  scopes text[], last_used_at, expires_at, revoked_at
)

retention_policies (
  id PK, org_id FK, scope jsonb,
  retain_days int, delete_after bool, created_at
)
```

### 6.3 Indexing Strategy

| Table | Indexes | Rationale |
|---|---|---|
| documents | `(org_id, status)`, `(org_id, workspace_id)`, GIN on `metadata` jsonb, `checksum` unique | Tenant-scoped listing + filter + dedup |
| chunks | `(org_id, document_id, ordinal)`, **HNSW on `embedding`** (pgvector), GIN `metadata` | Vector ANN + filtered retrieval |
| folders | GIST on `path` (ltree) | Fast subtree/inheritance |
| audit_log | BRIN on `created_at`, btree `(org_id, action, created_at)` | Time-series scan + filtered export |
| messages | `(conversation_id, created_at)` | Thread ordering |
| document_permissions | `(document_id, principal_type, principal_id)` | ACL resolution |

### 6.4 Normalization
3NF for transactional tables; **denormalize deliberately** for read-heavy analytics (`document_versions` caches size/mime; `messages` caches cost for dashboards). Audit log is **append-only** (no normalization needed).

### 6.5 Document Versioning
- Immutable `document_versions`; `documents.current_version_id` points to active.
- New upload with matching `checksum` = no-op (dedup). New version bumps `version`, triggers **incremental re-index**: diff old/new chunks, delete orphaned vectors, upsert changed.
- Old versions queryable per retention policy.

### 6.6 Chunk Metadata
Each chunk carries: `page`, `bbox` (bounding box for highlight), `section_path`, `chunk_type`, `token_count`, plus extensible `metadata` (e.g., table rows, language, confidence). This metadata powers grounded citations and filtered retrieval.

### 6.7 Permissions Model (data-level)
- **RBAC** via `roles` + `user_memberships`.
- **ABAC** via `policies` (effect/action/resource/condition) evaluated by a policy engine (OPAL/Cedar or custom).
- **ACL** via `document_permissions` for explicit shares.
- Effective permission = ABAC decision ∪ ACL − explicit deny. Vector search results are **post-filtered** against the requester's effective permissions **before** LLM call (security boundary — never trust the index alone).

### 6.8 Sessions
JWT access token (5–15 min) + refresh token (rotating, 30 days, revocable list in Redis). Active sessions tracked in `users`/Redis for device management.

### 6.9 Tenancy & Isolation (data)
- Every table has `org_id`; **Postgres Row-Level Security** policies enforce `current_setting('app.tenant_id') = org_id` so a bug cannot leak across tenants.
- Per-tenant encryption keys (KMS); large tenants → dedicated schema/cluster option.

---

## Step 7 — RAG Architecture

### 7.1 RAG Pipeline (Mermaid)

```mermaid
flowchart TD
    A[User Query] --> B[Query Understanding<br/>rewrite, intent, HyDE]
    B --> C{Semantic Cache hit?}
    C -- yes --> Z[Cached Answer + Citations]
    C -- no --> D[Permission Scope<br/>tenant/user/ACL]
    D --> E1[BM25 Sparse Retrieval<br/>OpenSearch]
    D --> E2[Dense Retrieval<br/>Vector ANN + metadata filter]
    E1 --> F[Fusion<br/>Reciprocal Rank Fusion RRF]
    E2 --> F
    F --> G[Reranker<br/>Cross-encoder / Cohere]
    G --> H[Context Assembly<br/>dedupe + window expand + compress]
    H --> I{Guardrails<br/>PII / injection / moderation}
    I -- blocked --> Y[Refuse / sanitize]
    I -- ok --> J[Prompt Construction<br/>system + citations schema + context]
    J --> K[LLM Generation<br/>streaming]
    K --> L[Answer Verification<br/>faithfulness / citation check]
    L --> M[Confidence Score]
    M --> N[Cache Write semantic]
    N --> O[Stream Answer + Citations]
    O --> P[Conversation Memory update]
```

### 7.2 Stage Details

| Stage | Design | Notes |
|---|---|---|
| **Ingestion→Parsing** | Workers parse to markdown/structured JSON + preserve page/box spans | Layout-aware parsing preserves grounding |
| **Cleaning** | Normalize whitespace, remove headers/footers boilerplate, de-hyphenate, repair OCR errors (LLM-assisted where needed) | Improves retrieval precision |
| **OCR** | See [Step 8](#step-8--ocr-pipeline) | Tiered by document type |
| **Chunking** | **Structure-aware recursive splitting**: respect headings/sections; **table-aware** (keep table + caption together); **semantic chunking** (embed-similarity boundaries) for prose; overlap 10–15%; target ~512 tokens | Hybrid chunker beats naive fixed-size |
| **Metadata Extraction** | Auto-classify type, detect language, extract title/author/dates/entities, PII flags, generate per-chunk summary (optional "proposition" chunks) | Powers filtering + small-to-big retrieval |
| **Embedding** | Pluggable model (default OpenAI 3-small, 1536→projected, or BGE-M3 1024); batch + queue; store with metadata in pgvector/Qdrant | Normalize dims to allow model swaps |
| **Vector Storage** | pgvector (MVP) / Qdrant; HNSW index; tenant+metadata-filtered | Filtered ANN keeps retrieval scoped |
| **Hybrid Search** | Parallel BM25 (OpenSearch) + dense (vector); fuse with **RRF** | Hybrid > either alone (~15–25% better recall) |
| **BM25** | OpenSearch per-tenant index; analyzer per language; field boosting (title>heading>body) | Strong for exact terms (IDs, clauses) |
| **Dense Retrieval** | top-K (e.g., 50) with metadata filter; consider **multi-vector** (DenseX/propositions) | Captures semantics & synonyms |
| **Reranking** | Cross-encoder (bge-reranker) or Cohere rerank; re-score top-50 → top-8–12 | Largest quality lever for low cost |
| **Context Compression** | Remove low-relevance sentences; **long-context re-ranking**; summarization of context if over budget | Saves tokens, raises faithfulness |
| **Prompt Construction** | System prompt (persona, rules, citation format), retrieved context with IDs, conversation history (compressed), guardrails | Strict output schema (citations array) |
| **Citation Generation** | LLM emits inline `[chunk_id]` markers; mapped to span (page/box/cell); UI renders clickable highlights | Verifiable trust |
| **Answer Verification** | Post-hoc **faithfulness check**: each claim must be supported by ≥1 retrieved chunk (NLI/LLM-as-judge); flag unsupported | Cuts hallucinations |
| **Hallucination Detection** | (a) faithfulness gate, (b) answer-vs-source entailment, (c) abstention when confidence < threshold ("I don't have enough information") | Safe defaults; configurable |
| **Confidence Score** | Composite: retrieval density/score + reranker margin + faithfulness pass + model self-score | Calibrated heuristic; shown as low/med/high |
| **Caching** | **Semantic cache** (embed query → match prior similar query, reuse if semantically close & same scope) + **exact cache** | Major cost/latency win |
| **Conversation Memory** | Sliding window + **summarized** older turns; per-conversation; scope-aware (filters persist) | Multi-turn without context bloat |

### 7.3 Advanced RAG Patterns (roadmap)
- **HyDE** (Hypothetical Document Embeddings) & **query rewriting/expansion** (multi-query).
- **Small-to-big**: retrieve chunk summaries, then expand to parent section for context.
- **Graph RAG** (entity-centric retrieval) for cross-document reasoning (Phase 4+).
- **Self-corrective / CRAG**: if verification fails, re-retrieve with revised query.
- **Agentic retrieval**: LLM decides which source/tool to query (ties into MCP).

### 7.4 Evaluation Harness
Offline: **Ragas/TruLens** metrics (context precision/recall, faithfulness, answer relevance, citation accuracy) on a golden benchmark set. Online: 👍/👎, implicit signals (rephrase = bad), sampled LLM-judge. See [Step 13](#step-13--testing-strategy).

---

## Step 8 — OCR & Document Pipeline

### 8.1 OCR Pipeline (Mermaid)

```mermaid
flowchart TD
    U[Uploaded File / MCP Fetched] --> V[Virus scan + Quarantine]
    V --> T{Type detection}
    T -- PDF digital --> P1[pdfplumber/pdfminer]
    T -- PDF scanned --> P2[Page render + OCR]
    T -- DOCX --> P3[python-docx → structured]
    T -- PPTX --> P4[python-pptx + slide image OCR]
    T -- XLSX/CSV --> P5[openpyxl → table model]
    T -- Image --> P6[Preprocess + OCR]
    T -- EML/MSG --> P7[parse headers+body+attachments]
    T -- ZIP --> P8[Extract + recurse each item]
    T -- MD/TXT --> P9[Normalize text]
    P2 & P6 --> PRE[Preprocess: deskew/despeckle/binarize/upscale]
    PRE --> OCR{OCR engine select}
    OCR --> O1[PaddleOCR multilingual + layout]
    OCR -->|complex| O2[Cloud: Textract/Google DI/LlamaParse]
    P1 & P3 & P4 & P5 & P7 & P8 & P9 & O1 & O2 --> TAB[Table/Structure extraction]
    TAB --> CLN[Cleaning + Language detect]
    CLN --> ART[Artifact store: markdown + JSON + spans]
    ART --> OUT[→ Chunking → Embedding → Index]
```

### 8.2 Engine & Strategy

| Format | Engine | Notes |
|---|---|---|
| Digital PDF | pdfplumber/pdfminer | Extract embedded text + tables; detect if truly digital else fall to scanned path |
| Scanned PDF/DOCX | render page→image → PaddleOCR | dpi 200–300; layout model preserves reading order |
| Images (PNG/JPG/TIFF/WEBP) | PaddleOCR + cloud fallback | Multilingual, table, handwriting (best-effort) |
| DOCX | python-docx | Headings/tables/lists preserved |
| PPTX | python-pptx + slide-image OCR | Capture speaker notes + image text |
| XLSX/CSV | openpyxl/pandas | Sheet/table model; row-chunking for retrieval |
| EML/MSG | mail-parser | Headers, body (HTML→text), inline + attachments (recurse) |
| ZIP | zipfile → recurse | Max depth/size limits; path-traversal protection |
| MD/TXT | direct normalize | Trivial path |

### 8.3 Table Extraction
- Digital: structure-preserving (openpyxl, pdfplumber).
- Scanned: layout model (PaddleOCR PP-Structure / Tesseract TSV / cloud) → reconstruct rows/cols → markdown table; **attach table + caption as a chunk** with `chunk_type=table`.
- Validate with cell-count heuristics; flag low-confidence tables for review.

### 8.4 Image Preprocessing & Quality Enhancement
- Deskew, despeckle, adaptive thresholding/binarization, DPI upscaling, orientation correction, border removal (OpenCV).
- Quality gate: if OCR confidence/word-density below threshold → escalate to cloud OCR or flag `needs_review`.

### 8.5 Language Detection
- `fasttext`/`langdetect` per document and per chunk; set OpenSearch analyzer + select matching embedding/stopwords; route to multilingual model (BGE-M3 supports 100+ langs).

### 8.6 Handwriting
- PaddleOCR / cloud handwriting models; **treated as best-effort** — lower confidence, surfaced to user, not used for high-stakes extraction without verification. ⚠️ Set realistic SLA.

### 8.7 Robustness & Resilience
- **Security:** uploaded files are virus-scanned (ClamAV) and quarantined before processing; sandboxed worker pods; OCR runs in restricted container (no network except egress to model APIs).
- **Limits:** per-file size, ZIP depth/file-count, timeout per page; partial-success: process successful pages, mark failed pages.
- **Idempotency & retries:** job dedup via checksum; per-stage retries with backoff; poison messages → DLQ.
- **Artifacts:** normalized markdown + structured JSON + page/box spans persisted to object storage (enables re-chunking/re-embedding without re-OCR).

---

## Step 9 — MCP Integration (Model Context Protocol)

**Goal:** Treat 20+ enterprise data sources as first-class, secure data providers and tool surfaces — turning the platform into a *connected* intelligence layer rather than an upload-only silo. MCP (Anthropic's open protocol) standardizes connector discovery, invocation, and auth.

### 9.1 MCP Architecture (Mermaid)

```mermaid
flowchart TD
    CORE[Core: MCP Client] --> MGR[MCP Server Manager]
    MGR --> REG[Connector Registry + Catalog]
    MGR --> AUTH[Auth Broker<br/>OAuth2/OIDC/API-key vault]
    MGR --> SCHED[Sync Scheduler + Incremental Crawl]
    MGR --> POOL[Connection Pool + Health]
    MGR --> SANDBOX[Sandbox/Isolation]

    SANDBOX --> S1[Drive MCP]
    SANDBOX --> S2[OneDrive/SharePoint]
    SANDBOX --> S3[Dropbox]
    SANDBOX --> S4[GitHub]
    SANDBOX --> S5[Notion]
    SANDBOX --> S6[Confluence]
    SANDBOX --> S7[Slack]
    SANDBOX --> S8[Gmail/Outlook]
    SANDBOX --> S9[Jira/Linear]
    SANDBOX --> S10[DB: PG/MySQL/Mongo]
    SANDBOX --> S11[Warehouse: Snowflake/BQ]
    SANDBOX --> S12[Storage: S3/Azure/GCS]
    SANDBOX --> S13[Local FS / SFTP]

    S1 & S2 & S3 & S4 & S5 & S6 & S7 & S8 & S9 & S10 & S11 & S12 & S13 --> INV[Invoke: tool call]
    INV --> ROUTE[Tool Router + Policy + Rate Limit]
    ROUTE --> RES[Stream/Results]
    RES --> CORE
```

### 9.2 Sources Supported (Phase mapping)

| Source | Type | Phase | Ingest | Tool-call |
|---|---|---|---|---|
| Google Drive | files | 2 | ✅ | ✅ |
| OneDrive/SharePoint | files | 2 | ✅ | ✅ |
| Dropbox | files | 3 | ✅ | ✅ |
| GitHub | repos/issues | 2 | ✅ code/docs | ✅ |
| Notion | docs/db | 2 | ✅ | ✅ |
| Confluence | wiki | 3 | ✅ | ✅ |
| Slack | messages | 3 | ✅ channels | ✅ |
| Gmail / Outlook | email | 3 | ✅ | ✅ (draft/send gated) |
| Jira / Linear | issues | 3 | ✅ | ✅ |
| PostgreSQL/MySQL/Mongo | data | 4 | ✅ (query→text) | ✅ (read-only SQL) |
| Snowflake / BigQuery | warehouse | 4 | ✅ | ✅ (read-only) |
| S3 / Azure Blob / GCS | storage | 3 | ✅ | ✅ |
| Local FS / SFTP | files | 4 | ✅ (agent/runner) | ✅ |

### 9.3 MCP Client & Server Manager

- **MCP Client** lives in Core; speaks the MCP protocol (JSON-RPC over stdio/SSE/HTTP) to each connector server.
- **Server Manager** handles: registration, lifecycle (start/stop/restart), connection pooling, health checks, versioning, and a **catalog** of available tools/resources/prompts per connector (tool discovery).
- **Tool discovery:** on connect, manager introspects `tools/list` & `resources/list`, caches the manifest, and exposes a unified "tool catalog" to the LLM/agent layer (with per-tenant enablement).

### 9.4 Authentication & Permissions
- **Auth Broker:** centralizes OAuth2/OIDC flows (token exchange, refresh, storage in **vault** — never plaintext in DB). Supports service-account and per-user (delegated) auth.
- **Permission model:** each connection scoped to a workspace; tool invocation gated by RBAC/ABAC (e.g., "send email" requires `mcp:write:email`). Per-tool allow/deny lists per tenant.
- **Principle of least privilege:** request minimal scopes; read-only by default; write actions require explicit admin approval + are audit-logged.

### 9.5 Connection Management
- Persistent connections with heartbeat; auto-reconnect; circuit breaker on flaky connectors.
- Per-connection quotas (docs/day, API rate).

### 9.6 Tool Invocation & Streaming
- LLM emits a structured tool-call → MCP Client routes via **Tool Router** (policy + rate limit) → connector executes → **streams** large results back (chunked) → results fed to RAG/LLM.
- Structured outputs validated via JSON schema; failures surfaced to the model for self-correction.

### 9.7 Reliability: Retries, Caching, Rate Limiting, Timeouts
- **Retries:** idempotent calls retried w/ exponential backoff + jitter; non-idempotent (writes) retried only on safe errors.
- **Caching:** connector responses cached (TTL by resource type) to cut latency/cost.
- **Rate limiting:** token bucket per connector & per tenant; respect provider limits (429 backoff).
- **Timeouts:** hard timeouts per tool; partial results returned with warnings.

### 9.8 Security Isolation & Sandboxing
- Each connector runs in an **isolated container/pod** with restricted egress (allow-listed to the provider only), no access to other tenants' data, no shared filesystem.
- Secrets injected via vault; never logged.
- **Prompt-injection hardening:** tool outputs are treated as untrusted data (tagged, fenced) and re-scanned before entering LLM context.

### 9.9 Future: MCP Plugin Marketplace
- Third-party developers publish signed MCP servers; tenants install with scoped permissions and a security review gate. Ratings, usage analytics, revenue share. (Phase 5.)

### 9.10 Sync vs. Real-time
- **Scheduled incremental sync** (delta tokens/change feeds where available) for ingestion indexing.
- **On-demand tool calls** for live actions (the agent "queries Jira now").

---

## Step 10 — AI Features

### 10.1 Enterprise AI Assistant
The primary surface: a chat assistant scoped to the user's accessible knowledge. Capabilities: Q&A, summarization, extraction, drafting, comparison. Streaming answers with citations, confidence, and feedback loop.

### 10.2 Document Chat & Cross-Document Reasoning
- Single-doc, multi-doc, and **whole-workspace** modes.
- **Cross-document synthesis:** retrieve across many docs, group by theme, cite multiple sources; optionally **Graph RAG** for entity relationships.
- Reasoning over tables/figures (grounded) for structured answers.

### 10.3 Domain Capabilities (verticals)
- **Meeting summary:** transcript → decisions/actions/owners.
- **Email drafting:** from KB context; tone presets; gated send.
- **Contract analysis:** clause extraction, obligation/risk flagging, redline suggestions, comparison to clause library.
- **Invoice understanding:** line-item extraction, validation, PO matching.
- **Policy search:** HR/legal Q&A with source policy citations.
- **Report generation:** structured reports (exec summary, charts) from retrieved data.

### 10.4 Workflow Automation
Event-driven: e.g., "new contract in Drive → run risk analysis → notify legal channel." Composed from ingestion triggers + AI steps + MCP actions.

### 10.5 AI Agents & Multi-Agent Orchestration

```mermaid
flowchart LR
    U[User Goal] --> ORCH[Orchestrator / Planner Agent]
    ORCH --> R[Researcher Agent<br/>RAG + MCP retrieval]
    ORCH --> A[Analyst Agent<br/>extraction/reasoning]
    ORCH --> W[Writer Agent<br/>drafting]
    ORCH --> CR[Critic/Verifier Agent<br/>faithfulness/citation]
    ORCH --> T[Tool Agent<br/>MCP actions]
    R & A & W & T --> CR --> ORCH
    ORCH --> MEM[(Agent Memory<br/>short + long-term)]
    ORCH --> OUT[Final Answer + Plan trace]
```

- **Planner/Orchestrator** decomposes a goal into steps, delegates to specialist agents, integrates results.
- **Agent memory:** short-term (task scratchpad) + long-term (per-user/org vectorized memory of facts/preferences), with retention controls.
- **Tool calling:** agents invoke MCP tools & internal APIs via structured outputs (JSON-schema-constrained).
- **Structured outputs:** Pydantic/JSON-schema enforce response shape for downstream reliability.
- **Human-in-the-loop:** risky/irreversible actions (send email, modify Jira) require explicit approval.

### 10.6 Guardrails & Safety
Prompt-injection detection, PII redaction, content moderation, jailbreak resistance, abstention when confidence low. All configurable per tenant; violations audited. (Full security model in [Step 11](#step-11--security).)

---

## Step 11 — Security

### 11.1 Authentication Flow (Mermaid)

```mermaid
sequenceDiagram
    participant U as User/Browser
    participant GW as API Gateway
    participant IDP as IdP (WorkOS/Keycloak)
    participant CORE as Core (AuthZ)
    participant R as Redis (Sessions)
    participant DB as Postgres (RLS)

    U->>GW: Access protected route
    GW->>GW: Validate JWT (signature/expiry)
    alt No/invalid token
        U->>IDP: SSO/OIDC login
        IDP-->>U: Auth code
        U->>GW: code
        GW->>IDP: exchange code
        IDP-->>GW: access+refresh tokens
        GW->>R: store session
        GW-->>U: set HttpOnly cookies (access+refresh)
    end
    GW->>CORE: request + tenant context
    CORE->>CORE: resolve RBAC/ABAC/ACL
    CORE->>DB: SET app.tenant_id; query (RLS enforced)
    DB-->>CORE: rows (only tenant-scoped)
    CORE-->>U: response
```

### 11.2 Access Control: RBAC + ABAC
- **RBAC:** roles (owner/admin/editor/viewer/api/guest) mapped to permission sets.
- **ABAC:** attribute policies (resource attributes like `classification=confidential`, `department=finance`; user attributes like `clearance`; conditions/time/IP). Evaluated by a policy engine (Cedar/OPA/OPAL) — deny by default; explicit allow.
- **ACLs:** per-document explicit shares.
- **Decision precedence:** explicit deny > explicit allow > default deny.

### 11.3 Identity & Federation
- SSO via **SAML 2.0** and **OIDC**; SCIM 2.0 provisioning; MFA (TOTP/WebAuthn); just-in-time provisioning.
- **OAuth 2.0** for MCP connections (delegated, scoped tokens).

### 11.4 Tokens & Sessions
- **JWT** short-lived access tokens (asymmetric RS256); rotating refresh tokens with revocation list (Redis). HttpOnly, Secure, SameSite cookies on web; bearer tokens for API clients.
- Device/session management; forced logout; session timeout.

### 11.5 Encryption
- **In transit:** TLS 1.2+ (1.3 preferred); mTLS between internal services (service mesh/Istio optional).
- **At rest:** AES-256 via cloud KMS; per-tenant data-encryption-keys (envelope encryption); **BYOK/HYOK** option (Phase 4).
- **Field-level:** secrets, MCP credentials, PII flagged fields encrypted separately.

### 11.6 Audit Logging
- Immutable, append-only, partitioned audit log (Step 6.2). Every auth, read, write, admin, model call, and MCP tool invocation logged with actor, action, resource, IP, request_id. Exportable + SIEM streaming (Splunk/Datadog).

### 11.7 Secrets Management
- All secrets in a **vault** (HashiCorp Vault / AWS Secrets Manager); DB stores only references. Auto-rotation; least-privilege IAM; no secrets in env files/images/logs.

### 11.8 Data Isolation & Tenant Isolation
- Shared DB + **Postgres RLS** as primary guard; `tenant_id` everywhere; connection sets `app.tenant_id`.
- Defense in depth: app-layer enforcement, vector results post-filtered, per-tenant namespaces in object storage and caches, dedicated clusters for the largest/most-sensitive tenants.

### 11.9 AI-Specific Threats & Controls

| Threat | Control |
|---|---|
| **Prompt injection** (user or ingested doc) | Treat all external text as untrusted; fence/tag; input sanitization; instruction hierarchy; output filtering; restrict tools; human approval for writes |
| **Indirect injection via retrieved docs** | Sandbox retrieval content; re-scan before LLM; deny-by-default tool calls |
| **PII leakage** | PII detection + redaction at ingest & before LLM egress; DLP policies |
| **Hallucination / ungrounded claims** | Faithfulness verification; abstention; citations required |
| **Model data exfiltration** | No base-model training on customer data (default off); zero-retention provider modes |
| **Jailbreak** | Moderation classifiers; system-prompt hardening; rate limiting |
| **Model/IP leakage** | No verbatim long copyrighted reproduction; output length caps |

### 11.10 PII Detection & Content Filtering
- PII detectors (Presidio/regex/NER) classify & optionally redact/mask/tag PHI/PII/financial data at ingest and on egress.
- Content moderation (provider safety APIs + custom classifiers) blocks policy-violating content.

### 11.11 Rate Limiting & Abuse
- Token-bucket per user/org/IP/API key (Redis); tiered quotas; adaptive throttling on anomalies; CAPTCHA on signup; WAF + bot protection at edge.

### 11.12 Security Operations
- Vulnerability scanning (Trivy, Dependabot, Snyk); periodic pen-tests; bug bounty; runtime threat detection; IR runbooks; least-privilege K8s RBAC; network policies; admission controllers (OPA Gatekeeper); supply-chain (SBOM, signed images, Cosign).

---

## Step 12 — DevOps

### 12.1 Deployment Architecture (Mermaid)

```mermaid
flowchart TB
    GIT[Git Repo] --> CI[GitHub Actions<br/>build/test/scan/sign]
    CI --> REG[(Container Registry<br/>signed images)]
    REG --> ARGO[Argo CD GitOps]
    ARGO --> STG[Staging K8s]
    STG -->|canary/blue-green| PROD[Production EKS]
    PROD --> HPA[HPA + KEDA autoscaling]
    TF[Terraform] --> AWS[AWS: VPC/RDS/S3/OpenSearch/MSK]
    PROD -.metrics/traces.-> OBS[Prometheus/Grafana/Loki/Tempo/Langfuse]
    PROD -.alerts.-> PD[PagerDuty]
    PROD --> DR[Multi-AZ + Cross-region backups/DR]
```

### 12.2 Containerization
- Multi-stage Docker images (distroless/slim); non-root user; SBOM (Syft); image signing (Cosign); scanned (Trivy) in CI gate.

### 12.3 Kubernetes (EKS)
- Namespaces per env; HPA on CPU/RPS; **KEDA** scales OCR/embedding workers on **queue depth** (true event-driven autoscaling — strong interview point). Ingress via ALB + Istio/Linkerd (mTLS, traffic shaping). NetworkPolicies; PodSecurity admission.

### 12.4 Infrastructure as Code
- **Terraform** modules per environment (dev/staging/prod); remote state (S3 + DynamoDB lock); `terraform plan/apply` in CI; drift detection. **Helm/Kustomize** for app manifests; **Argo CD** for GitOps reconciliation.

### 12.5 CI/CD
- PR → lint + unit + integration + security scan + build; merge → deploy to staging; tag → **blue/green** or **canary** (Flagger) to prod with automated metric-based promotion/rollback. Database migrations reviewed + reversible (expand/contract).

### 12.6 Deployment Strategies
- **Blue/Green** for stateless API (instant switch, easy rollback).
- **Canary** for riskier releases (e.g., RAG changes) — route 1→5→25% traffic, gate on error rate/latency/feedback.
- Feature flags (Unleash/LaunchDarkly) for decoupling deploy from release.

### 12.7 Observability
- **OpenTelemetry** SDK across services; **Prometheus** metrics + **Grafana** dashboards; **Loki** logs; **Tempo/Jaeger** distributed traces; **Sentry** errors; **Langfuse** LLM tracing/eval; SLOs (error budget) tracked. Alerting via PagerDuty/Opsgenie.

### 12.8 Autoscaling
- API: HPA on RPS/CPU. Workers: **KEDA on queue length**. Vector/DB: vertical + read replicas; autoscale OpenSearch nodes. Predictive scaling for known bursts.

### 12.9 Disaster Recovery
- Multi-AZ for all stateful services; **automated PITR backups** (RDS: <5 min RPO); cross-region replication for critical tenants; documented runbooks; quarterly DR drills; chaos testing (chaos-mesh) for resilience validation.

---

## Step 13 — Testing Strategy

| Level | Scope | Tools | Gate |
|---|---|---|---|
| **Unit** | Pure functions, chunkers, parsers, policy engine, prompt builders | pytest, Vitest | ≥80% core coverage; PR required |
| **Integration** | API↔DB (RLS), queue↔worker, RAG retrieval, MCP client↔mock server | pytest + testcontainers | PR required |
| **Contract** | API/OpenAPI conformance; MCP tool schemas | Schemathesis, Dredd | PR required |
| **E2E** | Upload→chat→citation flows; admin flows | Playwright | Nightly + release |
| **Load** | QPS, concurrent ingest, search p95 | k6 / Locust | Pre-prod capacity check |
| **Stress/Soak** | Breaking points, memory leaks, 24h soak | k6 | Periodic |
| **Security** | SAST/DAST, dependency scan, secret scan, fuzzing | Snyk/CodeQL/OWASP ZAP/TruffleHog | PR + scheduled |
| **Chaos** | Node/queue/model-provider failure | chaos-mesh | Periodic |
| **AI / RAG Evaluation** | Retrieval quality, faithfulness, citations | Ragas, DeepEval, TruLens | Golden-set regression per model change |
| **Prompt Evaluation** | Output quality across prompts/edge cases | promptfoo, Langfuse | Pre-release |
| **Benchmark Dataset** | Curated golden Q&A per domain w/ expected citations & answers | versioned in repo | Tracked over time |

### 13.1 AI Evaluation Detail
- **Retrieval:** context precision/recall, MRR, NDCG; hit-rate on "needle in haystack".
- **Generation:** faithfulness (claims grounded), answer relevance, citation accuracy (claim→span valid).
- **Safety:** injection/PII/moderation red-team suite.
- **Ops:** token cost, latency p50/p95, cache hit rate.
- **Regression:** every model/prompt/reranker change must not regress benchmark scores beyond threshold.

---

## Step 14 — API Design

### 14.1 REST API (core endpoints)

| Method | Path | Purpose |
|---|---|---|
| POST | `/v1/auth/login` `/callback` `/refresh` `/logout` | Auth |
| GET/POST/PATCH/DELETE | `/v1/orgs`, `/v1/workspaces`, `/v1/folders` | Hierarchy |
| POST/GET/DELETE | `/v1/documents` (multipart/resumable upload) | Upload & list |
| GET | `/v1/documents/{id}` `/versions` `/status` | Metadata & status |
| POST | `/v1/documents/{id}/permissions` | Share |
| POST | `/v1/search` | Hybrid search |
| POST | `/v1/chat/conversations` | Create conversation |
| POST | `/v1/chat/conversations/{id}/messages` | **Streaming (SSE)** message |
| POST | `/v1/ai/summarize` `/extract` `/classify` `/draft` | AI actions |
| GET/POST/DELETE | `/v1/mcp/connections` | MCP connections |
| POST | `/v1/mcp/connections/{id}/sync` `/tools/{tool}/invoke` | Sync & tool call |
| GET/POST | `/v1/admin/users` `/roles` `/policies` `/audit` `/usage` | Admin |
| POST | `/v1/webhooks` (register) | Event subscriptions |

**Conventions:** versioned (`/v1`); kebab-case paths; cursor pagination (`?cursor=&limit=`); `Idempotency-Key` for writes; RFC 7807 problem+json errors; ETag/conditional GETs; bulk endpoints.

### 14.2 Streaming API
- **SSE** for chat (token streaming + structured `citation` events interleaved). Chosen over WebSocket for one-way streaming simplicity + HTTP/2 friendliness.
- **WebSocket** for bidirectional: live document status, notifications, multi-user presence (future).

### 14.3 GraphQL (optional)
- ⚠️ *Open decision.* GraphQL beneficial for flexible client queries (library facets). **Recommendation: keep REST for v1** (simpler caching/auth, OpenAPI tooling), introduce a GraphQL gateway later if frontend query flexibility demands it.

### 14.4 Webhooks
- Events: `document.ready`, `document.failed`, `extraction.completed`, `sync.completed`, `tool.invoked`. Signed (HMAC) payloads, retries w/ backoff, dead-letter.

### 14.5 OpenAPI
- Auto-generated from FastAPI; published to `/openapi.json` + developer portal (Scalar/Redoc). Typed SDKs generated (openapi-generator) for Python/TypeScript.

### 14.6 Cross-Cutting
- Rate limits (`429` + `Retry-After`), quotas, request IDs (`X-Request-Id` propagated for tracing), idempotency, tenant context headers (server-derived from token, not client-supplied).

---

## Step 15 — UI/UX

### 15.1 Design Principles
Clarity, trust (citations front-and-center), speed (streaming, optimistic UI), accessibility (WCAG 2.2 AA), responsive, dark mode.

### 15.2 Screens

1. **Landing Page** — value prop, live demo (sample doc chat), logos, pricing, security/compliance badges, "Try free."
2. **Dashboard** — recent docs, recent chats, quick actions, usage snapshot, org health.
3. **Workspace** — collections/folders tree, shared spaces, pinned items.
4. **Document Library** — grid/list with filters (type, date, source, tag, status), bulk actions, faceted search, drag-drop upload.
5. **Document Viewer** — rendered preview (page navigation), inline highlights for citations, extracted tables/figures panel, metadata/versions tab, comments.
6. **AI Chat** — streaming answers, citation chips (click → jump to source highlight), conversation history, scope selector (doc/folder/workspace), feedback, confidence indicator.
7. **Search** — hybrid search bar, faceted results, snippet previews, "ask as question" toggle, saved searches.
8. **Admin Panel** — users/roles/policies, audit log explorer, connectors, retention, feature flags, model config, impersonation.
9. **Analytics** — usage/cost/quality dashboards (adoption, latency, feedback, RAG metrics).
10. **Settings** — profile, security (MFA, sessions, API keys), preferences, locale/theme.
11. **Organization** — org profile, billing/plan, data residency, SSO config, SCIM.
12. **Permission Management** — roles editor, ABAC policy builder, document share modal, access viewer.
13. **Connection Manager (MCP)** — add/manage connectors, auth flows, sync schedule, tool enablement per connector.
14. **MCP Marketplace (future)** — browse/install signed connectors & agents, permissions review, ratings.

### 15.3 Key UX Flows
- Upload → live status (queued/processing/ready) → open & chat.
- Ask → streaming answer → click citation → highlight in viewer.
- Connect source (Drive/Notion) → choose folders → auto-index → chat across all.

---

## Step 16 — Project Structure

### 16.1 Monorepo vs Polyrepo

| Criterion | Monorepo | Polyrepo |
|---|---|---|
| Shared code/config | ⭐⭐⭐⭐⭐ | ⭐⭐ |
| CI simplicity | ⭐⭐⭐ | ⭐⭐⭐⭐ |
| Ownership boundaries | ⭐⭐⭐ | ⭐⭐⭐⭐⭐ |
| Velocity (small team) | ⭐⭐⭐⭐⭐ | ⭐⭐⭐ |

**→ Monorepo** (Turborepo/Nx) for now: small team, shared types/schemas/SDK, atomic cross-cutting changes. Split later along service boundaries if scale demands.

### 16.2 Proposed Layout

```
docintel/
├── apps/
│   ├── web/                     # Next.js frontend
│   │   ├── app/                 # App Router routes (landing, dashboard, chat…)
│   │   ├── components/          # UI (shadcn-based)
│   │   ├── lib/                 # client utils, API client
│   │   └── public/
│   ├── api/                     # FastAPI core monolith
│   │   ├── src/docintel/
│   │   │   ├── core/            # config, security, deps
│   │   │   ├── modules/         # identity, orgs, documents, chat, search, mcp, admin
│   │   │   │   └── <module>/{routes,services,models,schemas}
│   │   │   └── main.py
│   │   ├── tests/
│   │   └── alembic/             # DB migrations
│   └── workers/                 # async pipeline services
│       ├── ingestion/           # intake, virus scan, queue
│       ├── ocr/                 # parsing + OCR tiered pipeline
│       ├── embedding/           # chunk + embed
│       ├── indexer/             # vector + search index writes
│       └── llm-gateway/         # model routing/cache/guardrails
├── services/
│   ├── mcp-manager/             # MCP client + server manager
│   └── rag/                     # retrieval/rerank/compose (library + service)
├── packages/                    # shared (published internally)
│   ├── shared-types/            # TS types mirroring OpenAPI
│   ├── sdk-python/
│   ├── sdk-ts/
│   ├── proto/                   # gRPC definitions
│   ├── prompts/                 # versioned prompt templates
│   ├── eval/                    # golden sets + Ragas/DeepEval harness
│   └── ui/                      # shared component library
├── infra/
│   ├── terraform/               # cloud (env modules)
│   ├── helm/                    # k8s charts
│   ├── argocd/                  # GitOps apps
│   └── docker/
├── .github/workflows/           # CI/CD
├── docs/                        # ADRs, runbooks, SDD
├── turbo.json / nx.json
└── package.json / pyproject.toml (workspaces)
```

### 16.3 Conventions
- **ADR** (Architecture Decision Records) in `docs/adr/` for every significant decision.
- Module = DDD bounded context; future service extraction along module seams.
- Shared schema/proto is the contract; generated types consumed by SDKs & frontend.

---

## Step 17 — Roadmap

Effort in engineering-person-months (PM). Assumes a small senior team (4–6 engineers). ⚠️ *Estimates are planning ranges, not commitments.*

### Phase 1 — MVP: Trustworthy cited Q&A over uploaded docs
- **Objectives:** Upload → OCR/parse → RAG → cited streaming chat.
- **Deliverables:** Auth + orgs + RBAC; upload (PDF/DOCX/PPTX/XLSX/CSV/MD/img/ZIP); OCR pipeline; pgvector RAG (hybrid+rerank); chat UI w/ citations; semantic cache; audit log; observability; CI/CD; IaC.
- **Dependencies:** Cloud account; model provider accounts; key auth/identity choice.
- **Effort:** ~30–40 PM (~3 months, 4 eng).
- **Risks:** OCR/table quality on complex docs (mitigate: tiered pipeline + cloud fallback); cost overrun (cache + tiering); citation grounding accuracy.

### Phase 2 — Production: enterprise readiness & connectors
- **Objectives:** SSO/SCIM, MCP connectors (Drive/Notion/GitHub), versioning, batch API, mobile-responsive, hardened security.
- **Deliverables:** SSO(SAML/OIDC)/SCIM; MCP client + 3 connectors; scheduled sync; document versioning + incremental reindex; batch/resumable API; PII redaction; prompt-injection guard; analytics; OpenSearch hybrid + facets; blue/green + canary.
- **Dependencies:** Phase 1 stable; security review; connector OAuth apps approved.
- **Effort:** ~30–40 PM.
- **Risks:** Connector API quirks/rate limits; permission mapping fidelity across sources; migration to Kafka/OpenSearch.

### Phase 3 — Enterprise: governance, scale, verticals
- **Objectives:** ABAC, data residency, BYOK, audit/SIEM, vertical packs, cost governance, self-serve admin.
- **Deliverables:** ABAC engine; region pinning; BYOK; SIEM export; contract/invoice/policy verticals; cost dashboards & budgets; Qdrant migration at scale; saved searches/alerts; SCIM mover/leaver.
- **Dependencies:** SOC 2 in progress; enterprise design partners.
- **Effort:** ~35–45 PM.
- **Risks:** Multi-region data-plane complexity; BYOK crypto ops; ABAC performance at scale.

### Phase 4 — AI Agents: autonomous, multi-agent
- **Objectives:** Agentic workflows, multi-agent orchestration, MCP tool-calling agents, agent memory, Graph RAG.
- **Deliverables:** Orchestrator + specialist agents; agent memory; HITL approvals; MCP write-actions; workflow automation; Graph RAG for cross-doc reasoning; audio/video ingestion.
- **Dependencies:** Phase 3 RAG eval maturity; robust guardrails.
- **Effort:** ~30–40 PM.
- **Risks:** Agent reliability/safety; cost of agent loops; hallucination in multi-step plans.

### Phase 5 — Marketplace & Platform
- **Objectives:** Third-party MCP/plugin marketplace, native mobile, white-label/OEM, real-time co-editing, on-device model.
- **Deliverables:** Signed marketplace + review gate; revenue share; native apps; white-label; Figma-like copilot; edge model.
- **Dependencies:** Strong security review process; partner ecosystem.
- **Effort:** ~40+ PM.
- **Risks:** Marketplace trust/safety; mobile parity; business model validation.

### Roadmap Gantt (Mermaid)

```mermaid
gantt
    title DocIntel Roadmap (illustrative)
    dateFormat  YYYY-MM
    section MVP
    Upload+OCR+RAG+Chat+Security+DevOps   :p1, 2026-07, 3M
    section Production
    SSO/SCIM + MCP connectors + Versioning + Hardening :p2, after p1, 3M
    section Enterprise
    ABAC + Residency + BYOK + Verticals :p3, after p2, 3M
    section Agents
    Multi-agent + MCP tools + GraphRAG :p4, after p3, 3M
    section Marketplace
    Marketplace + Mobile + White-label :p5, after p4, 4M
```

---

## Step 18 — Interview Value

This project demonstrates breadth + depth rarely seen in a single artifact — a strong talking point at every level.

### 18.1 Software Engineering Concepts
- **System design:** modular monolith→microservices evolution, CQRS-lite, event-driven pipelines, idempotency, bulkheads, circuit breakers, DLQ.
- **Data modeling:** multi-tenant RLS, normalized + denormalized trade-offs, partitioning, HNSW vector indexes, ltree hierarchies, immutable audit.
- **API design:** versioned REST, streaming (SSE), idempotency, OpenAPI contracts, pagination, error semantics.
- **Code structure:** DDD bounded contexts, ports/adapters (pluggable LLM/OCR/vector), monorepo + shared packages.

### 18.2 AI Engineering Concepts
- **Production RAG:** hybrid retrieval, RRF fusion, reranking, context compression, faithfulness/citation verification, hallucination control, confidence scoring, semantic caching, conversation memory.
- **Document intelligence:** tiered OCR, layout/table extraction, structure-aware chunking, multilingual handling.
- **Agents:** multi-agent orchestration, tool-calling, structured outputs, agent memory, HITL.
- **AI eval:** Ragas/DeepEval golden-set regression, prompt evaluation, LLM observability (Langfuse).

### 18.3 System Design Concepts
Scalability (KEDA queue-driven autoscaling, vector DB sharding), availability (multi-AZ, blue/green, canary), caching tiers, read replicas, backpressure, capacity planning, RTO/RPO.

### 18.4 Cloud Concepts
AWS service selection, IaC (Terraform), multi-cloud-ready abstractions, data residency, KMS/BYOK, managed vs self-host trade-offs, cost optimization.

### 18.5 DevOps Concepts
GitOps (Argo CD), CI/CD with quality gates, image signing/SBOM, observability (OTel→metrics/logs/traces), SLOs/error budgets, chaos testing, DR drills.

### 18.6 Security/Compliance Concepts
RBAC+ABAC, RLS tenant isolation, SSO/SAML/OIDC/SCIM, JWT lifecycle, prompt-injection defense, PII/DLP, audit/SIEM, SOC 2/GDPR/HIPAA, least privilege, supply-chain security.

### 18.7 Differentiators that impress
- **Defense-in-depth security** (especially AI-specific threats) — shows senior thinking.
- **Pragmatic scaling path** (pgvector→Qdrant, monolith→services) — shows cost/operational judgment.
- **Built-in eval harness** — shows production AI maturity (not just a demo).
- **MCP ecosystem** — current, ambitious, demonstrates understanding of the agentic frontier.

---

## Step 19 — Open Questions & Missing Information

The following require decisions **before** implementation. Flagged intentionally per the instruction not to assume.

### Product / Business
1. ⚠️ Primary target segment for MVP — **Enterprise-first (landed) or PLG/individual-first?** Affects onboarding friction, pricing, and feature priority.
2. ⚠️ Pricing tiers, seat vs usage split, and free-tier limits — not yet defined.
3. ⚠️ Self-host / air-gapped requirement timing (Phase 3 vs Phase 4).
4. ⚠️ Target languages/locales beyond English for MVP.
5. ⚠️ Geographic launch regions (US first? EU/GDPR from day one?).

### Technical
6. ⚠️ **Build vs buy identity**: WorkOS/Auth0/Clerk (buy) vs Keycloak (build). Affects cost, lock-in, and timeline.
7. ⚠️ **Managed vs self-hosted infra**: managed Kafka (MSK/Confluent) vs RabbitMQ/SQS to start; managed OpenSearch vs self-hosted.
8. ⚠️ **Vector DB migration trigger/threshold** (exact vector count or latency target) for pgvector→Qdrant.
9. ⚠️ **Embedding model dimension strategy** if model changes — confirm re-embed migration approach + storage of original text for re-embedding.
10. ⚠️ **Handwriting accuracy SLA** — must be set realistically (best-effort vs guaranteed).
11. ⚠️ **GraphQL introduction** decision and timing.
12. ⚠️ **Team's language fluency** — confirms Python/FastAPI vs Node/NestJS fallback.
13. ⚠️ **GPU vs API** for OCR/embedding/LLM self-host — depends on cost model and privacy tier.
14. ⚠️ **Training-on-customer-data opt-in** productization (default off, but UI/audit needed).

### Compliance / Legal
15. ⚠️ Confirmed compliance scope for v1 (SOC 2 only? GDPR from day one? HIPAA target date?).
16. ⚠️ Model provider DPAs + zero-retention/no-training modes — must be contractually confirmed before processing customer data.
17. ⚠️ Data residency commitments per region and how enforced at the data-plane level.

### Operational
18. ⚠️ SLA tiers and the error-budget SLOs that back them (99.9 vs 99.95).
19. ⚠️ Support model (self-serve vs CSM) and on-call expectations.

---

## Appendix A — Mermaid Diagram Index
- Architecture (4.2), Service flow (4.5)
- ER Diagram (6.1)
- RAG Pipeline (7.1)
- OCR Pipeline (8.1)
- MCP Architecture (9.1)
- Agent Orchestration (10.5)
- Authentication Flow (11.1)
- Deployment Architecture (12.1)
- Roadmap Gantt (17)

## Appendix B — Glossary
**RAG** Retrieval-Augmented Generation · **RRF** Reciprocal Rank Fusion · **MCP** Model Context Protocol · **RLS** Row-Level Security · **RBAC/ABAC** Role/Attribute-Based Access Control · **HNSW** Hierarchical Navigable Small World (ANN index) · **BYOK/HYOK** Bring/Hold Your Own Key · **KEDA** Kubernetes Event-Driven Autoscaling · **HITL** Human-in-the-Loop · **DPA** Data Processing Agreement · **DLQ** Dead-Letter Queue · **SBOM** Software Bill of Materials · **ADR** Architecture Decision Record.

---

> **End of SDD v0.1.** This blueprint is a living document. No application code will be written until this design is reviewed and the ⚠️ Open Questions are resolved. Next step: review with engineering, product, and security, ratify v1.0, and open ADRs for each major decision.
