# Kamyon dönüş yarıçapı ve clearance

Kaynak: `Truck_Coop.prefab` gövde ölçeği `(2.5, 1.8, 5.5)`, `SimpleTruckController._maxSteerAngle = 28`, `ChassisClearance = 0.3`.

- Genişlik: 2.5 m, uzunluk: 5.5 m, yükseklik: 1.8 m.
- Dingil mesafesi yaklaşık 3.4 m.
- Dönüş yarıçapı: `wheelbase / tan(max_steer)` ≈ **6.4 m**. Rota virajlarında güvenli yarıçap **8.0 m**.
- Yol kenarı prop'ları, yol yarı genişliği + **1.5 m** clearance dışında durmalı.
- Oyuncu spawn'ları araç kutusunun dışında: yerel `|x| >= 1.6` veya `|z| >= 3.4`.
- Araç spawn işareti MissionSceneBuilder'da `2.5 x 2 x 6` kutu.
- `check_truck_clearance` yol genişliği, viraj yarıçapı ve prop mesafesini doğrular.
