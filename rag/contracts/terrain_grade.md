# Terrain eğim kontratı

Kaynak: `SimpleTruckController._maxClimbAngle = 30` ve mevcut görev JSON'ları.

- Unity birimi 1 metre (`unit_scale_meters = 1.0`).
- `environment.base_terrain_size` = `[X, Y, Z]`. X ve Z 20–5000 m aralığında olmalı.
- MissionCatalogService sınır kutusu: merkez `(X*0.25, Y*0.5, Z*0.25)`, boyut `(X, Y, Z)`.
- Önerilen yüklü kamyon eğimi: **%18** (`recommended_max_grade_pct`).
- Sert üst sınır: **%28**. %28 üzeri hard fail.
- 30 derece tırmanış açısı yaklaşık %57.7 eğime denk gelir; üretimde bu tavan kullanılmaz.
- Rota noktaları arasında `grade_pct = abs(dy) / max(horizontal_distance, 0.01) * 100`.
- Dar köprü / geçit genişliği kamyon genişliği 2.5 m + pay bırakmalı; mevcut görevlerde 4.6–5.2 m.
