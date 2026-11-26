# SmartAlexa – lokal prototyp

En kraschsäker lokal prototyp för bilreparationer: projekt/bilar som separata flikar, chatt med minne, anteckningar, bilder/kvitton och ett färgat reparationsträd. Allt bygger på **Python-standardbiblioteket** – inga `pip install`-kommandon behövs. Prototypen fungerar utan internet via **MOCK-läge**, men kan använda Gemini när en API-nyckel finns.

## Vad fungerar redan?

- Skapa, välja och ta bort **projekt** och **bilar** i egna flikar. En bil är ett projekt under huven med egen chatt, egna anteckningar och eget träd.
- Bilar-menyn är bredare så **regnummer**, **årsmodell** (heltal) och sparaknappar får plats.
- **Chatta** med AI:n. Historiken sparas, och de senaste meddelandena skickas med som minne.
- AI:n kan föreslå en **strukturerad reparation**. Klicka **Spara som reparation** under svaret så hamnar den i trädet. Vid nätverksfel faller appen tillbaka till MOCK i stället för att krascha.
- **Redigera** reparationer. Gamla värden sparas i `node_revisions`, så historiken går inte förlorad. Mjukt raderade poster kan **ångras**.
- **Reparationsträd** med grenlinjer, färgade systemgrenar och ihopfällning. Systemen har en egen lista med namn/färg; "Övrigt" används när inget system valts.
- **Sök** i projekt, anteckningar, reparationer och chatt. **Statistik** visar antal, totalkostnad, km och kostnad per system.
- **Bifoga bilder och kvitton** (JPEG, PNG, WebP, PDF, max 20 MB). Typen kontrolleras mot filens signatur. Bilder laddas aldrig upp till AI:n – bara text skickas till Gemini.
- **ZIP-backup** med knapp, automatiskt vid start, vid avstängning och valfritt på timer. Senaste 7 behålls.
- **Återställ backup** och **exportera/importera JSON** med kommandoradsverktyg. Allt kan testas i en temporär mapp utan att röra produktionsdatan.
- **Alexa-kontrakt** på `/alexa` med intents för att fråga om bil, senaste reparation, logga reparation och skapa projekt. **Testpanel** i webbgränssnittet (`/api/alexa-simulate`) så du kan prova utan Echo Dot.
- **Röst i webbläsaren**: mikrofonknapp (`sv-SE`) och uppläsning av AI-svar via Web Speech API i Chrome/Edge.
- Valfri **API-token** och **TLS** när servern en dag nås utanför datorn.
- Automatiska tester (`test_smoke.py`) och en samlad kontroll (`run_all.py`).

## Vad är INTE byggt ännu?

| Del | Status |
| --- | --- |
| Riktig Alexa-skill publicerad för Echo Dot 2 | Kontraktet finns; skillen måste skapas i Alexa Developer Console senare |
| Wake-ord + Whisper/TTS på Raspberry Pi | Ej byggt – Pi:t skickar bara text vidare till garagedatorn |
| Spotify-styrning via OAuth | Ej byggt |
| Docker Compose / Linux på garage-datorn | Ej byggt – förberedda skript finns |
| Tailscale Funnel utåt | Ej byggt – token/TLS kan aktiveras lokalt redan nu |

---

## Kom igång

Kräver **Python 3.10 eller nyare**. Inga paket behövs.

```powershell
cd C:\Users\oskar\Projekt\SmartAlexa
python server.py
```

Öppna sedan <http://localhost:8000>. På Windows kan du också dubbelklicka `run.bat`.

Du hamnar automatiskt i **MOCK-läge** eftersom ingen API-nyckel är satt. Allt utom AI-svarens innehåll fungerar på riktigt. Avsluta med `Ctrl+C` – då tas en avslutningsbackup.

### Prova snabbt

1. Skapa ett projekt eller gå till fliken **Bilar** och skapa en bil med regnummer och årsmodell.
2. Skriv i chatten: `Bytte bromsskivor, 42000 km, 1200 kronor`. I MOCK-läge får du ett förslag med en **Spara som reparation**-knapp.
3. Klicka knappen – posten hamnar under Bromsar i trädet.
4. Klicka **Redigera** på posten, ändra kostnaden och spara. Den gamla versionen finns kvar i historiken.
5. Lägg till en anteckning, sök efter ordet i sidopanelen och titta på **Statistik**.
6. Skriv `senaste reparation på Volvon` i rutan **Testa Alexa-kommando** och klicka **Kör**.
7. Klicka **Ta backup nu**. ZIP:en hamnar i `backups/`.

---

## Använd Gemini

1. Skaffa en nyckel i [Google AI Studio](https://aistudio.google.com/api-keys).
2. Kopiera `.env.example` till `.env` och fyll i:

   ```env
   GEMINI_API_KEY=din_nyckel_här
   GEMINI_MODEL=gemini-3.8-flash
   ```

3. Starta om servern. Badget uppe till höger visar modellen, och `/api/health` innehåller `ai_status`.

`doctor.py` verifierar både nyckeln och att `GEMINI_MODEL` finns på kontot:

```bash
python doctor.py
```

**Integritet:** endast projektnamn, anteckningar och chatttext skickas till Gemini. Bilder och kvitton stannar på disken. `.env` är gitignorerad. Vid nätverksfel eller ogiltig JSON svarar appen med ett lägesmeddelande och fortsätter i MOCK-läge, så chatten fungerar även med dålig Wi-Fi.

Modellen kan bytas när som helst med `GEMINI_MODEL`. Adapterkoden ligger i `gemini.py`; `ai_provider.py` är den enda ingången resten av appen använder, så en annan leverantör kan läggas till senare.

---

## Konfiguration

Allt kan styras med miljövariabler eller i `.env`:

| Variabel | Standard | Betydelse |
| --- | --- | --- |
| `GEMINI_API_KEY` | tom | API-nyckel. Tom = MOCK-läge. |
| `GEMINI_MODEL` | `gemini-3.8-flash` | Modell att använda; verifieras vid start. |
| `GEMINI_TIMEOUT` | `20` | Sekunder innan anropet ges upp. |
| `AI_PROVIDER` | auto | `mock` eller `gemini`. Tom = auto baserat på nyckel. |
| `SMARTALEXA_MOCK` | auto | Sätt `1` för att tvinga MOCK även med nyckel. |
| `SMARTALEXA_DB` | `smartalexa.db` i projektmappen | Var databasen ligger. |
| `SMARTALEXA_HOST` | `127.0.0.1` | Adress servern lyssnar på. |
| `SMARTALEXA_PORT` | `8000` | Port. |
| `SMARTALEXA_MAX_HISTORY` | `12` | Antal senaste meddelanden som skickas till AI:n. |
| `SMARTALEXA_DATA_DIR` | `data/` bredvid databasen | Bilder och kvitton. |
| `SMARTALEXA_BACKUP_DIR` | `backups/` bredvid databasen | ZIP-backuper. |
| `SMARTALEXA_MAX_UPLOAD_BYTES` | `20971520` (20 MB) | Största tillåtna bilaga. |
| `SMARTALEXA_KEEP_BACKUPS` | `7` | Antal ZIP-backuper som behålls. |
| `SMARTALEXA_BACKUP_ON_EXIT` | `1` | Ta backup vid avstängning. |
| `SMARTALEXA_BACKUP_INTERVAL` | `0` | Minuter mellan tidsbackupar; `0` = av. |
| `SMARTALEXA_TOKEN` | tom | Valfri token för `/api/*` och `/alexa` (header `X-Token` eller `Bearer`). |
| `SMARTALEXA_TLS_CERT` / `SMARTALEXA_TLS_KEY` | tomma | Valfria certifikatfiler för HTTPS. |

---

## API:et

| Metod | Väg | Beskrivning |
| --- | --- | --- |
| `GET` | `/api/health` | Status, provider, modell, `ai_status`, databasväg. |
| `GET`/`POST` | `/api/projects` | Lista/skapa projekt. |
| `GET`/`DELETE` | `/api/projects/{id}` | Läs/ta bort projekt. |
| `POST` | `/api/projects/{id}/notes` | Spara anteckning. |
| `POST` | `/api/projects/{id}/systems` | Skapa systemgren. |
| `GET` | `/api/projects/{id}/stats` | Statistik för projekt/bil. |
| `GET`/`POST` | `/api/projects/{id}/nodes` | Trädet som platt lista med `nodes` och `systems`. |
| `GET`/`POST`/`DELETE` | `/api/cars`, `/api/cars/{id}`, `/api/cars/{id}/notes`, `/api/cars/{id}/nodes` | Motsvarande för bilar. |
| `GET`/`POST` | `/api/systems/{id}` | Byt namn/färg på system. |
| `DELETE` | `/api/systems/{id}` | Ta bort system; posterna flyttas till Övrigt. |
| `PUT` | `/api/nodes/{id}` | Redigera reparation (gammal version sparas). |
| `GET` | `/api/nodes/{id}/revisions` | Lista tidigare versioner. |
| `DELETE` | `/api/nodes/{id}` | Mjuk radering. |
| `POST` | `/api/nodes/{id}/restore` | Ångra radering. |
| `POST` | `/api/nodes/{id}/attachments` | Ladda upp fil (`multipart/form-data`, fält `file`). |
| `GET`/`DELETE` | `/api/attachments/{id}` | Hämta/ta bort bilaga. |
| `POST` | `/api/chat` | `{"project_id": 1, "message": "..."}` eller `{"car_id": 1, ...}`. Svarar med `reply`, `structured`, `mock`. |
| `POST` | `/api/chat/commit` | Spara AI-förslaget: `{"message_id": 7, "project_id": 1}` (eller `car_id`). |
| `GET` | `/api/search?q=bromsar` | Sök i projekt, anteckningar, noder och chatt. |
| `POST` | `/api/backup` / `GET /api/backups` | Skapa/lista ZIP-backuper. |
| `POST` | `/alexa`, `/voice` | Riktiga Alexa-requests (se intents nedan). |
| `POST` | `/api/alexa-simulate` | `{"utterance": "senaste reparation på Volvon"}` – returnerar även `speech`. |

Exempel med curl:

```bash
curl -X POST http://localhost:8000/api/chat \
  -H "Content-Type: application/json" \
  -d '{"project_id":1,"message":"Bytte olja"}'
```

---

## Data säkerhet: backup, återställning och export

```bash
python backup.py                  # skapa en ZIP manuellt
python restore.py backups/smartalexa-20260101-120000.zip --dry-run
python restore.py backups/smartalexa-20260101-120000.zip --target-db test.db --force
python exporter.py export.json --include-files
python importer.py export.json --dry-run
python importer.py export.json --force     # fyll i den databas SMARTALEXA_DB pekar på
```

För att importera till en annan databas: sätt `SMARTALEXA_DB=annat.db` (eller `$env:SMARTALEXA_DB = "annat.db"` i PowerShell) före kommandot. `restore.py` kontrollerar ZIP:ens sökvägar och kör `PRAGMA integrity_check` innan något skrivs. `--dry-run` ändrar ingenting. Import kräver en tom databas (eller `--force`).

Servern tar backup vid start, vid avstängning och – om `SMARTALEXA_BACKUP_INTERVAL` sätts – med jämna mellanrum. ZIP:en innehåller en konsistent databasögonblicksbild plus bilagorna. **Flytta en kopia då och då till USB eller OneDrive** – en backup på samma disk skyddar inte mot diskfel.

---

## Alexa och röst

`/alexa` tar emot vanlig Alexa JSON. Intents som stöds:

- `LaunchRequest` – hälsning och antal bilar.
- `AskAboutCar` – info om bil och senaste reparation.
- `LastRepair` – senaste reparationen med datum/kostnad.
- `LogRepair` – logga ny reparation med `car`, `title`, `system`, `km`, `cost`, `date`.
- `CreateProject` – skapa nytt projekt.
- `AMAZON.HelpIntent`, `AMAZON.CancelIntent`, `AMAZON.StopIntent`.

Testpanelen i webbgränssnittet använder `/api/alexa-simulate` och talar svaret högt om webbläsaren stöder det. Mikrofonknappen i chatten använder Web Speech API och kräver Chrome/Edge samt mikrofonbehörighet. Båda funktionerna fungerar på `localhost` utan Alexa-enhet.

Raspberry Pi:n ska bara känna igen wake-ord och skicka text till garagedatorn – den kör inte någon AI-modell.

---

## Förbereda installation på garagedatorn

Skripten finns redan men inget körs automatiskt på skoldatorn:

```powershell
powershell -ExecutionPolicy Bypass -File install.ps1 -DryRun
python doctor.py
```

`install.ps1` skapar `.env`, `data/` och `backups/`, kör testerna och kan valfritt registrera en daglig backupuppgift med `-ScheduleBackup`. Utan `-DryRun` görs ändringarna på den dator där du kör skriptet. Använd `run.bat` för att starta servern. När du väl flyttar till garagedatorn: `git pull`, fyll i `.env`, kör `doctor.py` och `run.bat`.

---

## Databasen

`smartalexa.db` skapas automatiskt. Tabellerna är:

- **projects** – projekt; bilar är projekt med en rad i **cars** (`registration`, `model_year`).
- **conversations**, **messages** – chatt. Meddelanden kan ha `structured_json` (AI-förslag) och `committed_node_id`.
- **notes** – anteckningar per projekt.
- **systems** – grenar med namn och färg. Fyra standardgrenar skapas per projekt.
- **nodes** – reparationer med `parent_id`, `system_id`, `performed_at`, `mileage_km`, `cost_sek`, `updated_at` och `deleted_at`.
- **node_revisions** – tidigare värden vid redigering.
- **attachments** – metadata; filerna ligger i `data/attachments/`.

Vid start lägger `init_db()` till saknade kolumner och tabeller i äldre databaser utan att ändra befintlig data. Skrivningar commitas direkt med WAL + `synchronous = FULL`; en reparation sparas i en transaktion och bilagor skrivs atomiskt.

---

## Filstruktur

```
SmartAlexa/
├── README.md            ← du läser den här
├── server.py            ← HTTP-server och endpoints
├── storage.py           ← SQLite: projekt, bilar, träd, chatt, redigeringar
├── ai_provider.py       ← gemensam ingång till AI:n
├── gemini.py            ← Gemini + mock, strukturerad JSON, anslutningskontroll
├── alexa.py             ← Alexa-intents och simulator
├── uploads.py           ← multipart och filtypkontroll
├── backup.py            ← ZIP-backup med rotation
├── restore.py           ← återställning med integritetskontroll
├── exporter.py          ← JSON-export
├── importer.py          ← JSON-import
├── doctor.py            ← hälsokontroll före installation
├── install.ps1          ← installationsförberedelser (-DryRun)
├── run.bat              ← starta servern på Windows
├── backup-daily.cmd     ← används av valfri schemalagd uppgift
├── run_all.py           ← kör alla kontroller
├── config.py            ← miljövariabler
├── test_smoke.py        ← 19 tester utan externa beroenden
├── .env.example         ← mall för API-nyckel och inställningar
├── data/                ← bilder och kvitton
├── backups/             ← ZIP-backuper
└── web/
    ├── index.html
    ├── app.js
    └── style.css
```

---

## Tester

```bash
python test_smoke.py -v
python run_all.py
```

Testerna använder en tillfällig databas och tvingar MOCK-läge, så din riktiga data påverkas aldrig. De täcker lagring, trädvalidering, redigering/historik, sök/statistik, chat-commit, Gemini-fallback, Alexa-intents, backup→restore, export→import och hela HTTP-flödet. `run_all.py` kör dessutom `py_compile` och `node --check web/app.js`.

---

## Begränsningar och felsökning

- **Ingen inloggning som standard.** Servern lyssnar bara på `127.0.0.1`. Sätt `SMARTALEXA_TOKEN` och/eller TLS innan den nås utanför datorn.
- **Port upptagen?** `SMARTALEXA_PORT=8001`.
- **`429 RESOURCE_EXHAUSTED`:** gratisnivåns kvot är slut. Vänta eller byt modell.
- **Fel modellnamn:** `doctor.py` visar om `GEMINI_MODEL` finns på kontot.
- **Konstiga tecken i terminalen:** kör `chcp 65001` eller Windows Terminal.
- **Bildinmatning stöds inte** av Gemini-gränssnittet här. Beskriv skärmdumpar i text i stället.
- **Röst kräver webbläsarstöd:** Chrome/Edge på `localhost`; taligenkänning fungerar inte i alla webbläsare.
- **Backup på samma disk:** kopiera ZIP:en utanför datorn regelbundet.
