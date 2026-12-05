# agent-office

Kaan'ın yerel ofisi: tek cümleyi sekreter ayırır, on iki uzman çalışır, geri alınamaz her eylem onay kuyruğuna düşer.

## Plan 2 sonrası çalışan özellikler

- On iki uzman: physics-partner, week-tracker, project-watch, course-librarian, planner, quota-watch, recording-notes, subscriptions, inbox, quality-gate, video-editor, threejs-explainer (kartlar: `docs/agents/`).
- Model dağılımı: 13 model, 6 sağlayıcı, tek firma en çok %40; hassas ajanlar (inbox, subscriptions) yalnız yerel modelde.
- Demo cümlesi sahte modelle uçtan uca denenir (`tests/test_demo_chain.py`): hiçbir şey gönderilmez, takvime ve maile yazma onay bekler.
- Gerçek modellerle canlı deneme henüz doğrulanmadı.
- İngilizce README Plan 4'te yazılacak.
