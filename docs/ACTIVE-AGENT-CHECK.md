# Active agent acceptance, Mac profile

11 active specialists were exercised; quota-watch is intentionally disabled on the Mac deployment. “Live chat” means the same localhost chat the owner opens. “Isolated” means the same source revision was run against test inputs without modifying personal records. Fast local paths in the UI do not always send the task to an LLM; a local response is not a model invocation. The checked outputs below do not establish readiness on every phrasing or input.

| Capability | Natural test / check | Where and outcome |
| --- | --- | --- |
| Planner | “Bu haftaki ajandam ne?” | Live: read the real Google Calendar. |
| Inbox | “Gelen son e-posta kimden geldi?” | Live: one real Gmail sender and subject; no mail sent. |
| Course librarian | “Ders notlarımda zincir kuralının sayfası kaç?” | Live: matching pages from the connected notes. |
| Project watch | “Bu bilgisayarda yerel Git depolarını listele.” | Live: verified local repository roots. Separate specialist runner used a controlled Git source. |
| Subscriptions | “Bu ay aboneliklere ne harcadım, özetle.” | Live: manual local records only; no bank connection or inferred total. |
| Week tracker | “NEXA’da teslimle sahneye çıkış aynı gün mü, ikisinin saatini ayrı yaz.” | Live: compared the two dates from the connected task sheet. |
| Physics partner | “Gözle değil, aralarında eşit mesafe olan üç işaretle baksam neyi kıyaslamalıyım? Yine cevabı söyleme, tek soru.” | Live follow-up within a test physics session; a real specialist call returned a question. The test session was closed afterward. |
| Video editor | “İlk bir saniyeyi at, orijinale dokunma.” | Isolated: generated 3-second source, confirmed cut, downloaded 2-second MP4. |
| Recording notes | Asked for notes from a generated Turkish physics recording. | Isolated: actual local Whisper transcription and a real Gemini summary; the Markdown note opened and contained Newton’s second law. This was not a personal recording. |
| 3D explainer | Requested a visual explanation of a vector cross product. | Isolated: opened the returned HTML from chat. |
| Quality gate | Checked an output claiming 14 files when the source said 2. | Isolated: marked the unsupported 14; the actual Gemini specialist call was logged. |

Additional synthetic harness runs exercised the underlying specialist runners, not just the display. Some answers failed strict corpus checks (including fixture subscription output, one deadline-only task, and one filler-word task). Do not extrapolate the acceptance rows to the whole synthetic benchmark, and do not count these prompts as the owner's human-authored prompts.
