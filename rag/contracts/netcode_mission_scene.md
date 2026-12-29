# Netcode / MissionSceneBuilder kontratı

- Görev JSON'u `Assets/StreamingAssets/Missions/{mission_id}.json` olarak yüklenir.
- Dosya adı `mission_id` ile aynı olmalı. `mission_NN_ad` biçimi zorunlu.
- MissionSceneBuilder kökü: `MissionRoot_{mission_id}`.
- Gruplar: Spawns, RouteSegments, Hazards, Checkpoints, WinchAnchors, CargoSpawns, Props, DeliveryZone.
- Hazard nesne adı: `Hazard_{type}_{id}`. Desteklenen türler: `mud_zone`, `mud_deep`, `rockfall`, `loose_rock`, `narrow_bridge`, `narrow_pass`.
- Checkpoint'ler hazard veya rota segmentlerinden üretilir; en az iki rota noktası gerekir.
- Kargo prefabı: `Assets/_Prefabs/CargoBox_Coop.prefab`. JSON `prefab_id` katalog anahtarıdır.
- Araç: `truck_flatbed_light` → `Assets/_Prefabs/Truck_Coop.prefab`. NetworkObject + Rigidbody + WinchSystem.
- Oyuncu: `Assets/_Prefabs/Player_Coop.prefab`. En az 2 `player_spawns`.
- Teslimat: `DeliveryZone_{id}`, trigger collider, yarıçap > 0.
- `map_id = Map_Test` çalışma zamanı şablonudur. Diğer `Map_*` kimlikleri sahne dosyası ister.
- Yeni üretilen görevler varsayılan olarak `map_id: Map_Test` kullanır; fabrika Unity reposuna yazmaz.
