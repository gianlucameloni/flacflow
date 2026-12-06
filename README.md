# FlacFlow

FlacFlow è un'applicazione web **self-hosted** per sistemare gli album FLAC acquistati
(OTOTOY, Bandcamp, HDtracks, Qobuz…) prima di metterli in libreria. Non è un gestore di libreria: è
uno strumento **ETL**.

```
 EXTRACT                     TRANSFORM                          LOAD
 scelgo una sottocartella →  regole del provider + modifiche →  export FLAC  (template)
 di /source = workspace      manuali nella tag grid             export MP3   (template + encoder)
                                                                 → pulizia del workspace, si ricomincia
```

Principi:

- **I file sorgente non vengono mai modificati.** Tag e copertine modificati vivono in un *overlay*
  nel database; i file nuovi vengono scritti solo all'export. L'unico codice che tocca la cartella
  sorgente è la pulizia finale (sposta / elimina), sempre dopo conferma.
- **Anteprima sempre**: regole ed export mostrano cosa cambierà prima di applicarlo.
- **Nessuna sovrascrittura silenziosa**: conflitti di percorso e file già presenti vanno confermati.
- **Tutto annullabile** nel workspace (`⌘Z` / `⇧⌘Z`, oppure `Ctrl`).

Documenti di progetto: `docs/DESIGN.md` (specifica), `docs/PLAN.md` (fasi di sviluppo).

## Come si usa

1. **Workspace** — si sceglie una sottocartella del volume sorgente (es. `Acquisti/2026-12 OTOTOY`):
   tutti i `.flac` al suo interno vengono letti e raggruppati in album. Un workspace alla volta; resta
   salvato anche dopo un riavvio del container.
2. **Provider e pipeline** — a ogni album si assegna il provider (c'è un suggerimento automatico) e si
   preme *Esegui pipeline*: compare il diff per traccia (tag aggiunti / modificati / rimossi, avvisi) e
   si applica.
3. **Tag grid** — editor tipo foglio di calcolo, per album oppure su «Tutte le tracce»: modifica in
   cella, selezione multipla con pannello laterale (`‹valori diversi›`), menu di colonna, strumenti
   (rinumera, tag da nome file, maiuscole/minuscole, totali), copertine, unione album / spostamento
   tracce. Le celle modificate sono evidenziate e il tooltip mostra il valore originale.
4. **Export** — si sceglie il profilo, le destinazioni (FLAC, MP3) e gli album, poi *Anteprima*: elenco
   sorgente → destinazione con errori bloccanti e avvisi. Poi *Esporta*, con avanzamento in tempo
   reale e report finale.
5. **Pulisci workspace** — lascia i file sorgente, li sposta nella cartella *Processati* oppure li
   elimina (doppia conferma con il numero di file). Il workspace viene svuotato e si ricomincia.

## Concetti

### Provider e pipeline Comune

Un **provider** rappresenta uno store e ha una **pipeline**: una lista ordinata di regole (anche vuota).
La **pipeline Comune** viene eseguita *dopo* quella del provider (se «usa pipeline Comune» è attivo)
e per gli album senza provider. Le regole lavorano solo sui tag dell'overlay: i nomi dei file di
output li decidono i template di export.

Il suggerimento automatico confronta la percentuale di file che corrispondono alle regex
«Tag da percorso» del provider, più 0,25 per ogni indizio soddisfatto (regex sul percorso dell'album,
valore di un tag, es. `COMMENT ~ bandcamp`).

Provider iniziali: OTOTOY, Bandcamp, HDtracks (regex `tag_from_path` sul nome file), Qobuz (vuoto).
La Comune iniziale normalizza i nomi dei tag, separa `3/12`, toglie suffissi come `(Album Version)`,
tiene solo i tag essenziali, calcola i totali e controlla i tag obbligatori.

### Tipi di regola

| Tipo | Cosa fa |
|---|---|
| `tag_from_path` | Ricava i tag da nome file o cartella con una regex a gruppi nominati (`disc`, `track`, `title`…); *solo se vuoto* o *sovrascrivi* |
| `normalize_keys` | Nomi dei tag in maiuscolo (`Artist` → `ARTIST`), fusione dei duplicati |
| `split_total` | `3/12` → `3` + `TRACKTOTAL=12` (idem per il disco); se il totale esiste ed è diverso: avviso |
| `strip_patterns` | Rimuove suffissi/testi (letterali o regex) dai tag scelti, es. `(192kHz24bit)` |
| `tag_whitelist` | Tiene solo i tag elencati (le copertine non sono tag) |
| `tag_blacklist` | Rimuove i tag elencati |
| `tag_replace` | Cerca e sostituisci con regex nei valori (tag specifici o `*`) |
| `tag_case` | Title Case / minuscolo / MAIUSCOLO / frase, con eccezioni; il testo CJK non viene toccato |
| `tag_set` | Imposta un tag con un valore che può essere un template, es. `{artist}`; *solo se vuoto* o *sovrascrivi* |
| `compute_totals` | `TRACKTOTAL` per disco e `DISCTOTAL` se mancanti |
| `pad_numbers` | Aggiunge o toglie gli zeri iniziali in `TRACKNUMBER` / `DISCNUMBER` |
| `picture_policy` | Tieni solo la front cover / rimuovi tutte / tieni tutte |
| `check_required` | Solo avvisi: tracce a cui mancano i tag indicati |
| `check_numbering` | Solo avvisi: tracce mancanti o duplicate per disco, totali incoerenti |

Ogni regola ha un form dedicato e un **test dal vivo** su un album del workspace.

### Template di export

Il template descrive il percorso di ogni file (senza estensione, che viene aggiunta).

| Elemento | Esempio | Significato |
|---|---|---|
| Variabile | `{album}` | Valore del tag (senza distinzione maiuscole/minuscole) o variabile derivata |
| Formato numerico | `{track:02}` | Zero-padding |
| Fallback | `{albumartist\|artist}` | Primo valore non vuoto |
| Condizionale | `{multidisc?Disc {disc}/}` | Testo incluso solo se la condizione è vera / non vuota; può contenere variabili |
| Negazione | `{!multidisc?…}` | Il contrario |
| Letterali | `[`, `]`, `(`, `-` | Testo normale; `{{` e `}}` per le graffe letterali |

Variabili derivate: `year` (prime 4 cifre di `DATE`), `disc`, `disctotal`, `track`, `tracktotal`,
`multidisc` (vero se l'album ha più dischi), `ext`, `provider`, `samplerate`, `bitdepth`.

Template predefinito e risultato:

```
{albumartist|artist}/{year?[{year}] }{album}/{multidisc?Disc {disc}/}{track:02}. {title}
→ Ryuichi Sakamoto/[1983] Coda/01. Coda.flac
→ Pink Floyd/[1979] The Wall/Disc 2/01. Hey You.mp3
```

- `{year?[{year}] }` aggiunge `[1983] ` solo se l'anno c'è.
- `{multidisc?Disc {disc}/}` crea la sottocartella `Disc N` solo per gli album con più dischi.

Ogni segmento di percorso viene **sanificato** (compatibile SMB/Windows): `/ \ : * ? " < > |` sono
sostituiti secondo una tabella configurabile, niente punti o spazi finali, massimo 255 byte; i segmenti
vuoti vengono eliminati. In Impostazioni → *Prova template* si può sperimentare con tracce reali.

### Profili di export e profili encoder

- **Profilo di export**: per ciascuna destinazione (FLAC, MP3) salva se è attiva di default, il
  template, la copertina (*come sorgente* oppure *max N px*), la qualità JPEG e se scrivere `cover.jpg`
  nella cartella dell'album; per l'MP3 anche il profilo encoder. Predefinito: «Standard»
  (FLAC con copertina originale, MP3 con copertina max 1000 px).
- **Profilo encoder MP3**: `lame` in VBR (`-V`, bitrate min/max), CBR o ABR, CRC, ID3v2.3 / 2.4,
  ID3v1 opzionale. Predefiniti: «V0 (default)» = `-V 0 -b 64 -B 320` e «CBR 320».

Come vengono scritti i file: FLAC = copia con riscrittura dei Vorbis comment e delle immagini (i
frame audio restano identici, MD5 di STREAMINFO invariato); MP3 = `ffmpeg | lame` (96/192 kHz → 48 kHz,
88,2/176,4 kHz → 44,1 kHz, 24 → 16 bit con dither), tag ID3 con mutagen. Ogni file è scritto in un
temporaneo e rinominato in modo atomico: un export interrotto non lascia file a metà.

### Avvisi e errori dell'anteprima di export

- **Errori bloccanti**: due tracce verso lo stesso file (confronto senza distinzione maiuscole/minuscole,
  come su SMB), tag obbligatori o segmenti di percorso vuoti, file sorgente cambiato o scomparso dopo il
  caricamento, radici di export non scrivibili o sovrapposte alla sorgente.
- **File già esistenti** a destinazione: si sceglie *salta* o *sovrascrivi* (con conferma).
- **Album scritto in più cartelle** (avviso non bloccante, in evidenza): succede per esempio quando una
  traccia ha un `ARTIST` con più valori e manca `ALBUMARTIST`, e `{albumartist|artist}` produce una
  cartella diversa. L'avviso elenca le cartelle e le tracce responsabili. Il rimedio è impostare
  `ALBUMARTIST` sull'album; quando il primo segmento del template usa solo `albumartist`/`artist` c'è il
  pulsante *Imposta ALBUMARTIST su tutto l'album* (usa il valore più frequente; annullabile con `⌘Z`).

### Pulizia del workspace

Dopo l'export, *Pulisci workspace* agisce solo sugli album esportati con successo:

| Modo | Effetto |
|---|---|
| **Lascia** | I file sorgente restano dove sono; il workspace viene svuotato |
| **Sposta in Processati** | Le cartelle degli album vengono spostate nella cartella Processati (default `_processati` dentro la sorgente), mantenendo la struttura relativa al workspace |
| **Elimina** | Cancellazione definitiva, con seconda conferma digitando il numero di file |

Una cartella viene spostata/eliminata per intero solo se ogni file audio al suo interno è stato
esportato (immagini, PDF, cue viaggiano con la cartella); altrimenti si toccano solo le tracce esportate.

### Impostazioni

- **Provider** — provider, pipeline e pipeline Comune.
- **Export** — profili di export, profili encoder, tabella di sanificazione dei nomi.
- **Generali** — regex delle cartelle disco (con prova dal vivo su nomi di esempio; deve contenere un
  gruppo `(?P<disc>…)`), nomi delle immagini considerate copertina quando i file non ne hanno una
  incorporata (default `cover, folder, front, albumart, album`), cartella Processati. Salvate nel
  database: la variabile `FLACFLOW_DISC_REGEX` fornisce solo il valore iniziale. **Le modifiche valgono
  dal prossimo caricamento di un workspace.**
- **Importa / esporta** — un unico file JSON (`{"format": "flacflow-settings", "version": 1, …}`) con
  provider e regole (Comune inclusa), profili encoder e di export, sanificazione e impostazioni
  generali. L'importazione valida tutto (regole, parametri, template, regex), mostra un'**anteprima**
  di cosa verrà aggiunto / sostituito / rimosso e poi applica in un'unica transazione (o niente).
  - **Unisci**: le voci con lo stesso nome vengono sostituite, quelle nuove aggiunte, il resto resta; la
    pipeline Comune viene sostituita solo se il file ne contiene (non vuota); la tabella di
    sanificazione viene unita.
  - **Sostituisci tutto**: provider e profili non presenti nel file vengono eliminati; gli album del
    workspace aperto assegnati a un provider eliminato restano senza provider.
- **Prova template** — editor di template con anteprima su tracce reali.

## Deploy su Unraid con Portainer

Volumi del container:

| Percorso nel container | Contenuto | Esempio Unraid |
|---|---|---|
| `/source` | Album acquistati (letti; scritti solo dalla pulizia) | `/mnt/user/Music/Acquisti` |
| `/export/flac` | Destinazione FLAC | `/mnt/user/Music/FLAC` |
| `/export/mp3` | Destinazione MP3 | `/mnt/user/Music/MP3` |
| `/config` | Database SQLite, copertine, miniature | `/mnt/user/appdata/flacflow` |

Variabili d'ambiente:

| Variabile | Default | Significato |
|---|---|---|
| `PUID` / `PGID` | `99` / `100` | Utente e gruppo con cui gira l'app (Unraid: `nobody:users`); `/config` viene assegnato a loro |
| `UMASK` | `002` | Permessi dei file creati (`002` → file 664, cartelle 775) |
| `MAX_ENCODERS` | `2` | Encoder MP3 in parallelo |
| `TZ` | — | Fuso orario, es. `Europe/Rome` |
| `ROOT_PATH` | vuoto | Solo se l'app è servita sotto un sotto-percorso dal proxy |
| `FLACFLOW_DISC_REGEX` | regex `CD1`/`Disc 2`/… | Valore iniziale della regex dischi (poi si cambia in Impostazioni → Generali) |

### Costruire l'immagine

L'immagine si chiama `flacflow:latest` e va costruita (non c'è un'immagine pubblica). Il contesto è la
radice del repository.

**Direttamente su Unraid** (terminale, con Docker):

```sh
git clone <url-del-repo> /mnt/user/appdata/flacflow-src && cd /mnt/user/appdata/flacflow-src
docker build -f Containerfile -t flacflow:latest .
```

**Su un altro computer + registry** (es. un registry locale o GHCR):

```sh
podman build -f Containerfile -t registry.example.lan/flacflow:latest .
podman push registry.example.lan/flacflow:latest
# su Unraid: in compose.yaml usare  image: registry.example.lan/flacflow:latest
```

(Per costruire per un'architettura diversa dalla macchina di build, es. Mac ARM → Unraid x86:
`--platform linux/amd64`.) L'immagine finale pesa circa 360 MB: Python 3.12, `lame`, `ffmpeg`
statico, nessun compilatore né `uv`.

### Stack in Portainer

1. In Portainer: *Stacks → Add stack*, incolla il contenuto di `compose.yaml` (oppure scegli
   *Repository* e punta a questo repository, decommentando la sezione `build:`).
2. Adatta i quattro volumi ai tuoi percorsi e, se serve, `PUID` / `PGID` (Unraid: `99` / `100`).
3. *Deploy the stack*; l'interfaccia è su `http://<ip-unraid>:8080`.

Il container ha un healthcheck (`/api/health`) già definito nel compose.

### Reverse proxy (Caddy)

**FlacFlow non ha autenticazione**: chiunque raggiunga la porta può leggere ed eliminare i file
montati. Tienilo solo nella LAN (o dietro una VPN) e, se vuoi un nome e HTTPS interno, usa un proxy:

```caddyfile
flacflow.example.lan {
    reverse_proxy <ip-unraid>:8080
}
```

Se Caddy serve l'app sotto un sotto-percorso, imposta `ROOT_PATH`. Lo streaming degli eventi
(avanzamento) usa Server-Sent Events: `reverse_proxy` di Caddy li gestisce senza opzioni particolari.

### Backup

- Copia `/config` (nell'esempio `/mnt/user/appdata/flacflow`): contiene database (impostazioni,
  provider, workspace corrente con le modifiche), copertine e miniature.
- In più, **Impostazioni → Importa / esporta → Scarica impostazioni** produce un file JSON portabile
  con la sola configurazione (provider, regole, profili, sanificazione, generali): ideale per
  versionarla o ripristinarla su un'installazione nuova. Il workspace corrente non è incluso.

## Sviluppo

Requisiti: `uv`, `ffmpeg`, `lame`, `flac`, Node 22 (`mise install` legge `mise.toml`), `podman` per
il container.

```sh
# libreria di esempio -> dev/source/Acquisti (idempotente; --force per rigenerarla)
uv run --project backend python scripts/make_samples.py

# backend (http://127.0.0.1:8000, stato in ./dev/config)
cd backend
uv sync
uv run uvicorn flacflow.main:app --reload

# frontend (http://localhost:5173, proxy di /api verso il backend)
cd frontend
mise exec -- npm install
mise exec -- npm run dev

# test / lint / type-check / build di produzione
cd backend && uv run pytest && uv run ruff check
cd frontend && mise exec -- npm run build     # tsc -b && vite build
```

Variabili d'ambiente (i default puntano a `./dev/...`): `FLACFLOW_SOURCE`, `FLACFLOW_EXPORT_FLAC`,
`FLACFLOW_EXPORT_MP3`, `FLACFLOW_CONFIG`, `MAX_ENCODERS`, `ROOT_PATH`, `FLACFLOW_DISC_REGEX`,
`FLACFLOW_STATIC` (frontend compilato; rilevato in automatico in `frontend/dist`).
Documentazione interattiva delle API: `/docs`.

### Container (podman)

```sh
podman build -f Containerfile -t flacflow:dev .
podman compose -f compose.dev.yaml up -d --build   # UI + API su http://localhost:8080
podman compose -f compose.dev.yaml down
```

`compose.dev.yaml` monta `./dev/source`, `./dev/export/*` e `./dev/config` e gira come root (`PUID=0`);
attenzione: la pulizia «sposta in Processati» modifica davvero `dev/source`.
Il container parte come root solo per applicare `PUID`/`PGID`/`UMASK` e subito dopo abbandona i
privilegi (`setpriv`).

### Note sulla tag grid

- I tag multi-valore si mostrano e si digitano come `a; b` (separatore `; `). Un valore che contiene
  `; ` (o spazi iniziali/finali) non può passare da questa forma testuale: la cella apre allora un
  editor a lista (un campo per valore); lo stesso editor è nel menu contestuale e nel pannello laterale.
  I valori vuoti non vengono mai salvati: un commit vuoto rimuove il tag.
- Gli album svuotati da un'unione / spostamento sono nascosti, non eliminati (l'annullamento li
  riporta).
- Incolla: un valore su più righe selezionate le riempie tutte; N valori scorrono dall'alto in basso
  sulle righe selezionate (o dalla riga attiva se ne è selezionata una).
