# NEXA Week 6 — delivery evidence

## Reproduce the verified desktop candidate

Use the tested revision, not the default branch. No private configuration or
account data is included or needed to open the interface.

```sh
git clone https://github.com/Biontra/agent-office.git
cd agent-office
git checkout b4f3b678d0ac4254aed6e850192c606c449b9d5a
cp .env.example .env
make up
```

Open `http://127.0.0.1:8765/sohbet`. A configured model is needed for
open-ended conversation. A loaded UI is not evidence of a live model or
working Google accounts. A fresh checkout on the developer's Mac launched
successfully; a peer installation on a separate computer remains unverified.

## What to demonstrate

1. Ask for a 45-minute history study plan, then say you only have half an
   hour. Show that the subject stays history and the plan totals 30 minutes.
2. Attach a short video, request a two-second cut, and approve the draft.
   Open the resulting MP4 from the chat; the original is unchanged.
3. From a physics discussion, switch to a request for a rotating 3D cube.
   Show the scene link opens and that the conversation did not stay trapped
   in the physics agent. This was verified in fresh Chrome with Gemini
   Neon through an isolated Mac test adapter, not the default deployment.
4. Optional: an example FENS111 recording yielded a downloadable lesson note
   through local Whisper and Gemini Neon. Do not describe example sources
   as the user's real records.

## What the evidence does and does not establish

- The repository defines 12 specialists and a secretary. Presence in the
  repository is not the same as successful end-to-end execution.
- The exact desktop revision returned **3,370 passed, 11 skipped, 3 deselected**
  in the software regression suite. This is not the secretary benchmark.
- [The candidate input set](SENTETIK-TEST-SETI.md) contains 300 synthetic
  prompts and 31 spares. [EVAL.md](EVAL.md) describes an older specialist
  evaluation. Task 05 calls for a 300+ task set and comparing the secretary on
  the same tasks and settings across at least three models: free, low-cost
  and local. The input dataset is not evidence of any completed run.
- Record and verify separately before claiming completion: the author's 40
  prompts, manual review of the required synthetic prompts, measured secretary comparison
  across three models and the Week 5 fine-tuned model comparison in Task 04, a
  peer clean installation (include actual MCP connections versus fallback),
  the demo video, and the submission receipt.
- The public GIF uses stubs. The private Google authorization check proved
  read-only access from the Mac CLI, but normal chat integration timed out
  and is not part of this verified revision. No live mailbox or calendar
  write is demonstrated here.

## Presentation pass: 10 specialists, separate from the stress test

Keep the stress test focused on the secretary, planner, and video editor.
For the presentation, rehearse the following on **one pinned build**. The
table is an inventory of prior Mac evidence, not a claim that all ten passed
on the same live release. Fixture examples must be labeled as such.

| Specialist | Prior visible output | Same-build check still needed |
| --- | --- | --- |
| Planner | Shortened a 45-minute history plan to 30 minutes after a colloquial correction | Same course and exact total; do not imply a real calendar write |
| Video editor | Four-second clip became a two-second MP4 after approval | Verify output plays and source is preserved |
| Physics partner | Asked a counter-question about an observation instead of restating the claim | A follow-up retains context; an unrelated request leaves the session |
| 3D explainer | Openable HTML returned after changing subject from physics | Open the actual scene from chat, not a filesystem path |
| Recording notes | Whisper transcription and an opened Markdown note contained F=m·a | Use an authorized recording; verify a wrong filename does not select another recording |
| Course librarian | Located the chain rule on page 2 of an example lecture note | Verify against the file that is actually mounted |
| Week tracker | Reported two dates from the example week task sheet | Check both against the chosen task sheet and ask a date follow-up |
| Project watch | Returned the actual branch, commit subject and three dirty files in a test repo | Configure that repo explicitly; compare with Git |
| Subscriptions | Returned the last payment from an example statement and said the list price was unknown | Use a known document, not an inferred price |
| Inbox | Read an example deadline and excluded suspicious mail; no mail sent | Example EML output is not live Gmail. Live mail has not passed in normal chat |

Neither “quota unavailable” nor a correct arithmetic reply without a recorded
quality-gate invocation is a substitute for an end-to-end specialist result.
If a specialist cannot be demonstrated on the pinned build, do not count it.
A fallback delivery-file checker would need to inspect actual artifacts and
return usable findings before it can be counted; it is not implemented here.
