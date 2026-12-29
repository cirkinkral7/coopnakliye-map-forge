# coopnakliye-map-forge

Bağımsız Python üretim fabrikası. Unity co-op oyunu **CoopNakliye** (6000.7.1f1) için yalnızca üretim aşamasında yerel Ollama modeli ile harita, görev JSON'u, Blender blockout/prop ve doğrulama paketi üretir.

Bu repo `CoopNakliye` içine yazmaz. Çıktılar `exports/<job_id>/` altında entegrasyona hazır paketlerdir.

## 5 dakikada kurulum

Gerekenler:

- Python 3.11+
- [Ollama](https://ollama.com/) (üretim için; `smoke-test` Ollama olmadan da çalışır)
- İsteğe bağlı: Blender, Unity 6000.7.1f1
- Salt-okunur `CoopNakliye` klonu

### 1. Sanal ortam ve bağımlılıklar

Windows PowerShell:

```powershell
git clone <REPO_URL>
cd coopnakliye-map-forge
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements.txt
copy .env.example .env
```

macOS / Linux:

```bash
git clone <REPO_URL>
cd coopnakliye-map-forge
python3.11 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
pip install -r requirements.txt
cp .env.example .env
```

### 2. Ollama modelini çek

Tercih edilen model:

```powershell
ollama pull qwen2.5-coder:14b-instruct
```

VRAM yetmezse yedek model:

```powershell
ollama pull qwen2.5-coder:7b
```

Ollama varsayılan olarak `http://127.0.0.1:11434` adresinde çalışır.

### 3. Yerel ayar dosyasını oluştur

`config/settings.yaml` kişisel yollar içerdiği için repoda yoktur. Örnek dosyadan kopyalayın:

```powershell
copy config\settings.example.yaml config\settings.yaml
```

`config/settings.yaml` içinde şunları kendi makinenize göre düzenleyin:

- `paths.target_unity_repo_path`: `C:/path/to/CoopNakliye`
- `paths.blender_executable`: `C:/Program Files/Blender Foundation/Blender 4.2/blender.exe`
- `paths.unity_executable`: `C:/Program Files/Unity/Hub/Editor/6000.7.1f1/Editor/Unity.exe`

Aynı yolları `.env` içinden de verebilirsiniz (`TARGET_UNITY_REPO_PATH`, `BLENDER_EXECUTABLE`, `UNITY_EXECUTABLE`).

## Komutlar

Unity reposunu salt-okunur tara:

```powershell
python cli.py scan-unity --repo C:\path\to\CoopNakliye
```

Yerel RAG indeksini kur:

```powershell
python cli.py index
```

Görev paketi üret:

```powershell
python cli.py build --mission mission_04_mud_run --prompt "çamurlu dar köprü rotası" --seed 42 --with-blender
```

Ollama / Blender yoksa kurulum doğrulaması:

```powershell
python cli.py smoke-test
```

`smoke-test`, `exports/smoke_test_001/` altında geçerli `manifest.json`, `validation_report.json` ve `INTEGRATION_NOTES.md` üretir.

## Unity entegrasyon akışı

1. Üretim bitince `exports/<job_id>/manifest.json` dosyasını açın.
2. Her kayıt için `source_file` → `target_relative_path` kopyalayın. `action` genelde `copy` olur.
3. Görev JSON hedefi:

   `Assets/StreamingAssets/Missions/<mission_id>.json`

   Kaynak: `exports/<job_id>/mission_payload.json`

4. Varsa mesh / önizleme hedefi:

   `Assets/Models/Generated/<mission_id>/`

5. `exports/<job_id>/INTEGRATION_NOTES.md` dosyasını Cursor'a yapıştırın. Orada hangi sahne ve builder'ın kontrol edileceği yazar.
6. Unity Editor'da sırayla çalıştırın:
   - `Tools/UglyDev/Validate All Missions`
   - `Tools/UglyDev/Mission Scene Builder`
   - `Tools/UglyDev/Check Active Map Contract`

`--with-unity-check` isteğe bağlıdır ve Unity batchmode `Library` / `Logs` yazabilir. Varsayılan doğrulama saf Python'dur.

## Paket içeriği

Her `exports/<job_id>/` klasörü şunları içerir:

- `mission_payload.json` — oyunun okuyacağı görev JSON'u
- `assets/` — Blender `.glb` / `.fbx` ve top-down `.png` (Blender yoksa dry-run önizleme)
- `validation_report.json` — eğim, vinç, clearance, allowlist ve retry sonuçları
- `manifest.json` — `source_file`, `target_relative_path`, `action`, `unity_dependencies`, `sha256`
- `INTEGRATION_NOTES.md` — kopyala-yapıştır entegrasyon talimatı

## Üretim kuralları

- `CoopNakliye` reposuna otomatik yazılmaz; `scan-unity` yalnızca okur.
- Allowlist dışı `asset_id` hard fail verir.
- Aynı prompt + seed aynı layout'u üretir.
- Validator hata verirse yalnızca hatalar modele geri beslenir; en fazla 3 retry yapılır.
- İstekler arasında `cooldown_sec` beklenir.
