# FlacFlow — Piano di implementazione

Riferimento funzionale: `docs/DESIGN.md` (v1.0). Ogni fase è implementata da un agente (Sonnet), revisionata e poi integrata su `main` (Conventional Commits) prima della successiva. Dalla v0.1.0 si usa GitHub Flow: ogni fase su un branch breve (`feat/…`, `fix/…`) con pull request; la CI deve essere verde e il merge su `main` produce la release (semantic-release, serie 0.x, immagine su GHCR). Ogni fase deve terminare con: test verdi, `ruff` pulito, `tsc` + build frontend senza errori, app avviabile.

## Convenzioni

- **Backend**: Python 3.12 (`uv`, `pyproject.toml`), FastAPI, SQLModel + SQLite (WAL), Alembic, mutagen, Pillow, pytest, ruff. Package `flacflow` in `backend/flacflow/`.
- **Frontend**: React 19 + Vite + TypeScript strict, TanStack Query/Table/Router, Tailwind v4. In `frontend/`. Node 22 via `mise` (`mise.toml` nella root).
- **Configurazione via env**: `FLACFLOW_SOURCE` (`/source`), `FLACFLOW_EXPORT_FLAC` (`/export/flac`), `FLACFLOW_EXPORT_MP3` (`/export/mp3`), `FLACFLOW_CONFIG` (`/config`), `MAX_ENCODERS`, `ROOT_PATH`, `PUID`/`PGID`/`UMASK`.
- **Sicurezza percorsi**: ogni percorso ricevuto dall'API viene risolto e verificato come contenuto nella sua radice (niente `..`, symlink in uscita).
- **Originali intoccabili**: nessun codice al di fuori di `core/cleanup.py` può scrivere, rinominare o cancellare sotto `FLACFLOW_SOURCE`. Un test lo verifica (hash dei file sorgente prima/dopo tutte le operazioni).
- **API**: REST JSON sotto `/api`, eventi SSE sotto `/api/events`. Schemi Pydantic; client TS tipizzato a mano o generato da OpenAPI.
- **UI** in italiano, codice in inglese.
- Dev: `dev/` (gitignored) con `source/`, `export/flac`, `export/mp3`, `config/`.

## Fase 1 — Fondamenta, scansione, overlay

Backend
- Struttura progetto, `pyproject.toml`, settings (pydantic-settings), app FastAPI che serve anche i file statici del frontend (fallback SPA).
- DB: modelli `Workspace`, `Album`, `Disc` (o campo disco sulla traccia), `Track` (percorso, size, mtime, info stream, tag originali JSON, tag correnti JSON), `Picture` (hash, mime, dimensioni, tipo; blob in `/config/pictures/<hash>`), `TrackPicture` (originali/correnti), `Changeset` + `Change` (prima/dopo per traccia) con puntatore undo/redo.
- `core/tags.py`: lettura FLAC → dict multi-valore con chiavi normalizzate per lookup case-insensitive ma che conserva la chiave originale; estrazione copertine.
- `core/scan.py`: scansione ricorsiva + raggruppamento album/dischi (§3.2 del design), regex dischi configurabile.
- `core/overlay.py`: applicare un insieme di modifiche come changeset, undo, redo, ripristina originale (traccia/album).
- API: browse di `/source` (solo cartelle, con conteggio flac), apertura workspace (job di caricamento con avanzamento), stato workspace, lista album, tracce di un album (tag correnti + originali + flag "modificato"), copertine (thumbnail), modifica tag di più tracce (set/remove/rename key), undo/redo, chiusura workspace (senza cleanup dei file per ora).
- `scripts/make_samples.py`: genera `dev/source/Acquisti/...` con album di test (DESIGN §9) usando ffmpeg + mutagen.
- Test: scansione/raggruppamento, tag case-insensitive, overlay undo/redo, sicurezza percorsi, originali intoccati.

Frontend
- Scaffold, layout con navigazione (Workspace, Export, Impostazioni), client API, Query.
- Schermata Workspace: browser cartelle → Apri (avanzamento) → lista album (copertina, artista, album, anno, tracce/dischi, formato, avvisi) → click apre una vista album *provvisoria* (tabella in sola lettura dei tag; la tag grid vera è la fase 3).

Container
- `Containerfile` multi-stage, `compose.yaml` (deploy), `compose.dev.yaml`, entrypoint con PUID/PGID/UMASK (gosu o `setpriv`), `.containerignore`.

## Fase 2 — Vista "Tutte le tracce", template, provider e regole

- Vista **Tutte le tracce** (DESIGN §5/§7): endpoint per le tracce dell'intero workspace, interruttore *Per album / Tutte le tracce* nella schermata Workspace (scelta ricordata), griglia in sola lettura con colonne album/percorso, raggruppamento per album, filtro. Griglia virtualizzata e componente condiviso con la vista album, perché la fase 3 la renda editabile in entrambe le modalità.

- `core/template.py`: parser + renderer (DESIGN §6.1), sanificazione percorsi, errori con posizione; test esaustivi.
- `core/rules/`: tutti i tipi di regola §4.2 come funzioni pure, registro dei tipi con schema parametri (per generare i form in UI).
- Provider + pipeline Comune nel DB, seed iniziale, suggerimento provider (§4.4), assegnazione per album / tutti.
- API: CRUD provider/regole, test regola su tracce del workspace, anteprima pipeline (diff + avvisi), applica (→ changeset).
- UI: Impostazioni → Provider (lista, editor pipeline con drag & drop, form per tipo di regola, test dal vivo); nella vista album: selettore provider, *Esegui pipeline* con dialog diff, pannello avvisi.

## Fase 3 — Tag grid

- Tutto DESIGN §5: griglia TanStack Table virtualizzata, selezione multipla, pannello laterale con `‹valori diversi›`, menu colonna (cancella/rinomina/imposta/case/cerca-sostituisci), modifica in cella con tastiera, + colonna con autocompletamento, strumenti (rinumera, tag da nome file, case, totali), copertine (upload, da file in cartella, rimuovi, applica a tutto l'album), evidenziazione modifiche con tooltip originale, undo/redo da tastiera, unione album / spostamento tracce.

## Fase 4 — Export e pulizia

- Profili encoder e profili di export nel DB (seed "Standard" = DESIGN §6.3, template d'esempio §6.1).
- Planner di export: percorsi, conflitti interni, file esistenti, tag mancanti.
- Writer FLAC (copia + riscrittura metadati + immagini), encoder MP3 (`ffmpeg | lame`, resample per famiglia, dither 16 bit, ID3v2.4 con mutagen), copertine ridimensionate (Pillow), `cover.jpg` opzionale, scrittura temp + rename atomico.
- Job runner con `ProcessPoolExecutor(MAX_ENCODERS)`, eventi SSE, annullamento, report.
- `core/cleanup.py`: lascia / sposta in Processati / elimina, solo album esportati.
- UI: schermata Export (profilo, destinazioni, selezione album, anteprima con conflitti e scelta salta/sovrascrivi, avanzamento, report, dialog pulizia); Impostazioni → profili export (editor template con anteprima dal vivo) ed encoder.

## Fase 5 — Rifinitura

- Import/export impostazioni JSON, impostazioni generali (regex dischi, cartella Processati, tabella sanificazione).
- Verifica dei file sorgente cambiati prima dell'export.
- Test end-to-end sul container con podman e cartelle di esempio; README con deploy Unraid/Portainer e Caddy.

## Fase 6 — Integrità e verifica post-export (DESIGN §12.1, §12.4-A)

- `flac` CLI nell'immagine. Job di integrità dopo il caricamento (parallelo, annullabile, rilanciabile), stato per traccia in DB, badge e colonna nella griglia, filtro "solo problemi".
- Planner: le tracce corrotte sono un errore bloccante, con possibilità di forzare per singola traccia (registrata nel report).
- Verifica post-export per FLAC e MP3, opzione nel profilo (default on), stato `verified` / `verify_failed` negli item. La pulizia considera esportati solo gli item verificati, o scritti se la verifica è disattivata.

## Fase 7 — Analisi spettrale e autenticità hi-res (DESIGN §12.2)

- Spettrogramma PNG su richiesta (cache). Analisi del taglio in frequenza e dei bit effettivi con numpy, verdetto con confidenza, job su traccia, album o workspace, badge.
- Test con segnali sintetici: hi-res reale, upsampling da 44.1, filtro passa-basso a 16 kHz, 16 bit imbottito a 24.

## Fase 7b — Storico export e pulizia semplificata (DESIGN §12.5)

- Tabelle persistenti dello storico (indipendenti dal workspace) con sha256 calcolato in scrittura. Badge "già esportato" nel browser delle cartelle e nella lista album.
- Il planner rileva gli export precedenti in altri percorsi. Gli interruttori di eliminazione per destinazione e per file (default spento) agiscono dopo la scrittura e la verifica, solo su file non modificati, e rimuovono le cartelle rimaste vuote.
- Pulizia ridotta a Lascia/Elimina, rimozione di Processati (migrazione e import impostazioni). Per gli album con tracce forzate è possibile solo Lascia.
- Impostazioni → Storico export.

## Fase 8 — ReplayGain (DESIGN §12.3)

- Calcolo EBU R128 con ffmpeg (traccia e album in concat), cache, opzione per destinazione nel profilo, scrittura dei tag in MP3 e FLAC.
- Test sui valori attesi con segnali di loudness nota.

## Fase 8b — Cartelle di export configurabili (DESIGN §12.6)

- `FLACFLOW_EXPORT_ROOTS` con compatibilità verso le vecchie variabili, cartella base per destinazione nel profilo (migrazione), browser di cartelle limitato alle radici, controllo di sovrapposizione con `samefile`/inode, destinazioni condivise, storico e pulizia basati sulla cartella effettiva, aggiornamento di compose e README.

## Fase 9 — Schermata Confronto (DESIGN §12.4-B)

- Riferimenti da upload o dal browser in sola lettura di `/export/*`, abbinamento automatico e manuale, export in memoria, confronto di formato, tag, copertina e audio (allineamento, null test, SNR rispetto alla sorgente, spettro), verdetto, riepilogo JSON.

## Fase UX-A — Fondamenta del design system (docs/UX_REVIEW.md §1, §2, V*, T*, D*, A*)

- Componenti e classi condivisi: Button, Badge, Dialog, input, Field, Segmented/Tabs, PageHeader, Section, Alert, EmptyState, Spinner, link, focus.
- Icone lucide-react, glossario applicato ovunque, migrazione di tutte le finestre e di tutti i badge, conferme e varianti danger, accessibilità.

## Fase UX-B — Flusso, griglia e feedback (docs/UX_REVIEW.md F*, G*, S*)

- Indicatore di fase, Export a sezioni numerate con errori azionabili e riepilogo, Storico nella pagina Export.
- Griglia con colonne sticky, pannello richiudibile, toolbar a tre zone.
- Avanzamento unificato in una barra di stato globale.
- Salvataggio nelle Impostazioni, gestione degli errori, scorciatoie.

## Fase 10 — Archiviazione degli originali (DESIGN §12.7, §13.1)
## Fase 11 — Import di archivi ZIP (§13.2)
## Fase 12 — Regole di normalizzazione, coerenza, split_feat e costruttore di pattern (§13.3–13.5)
## Fase 13 — Nuovi acquisti, notifiche, file extra, manifest (§13.6–13.8)
## Fase 14 — Verifica degli export, acquisto doppio, terza destinazione Opus/AAC e playlist (§13.9–13.11)

## Fase 15 — Revisione stateless (DESIGN §14.1–14.6)

- Workspace come sessione, export senza storico, controllo delle destinazioni al caricamento, Verifica cartella, storico informativo con conservazione, nuovi acquisti senza memoria. Migrazioni per le tabelle e colonne eliminate.

## Fase 15b — Cartelle di riferimento (§14.13)

## Fase 16 — Applica struttura (§14.7)
## Fase 17 — FLAC ridotto e avviso ai media server (§14.8–14.9)
## Fase 18 — Riconoscimento del provider e modalità automatica (§14.10–14.11)
## Fase 19 — Backup della configurazione (§14.12)
