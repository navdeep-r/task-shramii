# Repair visit confirmation agent

A bilingual, text-simulated call desk confirms ten mock appliance visits, interprets Hindi and English replies, answers questions from a local price list, and schedules three technicians. Four customers wait for released slots. All model inference runs locally. The only external account used by the submission workflow is LangSmith for sharing traces.

## Run the demo

Use Python 3.13 on 64-bit Windows (tested), PostgreSQL and MongoDB. The Compose configuration is the portable database setup. The local LLM and multilingual retrieval model together require roughly 1.3 GB of downloadable assets.

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python -m pip install --only-binary=:all: llama-cpp-python==0.3.18 --extra-index-url https://abetlen.github.io/llama-cpp-python/whl/cpu
Copy-Item .env.example .env
docker compose up -d --wait
python -m repair.download
python -m repair.cli demo --output evidence
python -m pytest -q tests
```

If using this prepared workspace, the environment, models and native database files already exist. Use the existing local configuration to run it again:

```powershell
.\tools\start-native.ps1
.\.venv\Scripts\python -m repair.cli demo --output evidence
```

The native launcher targets PostgreSQL 18 and MongoDB 8 on Windows, using loopback ports 55433 and 57018. Compose uses ports 55432 and 57017. The two setups have independent data. Restarting a demo creates a fresh campaign schema and Mongo database and prints its name. Commands that inspect or review a demo need that campaign name. The seed date is tomorrow in the local service timezone.

## Play a customer or resume a human review

```powershell
python -m repair.cli seed --campaign repair_walkthrough
python -m repair.cli call --campaign repair_walkthrough --visit 1
python -m repair.cli review --campaign repair_walkthrough --visit 1 --resolution retain
python -m repair.cli schedule --campaign repair_walkthrough
python -m repair.cli handoffs --campaign repair_walkthrough
python -m repair.cli waitlist --campaign repair_walkthrough
python -m repair.cli flush --campaign repair_walkthrough
```

Enter a keypad digit or free text at the prompt. Enter `/no_answer` for an unanswered call and `/end` for a hang-up. To try the review command above, first report a burning smell in the interactive call. The reviewer may retain or cancel the booking. The batch demo completes its booked calls before issuing waitlist offers. The standalone waitlist command lets an operator run that step interactively.

## Design choices

| Component | Implementation and rationale | Alternative considered |
|---|---|---|
| Conversation | LangGraph named nodes and conditional edges. A PostgreSQL checkpointer stores each thread and a human interrupt resumes in another process. | A supervisor LLM would add uncertainty to a fixed menu and booking policy. |
| Language understanding | A LangChain prompt and runnable invoke local Qwen2.5‑1.5B‑Instruct through llama.cpp. A decoding grammar constrains JSON and Pydantic validates it. The application checks extracted text against the source, preserves corrections, and asks for missing data. | A hosted model may improve language quality, but brings keys, limits and network dependencies. A small local model can still misinterpret a reply; test it with actual inputs. |
| FAQ | Six authored bilingual FAQ and price entries. Local multilingual E5 embeds each language variant, then cosine search ranks all entries. Exact approved questions use the stored answer. Paraphrases receive an additional model-based support check. Total repair quotes are explicitly outside the price list. | A persistent vector database offers little benefit for twelve short passages. |
| Booking | Deterministic scheduling selects an available technician for an accepted window. It checks the slot inside the reservation transaction. | Route optimization would require travel and duration data beyond the mock scenario. |
| Telephony | CLI interactive input and script replay reach the same graph. No telephone numbers or live calls are used. | A provider adapter can translate real keypad, transcript and call status events using the integration contract. |
| Observability | LangSmith captures graph nodes, prompt chains and the intentionally failing run. PostgreSQL and MongoDB preserve operational evidence independently. | Logs alone do not give reviewers the requested shareable run tree. |

The model licenses and retrieval conventions are documented in the [Qwen model card](https://huggingface.co/Qwen/Qwen2.5-1.5B-Instruct-GGUF) and [multilingual E5 model card](https://huggingface.co/intfloat/multilingual-e5-small). The embedding runtime uses the [quantized ONNX distribution](https://huggingface.co/Xenova/multilingual-e5-small).

## Booking and data ownership

**PostgreSQL** owns customers, contact permission, visits, technicians, fixed slots, historical and active reservations, waiting-list positions, every input event, handoffs and the final schedule view. Booking updates need referential integrity and transactions. Partial unique indexes enforce one active booking per technician slot and one per visit. A failed move leaves the original booking intact. Replaying the same committed event returns its saved outcome.

**MongoDB** holds a document per attempt with original input, replies, extraction, retrieval evidence and decision reasons. A complete conversation can be read in one query. PostgreSQL writes the latest audit document to an outbox in the same transaction as the decision. Mongo delivery is an upsert, and the `flush` command retries pending deliveries. LangGraph checkpoints support pause/resume; the SQL schedule is authoritative.

Each slot represents one technician, one service day and one fixed, non-overlapping time window. Technicians are interchangeable in this mock. No answer retains the existing booking. An opt-out suppresses outbound contact immediately. The first compatible waiting customer receives the offer; decline or timeout passes it on. Unsupported dates and unresolved details go to a human.

## Submission materials

- [Call flow](docs/flow.md) and [one-page platform integration design](docs/integration.md)
- [SQL schema](data/schema.sql), [schedule query](docs/schedule.sql), [MongoDB handoff query](docs/handoffs.js)
- [Eight-case results](evidence/results.md), [full run and schedule](evidence/demo.json), [saved Mongo document](evidence/mongo-example.json), [Hindi extraction](evidence/hindi-call.json)
- [Ten bilingual JSONL examples](data/training.jsonl), checked against the same extraction schema
- [Two shared LangSmith traces](evidence/traces.json) (successful Hindi confirmation and injected timeout → human review)
- [Three-minute narrated and captioned demo](evidence/demo.mp4), rendered from the saved run
- [FAQ and mock prices](data/faq.json)

To execute the SQL query manually, set the search path to the printed campaign schema. In mongosh, select the MongoDB database of the same name before running the handoff query.

The batch writes its eight-case acceptance table and checks the final database schedule. The pytest suite also exercises two concurrent moves into the last slot, duplicate event delivery, human resume after reopening the graph, contact suppression, model timeout recovery, bilingual retrieval, audit replay and the JSONL schema. To regenerate the video on Windows, run `python tools/demo_video.py` after the batch. Rendering uses Pillow, FFmpeg, PowerShell 7 and the installed Windows narration voice.

## Two LangSmith traces

Add `LANGSMITH_API_KEY` (and `LANGSMITH_ENDPOINT` if using a non-default region such as `https://aws.api.smith.langchain.com` or EU) privately to the ignored `.env`, and set `LANGSMITH_TRACING=true`. Run:

```powershell
python -m repair.cli traces
```

This creates a fresh mock campaign, runs a Hindi confirmation, injects a model timeout into a second call, checks that it reaches human review, and shares both root traces. It writes the returned URLs to `evidence/traces.json`. The timeout trace deliberately ends with an error after exercising recovery. Only use mock data when sharing.

Recorded shared traces in [evidence/traces.json](evidence/traces.json):
- Successful (Hindi confirmation): https://aws.smith.langchain.com/public/2fe19b7a-42bd-45cb-be4b-d292d9b67a3a/r
- Failed (injected timeout → human review): https://aws.smith.langchain.com/public/acd1c3f3-69b9-461a-b239-92fdba5f71a6/r
