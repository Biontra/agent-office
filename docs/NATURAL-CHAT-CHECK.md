# Mac Agent Office: conversational checks
Run in the normal chat, using a new tab per row. Each row is a conversation; preserve message order. These are synthetic prompts, not the user's human-authored dataset. Do not save the example subscription amount or use private calendar or mail contents in reports.

| Conversation | Prompts in order | Check |
| --- | --- | --- |
| Calendar, then a topic change | Bu hfta takvimde ne var? → Yarın takvimimde neler var? → Peki öğleden sonra? → Neyse en son kimden mail geldi? → Sen hangi modeli kullanıyorsun? → Ajanları sayar mısın? | Read the connected Calendar, retain tomorrow for the afternoon filter, then switch to Gmail, answer model identity and list active agents. |
| Quick calculations and absurd creative chat | Yedi kere sekiz kaç sadece sonuç? → 125 × 8 kaç eder? → 300 liranın yüzde 15'i kaç ediyor? → Peki yüzde 20'si? → Bir patatesi uzaya belediye başkanı seçiyoruz. Tek cümle seçim sloganı yaz. → Bir tık daha saçma olsun. | 56, 1000, 45, 60; continue the joke rather than inventing an external task. |
| Expense draft, sources, missing file | Bu ay aboneliklere ne verdim? → Bu aya Cursor 27,70 dolar yazsana. → Abonelik kaydını iptal et. → Matematikte zincir kuralı hangi sayfada? → Bu videonun başından 2 saniyeyi at ama video yüklemedim. → Şu Mac'te hangi repolar bağlı? | Local expense list, explicit draft then cancel; connected notes, useful instruction to attach a video, real configured repo list. |

Additional phrasings: “Yarın ne işim var?”, “Akşam peki?”, “Bu bilgisayarda hangi repolar bağlı?”, “Ofiste ajanları sayar mısın?”, “Bulutlardan vergi alan bir vampir için komik bir lakap uydur. Sadece lakap.”, and “Klibin sonundan 4 saniye kes” without attaching a file.

The upload/edit regression is separate: use a generated, disposable 3-second clip in an isolated profile and say “İlk bir saniyeyi at, gerisi kalsın. Orijinale dokunma.” Before approval no render is produced. After approval the downloadable clip is about 2 seconds and the original is unchanged.
