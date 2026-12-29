# Vinç ankraj kontratı

Kaynak: `Assets/StreamingAssets/Config/balance_profile.json` → `winch`.

- `scan_range`: **22.0 m**. Kamyon bu mesafe içindeki ankrajı tarar.
- `break_distance`: **28.0 m**. Halat bu mesafede kopar.
- `warning_ratio`: 0.7.
- Hazard veya dik rampa yakınında en az bir `winch_anchors` noktası, ilgili rota noktasına **scan_range içinde** olmalı.
- Ankraj, oyuncu spawn'ına 1.0 m'den yakın olamaz.
- `max_pull_force` mevcut görevlerde 18000–24000.
- Ankraj kimliği `anchor_` önekiyle üretilir; koordinatlar geometry tool çıktısından gelir.
