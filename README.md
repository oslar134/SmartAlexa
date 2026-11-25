# SmartAlexa – lokal prototyp

Det här är första steget mot en riktig AI-assistent i en Echo Dot 2. Just nu är det en **lokal prototyp som körs helt utan att du behöver installera något paket** – bara Python. Allt bygger på standardbiblioteket.

## Vad fungerar redan?

- Skapa, lista, välja och ta bort **projekt**.
- Chatta med AI:n inom ett projekt. Hela historiken sparas.
- Spara **anteckningar** per projekt; de skickas med som kontext till AI:n.
- AI:n får de senaste meddelandena som minne, så du kan lämna och återuppta ett projekt senare.
- Fungerar utan internet/API-nyckel via ett **MOCK-läge**, så du kan prova flödet direkt.
- En enkel webbgränssnitt på `http://localhost:8000`.
- Automatiska tester (`test_smoke.py`).

## Vad är INTE byggt ännu?

| Del | Status | Planeras i |
| --- | --- | --- |
| Alexa-skill för Echo Dot 2 | Stub på `/alexa` (501) | Fas 3 |
| Röst konversation med wake-ord (Raspberry Pi) | Stub på `/voice` (501) | Fas 5 |
| Spotify-styrning via OAuth | Ej byggt | Fas 4 |
| Tailscale Funnel / HTTPS utåt | Ej byggt | Fas 1 |
| Docker, backup-jobb, Linux på garage-datorn | Ej byggt | Fas 1 |

---

## Kom igång

Kräver **Python 3.10 eller nyare**. Inga `pip install`-kommandon behövs.

```bash
cd C:\Users\oskar\Projekt\SmartAlexa
python server.py
```

Öppna sedan <http://localhost:8000> i webbläsaren.

Du hamnar automatiskt i **MOCK-läge** eftersom ingen API-nyckel är satt. Det betyder att AI-svaren är förutsägbara exempeltexter, men allt annat – projekt, chatt, minne, anteckningar, lagring – fungerar på riktigt.

Avsluta servern med `Ctrl+C`.

### Prova snabbt

1. Skriv ett namn i rutan **Nytt projekt...** och klicka **Skapa**, t.ex. `Bevattning`.
2. Skriv ett meddelande i chattrutan och tryck `Enter`.
3. Lägg till en anteckning längst ner, t.ex. `Använd jordfuktighetssensor`.
4. Skicka ett till meddelande och se att svaret nämner både projektet och anteckningen.
5. Starta om servern och öppna sidan igen – historiken finns kvar i databasen.

---

## Använd riktig Gemini (gratis API)

1. Skaffa en nyckel i [Google AI Studio](https://aistudio.google.com/api-keys).
2. Kopiera `.env.example` till `.env` och fyll i:

   ```env
   GEMINI_API_KEY=din_nyckel_här
   GEMINI_MODEL=gemini-3.8-flash
   ```

   Appen läser `.env` automatiskt vid start – inget extra paket behövs.

3. Starta om servern. Badget uppe till höger ändras från `MOCK-läge` till `Gemini: gemini-3.8-flash`.

Du kan också sätta nyckeln direkt i terminalen:

**PowerShell:**
```powershell
$env:GEMINI_API_KEY = "din_nyckel_här"
python server.py
```

**Linux/macOS:**
```bash
GEMINI_API_KEY="din_nyckel_här" python server.py
```

### Om Gemini gratisnivån

- Gratis men med **kvoter per minut/dygn** (RPM/RPD). För en personlig assistent räcker det normalt. Vid överdriven användning får du `429`-fel och appen visar felet i chattgränssnittet.
- På gratisnivån får indata användas för att förbättra Googles produkter enligt villkoren. Betald nivå är den som garanterar att data inte används på det sättet.
- Modellen kan bytas när som helst med `GEMINI_MODEL`. Adapterkoden ligger i `gemini.py`, så ett byte till annan leverantör senare påverkar inte resten av appen.

---

## Konfiguration

Allt kan styras med miljövariabler (eller i `.env`):

| Variabel | Standard | Betydelse |
| --- | --- | --- |
| `GEMINI_API_KEY` | tom | API-nyckel. Tom = MOCK-läge. |
| `GEMINI_MODEL` | `gemini-3.8-flash` | Vilken Gemini-modell som används. |
| `GEMINI_TIMEOUT` | `20` | Sekunder innan anropet ges upp. |
| `SMARTALEXA_MOCK` | auto | Sätt `1` för att tvinga MOCK även med nyckel. |
| `SMARTALEXA_DB` | `smartalexa.db` i projektmappen | Var databasen ligger. |
| `SMARTALEXA_HOST` | `127.0.0.1` | Adress servern lyssnar på. |
| `SMARTALEXA_PORT` | `8000` | Port. Byt om 8000 är upptagen. |
| `SMARTALEXA_MAX_HISTORY` | `12` | Hur många senaste meddelanden som skickas till AI:n. |

---

## API:et

Allt som webbgränssnittet gör går också att göra via HTTP. Bra när Alexa-skillen senare kopplas på.

| Metod | Väg | Beskrivning |
| --- | --- | --- |
| `GET` | `/api/health` | Status, läge (mock/riktigt), databasväg. |
| `GET` | `/api/projects` | Lista projekt med antal meddelanden. |
| `POST` | `/api/projects` | Skapa projekt. Body: `{"name": "..."}` |
| `GET` | `/api/projects/{id}` | Projekt med meddelanden och anteckningar. |
| `DELETE` | `/api/projects/{id}` | Ta bort projekt och allt dess innehåll. |
| `POST` | `/api/projects/{id}/notes` | Spara anteckning. Body: `{"text": "..."}` |
| `POST` | `/api/chat` | Skicka meddelande. Body: `{"project_id": 1, "message": "..."}` |
| `POST` | `/alexa` | Reserverad för Alexa-skillen (501 i dagsläget). |
| `POST` | `/voice` | Reserverad för framtida Pi-klient (501 i dagsläget). |

Exempel:

```bash
curl -X POST http://localhost:8000/api/projects \
  -H "Content-Type: application/json" \
  -d '{"name":"Bevattning"}'

curl -X POST http://localhost:8000/api/chat \
  -H "Content-Type: application/json" \
  -d '{"project_id":1,"message":"Vilka sensorer behöver jag?"}'
```

PowerShell-motsvarighet:

```powershell
Invoke-RestMethod -Method Post -Uri http://localhost:8000/api/chat `
  -Body '{"project_id":1,"message":"Hej!"}' -ContentType application/json
```

---

## Databasen

`smartalexa.db` skapas automatiskt i projektmappen när servern startar. Den ignoreras av Git (se `.gitignore`). Tabellerna är:

- **projects** – `id`, `name`, `created_at`
- **conversations** – ett huvudsamtal per projekt (`project_id`, `title`)
- **messages** – `role` (`user`/`assistant`), `content`, `created_at`
- **notes** – anteckningar kopplade till projektet

Allt är vanlig text, så det går att läsa och exportera senare. Databasen använder SQLite WAL-läge.

**Backup:** stäng servern och kopiera `smartalexa.db` (samt eventuella `.db-wal`/`.db-shm`-filer) till en annan plats. När Docker och garage-datorn är på plats ersätts detta med ett automatiskt backup-jobb.

---

## Filstruktur

```
SmartAlexa/
├── README.md            ← du läser den här
├── server.py            ← HTTP-server och alla endpoints
├── storage.py           ← SQLite: projekt, samtal, meddelanden, anteckningar
├── gemini.py            ← Gemini-adapter + mock-läge
├── config.py            ← miljövariabler och inställningar
├── test_smoke.py        ← tester utan externa beroenden
├── .env.example         ← mall för API-nyckel
├── .gitignore
└── web/
    ├── index.html
    ├── app.js
    └── style.css
```

---

## Tester

```bash
python test_smoke.py -v
```

Testerna använder en tillfällig databas och tvingar MOCK-läge, så de påverkar aldrig din riktiga data. De kontrollerar både lagskiktet (projekt, anteckningar, historik) och hela HTTP-flödet (skapa projekt → spara anteckning → chatta → läsa tillbaka).

---

## Så hänger prototypen ihop med hela planen

1. **Fas 1 – grunden ✅ (den här prototypen):** kärna, projekt, minne, webb-UI, SQLite, Gemini-adapter.
2. **Fas 2 – garage-datorn:** Linux Mint, Docker Compose, Tailscale Funnel för HTTPS, automatisk backup. Flytta samma kod dit med `git pull`.
3. **Fas 3 – Echo Dot 2:** svensk Alexa-skill som skickar transkriberad text till `/alexa`. Samma funktionsanrop som `/api/chat` används, så historiken delas med webb-UI:t. Reprompter löser Alexas ca 8-sekundersgräns.
4. **Fas 4 – Spotify:** OAuth-inloggning via webb-UI:t, krypterad refresh-token i databasen, verktyg för `spela`, `pausa`, `nästa`, `sök`, `kö`. Echo-doten kan vara Spotify Connect-mål. Kräver Premium.
5. **Fas 5 – Raspberry Pi:** `/voice` får wake-ord, Whisper (tal→text) och TTS (text→tal). Använder samma backend och samma projekt – då kan du prata fritt utan att säga "Alexa, fråga ...".

Poängen med hybriden är att **allt skrivs till samma databas oavsett var samtalet började**. Ett meddelande från Doten fortsätter i webbläsaren och tvärtom.

---

## Flytta vidare till garage-datorn (senare)

När du är redo:

```bash
git add .
git commit -m "Lokal prototyp av SmartAlexa-kärnan"
git push
```

På garage-datorn:

```bash
git pull
python server.py
```

Sen kan du lägga till Docker, Tailscale Funnel och Alexa-skillen steg för steg utan att skriva om kärnan.

---

## Begränsningar och felsökning

- **Ingen inloggning ännu.** Servern lyssnar som standard bara på `127.0.0.1`, alltså bara från den här datorn. Publicera den inte på internet förrän Tailscale Funnel + skill-ID-validering är på plats.
- **`Port 8000 upptagen?`** Sätt `SMARTALEXA_PORT=8001`.
- **`429 RESOURCE_EXHAUSTED` från Gemini:** gratisnivåns kvot är slut. Vänta lite, byt till `gemini-3.5-flash-lite`, eller gå till betald nivå.
- **Konstiga tecken i terminalen (Windows):** kör `chcp 65001` eller använd Windows Terminal.
- **Databasen låst:** se till att bara en serverprocess kör åt gången.
- **Rösten fungerar inte i prototypen:** det är väntat. `/alexa` och `/voice` är medvetna platshållare tills fas 3 och 5.
