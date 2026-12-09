# Tek mesaj / soru kapısı, tur 5 kapanışı (8 Ara 2026)

- Durum: Kod çalışma ağacında, commitlenmedi. Commit için kullanıcının onayı gerekir. 1546 test geçti, 3 canlı test seçilmedi. Bunu bağımsız Opus kontrolcüsü doğruladı.
- Tur 5 hedefleri doğrulandı:
  - "¿" cümle ortasında tek soru sayılıyor.
  - Tek sayım işlevi soru_sayisi.
  - Fazla boş satır yok.
  - Partner "SORU:" etiketini göndermiyor.
  - Mutasyon testleri her düzeltmede kırıldı.
- Açık kalanlar (kullanıcıya söz verildiği gibi ayrı not; iş kapatıldı):
  1. Gerçek hata, nadir: soru_sayisi("¿Neden ¿Nasıl") ve "¿Neden böyle ¿nasıl oluyor?" 1 dönüyor, 2 olmalı. İkinci "¿", kapanmamış ilk soruyu yutuyor. Fizik partneri bu durumda iki soru gönderebilir (check_turn ve clean_proactive geçiriyor). Düzeltme: office/sorular.py soru_sayisi içinde, kapanmamış açık soru varken yeni bir "¿" gelirse önceki soru sayılsın. Bunun testi de eklenecek.
  2. Görünüş: CRLF ya da yalnız boşluktan oluşan satır, "Sorular:"dan önce fazladan bir boş satır ve "\r" artığı bırakıyor (son_kapi, soru_satirlari).
  3. Görünüş: partnerde kod çiti içindeki "SORU:" etiketi siliniyor. Satır başı "SORU: kelimesi..." gibi düz cümlede "SORU:" düşüyor (_etiketsiz).
  4. Küçük: son_turlar etiketli ham metni tutuyor. duz_soru_uyar link testi `n < 2` diye gevşek, tam 1 beklemeli. "a¿b?" 2 sayılıyor.
- Diğer açıklar:
  - mcp_server.py SENSITIVE_REPLY'da "panele bak" duruyor.
  - B ajanı yazılmadı (kullanıcı istemedi).
  - memory/notes altındaki 4 test notu temizlenecek.
  - agent_runner'da yalnız test için parametreler var (show_sensitive).
  - Panel girişi yok.
- Sırada: kullanıcının commit onayı, sonra Plan 3 (300 görevlik sekreter testi). Panel arayüzü en son. Teslim Perşembe 10 Aralık 18:00.
