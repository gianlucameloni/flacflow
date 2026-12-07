# Revisione UX/UI — 2026-12-06

Fonte: revisione Opus (screenshot in `/private/tmp/claude-501/ux-review/shots/`, potrebbero non essere più disponibili). Approvata dall'utente per intero, con le decisioni riportate in §0. Percorsi relativi a `frontend/src/`.

## 0. Decisioni dell'utente

- Correggere **tutte** le osservazioni di priorità alta e media, più quelle basse a basso costo.
- Icone: **lucide-react**, al posto di emoji e glifi Unicode.
- Pannello laterale della griglia: **richiudibile**, con stato ricordato.
- Storico export: **spostato nella pagina Export** come vista "Storico", con un collegamento rimasto in Impostazioni.

## 1. Design system di base (da applicare ovunque)

**Pulsanti** (`index.css`, `@layer components`):

| Classe | Uso |
|---|---|
| `.btn` | Secondario neutro |
| `.btn-primary` | Al massimo uno per area: è la prossima azione del flusso |
| `.btn-danger` | Pieno, solo per la conferma dentro una finestra |
| `.btn-danger-ghost` | Bordo e testo rossi su fondo neutro; apre una conferma |
| `.btn-ghost` | Azioni di riga e pulsanti solo icona |

- Taglia `.btn-sm` (`px-2 py-0.5 text-xs`), che sostituisce gli override `!px-2 !py-0.5`.
- Etichette nella forma verbo + oggetto. I puntini di sospensione "…" indicano che si apre una finestra o un'anteprima.

**Badge**: componente `<Badge tone>`. Il tono di base è neutro, mai ambra.

| Tono | Colori | Significato |
|---|---|---|
| neutral | zinc | Informazioni: formato, "esiste", "manuale", "non conclusivo", contatori a 0 |
| ok | green | Integro, verificato, Hi-Res o CD coerente, "Equivalente", export riuscito, già esportato (con icona) |
| warn | amber | Avvisi non bloccanti: tag mancanti, sospetti spettrali, "modificato dopo l'export", differenze nei metadati |
| error | red | Problemi bloccanti: corrotto, verifica fallita, differenze audio |
| info | sky | Suggerimenti e lavori in corso |
| accent | indigo | Modifiche nell'overlay ("N modificate") |

Elimina tutti gli override `!bg-…` sparsi. Quando un contatore è a 0 il badge usa il tono neutro, oppure non viene mostrato.

**Finestre modali**: un solo componente `<Dialog title subtitle size footer>`, basato su `<dialog>` nativo.
- Larghezze: `sm` = `max-w-md`, `md` = `max-w-xl`, `lg` = `max-w-4xl`, `full`.
- Header con titolo. Per le conferme il titolo è una domanda, es. "Eliminare «X»?".
- Corpo scorrevole.
- Footer allineato a destra: prima il secondario, poi il primario, che sta a destra.
- Azioni distruttive: verbo esplicito ("Elimina 20 file"), `.btn-danger`, focus iniziale sul pulsante secondario.
- Esc chiude la finestra, tranne durante un'operazione in corso.
- Etichetta del pulsante di uscita: "Chiudi" per le finestre di consultazione, "Annulla" per quelle che chiedono una scelta.
- Il componente sostituisce `ConfirmDialog`, `Modal` (AlbumDialogs), `PipelineDialog`, `BulkDialog`, `CleanupDialog`, `ExportFolderPicker`, `SpectrogramDialog` e `FolderImages` (CoverPanel).

**Campi**:
- `.input` / `.select`: `rounded-md border-zinc-300 px-2 py-1 text-sm dark:bg-zinc-950`, più la variante `.input-sm`. Eliminare gli `inputCls` duplicati (`SelectField.tsx`, `BulkDialog.tsx`, `SettingsPage.tsx`).
- Etichette con `Field` di `SelectField.tsx` (`text-xs font-medium text-zinc-700`). Il maiuscolo con spaziatura delle lettere si usa solo per le intestazioni di sezione.

**Altri componenti da estrarre**:
- `PageHeader`: titolo uguale alla voce di menu, sottotitolo di una riga sul ruolo della pagina nel flusso, azioni, breadcrumb.
- `Section`: con numero di passo, riusa quello di ComparePage.
- `Segmented` e `Tabs`: accessibili, con frecce da tastiera. Un solo colore per lo stato attivo. Le sotto-schede usano lo stile con sottolineatura.
- `Progress`: unifica `JobProgress`, `Bar` di ExportPage e l'avanzamento del Confronto.
- `Alert`: toni info, warn, error.
- `EmptyState` e `Spinner`.
- `.link`: `text-indigo-700 hover:underline dark:text-indigo-300`.

**Spaziature e tipografia**:
- Spaziature con la scala 1, 2, 3, 4, 6. Card `p-4`, sezioni `space-y-4`, toolbar `gap-2`, righe della griglia 32 px.
- h1: `text-xl font-semibold`.
- h2: `text-base font-semibold`.
- Intestazioni di sezione: `text-xs uppercase tracking-wide text-zinc-500`.
- Corpo: `text-sm`.
- Testo secondario: `text-xs text-zinc-500`.
- Font monospaziato solo per percorsi, nomi file e chiavi dei tag.

**Focus**: su `.btn`, `.input`, `.link`, voci di menu e schede, `focus-visible:outline-2 outline-offset-2 outline-indigo-500`.

## 2. Glossario italiano

| Concetto | Termine | Da evitare |
|---|---|---|
| undo | Annulla modifica (⌘Z), con icona e tooltip | Annulla da solo in contesti ambigui |
| redo | Ripeti (⇧⌘Z) | Ripristina |
| chiudere una finestra senza agire | Annulla (finestre di scelta) / Chiudi (finestre di consultazione) | — |
| fermare un lavoro in corso | Interrompi | Annulla |
| togliere tag, valori o copertine | Rimuovi | Cancella |
| file su disco ed entità di configurazione | Elimina, sempre con conferma | — |
| storico | Svuota storico (tutto) / Dimentica (una esecuzione) | — |
| chiudere il workspace con modifiche non esportate | Scarta le modifiche | — |
| sessione di confronto | Scarta | — |
| scartare le modifiche dell'overlay | Torna all'originale | Ripristina originale |
| reset | Valori predefiniti | Ripristina predefiniti |
| pipeline | Esegui pipeline… → finestra di anteprima → Applica | — |
| lavori lunghi | Avvia verifica integrità / Avvia analisi | — |
| export | Calcola anteprima → Avvia export → Pulisci workspace… | — |
| pulizia | Rimuovi dal workspace / Elimina sorgenti e rimuovi | — |
| stati | Integro / Corrotto / Non verificabile; Sospetto (analisi); Avviso / Errore bloccante | — |

Altri termini:
- "Workspace" resta come termine tecnico, con il sottotitolo "Area di lavoro: Acquisti · 6 album".
- "Copertina", non "Cover".
- "Upsampling?" e "Possibile lossy".
- Plurali con un helper `plural(n, "traccia", "tracce")`.
- Date con l'anno.
- Messaggi di flac in italiano, con il testo tecnico in un tooltip o dentro `<details>`.
- Nessun controllo nativo in inglese: niente "Choose File".

## 3. Osservazioni

### A. Flusso e intento
- **F1 (alta)** Gli errori del piano di export vanno raggruppati per causa e per album, es. «Night Signals: 6 tracce senza TRACKNUMBER», con la causa probabile («nessun provider / pipeline non eseguita») e le azioni «Apri album», «Esegui pipeline…», «Forza…». File: `pages/ExportPage.tsx` ~128-137, ~580-590.
- **F2 (alta)** Nella lista album dell'Export vanno messi gli stessi badge della lista del Workspace (integrità, analisi, provider o "nessun provider", già esportato). Sopra la lista, un riepilogo del tipo «2 album senza provider · 1 traccia corrotta». Il badge "⚠ 30" va sostituito con qualcosa di comprensibile. File: ExportPage ~494-509.
- **F3 (alta)**
  - Indicatore di fase nell'header: «1 Workspace → 2 Export → 3 Pulizia», con conteggi.
  - Pulsante «Vai all'export →» nella toolbar della lista album.
  - Nel report finale, una barra azioni in cima: «Pulisci workspace…» come azione primaria, «Confronta con i riferimenti» e «Nuovo export» come secondarie.
  - L'Export è diviso in sezioni numerate: 1 Profilo e album, 2 Anteprima, 3 Esecuzione, 4 Pulizia.
- **F4 (alta)** Ordine nel piano: prima gli errori bloccanti, poi i conflitti, poi gli avvisi. Lo split FLAC/MP3 dello stesso album va unito in un solo blocco con i chip «FLAC · MP3». Il blocco degli avvisi è richiudibile (`<details>`) quando gli avvisi sono più di 2.
- **F5 (media)** Lo storico export va spostato nella pagina Export, come da decisione utente.
- **F6 (media)** ⌘Z/⇧⌘Z funzionano solo sulle route Workspace e Album. Ogni annullamento mostra un toast «Annullato: <etichetta>». In Export, un undo invalida il piano. File: `hooks/useHistory.ts`, `components/Layout.tsx`.
- **F7 (media)** Copertina "da cartella" e copertina "incorporata" vanno distinte nella lista album, con l'avviso «Copertina solo nella cartella».
- **F8 (media)** «N modificate dopo l'export» va mostrato solo se l'overlay è cambiato dopo l'export; altrimenti l'informazione confluisce nel badge "esportato".

### B. Coerenza visiva
- **V1 (alta)** Toni dei badge come da tabella in §1. Lo stesso verdetto deve avere lo stesso colore ovunque (AnalysisBadge e SpectrogramDialog). Le card del Confronto con conteggio 0 usano il tono neutro.
- **V2 (alta)** Un unico `<Dialog>`, vedi §1.
- **V3 (media)** `.input` e `.select` unificati.
- **V4 (media)** Un unico stile per le etichette (`Field`).
- **V5 (media)** `Segmented` e `Tabs` unificati, con le sotto-schede in stile sottolineato.
- **V6 (media)** `PageHeader` coerente. Il titolo della pagina Confronto deve essere uguale alla voce di menu. Breadcrumb «Workspace / Acquisti / Night Signals».
- **V7 (bassa)** Icone lucide-react al posto di emoji e glifi, con `aria-hidden` più testo o `aria-label`.
- **V8 (bassa)** Classe `.link` con variante per il tema scuro. File: `ExportPage.tsx` ~477, 486, 489, 838; `CoverPanel.tsx` ~81, 191; `MultiValueEditor.tsx` ~56.

### C. Terminologia
- **T1–T5:** applicare il glossario di §2 ovunque, inclusi menu, toast, report, README e i testi di aiuto. Casi noti:
  - `UndoRedo.tsx` (Annulla/Ripristina);
  - `TrackGrid.tsx`: "Cancella tag", "Ripristina originale", toast «Copiati 1 valori»;
  - `IntegrityBar.tsx` (Annulla → Interrompi);
  - `ExportPage.tsx` ~693 (Annulla export → «Interrompi export…» con conferma), ~558 «1 tracce (anomala)»;
  - `ComparePage`;
  - `SelectionPanel.tsx` ~118;
  - `lib.ts` ~59-64 (verdetti in inglese);
  - colonna «Cover» (`TrackWorkbench.tsx` ~27, `TrackGrid.tsx` ~315);
  - `SettingsFile.tsx` ~142 (controllo file nativo);
  - date senza anno.
- **T6:** aggiungere il sottotitolo del Workspace.

### D. Feedback e stati
- **S1 (media)** Un solo `Progress`. I lavori lunghi (integrità, analisi, export, confronto) compaiono in una barra di stato fissa sotto l'header globale, visibile da ogni pagina, con «Interrompi». Il badge «in corso» usa il tono info e non sposta la griglia.
- **S2 (media)** Export completato con successo:
  - barre verdi e ✓ nel titolo;
  - contatori a zero nascosti;
  - sezione Album richiudibile, chiusa di default alla fine.
- **S3 (media)** Errori:
  - inline con `Alert` per gli errori di validazione o di una sezione;
  - toast per le azioni fuori contesto;
  - un `onError` di default per tutte le mutation, tramite `QueryClient.defaultOptions`.
  - Casi noti: `assign` e `close` in WorkspacePage, RuleCard.
- **S4 (media)** Impostazioni:
  - una barra sticky «Modifiche non salvate · Annulla modifiche · Salva» per i form lunghi;
  - un avviso se si cambia scheda con modifiche pendenti;
  - un'indicazione «Salvato» effimera per i campi che si salvano da soli.
- **S5 (bassa)**
  - «Aggiungi tutta questa cartella» va disabilitato se la cartella non contiene audio.
  - Quando l'esito è problematico, il toast usa il tono warn.
  - La posizione dei toast non deve coprire il pannello laterale.
- **S6 (bassa)** `EmptyState` e `Spinner` coerenti.

### E. Azioni distruttive
- **D1 (alta)** «Elimina regola» deve chiedere conferma (`RuleCard.tsx` ~86-88).
- **D2 (media)** Rimozioni in blocco:
  - icona del cestino grigia, rossa all'hover;
  - dopo ogni modifica di massa (pannello laterale, menu colonna, Canc/Backspace sulla griglia, «Rimuovi tutte» le copertine), un toast «TAG rimosso da N tracce · Annulla modifica», come per l'incolla.
- **D3 (media)** I pulsanti che aprono una conferma di eliminazione usano `.btn-danger-ghost`, oppure stanno in un menu «⋯»: Elimina provider e profili, Dimentica tutto, Elimina regola. File: `SettingsPage`, `ExportSettings.tsx` ~194, ~445, `HistoryPanel.tsx` ~87.
- **D4 (media)** «Interrompi export…» con una conferma che spiega cosa resta su disco.
- **D5 (bassa)** Nel `CleanupDialog`, quando è selezionata l'opzione "delete", bordo e fondo diventano rossi.
- **D6 (bassa)** Copertine:
  - una sola checkbox «Ambito: tutto l'album» al posto del link duplicato;
  - pulsanti piccoli uniformi;
  - pulsanti di rimozione in stile danger-ghost.

### F. Densità e griglia
- **G1 (alta)** Griglia:
  - colonna di selezione e prima colonna di identità (Album o File) sticky a sinistra;
  - etichetta dell'intestazione di gruppo sticky a sinistra, così non diventa una banda vuota scorrendo in orizzontale.
- **G2 (alta)** Pannello laterale:
  - richiudibile, con toggle e stato persistente;
  - a 1280 px la griglia usa tutta la larghezza e il pannello si apre come drawer sovrapposto;
  - intestazioni corte con larghezze minime: «Disco», «N.», icona per la copertina.
- **G3 (media)** Toolbar divisa in tre zone fisse:
  - sinistra: filtri, con il raggruppamento in un menu «Vista ▾»;
  - centro: contatore della selezione e «Deseleziona»;
  - destra: Strumenti ▾, Colonne ▾, «Controlli ▾» (verifica e analisi) e il primario «Esegui pipeline…».
  - Annulla/Ripeti compaiono una sola volta, nell'header di pagina.
- **G4 (media)** Gli avvisi della pagina album diventano una riga di chip richiudibile («5 avvisi ▸»).
- **G5 (media)** Colonna Stato della lista album:
  - colonne compatte e separate: Integrità, Analisi, Avvisi (contatore con popover), Export (icona e data);
  - in alternativa, una pillola con il problema peggiore e un popover con i dettagli.
- **G6 (media)** Scoperta delle funzioni:
  - un foglio delle scorciatoie, aperto con `?` o con un pulsante;
  - le scorciatoie mostrate nei menu (prop `hint`);
  - «⋯» sostituito da un'icona elenco con tooltip «Più valori»;
  - doppio clic sulla cella Analisi per aprire lo spettrogramma;
  - legenda delle scorciatoie in alto, non in fondo alla pagina.
- **G7 (bassa)** Righe del piano di export: la base del percorso compare una volta sola e nelle righe resta il percorso relativo; i messaggi tecnici vanno dentro `<details>`.

### G. Accessibilità
- **A1 (media)** Stili di focus, vedi §1.
- **A2 (media)** Schede accessibili: `tablist`/`tab`/`tabpanel`, `aria-controls`, frecce da tastiera. File: `WorkspacePage.tsx` ~310, `SettingsPage`.
- **A3 (media)**
  - Contrasto minimo `text-zinc-500` per il testo informativo.
  - `aria-label` sui pulsanti solo icona (es. `RuleCard.tsx` ~71, il «+» del provider).
  - Navigazione con le frecce su/giù nei menu (`Popover`).
  - Gli stati di integrità e analisi non vanno affidati solo al colore.

## 4. Da preservare

- Sicurezza della pulizia: digitare il numero di file, il caso solo MP3, gli album forzati.
- Il principio «anteprima sempre»: diff delle pipeline, finestre Bulk con anteprima dal vivo, prova di regole e template.
- La struttura a passi della pagina Confronto, da prendere come modello per l'Export.
- Le funzioni da power user della griglia.
- I testi esplicativi onesti sui limiti.
- Il tema scuro.
- La palette zinc con un solo accento indaco.
