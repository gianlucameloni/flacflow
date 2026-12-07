# FlacFlow — Design

> Stato: **v1.1** — v1.0 implementata; §12 aggiunge qualità e validazione (vedi `docs/PLAN.md`, fasi 6–9).

## 1. Obiettivo

FlacFlow è uno strumento **ETL** per album FLAC acquistati, non un gestore di libreria:

```
 EXTRACT                     TRANSFORM                          LOAD
 scelgo una sottocartella →  regole del provider + modifiche →  export FLAC  (template)
 di /source = workspace      manuali nella tag grid             export MP3   (template + encoder)
                                                                 → pulizia workspace, si ricomincia
```

Sostituisce il flusso attuale:

| Oggi | FlacFlow |
|---|---|
| `rename_FLACs.sh --from <STORE>` | Template di export (i nomi file derivano dai tag) + regole di parsing del **Provider** se i tag mancano |
| Tag Editor 2 | **Tag grid** (editor tipo foglio di calcolo) |
| `sanitize_FLACs.sh` | Regole di pulizia del **Provider** / pipeline **Comune** |
| To MP3 Converter 2 | **Export MP3** con profilo encoder |

Principi:

1. **Gli originali non vengono mai modificati.** Tutte le trasformazioni vivono in un *overlay* (DB). I file nuovi vengono scritti solo all'export, nelle destinazioni.
2. **Anteprima sempre.** Regole ed export calcolano un piano (diff / elenco file da scrivere) visibile prima di applicarlo.
3. **Nessuna sovrascrittura silenziosa.** Conflitti di percorso (tra file dello stesso export o con file già presenti a destinazione) vengono mostrati e richiedono una scelta esplicita.
4. **Tutto annullabile** nel workspace (undo/redo).
5. **Nessun tag perso per errore**: nomi tag case-insensitive; `X/Y` diviso salva `Y` in `*TOTAL`.

## 2. Volumi

```
/source      (rw)  es. "Acquisti". Letto per caricare un workspace; scritto SOLO dalla pulizia
                   (elimina), sempre dopo conferma.
/export/flac (rw)  radice di export FLAC
/export/mp3  (rw)  radice di export MP3
/config      (rw)  SQLite, impostazioni, copertine dell'overlay, file temporanei
```

## 3. Workspace

### 3.1 Ciclo di vita

```
 [vuoto] ──Apri──► CARICATO ──► (regole / modifiche, undo/redo) ──Export──► ESPORTATO ──Pulisci──► [vuoto]
```

- **Apri**: browser di cartelle su `/source`; scelgo una sottocartella (es. `Acquisti/2026-12 OTOTOY`). Le altre cartelle non vengono toccate né lette.
- **Caricamento**: scansione ricorsiva di tutti i `.flac` sotto la cartella scelta. Per ogni traccia salvo nel DB: percorso, dimensione/mtime, info stream (sample rate, bit depth, canali, durata), **tag originali** e **copertine originali** (blob per hash in `/config/pictures/`). Lo stato corrente parte uguale all'originale.
- Un solo workspace attivo alla volta, **persistente**: se il container si riavvia ritrovo il lavoro com'era.
- **Pulisci**: dopo l'export compare un dialog con due scelte: *lascia i file sorgente* (l'album esce solo dal workspace) / *elimina* (seconda conferma con il numero di file). La cartella "Processati" è stata eliminata (v1.1, §12.5): per sapere cosa è già stato fatto c'è il segno "già esportato" nel browser delle cartelle. In tutti i casi gli album puliti escono dal workspace.

### 3.2 Raggruppamento in album

La sottocartella può contenere artisti, album o file sparsi a qualunque profondità. Regole:

- Un **album** è una cartella che contiene direttamente `.flac`, oppure una cartella le cui sottocartelle con audio hanno nomi da disco (`CD1`, `Disc 2`, `Disk 02`… regex configurabile): in quel caso le sottocartelle sono **dischi** dello stesso album e, se `DISCNUMBER` manca, lo si propone dal nome.
- Nella GUI si possono **unire** due album o **spostare** tracce tra album (correzione manuale del raggruppamento).

### 3.3 Overlay e storico

- Ogni modifica (regola applicata, edit manuale, copertina) è un **changeset** con valori prima/dopo per traccia → undo/redo illimitato nel workspace.
- Pulsante "Ripristina originale" per traccia/album.
- All'export si verifica che i file sorgente non siano cambiati (size/mtime) dal caricamento.

## 4. Provider e regole

### 4.1 Modello

- **Provider** (OTOTOY, Bandcamp, HDtracks, Qobuz, …): creato/modificato in GUI, ha una **pipeline** = lista ordinata di regole, anche vuota.
- **Pipeline Comune**: eseguita *dopo* quella del provider; ogni provider ha uno switch "usa pipeline Comune" (default on).
- Il provider si assegna **per album**, con suggerimento automatico (§4.4); "applica a tutti gli album del workspace" per il caso comune (cartella di acquisti di un solo store).

### 4.2 Tipi di regola (v1)

Le regole lavorano solo sui **tag** dell'overlay: i nomi dei file di output sono decisi dai template di export (§6).

| Tipo | Parametri | Note |
|---|---|---|
| `tag_from_path` | regex con gruppi nominati applicata a nome file e/o nome cartella; modalità *solo se vuoto* / *sovrascrivi* | Gruppi = nomi tag (`disc`→DISCNUMBER, `track`→TRACKNUMBER, `title`, …). Sostituisce le logiche di `rename_FLACs.sh` quando i tag mancano o sono sbagliati. |
| `normalize_keys` | — | Chiavi in maiuscolo (`Artist`→`ARTIST`), fusione duplicati. |
| `split_total` | TRACK, DISC | `3/12` → `3` + `TRACKTOTAL=12`. Se `*TOTAL` esiste ed è diverso: avviso, non sovrascrive. |
| `strip_patterns` | lista pattern (letterali o regex), tag su cui agire (default TITLE) | Ex lista suffissi `(192kHz24bit)`, `(Album Version)`… |
| `tag_whitelist` | lista tag da tenere | Case-insensitive. Le copertine non sono tag: regola separata. |
| `tag_blacklist` | lista tag da rimuovere | |
| `tag_replace` | tag (o `*`), regex find, replace | |
| `tag_case` | tag, modalità (Title Case, lower, UPPER, Sentence), eccezioni | |
| `tag_set` | tag, valore (template §6.1 ammesso), *solo se vuoto* / *sovrascrivi* | Es. `ALBUMARTIST={artist}` se mancante. |
| `compute_totals` | — | Calcola TRACKTOTAL per disco e DISCTOTAL dall'album se mancanti. |
| `pad_numbers` | 0 / 2 cifre | Valore dei tag TRACKNUMBER/DISCNUMBER (non dei nomi file). |
| `picture_policy` | tieni solo front cover / rimuovi tutte / tieni tutte | |
| `check_required` | lista tag obbligatori | Solo avvisi. |
| `check_numbering` | — | Tracce mancanti/duplicate per disco, totali incoerenti. Solo avvisi. |

**Seed iniziale**:
- Provider **OTOTOY**: `tag_from_path` sul nome file `^(?P<disc>\d+)_(?P<track>\d+)_(?P<title>.+)$` (solo se vuoto).
- Provider **Bandcamp**: `tag_from_path` `^.+? - .+? - (?P<track>\d+) (?P<title>.+)$` (solo se vuoto).
- Provider **HDtracks**: `tag_from_path` `^(?P<track>\d+) - (?P<title>.+)$` (solo se vuoto).
- Provider **Qobuz**: pipeline vuota.
- **Comune** (= `sanitize` corretto): `normalize_keys`, `split_total`, `strip_patterns` con la lista attuale, `tag_whitelist` (ALBUM, ALBUMARTIST, ARTIST, DATE, DISCNUMBER, DISCTOTAL, TITLE, TRACKNUMBER, TRACKTOTAL), `check_required` (stessa lista).

### 4.3 Esecuzione

`Esegui pipeline` (su album selezionati o tutto il workspace) → anteprima diff per traccia (tag aggiunti/modificati/rimossi + avvisi) → *Applica* crea un changeset. Le regole sono funzioni pure `(album) → modifiche`: niente I/O, facili da testare.

### 4.4 Suggerimento provider

Per ogni provider: percentuale di file dell'album che corrispondono alle regex `tag_from_path` + indizi opzionali (regex sul percorso, valore di un tag, es. `COMMENT ~ bandcamp`). Si propone il punteggio più alto; l'utente conferma.

## 5. Tag grid (sostituto di Tag Editor 2)

Vista principale. Due modalità, commutabili in qualunque momento dalla schermata Workspace:

- **Per album**: lista album → griglia delle tracce dell'album scelto.
- **Tutte le tracce**: un'unica griglia con tutti i file audio del workspace (colonne album/percorso incluse, raggruppamento per album attivabile, con righe di intestazione album mostrabili o nascoste — nascoste: le tracce restano ordinate per album ma senza divisori —, filtro testuale e per album). Selezione, modifica in blocco, menu colonna, strumenti ed esecuzione della pipeline funzionano su qualunque selezione, anche trasversale a più album. Le operazioni "per disco/per album" (rinumera, calcola totali) vengono eseguite separatamente per ciascun album coinvolto.

Le funzionalità della griglia sono identiche nelle due modalità:

- **Righe** = tracce, raggruppate per album/disco. **Colonne** = nome file originale (sola lettura) + unione dei tag presenti + copertina. Colonne fisse: disco, traccia, titolo, artista. Colonne mostrabili/nascondibili e riordinabili.
- **Selezione multipla** (click, shift, cmd/ctrl, tutto).
- **Pannello laterale** della selezione: un campo per tag; `‹valori diversi›` se differiscono; scrivere imposta il valore su tutte le righe selezionate; cestino per rimuovere il tag dalle selezionate.
- **Menu intestazione colonna**: *Cancella tag* (tutte / selezionate), *Rinomina tag*, *Imposta valore*, *Maiuscole/minuscole*, *Cerca e sostituisci*.
- **Modifica in cella** (doppio click/Invio, Tab/frecce).
- **Copia/incolla di celle** in stile foglio di calcolo, per qualunque colonna modificabile **inclusa la copertina**: ⌘C su una cella (o su più righe) copia i valori; ⌘V incolla nella colonna della cella attiva su tutte le righe selezionate — un solo valore riempie tutte le righe, N valori su N righe vengono distribuiti in ordine, più colonne si incollano a partire dalla colonna attiva. Si può incollare in una colonna diversa da quella di origine (es. ARTIST → ALBUMARTIST). All'interno dell'app il copia/incolla conserva i valori esatti (multi-valore, immagini); verso/da altre app si usa testo TSV. Un incolla = un changeset.
- **+ Colonna** per tag custom, con autocompletamento (GENRE, COMPOSER, LABEL, ISRC, …).
- **Strumenti**: rinumera tracce (per disco, ordine della griglia), tag da nome file (pattern), maiuscole/minuscole su più campi, calcola totali.
- **Copertina**: miniatura per traccia; pannello con dimensioni/peso/formato/tipo; aggiungi (upload o `cover.jpg`/`folder.jpg` trovati nella cartella sorgente), sostituisci, rimuovi, applica a tutte le tracce dell'album.
- **Evidenziazione**: celle diverse dall'originale colorate; tooltip con il valore originale.
- Ogni modifica è subito un changeset (undo/redo `⌘Z`/`⇧⌘Z`): non serve "Salva" perché gli originali non vengono toccati.

## 6. Export

Due **destinazioni**, attivabili indipendentemente a ogni export:

| | FLAC | MP3 |
|---|---|---|
| Cartella base | configurabile nel profilo (default `/export/flac`) | configurabile nel profilo (default `/export/mp3`) |
| Template percorso | configurabile | configurabile |
| Copertina | come sorgente / max N px | come sorgente / max N px |
| Audio | stream copiato byte per byte (solo metadati riscritti) | encoder con profilo (§6.3) |

Preset per la dimensione massima della copertina: **500, 600, 800, 1000, 1200, 1400, 1600, 3000 px** (lato maggiore, proporzioni mantenute, mai ingrandita), JPEG qualità 90 (configurabile). Opzione per destinazione: scrivere anche `cover.jpg` nella cartella dell'album (default off).

### 6.1 Template

Sintassi:

| Elemento | Esempio | Significato |
|---|---|---|
| Variabile | `{album}` | Valore del tag (case-insensitive) o di una variabile derivata |
| Formato numerico | `{track:02}` | Zero-padding |
| Fallback | `{albumartist\|artist}` | Primo valore non vuoto |
| Condizionale | `{multidisc?Disc {disc}/}` | Testo incluso solo se la condizione è vera/non vuota; può contenere variabili |
| Negazione | `{!multidisc?…}` | |
| Letterali | `[`, `]`, `(`, `-`… | Testo normale; `{{` e `}}` per graffe letterali |

Variabili derivate: `year` (prime 4 cifre di DATE), `disc`, `disctotal`, `track`, `tracktotal` (numeri, anche se il tag era `3/12`), `multidisc` (vero se l'album ha più di un disco: DISCTOTAL > 1 o più valori distinti di DISCNUMBER), `ext`, `provider`, `samplerate`, `bitdepth`.

Esempi:

```
{albumartist|artist}/{year?[{year}] }{album}/{multidisc?Disc {disc}/}{track:02}. {title}
→ Ryuichi Sakamoto/[1983] Coda/01. Coda.mp3
→ Pink Floyd/[1979] The Wall/Disc 2/01. Hey You.mp3
```

L'estensione viene aggiunta automaticamente. Sanificazione per segmento (compatibile SMB/Windows): caratteri `/ \ : * ? " < > |` sostituiti secondo una tabella configurabile (default `:`→` -`, `/`→`-`, altri rimossi), niente punti/spazi finali, massimo 255 byte. I segmenti vuoti vengono eliminati.

Nella GUI l'editor del template mostra un'**anteprima dal vivo** su tracce reali del workspace.

### 6.2 Piano di export

`Anteprima export` → elenco dei file da scrivere (sorgente → destinazione FLAC / MP3). Errori bloccanti:
- due tracce verso lo stesso percorso;
- tag necessari al template mancanti (es. `{title}` vuoto) → segnalati per traccia.

File già esistenti a destinazione: segnalati, con scelta esplicita per l'esecuzione: *salta* / *sovrascrivi* / *annulla*.

### 6.3 Encoder MP3

Profilo di default (= impostazioni attuali di To MP3 Converter 2):

| Parametro | Valore |
|---|---|
| Pipeline | `ffmpeg` (decodifica) → `lame` (codifica), in pipe |
| Modalità | VBR `-V 0`, min 64 kbps (`-b 64`), max 320 kbps (`-B 320`) |
| CRC | off |
| Canali | come sorgente |
| Sample rate | come sorgente fino a 48 kHz; 88.2/176.4 kHz → 44.1 kHz, 96/192 kHz → 48 kHz |
| Bit depth | 24 → 16 bit con dither |
| Tag | ID3v2.4 UTF-8, niente ID3v1 |

Altri profili si possono creare (es. CBR 320). Mappatura dei tag: `TRACKNUMBER`+`TRACKTOTAL` → `TRCK` `3/12`, `DISCNUMBER`+`DISCTOTAL` → `TPOS`, `DATE` → `TDRC`, `ALBUMARTIST` → `TPE2`, ecc. I tag non standard vanno in `TXXX`.

### 6.4 Esecuzione

- Job in background, `MAX_ENCODERS` encoder in parallelo, avanzamento in tempo reale (SSE): per file, per album, totale; annullabile.
- Ogni file viene scritto in un file temporaneo nella stessa cartella di destinazione e poi rinominato in modo atomico. Un export interrotto non lascia file a metà.
- FLAC: copia → riscrittura completa dei Vorbis comment e delle immagini secondo l'overlay (mutagen) → rename.
- Report finale: file scritti / saltati / in errore. Poi si offre la pulizia del workspace (§3.1).

### 6.5 Profili di export

Il profilo salva template, opzioni copertina ed encoder per entrambe le destinazioni (es. "Standard", "Auto"). All'export si sceglie il profilo e quali destinazioni attivare.

## 7. Schermate

1. **Workspace**: vuoto → browser cartelle di `/source` → *Apri*. Se caricato: interruttore **Per album / Tutte le tracce**. *Per album*: lista album (copertina, artista, album, anno, n. tracce/dischi, formato, provider, avvisi). *Tutte le tracce*: griglia unica (§5). La scelta è ricordata.
2. **Album / tag grid** (§5), con barra: provider, *Esegui pipeline*, undo/redo, avvisi.
3. **Export**: scelta profilo e destinazioni → anteprima → esecuzione con avanzamento → report → pulizia.
4. **Impostazioni**:
   - Provider e pipeline (editor regole con test su tracce del workspace);
   - Profili di export (editor template con anteprima);
   - Profili encoder;
   - Generali: regex dischi, nomi delle immagini di copertina, tabella di sanificazione dei caratteri.
   - Import/export delle impostazioni in JSON (backup, versioning).

## 8. Architettura

```
backend/   Python 3.12, FastAPI, uv
  flacflow/
    api/            router REST + SSE
    core/
      scan.py       scansione + raggruppamento album/dischi
      tags.py       wrapper mutagen: FLAC/Vorbis in lettura e scrittura, MP3/ID3 in scrittura
      overlay.py    stato corrente, changeset, undo/redo
      rules/        un modulo per tipo di regola, funzioni pure
      template.py   parser/renderer dei template + sanificazione
      export/       planner, writer FLAC, encoder MP3, copertine (Pillow)
      jobs.py       coda job, ProcessPoolExecutor, eventi
    db/             SQLModel + SQLite (WAL), migrazioni Alembic
  tests/            pytest; FLAC sintetici generati con ffmpeg in fixture
frontend/  React 19, Vite, TypeScript, TanStack Table + Query, Tailwind
Containerfile   multi-stage: node:22 build → python:3.12-slim + ffmpeg + lame
compose.yaml    deploy (Portainer/Unraid); compose.dev.yaml per lo sviluppo con podman
```

- `core/` non dipende da FastAPI.
- Entrypoint del container: applica `PUID`/`PGID`/`UMASK` (default 99/100/002) e poi lancia uvicorn come quell'utente.
- **Dietro Caddy**: nessuna autenticazione; l'app usa URL relativi e funziona alla radice di un (sotto)dominio (`flacflow.lan { reverse_proxy unraid:8080 }`). SSE è compatibile con il reverse proxy di Caddy senza configurazione aggiuntiva. Variabile `ROOT_PATH` opzionale per servirla sotto un path.

## 9. Sviluppo locale (Mac + Podman)

- Backend: `uv run uvicorn flacflow.main:app --reload` con variabili d'ambiente che puntano a cartelle locali (`./dev/source`, `./dev/export/...`, `./dev/config`).
- Frontend: `npm run dev` (Vite con proxy verso il backend).
- Integrazione: `podman build -f Containerfile` + `podman compose -f compose.dev.yaml up`.
- `scripts/make_samples.py`: genera un finto "Acquisti" con album di test (OTOTOY multi-disco con nomi `1_01_…`, Bandcamp, HDtracks hi-res 96/24, struttura mista, tag sporchi tipo `Artist=`, `3/12`, suffissi `(Album Version)`).

## 10. Fuori ambito (v1)

Libreria/gestione collezione, MusicBrainz/AcoustID, download dagli store, autenticazione, formati sorgente diversi da FLAC, export in formati diversi da FLAC/MP3.

## 11. Assunzioni (confermate)

1. Un solo workspace attivo alla volta (persistente ai riavvii).
2. Si esporta tutto il workspace o un sottoinsieme di album selezionati; la pulizia riguarda solo gli album esportati.
3. I file non FLAC nella cartella sorgente (`.jpg`, `.pdf` booklet, `.cue`, `.log`) vengono ignorati, tranne le immagini proposte come copertina. La copia dei "file extra" nell'export è rimandata a una versione futura.
4. Nell'export FLAC l'audio non viene mai ricodificato (niente conversione 24→16 o di sample rate).
5. Interfaccia in italiano; codice, commenti, nomi API e messaggi di commit in inglese.

## 12. Estensioni v1.1 — qualità e validazione

Decise il 2026-12-06. Principio comune: le analisi **leggono** soltanto. Lavorano sulle sorgenti in sola lettura o su file temporanei in `/config/tmp`, che vengono cancellati alla fine. I risultati restano in cache nel DB, indicizzati per traccia e per size/mtime della sorgente.

### 12.1 Controllo di integrità

- Dopo il caricamento del workspace parte in background un job che verifica ogni FLAC con `flac -t`. Il comando decodifica tutto il file e confronta l'audio con l'MD5 scritto nello STREAMINFO. I processi in parallelo sono al massimo `MAX_ENCODERS`. Il job si può rilanciare a mano su album o tracce.
- Ogni traccia ha uno di questi stati: **ok** / **corrotto** (errore di decodifica o MD5 diverso; si mostra il messaggio) / **non verificabile** (MD5 assente nello STREAMINFO, ma decodifica riuscita) / *in corso*.
- Nella UI lo stato compare come badge nella lista album e come colonna (nascosta di default) nella griglia. C'è anche un filtro "solo problemi".
- **Export**: una traccia corrotta è un errore bloccante nel piano. L'utente può forzare l'export della singola traccia, e la forzatura resta registrata nel report. Una traccia non verificabile genera solo un avviso. Se il controllo non è ancora terminato, il piano lo segnala con un avviso.

### 12.2 Analisi spettrale e autenticità hi-res

- Lo spettrogramma si genera su richiesta per una traccia, come PNG prodotto con `ffmpeg showspectrumpic` (scala log, legenda) e messo in cache. Si apre dal menu contestuale o dal pannello laterale.
- Un'analisi automatica, lanciata su richiesta per una traccia, un album o tutto il workspace, calcola tre cose (numpy, finestre su più punti del brano):
  - **frequenza di taglio**: la frequenza più alta con energia significativa sopra il rumore di fondo;
  - **bit effettivi**: per i file a 24 bit, se gli 8 bit meno significativi sono sempre zero (cioè un 16 bit "imbottito");
  - **verdetto** con livello di confidenza, tra questi:
    - *hi-res autentico* (contenuto oltre 22–24 kHz);
    - *probabile upsampling da 44.1/48 kHz* (taglio netto a circa 22/24 kHz in un file a 88.2 kHz o più);
    - *probabile sorgente lossy* (taglio a circa 16/19/20 kHz);
    - *falso 24 bit*.
- Il verdetto è un'indicazione, non una certezza: la UI lo dice chiaramente. I risultati compaiono come badge per album e traccia. Non bloccano mai nulla.

### 12.3 ReplayGain

- È un'opzione di ogni destinazione nel profilo di export: **off** (default) / **traccia** / **traccia + album**.
- Il calcolo segue ReplayGain 2.0 (EBU R128, riferimento −18 LUFS) con `ffmpeg ebur128` sulla sorgente FLAC:
  - il guadagno di traccia viene dalla loudness integrata della traccia, il picco dal true peak;
  - il guadagno d'album viene dalla loudness integrata di tutte le tracce dell'album messe in sequenza (concat), non dalla media dei valori delle singole tracce.
- I valori calcolati sono messi in cache.
- Tag scritti:
  - **MP3**: `TXXX:REPLAYGAIN_TRACK_GAIN`, `TXXX:REPLAYGAIN_TRACK_PEAK`, e `…ALBUM_GAIN/PEAK` se è attivo il guadagno d'album;
  - **FLAC**: i Vorbis comment equivalenti.
- I tag ReplayGain si aggiungono al momento dell'export e quindi non passano dalla whitelist della pipeline. Se l'overlay contiene già dei tag ReplayGain e l'opzione è attiva, vengono sostituiti; se l'opzione è *off*, restano quelli dell'overlay.
- L'audio non viene mai modificato: niente `--scale` e niente mp3gain.

### 12.4 Validazione

**A. Verifica automatica dopo l'export.** È attiva di default e si può disattivare nel profilo. Dopo aver scritto un file, l'app lo rilegge e controlla:
- **FLAC**: `flac -t` va a buon fine, l'MD5 dell'audio è uguale a quello della sorgente, e tag e immagini riletti sono identici all'overlay (più l'eventuale ReplayGain);
- **MP3**: si decodifica per intero senza errori, la durata coincide con la sorgente entro la tolleranza dovuta a encoder delay e padding, i frame ID3 riletti corrispondono alla mappatura attesa, e la versione ID3 e l'assenza di ID3v1 sono quelle del profilo;
- **esito**: ogni elemento del report ha lo stato *verificato* / *verifica fallita* (con dettaglio). Un file con verifica fallita non conta come esportato ai fini della pulizia.

**B. Schermata "Confronto".** Serve a verificare il funzionamento dello strumento rispetto al flusso precedente.
- **Riferimento**: uno o più file MP3, FLAC, Ogg Opus (`.opus`) o AAC in MP4 (`.m4a`), caricati dal browser oppure scelti in sola lettura nelle cartelle delle destinazioni (`/export/mp3`, `/export/flac`, la terza destinazione Opus/AAC). L'AAC ADTS grezzo (`.aac`) non è accettato: non ha tag né copertina e non è prodotto da FlacFlow. Si può scegliere anche un'intera cartella, cioè un album.
- **Abbinamento** alle tracce del workspace: per tag (album + disco + traccia, poi titolo con confronto approssimato), con la durata come criterio di riserva. L'utente può correggerlo a mano.
- **Export in memoria**: per ogni coppia FlacFlow esegue l'export della traccia con il profilo scelto in un file temporaneo, cancellato dopo il confronto.
- **Cosa si confronta, fianco a fianco con le differenze evidenziate**:
  - *Formato*: per l'MP3 versione/layer, sample rate, canali, modalità stereo, CBR/VBR/ABR, bitrate medio, durata, numero di frame, CRC e i dati del LAME tag (versione dell'encoder, qualità `-V`, lowpass, bitrate minimo, encoder delay/padding). Per il FLAC sample rate, bit, canali, durata e MD5 audio. Per Opus codec, canali, sample rate originale dell'header, pre-skip, guadagno di output, bitrate medio dell'audio ed encoder; per l'AAC profilo, sample rate, canali e bitrate medio dell'audio (senza tag e copertina). Il LAME tag riguarda solo l'MP3.
  - *Tag*: versione ID3, Vorbis comment (FLAC e Opus) o atomi MP4 (AAC), ogni frame o campo (uguale / diverso / solo in uno dei due), codifica del testo, presenza di ID3v1 o APEv2.
  - *Copertina*: presenza, formato, dimensioni, peso, tipo, e se è identica (hash) o solo simile (hash percettivo).
  - *Audio*:
    - per il FLAC, MD5 uguale o diverso;
    - per l'MP3, entrambi decodificati e allineati (gapless dal LAME tag, poi cross-correlazione), con differenza di loudness (LUFS) e di picco, livello del residuo del *null test* tra i due, fedeltà di ciascuno rispetto alla sorgente FLAC (SNR del residuo), frequenza di taglio e grafico dello spettro medio dei due file e della sorgente.
    - per Opus e AAC, la stessa procedura dell'MP3: ogni file è decodificato da ffmpeg e ricampionato alla frequenza comune (quella dell'export, ≤ 48 kHz) prima dell'SNR, quindi il file Opus a 48 kHz e la sorgente a 44,1 kHz sono confrontabili. Il pre-skip dell'Opus e il priming dell'AAC (1024-2112 campioni) sono assorbiti dal decoder quando l'header è corretto e, altrimenti, dalla cross-correlazione (finestra ±4096 campioni).
  - *Tag* di Opus e AAC: riportati agli stessi campi normalizzati del FLAC con l'inversa della mappatura dell'export (`atoms_to_tags`: `trkn`/`disk` come «n/totale», atomi `----:com.apple.iTunes:*` col nome nudo, ReplayGain in maiuscolo). La copertina è `METADATA_BLOCK_PICTURE` (Opus) o `covr` (AAC, senza tipo: la prima vale come frontale).
  - *Verdetto* per traccia: **equivalente** (impostazioni coincidenti e fedeltà rispetto alla sorgente entro una soglia) / **differenze nei metadati** / **differenze audio**, con le cause principali.
- **Riepilogo** per album, esportabile in JSON.

Soglie del verdetto, per codec (`verdict.CODEC_TOLERANCES`, e per il bitrate `fmt.BITRATE_TOLERANCE_PCT`):

| Codec | Tolleranza ΔSNR | Tolleranza loudness | Impostazioni critiche |
|---|---|---|---|
| MP3 | 1,0 dB | 0,2 LU | modalità, qualità `-V`, bitrate, sample rate, canali |
| AAC | 1,5 dB | 0,2 LU | profilo, sample rate, canali, bitrate medio entro il 15% |
| Opus | 2,0 dB | 0,3 LU | canali, bitrate medio entro il 15% |

Per Opus e AAC il modo (VBR/CBR) e la qualità non si leggono dal file, quindi il bitrate medio dell'audio fa da indicatore. Le soglie sono più larghe perché questi codec non conservano la forma d'onda: l'SNR rispetto alla sorgente dipende dall'encoder e dal segnale più che per l'MP3 (per l'Opus può restare vicino a 0 dB anche con un file corretto), e il livello decodificato varia leggermente tra gli encoder. Per un riferimento Opus o AAC valgono le impostazioni della destinazione Opus/AAC del profilo; se il suo codec è l'altro, si usano i valori predefiniti del codec del riferimento (Opus VBR 160 kbps, AAC CBR 256 kbps) con le opzioni di copertina e ReplayGain della destinazione.

Due MP3 codificati dalla stessa sorgente non saranno mai identici bit per bit, perché il dither e le eventuali versioni diverse di lame li fanno divergere. Per questo il confronto audio si basa sulla fedeltà rispetto all'originale e non sull'uguaglianza dei byte.

### 12.5 Storico degli export e pulizia semplificata

Decisa il 2026-12-06.

**Storico persistente.** Lo storico sopravvive alla chiusura del workspace. Per ogni file scritto da FlacFlow registra:
- destinazione (FLAC o MP3) e percorso relativo;
- dimensione, mtime e sha256, calcolato durante la scrittura;
- data e id dell'esecuzione;
- identità della traccia sorgente: percorso relativo in `/source`, MD5 dell'audio dallo STREAMINFO, dimensione;
- cartella del workspace da cui è stato esportato.

Lo storico si consulta e si sfoltisce da *Impostazioni → Storico export*. Si può dimenticare una singola esecuzione o tutto.

**Segno "già esportato".** Il browser delle cartelle di `/source` mostra per ogni cartella un badge con la data dell'ultimo export, ad esempio "esportato il 06/12". Se il segno è parziale lo indica, per esempio "3/5 album". Anche la lista album del workspace mostra se l'album era già stato esportato e quando.

**Riesportare verso percorsi diversi.** Quando un album viene riesportato, il planner cerca nello storico gli export precedenti della stessa traccia sorgente: prima per percorso, poi per MD5 dell'audio se la cartella è stata spostata o rinominata. Per ogni destinazione, i file precedenti in un percorso **diverso** da quello nuovo diventano *export precedenti in altri percorsi*.
- Di default **restano dove sono**.
- Nell'anteprima, una sezione apposita li elenca per destinazione. Ci sono due interruttori, "Elimina i vecchi FLAC in percorsi diversi" ed "Elimina i vecchi MP3 in percorsi diversi" (default spento), e la scelta si può fare anche file per file.
- Un vecchio file viene eliminato solo se è ancora identico a quello scritto da FlacFlow, cioè con la stessa dimensione e lo stesso sha256. Altrimenti risulta "modificato dopo l'export" e non è eliminabile.
- L'eliminazione avviene solo **dopo** che il nuovo file è stato scritto e verificato. Le cartelle rimaste vuote vengono rimosse fino alla radice della destinazione, esclusa. Anche il `cover.jpg` vecchio segue la stessa regola.
- Le stesse informazioni finiscono nel report dell'esecuzione.

Se il percorso nuovo coincide con quello vecchio vale il comportamento già esistente: il file risulta presente, e l'utente sceglie se saltarlo o sovrascriverlo con conferma.

**Pulizia.** Restano due modalità, *Lascia* ed *Elimina*. "Sposta in Processati" e la relativa impostazione vengono rimossi. Un'importazione di impostazioni che contiene ancora `processed_dir` lo ignora con un avviso. Gli album che hanno tracce **forzate** (§12.1) possono solo essere lasciati: *Elimina* è disattivato.

### 12.6 Cartelle di export configurabili

Decisa il 2026-12-06. Sostituisce le radici fisse `/export/flac` e `/export/mp3`.

- **Radici consentite.** I volumi in cui l'app può scrivere sono dichiarati con `FLACFLOW_EXPORT_ROOTS`: percorsi del container separati da virgola. Il default è `/export/flac,/export/mp3`, per compatibilità con le installazioni esistenti. Si può anche montare un unico volume (es. `/mnt/user/Music:/export`) e dichiarare `FLACFLOW_EXPORT_ROOTS=/export`.
- **Cartella base per destinazione nel profilo di export.** FLAC e MP3 hanno ciascuno la propria cartella base, che deve stare dentro una delle radici consentite. Si sceglie con un browser di cartelle limitato alle radici, e la cartella viene creata se non esiste.
  - Le due cartelle base **possono coincidere**, ad esempio `/export/Musica` per entrambe. Possono anche essere annidate l'una nell'altra.
  - I template restano distinti per destinazione, quindi nome e struttura dei file si definiscono separatamente.
  - Default dei profili esistenti: FLAC → `/export/flac`, MP3 → `/export/mp3`.
- **Destinazioni condivise.** Se FLAC e MP3 producono lo stesso percorso a meno dell'estensione non c'è conflitto. Se producono esattamente lo stesso percorso, il che può succedere solo con template che forzano l'estensione, è un errore bloccante. Se entrambe le destinazioni devono scrivere `cover.jpg` nella stessa cartella, viene scritto una sola volta.
- **Sicurezza.** Ogni cartella base deve essere esterna a `/source`, a `/config` e alla cartella del workspace. Il controllo non confronta solo i percorsi, ma usa anche dispositivo e inode (`samefile` risalendo le cartelle). Così viene intercettato anche il caso in cui lo stesso disco di Unraid è montato due volte con nomi diversi, ad esempio `/mnt/user/Music` su `/export` e `/mnt/user/Music/Acquisti` su `/source`.
- **Storico, export precedenti, pulizia dei temporanei e rimozione delle cartelle vuote** usano la cartella base effettiva di ogni file. Per questo lo storico salva il percorso assoluto nel container. Un profilo modificato non rende "orfani" i file già esportati: la loro rimozione resta limitata alla cartella base in cui erano stati scritti.

### 12.7 Archiviazione degli originali

Decisa il 2026-12-06. Serve a conservare gli acquisti "così come sono arrivati", separati dai FLAC e MP3 processati.

- **Radici d'archivio.** `FLACFLOW_ARCHIVE_ROOTS` è un elenco di volumi dedicati, separati da virgola, ad esempio `/mnt/user/Music/Originali → /archive`. Nessuna radice è configurata di default. Nelle impostazioni generali si sceglie la **cartella d'archivio** dentro una radice, con lo stesso browser di cartelle usato per gli export. Valgono gli stessi controlli di sovrapposizione del §12.6, anche per identità (st_dev/st_ino): la cartella non può stare dentro `/source`, `/config`, il workspace o una cartella base di export, né contenerli.
- **Pulizia.** Le modalità diventano tre: *Rimuovi dal workspace* / **Archivia originali** / *Elimina sorgenti e rimuovi*.
  - Se è configurata una cartella d'archivio, *Archivia originali* è preselezionata.
  - Sposta la cartella sorgente dell'album senza modificarla. La struttura resta quella relativa alla cartella del workspace: `Acquisti/2026-12 OTOTOY/Night Signals` → `<archivio>/2026-12 OTOTOY/Night Signals`.
  - Se il nome esiste già, aggiunge un suffisso ` (2)`. Con radici su dischi diversi fa copia, verifica e solo dopo cancella. Poi rimuove le cartelle rimaste vuote fino alla cartella del workspace, che non viene toccata.
  - Valgono le stesse regole di idoneità della pulizia: album esportati e verificati, non modificati dopo l'export.
  - Gli album con tracce **forzate** possono essere archiviati, perché spostarli non distrugge nulla.
- **Storico.** Registra la nuova posizione degli originali, così badge ed export precedenti riconoscono l'album con certezza, senza ricorrere all'abbinamento MD5 "probabile". Il report della pulizia elenca origine e destinazione di ogni spostamento.

## 13. Roadmap v1.2

Decisa il 2026-12-06, in ordine di priorità. Valgono sempre i principi del §1: ETL e non libreria, anteprima sempre, originali intoccabili salvo pulizia esplicita.

1. **Archiviazione degli originali** (§12.7).
2. **Import di archivi ZIP.**
   - Il browser di `/source` mostra anche i file `.zip`. *Apri come workspace* verifica lo ZIP (CRC, protezione dallo zip-slip, nessun symlink) e lo estrae in un'area di staging configurabile (`FLACFLOW_STAGING`, default `/config/staging`), con un controllo preventivo dello spazio libero.
   - Il workspace lavora sui file estratti e lo ZIP resta intatto.
   - Dopo la pulizia, i file estratti vengono sempre cancellati. Elimina e Archivia agiscono sullo **ZIP**.
   - Nello storico la sorgente è registrata come `percorso dello zip!percorso interno`.
3. **Regole di normalizzazione e coerenza.**
   - `normalize_unicode`: NFC sempre; NFKC opzionale, solo per i caratteri latini e i numeri a larghezza piena; pulizia degli spazi doppi e di quelli a inizio o fine valore.
   - `check_consistency`: segnala i valori diversi tra le tracce di uno stesso album per i campi d'album (ALBUM, ALBUMARTIST, DATE, DISCTOTAL, GENRE…) e propone come correzione il valore più frequente.
   - Il planner normalizza in NFC anche i percorsi di export.
4. **Regola `split_feat`.** Riconosce gli artisti ospiti in ARTIST: `feat.`, `ft.`, `featuring`; anche `with` e `&` se attivati. Modalità:
   - spostarli nel titolo come «(feat. X)»;
   - spostarli in un tag ARTISTS multi-valore lasciando in ARTIST solo l'artista principale;
   - solo avviso.

   Ha anteprima come ogni regola.
5. **Costruttore visuale dei pattern.** Nell'editor di `tag_from_path` si parte da un nome file d'esempio del workspace e si selezionano le sue parti assegnandole a un tag. L'app genera la regex con i gruppi nominati e mostra subito l'anteprima sugli altri file dell'album.
6. **Nuovi acquisti e notifiche.**
   - Un controllo periodico di `/source` segnala le cartelle e gli ZIP nuovi: badge nell'header e apertura come workspace con un clic.
   - Notifiche a fine export, a errore e ai nuovi acquisti tramite ntfy, Gotify o webhook generico, configurabili.
7. **File extra nell'export FLAC.** Un'opzione del profilo indica quali estensioni copiare accanto all'album (default: nessuna, quindi gli extra sono spenti e si abilitano per profilo; selezionabili `pdf`, `cue`, `log`, `txt`, `jpg`, `png`; la migrazione 0017 svuota l'elenco dei profili esistenti). I file non vengono rinominati, salvo la sanificazione del nome. Valgono le stesse regole di conflitto e storico degli altri file.
8. **Manifest di provenienza.** Un'opzione del profilo FLAC scrive `flacflow.json` nella cartella dell'album con: provider, cartella sorgente, data, versione di FlacFlow, MD5 dell'audio e sha256 di ogni file, riepilogo delle regole applicate. È incluso nella verifica e nello storico.
9. **Verifica degli export.** Un job ricontrolla i file già esportati confrontandoli con size e sha256 dello storico, su tutto lo storico o su un'esecuzione. Gli stati possibili sono integro / modificato / mancante. È un controllo di sola lettura dei file scritti da FlacFlow, non una funzione di libreria.
10. **Acquisto doppio.** Il planner segnala, come avviso non bloccante, le tracce il cui audio (MD5) risulta già esportato da un'altra sorgente, ad esempio un album ricomprato.
11. **Altri formati.** Una terza destinazione opzionale Opus o AAC, pensata per il telefono, con il proprio profilo encoder, cartella base e template. In più, una playlist `.m3u8` per album, opzionale per ogni destinazione.

Esclusa: l'integrazione con MusicBrainz e l'arricchimento automatico dei metadati, rimandati.

### 13.9-13.11 Decisioni di implementazione

- Verifica degli export: colonne `audit_state`, `audit_at`, `audit_detail` su `HistoryFile` (ultimo risultato per file) e riepilogo dell'ultima verifica nell'impostazione `audit_last`. Stati `intact | modified | missing | outside`; modalità `quick` (size + mtime, sha256 solo se l'mtime differisce) e `full` (sempre sha256). Job `AuditManager` con lo stesso `ProcessGate`, SSE `audit.*`, evento di notifica `audit_problems`. Non parte durante un export e viceversa.
- Acquisto doppio: `Track.audio_md5` (STREAMINFO, `""` se tutto zeri, `NULL` per i workspace precedenti, riempito al primo uso) contro `HistoryFile.src_md5` (indicizzato), escludendo lo stesso percorso sorgente e gli originali archiviati da FlacFlow (`core/duplicates.py`). Il piano espone `duplicates` e aggiunge le frasi a `warnings`; la lista album espone `duplicate`.
- Terza destinazione: id `opus`, con `codec` `opus | aac`. Le impostazioni dell'encoder stanno nel blocco JSON `ExportProfile.opus` (migrazione 0016, disattivata di default) e non in un profilo encoder, perché c'è un solo codec per volta. Cartella base di default = quella dell'MP3. ReplayGain: `R128_TRACK_GAIN`/`R128_ALBUM_GAIN` (Q7.8, −23 LUFS) per Opus, `----:com.apple.iTunes:replaygain_*` per AAC. Niente file extra né manifest su questa destinazione. Il Confronto accetta anche riferimenti Opus e AAC (12.4-B).
- Playlist: opzione `playlist` di ogni destinazione, elemento `kind=playlist` del piano, dell'export e dello storico, trattato come il manifest per gli export precedenti.


## 14. Revisione stateless e roadmap v1.3

Decisa il 2026-12-07. FlacFlow carica, modifica ed esporta: nessuna funzione dipende da ciò che è stato fatto in passato. Lo stato che resta tra un acquisto e l'altro è solo configurazione (provider, regole, profili, impostazioni, notifiche) più lo storico, che è informativo. Dove questa sezione contraddice §3.3, §12.5, §12.7, §13.6, §13.9 e §13.10, vale questa sezione.

### 14.1 Il workspace è una sessione

- Overlay, changeset, analisi (integrità, spettro, ReplayGain in cache) e sessioni di Confronto restano nel database mentre si lavora, quindi sopravvivono a un riavvio del container.
- Vengono scartati quando il workspace si chiude o dopo la pulizia che segue l'export. Chiudere un workspace con modifiche non esportate chiede conferma ("Scarta le modifiche").
- Al prossimo caricamento della stessa cartella si riparte dai file originali.

### 14.2 Export senza storico

- I conflitti si decidono solo guardando la destinazione: se il file esiste, si sceglie fra salta e sovrascrivi (con conferma), come oggi.
- Si rimuovono gli *export precedenti in altri percorsi* (§12.5): sezione dell'anteprima, interruttori, eliminazione, abbinamento MD5 "probabile". Per riorganizzare export già fatti c'è *Applica struttura* (§14.7).
- Si rimuovono i badge "già esportato" del browser di `/source` e della lista album.
- La pulizia (Lascia / Archivia / Elimina) non legge lo storico. Gli spostamenti dell'archivio finiscono nel report e, come informazione, nello storico.

### 14.3 Controllo delle destinazioni al caricamento

Sostituisce l'avviso di acquisto doppio basato sullo storico (§13.10). Parte al caricamento del workspace come job in background (barra dei job) e si ripete quando cambiano profilo o template.
- **Percorso già occupato.** Per ogni album e destinazione attiva, il percorso calcolato dal template contiene già file: badge "Già presente in FLAC/MP3/…" sull'album, con l'elenco.
- **Stesso audio altrove (solo FLAC).** Nella cartella del primo livello del template (di solito l'artista) si cercano FLAC con lo stesso MD5 audio dello STREAMINFO. Si legge solo l'header, con un limite di file per album. Badge "Probabile doppione" con il percorso trovato.
- Avvisi non bloccanti, ricalcolati e mostrati di nuovo nell'anteprima di export. Nulla viene salvato oltre la vita del workspace.

### 14.4 Verifica cartella

Sostituisce la *Verifica export* basata sugli hash dello storico (§13.9).
- Si sceglie una cartella dentro le radici di export. Il job controlla ogni file audio: `flac -t` per i FLAC, decodifica completa con ffmpeg per MP3, Opus e AAC, segnalando gli errori.
- Controlla anche i tag obbligatori (configurazione di `check_required`) e la presenza della copertina.
- Se nella cartella dell'album c'è un `flacflow.json`, confronta dimensione e sha256 dei file con il manifest. È un'informazione che viaggia con i file, non memoria dell'app.
- Il risultato è un report scaricabile (JSON). Le colonne `audit_*` di `HistoryFile` si eliminano.

### 14.5 Storico solo informativo

- Elenco consultabile di esecuzioni e file scritti, nella pagina Export. Nessuna funzione lo legge per decidere qualcosa.
- *Svuota storico* (con conferma) ed eliminazione della singola esecuzione restano.
- Nuova impostazione: conservazione massima in giorni (default 90; 0 = senza limite). Le voci più vecchie si eliminano all'avvio e una volta al giorno.

### 14.6 Nuovi acquisti senza memoria

- Un acquisto è una cartella o uno ZIP con FLAC presente in `/source` (stessi livelli di §13.6), stabile da qualche secondo. Non si guarda lo storico: ciò che è in `/source` è da processare, e la pulizia o l'archiviazione lo tolgono.
- Gli acquisti già annunciati si ricordano solo in memoria (si elimina la tabella `SeenPurchase`). Dopo un riavvio si manda una sola notifica riassuntiva: "N acquisti da processare".

#### Decisioni di implementazione (fase 15)

- Modifiche non esportate (§14.1): una traccia conta se il suo overlay (tag, copertine, raggruppamento) è diverso da quello dell'ultimo export riuscito della traccia nel workspace (confronto del digest salvato in `ExportItem`, solo item verificati, o scritti se la verifica era spenta), oppure, se non è mai stata esportata, se tag o copertine sono diversi dagli originali. Non si confrontano date: un annulla che riporta allo stato esportato azzera il conteggio. `GET /api/workspace` e la lista album espongono `unexported_changes`; `DELETE /api/workspace` risponde 409 (`code: unexported_changes`) finché il client non passa `discard=true` (dialog «Scarta le modifiche»). Alla chiusura vanno via anche la cache ReplayGain, il controllo delle destinazioni e la sessione di Confronto; dopo la pulizia dell'export (anche parziale) si scartano la cache ReplayGain, il Confronto e il controllo delle destinazioni, che riparte per gli album rimasti.
- Export senza storico (§14.2): `make_plan` e il runner non importano più lo storico; spariscono `previous_exports`, `delete_previous`, `ExportRun.previous_report` e i badge. Le voci di `HistoryFile` sovrascritte restano segnate (`removed_at`) solo come informazione.
- Controllo delle destinazioni (§14.3): `core/dest_check.py`, un job per volta con stato in memoria. Usa `make_plan` per i percorsi (stesso template, sanificazione e maiuscole reali). Cartella dell'album = percorso comune delle tracce (o ognuna se non c'è); «già presente» elenca fino a 12 file e il totale (visita limitata a 5000 voci). Doppioni: solo FLAC, indice MD5 → percorsi della cartella del primo livello del template, al massimo 2000 FLAC per cartella cercata (`MAX_FLAC_SCAN`), con `truncated` quando il limite scatta; i file dentro la cartella dell'album sono esclusi. Parte al caricamento con il primo profilo e le sue destinazioni attive; `POST /api/destination-check` è idempotente per firma (profilo, template, base, destinazioni, sanificazione) e l'anteprima mostra l'esito solo se la firma coincide (altrimenti `stale`). Gli avvisi entrano anche in `warnings` dell'anteprima, senza cambiare il token.
- Verifica cartella (§14.4): `core/folder_check.py`, endpoint `/api/folder-check`. Estensioni `.flac .mp3 .opus .m4a`. I tag obbligatori sono l'unione dei `tags` delle regole `check_required` abilitate della pipeline Comune, altrimenti `TITLE, ARTIST, ALBUM`. La copertina è presente se incorporata o se c'è un'immagine con un nome di copertina nella cartella. Il report è in memoria (nessuna tabella) e scaricabile; l'evento di notifica resta `audit_problems`, con nuovo testo. La migrazione 0018 elimina `audit_*` da `HistoryFile` e le impostazioni `audit_last` e `purchases_baseline_done`.
- Storico (§14.5): `core/history.py` contiene solo registrazione, elenco, eliminazione e conservazione (`history_retention_days`, default 90, in `general` dell'export delle impostazioni; potatura all'avvio, ogni 24 ore e al salvataggio). Un test statico vieta ad altri moduli di leggere `HistoryFile`/`HistoryRun`.
- Acquisti (§14.6): stato in memoria (`PurchaseWatcher`), niente baseline. Il primo passaggio dopo l'avvio manda una notifica `purchases_new` con `summary` («N acquisti da processare»); i passaggi successivi notificano i nuovi come prima. *Ignora* vale fino al riavvio. La migrazione 0018 elimina `SeenPurchase`.

### 14.7 Applica struttura

Nuova voce *Strumenti → Applica struttura*.
- Si sceglie una cartella dentro le radici di export e un template: quello di una destinazione di un profilo, oppure uno scritto al momento.
- Per ogni file audio (FLAC, MP3, Opus, M4A) si leggono i tag e si calcola il nuovo percorso con lo stesso motore dei template, sanificazione compresa. `multidisc` e i totali derivano dai tag (`DISCTOTAL`) o dal numero di dischi trovati per album (stesso album e album artist nella stessa cartella).
- Anteprima vecchio → nuovo con selezione per file e per album. Sono esclusi i file già al loro posto, quelli con variabili mancanti (elencati a parte) e i conflitti (anche solo di maiuscole/minuscole).
- I file collegati seguono l'album quando la sua cartella corrisponde a una sola cartella nuova: copertine, extra, `flacflow.json`. Le playlist `.m3u8` si riscrivono con i nuovi percorsi.
- Lo spostamento è una rinomina sullo stesso filesystem. Fra filesystem diversi si copia, si verifica e poi si elimina. Le cartelle rimaste vuote si rimuovono fino alla cartella scelta, esclusa.
- Job con report; nello storico solo come informazione.

#### Decisioni di implementazione (fase 16)

- Codice: `core/restructure.py` (scansione, piano, file collegati, job), `api/restructure_routes.py` (`/api/restructure`: `preview`, avvio, `cancel`, `report`, `template-check`), pagina `Strumenti` (`/tools`) con `RestructurePanel`. Un solo job per volta, stato in memoria; non parte durante un export o una verifica cartella (e viceversa).
- Guard: la cartella deve stare in una radice di export. Le radici di riferimento si rifiutano con un messaggio proprio (sola lettura, §14.13); sorgente, configurazione, workspace, radici d'archivio e staging passano dal `Guard` (`dir_problem`). Durante l'esecuzione ogni cartella di destinazione è risolta con `realpath` (un collegamento che esce dalla cartella scelta blocca il file) e ricontrollata. I collegamenti simbolici non si seguono e non si spostano.
- Tag: stessi lettori del Confronto (`read_tags`), con i frame ID3 riportati ai nomi Vorbis (`TIT2`→`TITLE`, `TXXX:x`→`X`, `TRCK`, `TPOS`, ...). `multidisc` e il disco usano `album_is_multidisc` sull'insieme dei file con stesso album artist (o artist) e album in tutta la cartella scelta, non solo nella stessa cartella: un album su `CD1`/`CD2` resta un album. Un file senza tag `ALBUM` forma un gruppo con la sua cartella. Provider, frequenza e profondità: provider vuoto, il resto dal file.
- Esclusioni: tutti gli errori di `render_output` (tag obbligatori `title` e `track`, segmenti vuoti, valori che spariscono dopo la sanificazione) finiscono in «variabili mancanti». Conflitto = chiave NFC + `casefold` già occupata da un file che non si sposta, da una cartella, oppure richiesta da un altro file spostato (entrambi esclusi). Un file il cui nuovo percorso è il vecchio percorso di un altro file in movimento non è un conflitto: l'esecuzione procede a passate e rimanda il file finché il posto non si libera; uno scambio ciclico fallisce senza sovrascrivere. Le cartelle che differiscono solo per maiuscole sono un avviso.
- Anteprima come job: `POST /api/restructure/preview` avvia la scansione in background (annullabile, nella barra dei lavori con i file letti) e risponde 202; il piano si legge con `GET /api/restructure/preview` a lavoro finito (409 mentre gira, 400 con l'errore, 404 se annullata o già usata). I tag si leggono con un pool di `MAX_ENCODERS` thread (ordine dei risultati deterministico). L'avvio usa il piano memorizzato e rifà solo l'elenco dei file per il controllo del token; il piano si usa una volta. Analisi, spostamento, export e Verifica cartella si escludono a vicenda (409).
- Token: sha256 di radice, template, tabella di sanificazione e dell'inventario (percorso, dimensione, mtime di ogni file, cartelle, collegamenti). L'avvio ricalcola il piano e risponde 409 se il token non coincide; i file scelti devono essere fra quelli spostabili.
- File collegati: una cartella con audio li porta con sé se tutti i suoi file audio si spostano in una sola cartella nuova. Una cartella senza audio proprio (l'album sopra `CD1`/`CD2`) li porta se tutto l'audio sotto di lei è dello stesso album e si sposta, nel genitore comune delle nuove cartelle (non la radice scelta). Un file collegato che troverebbe il posto occupato resta dov'è. Le playlist `.m3u8` (UTF-8) e `flacflow.json` si riscrivono con percorsi relativi aggiornati, anche per i file collegati spostati insieme; se non si leggono si spostano così come sono. Una playlist che resta nella sua cartella non si tocca.
- Esecuzione: `os.rename`; su `EXDEV` copia in un file temporaneo nella cartella di destinazione, verifica dimensione e sha256 della copia, la pubblica con `os.replace` e solo dopo elimina l'originale (copia non verificata: si elimina la copia, l'originale resta). Prima di ogni spostamento si controlla che la destinazione non esista (se non è lo stesso file con maiuscole diverse) e che il file sorgente sia ancora quello dell'anteprima. Le cartelle vuote si tolgono solo risalendo dalle cartelle svuotate dal lavoro, fino alla cartella scelta esclusa.
- Storico: nessuna migrazione. Una `HistoryRun` con `destinations = ["restructure"]` e `workspace_rel` = la cartella; un `HistoryFile` per file spostato (`destination = "restructure"`, `dest_path` = nuovo percorso assoluto, `src_rel` = vecchio). L'elenco espone `kind` e `restructured`. Si scrive solo da `core/history.py`: nessuna funzione lo legge.

### 14.8 FLAC ridotto

Quarta destinazione, `flac_lite`, spenta di default, con cartella base, template, copertina, ReplayGain e playlist propri come le altre.
- Frequenza massima 44,1 o 48 kHz secondo la famiglia (88,2/176,4 → 44,1; 96/192 → 48, come per gli MP3), profondità massima 16 bit con dither, ricampionamento con soxr. Si possono scegliere i limiti (per esempio solo 16 bit).
- I file già entro i limiti si trattano come nella destinazione FLAC (metadati riscritti, audio identico). Livello di compressione configurabile (default 8).
- Verifica dopo la scrittura con `flac -t`.

### 14.9 Avviso ai media server

Dopo un export riuscito, FlacFlow chiede una scansione ai server configurati.
- Navidrome (API Subsonic `startScan`), Jellyfin (`/Library/Media/Updated` con i percorsi, oppure refresh completo), Plex (`/library/sections/{id}/refresh?path=`).
- Per ogni server: quali destinazioni lo attivano e la mappatura dei percorsi (prefisso nel container → prefisso sul server) per le scansioni parziali.
- Credenziali in sola scrittura e fuori dall'export delle impostazioni, come per le notifiche. Pulsante *Prova*. Un errore è un avviso nel report e una notifica, mai un errore dell'export.

#### Decisioni di implementazione (fase 17)

- Migrazione 0019, unica per tutta la fase: colonna JSON `exportprofile.flac_lite` (`{}` = tutti i default, destinazione spenta, quindi i profili esistenti non cambiano), colonna `exportrun.media_report` (JSON, nullable) e tabella `mediaserver`.
- FLAC ridotto (§14.8): id `flac_lite` in `DESTINATIONS` (ordine flac, mp3, opus, flac_lite), `FlacLiteConfig` con `limit_rate`, `limit_depth` e `compression` (0-8, default 8). Estensione `.flac`, etichetta «FLAC ridotto». Cartella base di default `flac_lite` dentro una radice, solo se non contiene né sta dentro i default di FLAC e MP3 (`Settings.lite_default_base`); altrimenti nessun default: il profilo attivo senza cartella è rifiutato e l'anteprima risponde «Scegli una cartella base per FLAC ridotto». Regola generale `nested_problems`: la cartella base di una destinazione attiva non sta dentro quella di un'altra né la contiene (uguali = destinazione condivisa, ammesso); vale nel salvataggio del profilo e nel piano, per tutte le destinazioni (la regola prima non esisteva). `core/export/flac_lite.py`: `decide` (frequenza: fino a 48 kHz invariata, multipli di 44,1 kHz sopra → 44,1, il resto → 48; profondità > 16 → 16 con dither triangolare). Dentro i limiti si usa `write_flac` (copia con metadati riscritti, frame identici); altrimenti ffmpeg codifica FLAC (soxr se presente, `-compression_level`), con 16 o 24 bit in uscita, e i metadati si scrivono con `rewrite_metadata` (estratta da `write_flac`). Un file che deve solo cambiare frequenza con profondità non limitata esce a 24 bit (l'encoder FLAC di ffmpeg scrive 16 o 24).
- Verifica: `verify_flac_lite`. Dentro i limiti equivale a `verify_flac`. Per i file ricodificati: `flac -t` (sempre, anche per una traccia forzata, perché l'uscita è appena stata prodotta), frequenza, profondità e canali dello STREAMINFO, MD5 presente, durata entro 0,1 s, poi tag e immagini (stesso codice del FLAC, `_verify_flac_meta`).
- Il resto del sistema usa `DESTINATIONS`: piano, controllo delle destinazioni (§14.3: «Già presente in FLAC ridotto»; i doppioni per MD5 restano solo `flac`), storico (destinazione `flac_lite`), importazione ed esportazione delle impostazioni (blocco `flac_lite` nel profilo, assente = default), scelta del template in Applica struttura, collisioni e playlist condivise tra destinazioni con la stessa cartella base. La pulizia con Elimina continua a richiedere la destinazione `flac` (una copia ridotta non è una copia fedele). L'anteprima aggiunge un avviso con il numero di tracce ricampionate o ridotte.
- Media server (§14.9): `core/media_servers.py`, tabella `MediaServer` (nome, tipo, attivo, `config` JSON con indirizzo, credenziale in `secret`, `username`, `scan`, `sections`; `destinations`, `path_map`, `timeout`, ultimo esito), API `/api/media-servers` (CRUD e `POST …/{id}/test`). La credenziale è in sola scrittura (`null` la conserva, `""` la rimuove) e nel file delle impostazioni sta solo con `include_secrets=true`, come per le notifiche; importando senza segreti si conservano quelli esistenti e un server nuovo parte spento.
- Richieste: Navidrome `GET /rest/startScan.view` con `u`, `t = md5(password + sale)`, `s`, `v`, `c`, `f=json` (la risposta HTTP 200 con `status: failed` è un errore). Jellyfin: `X-Emby-Token`, `POST /Library/Media/Updated` con `{"Updates": [{"Path", "UpdateType": "Modified"}]}` oppure `POST /Library/Refresh`. Plex: `X-Plex-Token`, `GET /library/sections/{id}/refresh[?path=]` per sezione e cartella. Mappatura: prefisso più lungo su confine di segmento; se ci sono mappature e una cartella non è coperta, o le cartelle sono più di 50, si ricade sul refresh completo con una nota nel messaggio. Un tentativo in più solo per errori di rete e 5xx.
- Quando: `ExportManager.on_done` scatta dopo `export.finished` e la notifica, solo per un run `done` (non annullato né in errore), con le cartelle degli album delle tracce `verified`/`written` per destinazione (cartella comune delle tracce, `album_folders`). `MediaServerHub.trigger` avvia un thread coordinatore con un thread per server e torna subito: l'export non aspetta. Il thread salva l'esito in `ExportRun.media_report`, pubblica `export.media` e, per ogni fallimento, la notifica `media_server_failed` (nuovo evento). Il timeout è per richiesta (socket), non totale.
- *Prova*: richiesta di sola lettura (`ping.view`, `/System/Info`, `/library/sections`) senza avviare una scansione; per Plex segnala gli id di sezione inesistenti.
- Interfaccia: scheda «Media server» in Impostazioni, scheda «Media server» nel report dell'export, blocco «FLAC ridotto» nel profilo e quarta casella nella pagina Export.

### 14.10 Riconoscimento del provider

Estende §4.4.
- Ogni provider ha indizi modificabili: tag tipici (per esempio il `COMMENT` di Bandcamp con l'URL dello store, i tag di OTOTOY o Qobuz), pattern dei nomi di file e cartelle, nome dello ZIP. I provider predefiniti arrivano con indizi già compilati.
- Al caricamento il provider si assegna da solo se il punteggio supera una soglia e stacca il secondo di un margine. Altrimenti resta un suggerimento. Il motivo si vede sull'album ("tag COMMENT: bandcamp.com").

### 14.11 Modalità automatica

Opzione per provider, spenta di default.
- Quando arriva un nuovo acquisto (§14.6) riconosciuto con certezza (§14.10) come provider automatico, un job lo elabora in un workspace proprio, separato da quello dell'utente: integrità, pipeline del provider e Common, validazione.
- Se non ci sono errori (e nessun avviso, a meno che il provider non permetta gli avvisi), esporta con il profilo predefinito del provider, verifica, esegue la pulizia scelta per il provider (Lascia o Archivia, mai Elimina) e manda una notifica.
- Non sovrascrive mai: un percorso già occupato (§14.3) ferma l'elaborazione.
- Se si ferma, non tocca niente e notifica "Richiede intervento" con il motivo. L'acquisto resta nella campanella con quel motivo.
- Il workspace automatico si scarta alla fine. Se l'architettura ammette un solo workspace, i job automatici restano in coda finché quello dell'utente è chiuso.

#### Decisioni di implementazione (fase 18)

- Migrazione 0020: `workspace.automatic`, `album.provider_reason`, `provider.auto` (JSON), `historyrun.automatic` e `auto_outcome`. Sono aggiunte di colonna semplici (niente ricostruzione delle tabelle). Gli indizi restano nella colonna JSON `provider.hints`, ora `{tags: [{key, regex}], file_regex, folder_regex, zip_regex}`; i vecchi `path_regex`, `tag_key`, `tag_regex` si convertono (alla migrazione, in lettura e nell'importazione).
- Punteggio (`core/providers.py`): ogni indizio dà `peso × frazione` (tag 0,8 × quota di tracce con il tag, nomi dei file e regole `tag_from_path` 0,5 × quota, cartella 0,4, ZIP 0,4) e i contributi si combinano come probabilità indipendenti, `1 - Π(1 - c)`. Soglia 0,7 e margine 0,2 (impostazioni `detect_threshold` e `detect_margin`, anche nell'export delle impostazioni): un tag tipico su tutte le tracce passa da solo, i soli nomi dei file (0,5) no, perché schemi come `01 - Titolo` sono comuni; 0,2 evita di assegnare quando due provider hanno indizi quasi uguali, e due punteggi identici non assegnano mai. `suggest` resta (provider migliore senza parità); `detect` aggiunge motivo e assegnazione automatica. Il motivo dell'assegnazione si salva su `Album.provider_reason` e si azzera quando l'utente sceglie il provider. L'assegnazione parte a fine caricamento (hook `on_loaded`) solo per gli album senza provider; un album non riconosciuto resta un suggerimento. `POST /api/providers/{id}/test-hints` prova sul workspace aperto gli indizi salvati o quelli ancora in modifica.
- Indizi iniziali: Bandcamp `COMMENT` ~ `bandcamp\.com` e ZIP `^.+ - .+\.zip$`; OTOTOY nomi `^\d+_\d+_` e un tag qualsiasi con «ototoy»; HDtracks e Qobuz solo un tag qualsiasi con il nome dello store. Non si inventano tag che non si conoscono con sicurezza.
- Workspace dell'automatico: scelta (b) con un'aggiunta. L'app assume ovunque un solo `Workspace` (le rotte, i gestori dei job, `MUTATION_LOCK`, le tabelle di overlay senza filtro per workspace, la cache ReplayGain): una seconda riga sarebbe fragile. Il job usa quindi lo stesso posto, con `Workspace.automatic = True`. `WorkspaceManager.current` (usato da tutte le rotte) non lo restituisce mai, quindi l'utente vede «nessun workspace» e non può leggerlo né modificarlo; `current_any` è per chi deve vedere qualsiasi workspace (apertura, chiusura, ripristino). Al riavvio un workspace automatico residuo si scarta. Mentre il job lavora `open` risponde 409 con un messaggio dedicato e `DELETE /api/workspace` rifiuta. I job in coda partono solo con nessun workspace e nessun export, Verifica cartella o Applica struttura in corso; mentre uno è attivo (`AutoManager.is_active`) Verifica cartella e Applica struttura rispondono 409. Un job che trova occupato il posto (l'utente ha aperto un workspace per primo) torna in testa alla coda. Controllo e avvio sono atomici: `core/jobslot.py` ha un lock di processo (`JOB_SLOT`, rientrante) che prendono, solo per il controllo più l'avvio, l'apertura di un workspace, l'avvio dell'export, Verifica cartella, Applica struttura e la presa del posto da parte del job automatico (anche prima del suo export).
- Archivia (§12.7): dopo lo spostamento si tolgono le cartelle rimaste vuote risalendo fino alla radice del workspace, e anche la radice, ma solo se è essa stessa la cartella di un album archiviato (l'acquisto aperto come workspace) e rimasta vuota. Un contenitore come `Acquisti` resta, come la radice della sorgente, ciò che sta sopra e la cartella che contiene uno ZIP. Vale per la pulizia manuale e per l'automatica.
- Job (`core/automatic.py`, un thread con coda): apertura, attesa del caricamento, integrità (`corrupt`/`error` fermano, `unverifiable` è un avviso), assegnazione del provider (tutti gli album con lo stesso provider, con la modalità accesa; altrimenti, se nessun album è di un provider automatico, l'acquisto non è automatico e si lascia senza messaggio; se lo è solo in parte o i provider sono diversi si ferma), pipeline del provider e Comune applicata con un changeset, validazione (le verifiche della pipeline dopo l'applicazione: errori fermano, avvisi fermano salvo permesso), piano di export con tutte le destinazioni attive del profilo (errori bloccanti e percorsi già presenti, §14.3, fermano; gli avvisi del piano contano come avvisi), export con politica «salta» e verifica, controllo degli item (errori, verifica fallita, saltati), pulizia `keep` o `archive` (`delete` non si può salvare: 422, e letto dal DB vale «spenta»), notifica, chiusura. Il job non ripristina niente se si ferma dopo l'export (i file scritti restano; la sorgente non si tocca finché la pulizia non è riuscita). L'esito sta in memoria (`AutoManager.outcome`), mostrato nella campanella (`auto` di ogni acquisto) e, come informazione, in `HistoryRun.automatic` / `auto_outcome` (anche per i job fermati, senza file). Solo gli acquisti nuovi dopo l'avvio fanno partire un job: il passaggio che segue un riavvio manda la notifica riassuntiva e basta, altrimenti ogni acquisto lasciato con «Lascia» verrebbe rielaborato e fermato dal percorso occupato.
- Notifiche: eventi `auto_done` e `auto_attention` («Richiede intervento»). Durante un job le notifiche di export, pulizia e integrità del workspace interno sono sospese (ne arriva una sola). Barra dei lavori: voce «Modalità automatica» con la fase (`GET /api/automatic`, evento `automatic.changed`).

### 14.12 Backup della configurazione

- Backup pianificato (giornaliero, orario configurabile) e manuale in `/config/backups`: copia coerente del database SQLite (API di backup) più l'export JSON delle impostazioni.
- Conservazione: ultime N copie (default 7).
- Il ripristino del JSON passa dall'import delle impostazioni; quello del database è una procedura manuale documentata nel README.

Decisioni di implementazione (fase 19):

- Un backup è una coppia di file in `<config>/backups`: `flacflow-backup-AAAAMMGG-HHMMSS.db` (API di backup di sqlite3, `journal_mode=DELETE` sulla copia, controllo `quick_check`) e `.json` (export delle impostazioni). Scrittura con nome temporaneo e `os.replace`; i temporanei orfani si eliminano al backup successivo. L'elenco considera solo nomi ben formati; download ed eliminazione accettano solo quei nomi (nessun percorso libero, nessun link simbolico).
- Impostazioni nel database (`app_setting`, nessuna migrazione): `backup_enabled` (default vero), `backup_time` (`03:30`), `backup_keep` (7, da 1), `backup_include_secrets` (falso), più l'ultimo esito `backup_last`. Fanno parte della sezione `general` dell'export/import, quindi compaiono nell'anteprima dell'import.
- Pianificazione: thread demone `BackupManager` che ogni 30 s confronta l'ultimo orario previsto con l'ultimo controllo; scatta una volta sola e segue subito le modifiche di orario. Fuso del container (`TZ`). Un backup mancato perché il container era spento non viene recuperato.
- Concorrenza: un `threading.Lock` non bloccante; il backup non usa lo slot dei lavori. La richiesta manuale concorrente risponde 409.
- Errori: log, ultimo esito nella scheda e notifica `backup_failed`.
- I segreti di notifiche e media server sono nel database (`config` JSON), quindi la copia del database li contiene sempre; l'opzione riguarda solo il JSON, e la UI lo dichiara.
- API: `GET /api/backup`, `PUT /api/backup/settings`, `POST /api/backup/run`, `GET /api/backup/{nome}/{db|json}`, `DELETE /api/backup/{nome}`. UI: scheda Impostazioni › Backup.

Le funzioni già presenti che non sono citate qui restano come sono.

### 14.13 Cartelle di riferimento

Decisa il 2026-12-07. Servono a confrontare gli export con file prodotti fuori da FlacFlow (flusso precedente, altre librerie) senza montarli in una cartella dove FlacFlow scrive.
- Variabile `FLACFLOW_REFERENCE_ROOTS` (elenco separato da virgole come `FLACFLOW_EXPORT_ROOTS`; si accettano anche i `:`), vuota di default; nel compose il volume `/reference:ro` è commentato.
- FlacFlow non scrive mai nelle radici di riferimento: nessuna funzione di scrittura le accetta come destinazione. All'avvio si rifiuta (avviso e radice ignorata) una radice che coincide o si sovrappone con `/source`, `/config`, la staging degli ZIP, le radici di export o le radici di archivio, con lo stesso controllo su percorso e inode di §12.6.
- Confronto: terza origine "Riferimenti" accanto a upload ed export, con lo stesso browser in sola lettura e lo stesso abbinamento automatico. Formati come §12.4-B (FLAC, MP3, Opus, M4A).
- Verifica cartella (§14.4): può scegliere anche una cartella nelle radici di riferimento.
