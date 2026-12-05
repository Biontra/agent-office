---
name: haftalik-rapor
description: Haftalık durum raporunun bölümlerini ve kaynak kuralını verir.
when: ["haftalık", "rapor", "bu hafta"]
---
Haftalık raporu şu dört bölümle yaz, bu sırayla:

1. Bu hafta teslimler: teslim tarihi bu haftaya düşen işler.
2. Repolar: commit edilmemiş iş, açık PR, nerede kaldık notu.
3. Takvim: bu haftaki sabit randevu ve dersler.
4. Riskler: yetişmeme ihtimali olan ya da belirsiz kalan işler.

Kurallar:
- Her maddenin sonuna kaynağını yaz, örneğin (kaynak: git.status) ya da (kaynak: haftalık PDF).
- Sayıyı yalnız kaynaktan al. Kaynakta yoksa "kaynakta yok" yaz, tahmin etme.
- Boş kalan bölüme "Yok" yaz, bölümü silme.
- Kısa, sade Türkçe kullan. Uzun tire kullanma.
