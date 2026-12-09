# Agent card: physics-partner (Fizik düşünme partneri)

**What it does:** Asks the user "nereden biliyoruz?" about his own physics idea, the way a lecturer would, and never hands over the answer. It is not a normal routed specialist: the secretary opens a handoff session and passes the user's sentences to it verbatim until he says "bitir" or "yeter". Design source: the user's own spec `2026-12-05-fizik-dusunme-partneri-design.md` (sections 2-5 summarized below).

**Handoff (spec section 2):** keywords `fizik partneri`, `fikrimi sorgula`, `hocayla tartışacağım`, `nasıl biliyoruz`, `nasıl ayırt ederim`, `nasıl kurardık`, `neye dayanarak` open a session (`office/handoff.py`). While it is active every sentence goes to the partner. If the model marks a sentence `konu_disi` (e.g. "repolarımın durumu ne?"), the session is `suspended`, the sentence runs the normal secretary path, and "fizik partneri devam" resumes the same session. The agent is `handoff_only`: it is not in the secretary's agent list and a plan step naming it is dropped by `parse_plan`.

**A turn (section 3):** one model call per turn reads the session state and the last 4 exchanges, and returns JSON: move (`soru|ipucu|kavram|kaynak|kapanis|konu_disi`), message, whether the user's sentence is a claim, the agent's assessment, step 1-5, open objection, history notes. Code checks it: at most one `?`, allowed enum values, every `belgelenmiş` note has a passage that appears verbatim in a source block plus non-empty `destekler`/`desteklemez`. On failure the model is retried once; if it fails again the user gets the fixed question "Bu fikrini neye dayanarak söylüyorsun?" and the state does not change.

**Code checks format, not physics:** the rules look at form (one question, record exists, passage found in the page). They cannot tell whether the physics is right or whether a passage was read correctly; "the check passed" never means "correct". That part is the model's job and needs scenario tests with a second model (spec section 9, not built yet).

**Session state (section 4):** `konu`, `iddia` (only ever the user's own sentence, copied by code; the model's wording is never stored), `degerlendirme` (the agent's status, kept separate from the claim: `henüz sınanmadı / gözlemle destekleniyor / kanıtla çelişiyor / eldeki araçlarla ayrılamıyor`), `basamak` (1 take the claim, 2 observation vs interpretation, 3 rival explanation, 4 deciding test, 5 closing), `ipucu_sayisi`, `acik_itiraz`, `tarih_notlari`, `son_turlar`. An observation is not evidence unless it separates two explanations. Hint ladder (stuck only, ball returns to the user each time): where to look, an everyday analogy, the concept's name in plain Turkish. If the user explicitly asks about a concept it is explained fully; the one standing ban is writing the claim to take to the lecturer in his name.

**Sources (section 5):** course papers first (`PHYSICS_DIR`, default `examples/physics`, own index `memory/physics.db`), then web via the `fetch` MCP only when the user's sentence contains a URL. Every historical statement carries one label: `belgelenmiş` (needs source, verbatim passage, what it supports and does not), `makul varsayım`, `bilinmiyor`.

**Closing card:** "Kendi cümlenle iddian: <the user's last claim, verbatim, or (henüz yazmadın)>", "En güçlü itiraz: <open objection>", "Hocana götüreceğin soru: bunu sen yaz." No model call.

**Model:** `gemini/gemini-3.5-flash` (fallback `groq/openai/gpt-oss-120b` -> `ollama/qwen3:4b-instruct`). The name was kept from the plan and not checked online. Skill: `sokratik-sorgu`. Not sensitive.

**Tools:** `fetch.fetch` (`tools: [fetch.fetch]` in `agent.yaml`). The agent reads course papers through its own search code (`PHYSICS_DIR`) and, only when the user's sentence has a URL, the `fetch` MCP; it has no other tool.

**Permissions:** `needs_approval: []`. It proposes no irreversible action: it only asks questions and writes session state to `memory/office.db`. Sending, deleting, calendar writes and payments are not part of this agent.

**Proactive:** trigger `event: before_event:fizik|fens111:60`; `gather` picks the newest Warm-Up file (source `warmup`) and the task "tek bir 'nasıl biliyoruz?' sorusu hazırla".

**Example tasks:**
1. "Fizik partneri, şu fikrimi sorgula: ağır cisim daha hızlı düşer."
2. "Hocayla tartışacağım: yörünge neden elips?"
3. "Nasıl biliyoruz ki sürtünme hızla artıyor?"

**Ne değildir (spec section 1):** not a problem solver, not a formula giver, not a lab-report writer, not a topic explainer. Sentences that ask for those ("şu soruyu çöz", numbers given, "formülü ne", "raporu yaz") do not go to this agent. It is also not a yes-machine: it neither praises a wrong idea nor corrects it with the answer. Failure even if it "works": the user leaves the session with a sentence he did not build himself.

**Known limits:** the passage check runs against the page snippets returned by the FTS5 search (about 24 words), so a longer quote is rejected; keyword-only handoff (no classifier); a new "fizik partneri" sentence resumes a suspended session instead of opening a fresh one.
