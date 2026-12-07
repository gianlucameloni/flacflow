# FlacFlow

FlacFlow è un'applicazione web self-hosted per sistemare gli album FLAC acquistati
(OTOTOY, Bandcamp, HDtracks, Qobuz…) prima di metterli in libreria. È uno strumento ETL, non un
gestore di libreria.

```
 EXTRACT                     TRANSFORM                          LOAD
 scelgo una sottocartella →  regole del provider + modifiche →  export FLAC  (template)
 di /source = workspace      manuali nella tag grid             export MP3   (template + encoder)
                                                                 export Opus o AAC per il telefono (opzionale)
                                                                 export FLAC ridotto, 16 bit e 44,1/48 kHz (opzionale)
                                                                 → pulizia del workspace, si ricomincia
```

Principi:

- I file sorgente non vengono mai modificati. Tag e copertine modificati vivono in un *overlay*
  nel database; i file nuovi vengono scritti solo all'export. L'unico codice che tocca la cartella
  sorgente è la pulizia finale (sposta / elimina), sempre dopo conferma.
- Regole ed export mostrano sempre in anteprima cosa cambierà prima di applicarlo.
- Nessuna sovrascrittura avviene senza conferma: conflitti di percorso e file già presenti vanno confermati.
- Le modifiche nel workspace sono annullabili: *Annulla modifica* (`⌘Z`) e *Ripeti* (`⇧⌘Z`, oppure `Ctrl`), attivi solo nel
  Workspace e nelle pagine album (ogni annullamento mostra un toast e invalida l'anteprima di export in corso).
  Il tasto `?` (o il pulsante *Scorciatoie*) apre l'elenco di tutte le scorciatoie.

Documenti di progetto: `docs/DESIGN.md` (specifica), `docs/PLAN.md` (fasi di sviluppo).

## Come si usa

1. Nel Workspace si sceglie una sottocartella del volume sorgente (es. `Acquisti/2026-12 OTOTOY`):
   tutti i `.flac` al suo interno vengono letti e raggruppati in album. Un workspace alla volta: è una
   sessione di lavoro. Se il container si riavvia mentre è aperto, ritrovi il lavoro com'era; quando lo chiudi
   (o dopo la pulizia che segue l'export) modifiche, cronologia, analisi e confronti vengono scartati, e
   ricaricando la stessa cartella si riparte dai file originali.
2. A ogni album si assegna il provider (c'è un suggerimento automatico) e si
   preme *Esegui pipeline…*. Compare il diff per traccia (tag aggiunti / modificati / rimossi, avvisi), che
   si applica con *Applica*.
3. La tag grid è un editor tipo foglio di calcolo, per album oppure su «Tutte le tracce». Offre modifica in
   cella, selezione multipla con pannello laterale (`‹valori diversi›`), menu di colonna, strumenti
   (rinumera, tag da nome file, maiuscole/minuscole, totali), copertine, unione album / spostamento
   tracce. Le celle modificate sono evidenziate e il tooltip mostra il valore originale. La colonna di
   selezione e la prima colonna d'identità (Album / File) restano fisse scorrendo in orizzontale; il
   pannello laterale si chiude con il pulsante a destra della toolbar (stato ricordato) e sotto i 1440 px
   si apre come cassetto sovrapposto. La toolbar ha tre zone: filtri e *Vista* · selezione · *Strumenti*,
   *Colonne*, *Controlli* (verifica integrità, analisi) e il primario *Esegui pipeline…*.
4. La pagina Export è divisa in passi numerati: 1 *Profilo e album* (con integrità, analisi, provider e
   avvisi delle destinazioni di ogni album e un riepilogo dei problemi), 2 *Anteprima* (errori bloccanti raggruppati per
   album e causa, con *Apri album*, *Esegui pipeline…* e *Forza…*; poi conflitti, avvisi e il
   dettaglio dei file), 3 *Esecuzione* (*Avvia export*, avanzamento in tempo reale; *Interrompi export…* chiede
   conferma e lascia su disco i file già scritti) e 4 *Pulizia*. A export concluso una barra in cima offre
   *Pulisci workspace…*, *Confronta con i riferimenti* e *Nuovo export*. L'indicatore nell'header
   (1 Workspace → 2 Export → 3 Pulizia) mostra i conteggi e il passo corrente; una barra di stato sotto
   l'header elenca i lavori in corso (integrità, analisi, controllo delle destinazioni, export, verifica cartella, applica struttura, confronto) con *Interrompi*, su ogni pagina.
   Le viste *Verifica cartella* e *Storico* della stessa pagina controllano una cartella esportata ed elencano le esecuzioni registrate.
   *Strumenti → Applica struttura* riorganizza una cartella già esportata con un template.
5. In Pulisci workspace si sceglie tra *Rimuovi dal workspace* (i file sorgente restano), *Archivia originali* (li sposta,
   senza modificarli, nella cartella d'archivio) oppure *Elimina sorgenti e rimuovi*
   (doppia conferma con il numero di file). Il workspace viene svuotato e si ricomincia. FlacFlow non ricorda cosa è già
   stato esportato: ciò che resta nella sorgente è da processare, e ciò che c'è già a destinazione lo si vede dal controllo
   delle destinazioni (vedi *Controllo delle destinazioni*).

## Concetti

### Provider e pipeline Comune

Un provider rappresenta uno store e ha una pipeline: una lista ordinata di regole (anche vuota).
La pipeline Comune viene eseguita *dopo* quella del provider (se «usa pipeline Comune» è attivo)
e per gli album senza provider. Le regole lavorano solo sui tag dell'overlay: i nomi dei file di
output li decidono i template di export.

### Riconoscimento del provider

Ogni provider ha degli indizi modificabili (Impostazioni › Provider › Riconoscimento del provider):

- tag tipici: nome del tag (vuoto = qualsiasi tag) e regex sul valore, per esempio `COMMENT` ~ `bandcamp\.com`;
- regex sui nomi dei file (senza estensione), sul percorso dell'album e sul nome dello ZIP.

Ogni indizio dà un contributo da 0 a 1 e gli indizi si combinano come probabilità indipendenti
(`1 - prodotto di (1 - contributo)`). Un tag presente in tutti i file vale 0,8 (in proporzione alla quota di file che lo hanno),
i nomi dei file valgono 0,5 (anche le regole «Tag da percorso» del provider), il percorso della cartella e il nome dello ZIP 0,4 ciascuno.
I soli nomi dei file non bastano mai da soli per l'assegnazione automatica, perché schemi come `01 - Titolo` sono comuni a più store.

Al caricamento di un workspace il provider si assegna da solo ad ogni album se il punteggio raggiunge la soglia (default 0,7)
e supera quello del secondo di almeno il margine (default 0,2). Due provider alla pari non vengono mai assegnati. Soglia e margine
si cambiano in Impostazioni › Generali › Riconoscimento del provider. Se i valori non bastano, il provider resta un suggerimento
da confermare. Il motivo si vede sull'album (per esempio «tag COMMENT: bandcamp.com»), sia per il provider assegnato sia per il suggerito.
Nella pagina del provider, *Prova sul workspace corrente* mostra, per ogni album aperto, il punteggio e se con quegli indizi
(anche non ancora salvati) il provider verrebbe assegnato, solo suggerito o battuto da un altro.

Indizi iniziali, prudenti e modificabili: Bandcamp ha `COMMENT` ~ `bandcamp\.com` e il nome ZIP `Artista - Album.zip`; OTOTOY ha i nomi
file `1_01_...` e un tag qualsiasi che contenga «ototoy»; HDtracks e Qobuz hanno solo un tag qualsiasi che contenga il nome dello store.
Sulle installazioni esistenti la migrazione 0020 converte i vecchi indizi e compila quelli dei provider predefiniti rimasti vuoti.

Provider iniziali: OTOTOY, Bandcamp, HDtracks (regex `tag_from_path` sul nome file), Qobuz (vuoto).
La Comune iniziale normalizza Unicode (NFC) e spazi, normalizza i nomi dei tag, separa `3/12`, toglie suffissi come `(Album Version)`,
tiene solo i tag essenziali, calcola i totali e controlla coerenza dell'album e tag obbligatori.
Sulle installazioni esistenti una migrazione aggiunge `normalize_unicode` (in prima posizione) e
`check_consistency` (prima di `check_required`) alla Comune, se mancano.

### Tipi di regola

| Tipo | Cosa fa |
|---|---|
| `tag_from_path` | Ricava i tag da nome file o cartella con una regex a gruppi nominati (`disc`, `track`, `title`…); *solo se vuoto* o *sovrascrivi* |
| `normalize_unicode` | Forma NFC sui valori (accenti composti, come vogliono macOS e SMB), pulizia degli spazi doppi e di quelli a inizio o fine valore, tag di destinazione a scelta (default tutti). Opzione *larghezza piena → ASCII*: converte solo lettere latine, cifre e punteggiatura a larghezza piena (`Ａ１！` → `A1!`) e lo spazio ideografico; non è NFKC, quindi CJK, `㈱`, `½` e gli apici restano intatti. Opzione per normalizzare anche i nomi dei tag |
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
| `split_feat` | Riconosce gli ospiti in `ARTIST` (`A feat. B`, `A (ft. B)`, `A [featuring B]`; marcatori configurabili, parole intere, senza distinguere maiuscole; opzionali `with`, `&`, `x`, `vs.`; anche `ALBUMARTIST`). Modalità: titolo (`ARTIST` = principale, `TITLE` + ` (feat. B)` se non c'è già), ARTISTS (tag multi-valore `[principale, B…]`, ospiti separati da `,`, `&`, `and`, `e`, `、`) o solo avviso. Non è nei seed: si attiva dalla pipeline desiderata (con `tag_whitelist` nella Comune, inserirla prima o aggiungere `ARTISTS` ai tag tenuti) |
| `check_consistency` | Solo avvisi: tag d'album (ALBUM, ALBUMARTIST, DATE, DISCTOTAL, GENRE, LABEL, COMPILATION) con valori diversi tra le tracce, o che differiscono solo per maiuscole, spazi o forma Unicode; propone il valore più frequente con il pulsante «Uniforma a «X»» (negli avvisi dell'album: imposta il tag su tutte le tracce in un unico changeset annullabile). «Mancante» conta come differenza solo per i tag scelti (default ALBUM, ALBUMARTIST, DATE) |
| `check_required` | Solo avvisi: tracce a cui mancano i tag indicati |
| `check_numbering` | Solo avvisi: tracce mancanti o duplicate per disco, totali incoerenti |

Ogni regola ha un form dedicato e un test dal vivo su un album del workspace.

I percorsi di export sono sempre normalizzati in NFC (anche se i tag sono NFD) e le collisioni di nome
si controllano su chiavi NFC senza distinguere maiuscole.

Il costruttore di pattern si apre dal form di `tag_from_path` con «Costruisci dal nome file».
Nella finestra si sceglie un esempio dal workspace aperto (nome file, cartella o percorso, secondo *Applica a*), si
seleziona una parte (trascinando, con doppio clic su un blocco di cifre o lettere, oppure con le frecce
e Maiusc+frecce) e la si assegna a Disco, Traccia, Titolo, Artista, Album, Anno o a un altro tag; il
resto resta letterale. L'app genera la regex con gruppi nominati (`\d+` per disco e traccia, `\d{4}` per
l'anno, `.+?` per il testo e `.+` per l'ultimo gruppo di testo, con `^…$`) e mostra l'anteprima su tutti
i file dell'album o del workspace: i valori estratti e i file che non corrispondono, evidenziati.
*Generalizza i separatori* rende flessibili spazi, trattini e `_`. «Usa questa regex» riempie il
campo della regola (si salva poi con «Salva»).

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

Ogni segmento di percorso viene sanificato (compatibile SMB/Windows): `/ \ : * ? " < > |` sono
sostituiti secondo una tabella configurabile, niente punti o spazi finali, massimo 255 byte; i segmenti
vuoti vengono eliminati. Un segmento che inizia con `.` (cartella/file nascosti) ha i punti iniziali
sostituiti da `_`. Se il valore di una variabile non vuota diventa vuoto dopo la sanificazione (per
esempio `...`) la traccia ha un errore bloccante in anteprima invece di perdere il segmento in silenzio. In Impostazioni → *Prova template* si può sperimentare con tracce reali.

### Profili di export e profili encoder

- Il profilo di export salva, per ciascuna destinazione (FLAC, MP3 e, opzionali, Opus o AAC e FLAC ridotto), se è attiva di default, la
  cartella base (vedi *Radici e cartelle base di export*), il template, la copertina (*come sorgente* oppure *max N px*), la qualità JPEG e se scrivere `cover.jpg`
  nella cartella dell'album, se verificare ogni file dopo la scrittura (*Verifica*, attiva di default),
  se scrivere una playlist per album (vedi *Terza destinazione e playlist*);
  per il FLAC anche i file extra e il manifest (vedi *File extra e manifest di provenienza*); per l'MP3 anche il profilo encoder. Predefinito: «Standard»
  (FLAC e MP3 con copertina originale).
- Il profilo encoder MP3 imposta `lame` in VBR (`-V`, bitrate min/max), CBR o ABR, CRC, ID3v2.3 / 2.4,
  ID3v1 opzionale. Predefiniti: «V0 (default)» = `-V 0 -b 64 -B 320` e «CBR 320».

Come vengono scritti i file: FLAC = copia con riscrittura dei Vorbis comment e delle immagini (i
frame audio restano identici, MD5 di STREAMINFO invariato); MP3 = `ffmpeg | lame` (96/192 kHz → 48 kHz,
88,2/176,4 kHz → 44,1 kHz, 24 → 16 bit con dither), tag ID3 con mutagen. Ogni file è scritto in un
temporaneo (`.fftmp-<uuid>.<ext>`, nome corto fisso: anche i nomi finali vicini ai 255 byte funzionano;
i vecchi `.<nome>.flacflow-tmp-*` residui vengono comunque ripuliti all'avvio) e rinominato in modo atomico: un export interrotto non lascia file a metà.
Eventuali tag ID3v2/ID3v1 presenti nei FLAC sorgente non vengono copiati nei FLAC esportati.
`cover.jpg` è sempre un vero JPEG (un PNG trovato nella cartella viene convertito).

### Terza destinazione e playlist

La terza destinazione, pensata per il telefono, è Opus o AAC. Nel profilo di export ha il proprio blocco
(*Opus / AAC*), spento di default: i profili esistenti la ricevono disattivata con la migrazione. Nella pagina
Export compare come terza casella accanto a FLAC e MP3, con il nome del codec scelto. Nel codice e nelle API
la destinazione si chiama `opus` e copre entrambi i codec, che si scelgono con l'impostazione *Codec*.

- Impostazioni encoder: stanno nella destinazione e non in un profilo encoder condiviso, perché c'è un solo codec per volta
  e poche opzioni. Opus: libopus in VBR (`-vbr on`, `-compression_level 10`), 160 kbps di default, sempre a 48 kHz (anche da sorgenti a
  44,1 o 96 kHz). AAC: encoder nativo `aac` di ffmpeg in un file `.m4a`, CBR 256 kbps di default oppure VBR con
  qualità `-q:a` (0,1-2). Più di due canali vengono mixati su due. Anche questa destinazione scrive su un file temporaneo
  e rinomina in modo atomico.
- Cartella base e template: propri, dentro le radici di export (stessi controlli delle altre destinazioni). La
  cartella base di default è quella dell'MP3 e può coincidere con quella di FLAC e MP3: i file hanno un'altra estensione
  (`.opus` o `.m4a`), quindi non c'è conflitto. Il template di default è lo stesso dell'MP3, con l'estensione del codec.
- Copertina: la copertina frontale (come sorgente o ridimensionata, come per l'MP3) è incorporata in
  `METADATA_BLOCK_PICTURE` per Opus e nell'atomo `covr` per AAC. `cover.jpg` si può scrivere anche qui.
- Tag: Opus usa i Vorbis comment come il FLAC. AAC usa gli atomi MP4: `©nam`, `©ART`, `©alb`, `aART`, `©gen`, `©wrt`,
  `cprt`, `©cmt`, `©lyr`, `©day`, le coppie `trkn` e `disk` (numero e totale), e per ogni altro tag
  (ISRC, LABEL, valori multipli…) un atomo `----:com.apple.iTunes:<NOME>`.
- ReplayGain (stessa opzione delle altre destinazioni): per Opus si scrivono `R128_TRACK_GAIN` e, in modalità
  album, `R128_ALBUM_GAIN`, come numeri interi in Q7.8 dB relativi a −23 LUFS (RFC 7845), cioè il guadagno ReplayGain 2.0
  della traccia meno 5 dB. Non si scrivono tag `REPLAYGAIN_*`, né il picco (Opus non lo prevede), e l'header Opus
  resta con guadagno 0: sono i lettori ad applicare il tag. Per AAC si scrivono i quattro tag come
  `----:com.apple.iTunes:replaygain_track_gain` e simili, in minuscolo come fanno Picard e foobar2000.
- Verifica: decodifica completa con ffmpeg senza errori; durata decodificata entro 0,15 s dalla sorgente; tag e copertina riletti
  uguali a quelli attesi.
- Conflitti e storico: come per le altre destinazioni (nello storico il file ha destinazione `opus`, l'etichetta
  Opus o AAC viene dall'estensione). I file extra e il manifest non vengono scritti su questa destinazione.
- Confronto: la schermata Confronto accetta riferimenti MP3, FLAC, Opus (`.opus`) e AAC (`.m4a`).
- Requisiti: ffmpeg con `libopus` (Opus) o con l'encoder `aac` (AAC, sempre presente). Se manca, l'anteprima lo segnala come errore.
  L'immagine del container (ffmpeg statico) li include entrambi.

Playlist (opzione di ogni destinazione, spenta di default). Scrive `<nome album>.m3u8` nella cartella dell'album:
UTF-8, `#EXTM3U`, per ogni traccia `#EXTINF:<secondi>,<artista> - <titolo>` e il percorso relativo con la barra normale, in ordine
disco e traccia. Si scrive dopo la verifica di tutte le tracce della cartella: se una è fallita o non è stata scritta la playlist
viene saltata con il motivo, mentre una traccia già presente (saltata) non la blocca. Un album scritto in più cartelle
riceve una playlist per ogni cartella, con le sole tracce di quella cartella. Se due destinazioni scrivono nella stessa cartella,
la prima (nell'ordine FLAC, MP3, Opus/AAC) si chiama `<album>.m3u8` e le altre `<album> (MP3).m3u8`, `<album> (Opus).m3u8` o `<album> (AAC).m3u8`. Nello storico è un file
di tipo `playlist`.

### Controllo di integrità dei sorgenti

Dopo ogni caricamento parte in background `flac -t` su ogni FLAC (decodifica completa e confronto
con l'MD5 dello STREAMINFO; sola lettura, nessun file viene modificato). Il risultato è in cache per
traccia, legato a size e mtime del sorgente: se il file cambia viene ricontrollato.

| Stato | Significato |
|---|---|
| ok | decodifica riuscita e MD5 uguale |
| corrotta | errore di decodifica o MD5 diverso (il messaggio di `flac` è nel tooltip) |
| non verificabile | decodifica riuscita ma MD5 assente (tutti zeri) nello STREAMINFO |
| errore | il controllo non è partito (es. `flac` mancante, file illeggibile) |
| *in corso / non ancora verificata* | controllo in coda o in esecuzione |

La UI mostra un badge nella lista album (*N corrotte*, *non verificabili*, *verifica n/m*, *integro*),
la colonna Integrità nella griglia (nascosta di default: attivala da *Colonne*), il filtro
*Solo problemi* nella vista «Tutte le tracce» e il pulsante *Avvia verifica integrità* (tutti gli album, gli
album spuntati, la selezione di tracce) con indicatore di avanzamento e *Interrompi*. Il job usa al
massimo `MAX_ENCODERS` processi, condivisi con l'export e con la verifica post-export.

Nell'export: una traccia corrotta è un errore bloccante, a meno che nell'anteprima si attivi
*Forza* sulla singola riga (con conferma: la copia avrà gli stessi difetti). Le tracce forzate sono
registrate nel run (`forced`) e riportate nel report. Una traccia non verificabile produce solo un
avviso; se il controllo non è finito, l'anteprima avvisa «controllo non ancora completato».

### Analisi spettrale e autenticità hi-res

Su richiesta (pulsante Avvia analisi su tutti gli album, sugli album spuntati o sulle tracce selezionate;
oppure automaticamente dopo il caricamento se in *Impostazioni → Generali* attivi «Analizza
automaticamente dopo il caricamento», di default spento perché è più pesante del controllo di
integrità) FlacFlow legge in sola lettura 5 finestre da circa 4 s distribuite sul brano (si salta il
5% iniziale e finale; per i brani corti le finestre si accorciano) e calcola:

- frequenza di taglio: spettro di potenza medio (Welch, finestra di Hann, FFT da 8192) in bande da
  100 Hz. Il rumore di fondo è la mediana dell'8% più alto della banda; il taglio è la fine della
  regione contigua (almeno 300 Hz) più di 10 dB sopra il fondo (e al massimo 80 dB sotto le medie
  frequenze, per ignorare le immagini deboli dei ricampionatori). Se il fondo non si distingue dalle
  medie (meno di 30 dB di differenza) il contenuto arriva fino a Nyquist. Il taglio è netto
  («brick-wall») se due tratti da 300 Hz attorno al taglio differiscono di almeno 20 dB;
- bit effettivi (file oltre i 16 bit): quota di campioni non nulli con i bit bassi a zero; se gli 8
  bit meno significativi sono a zero nel 99,9% dei campioni il file è un 16 bit imbottito a 24;
- verdetto con confidenza alta/media/bassa e spiegazione, uno o più tra: *Hi-Res autentico*
  (contenuto oltre circa 26 kHz in un file da 88,2 kHz o più), *probabile upsampling* (taglio netto
  tra 15,5 e 27,5 kHz in un file da 88,2 kHz o più), *probabile sorgente lossy* (taglio netto tra
  15,5 e 20 kHz), *falso 24 bit*, *qualità CD coerente* (contenuto fino a 20 kHz o più),
  *non conclusivo*. Segnale molto debole (RMS sotto -50 dBFS) o quasi privo di medie frequenze
  (un sinusoide grave, silenzio) dà sempre *non conclusivo*, per non segnalare come sospetto un file senza evidenze.

Il risultato (JSON) è in cache per traccia, legato a size e mtime del sorgente. Nella UI: badge nella
lista album (*Hi-Res autentico*, *Upsampling?*, *Possibile lossy*, *Falso 24 bit?*, *Non conclusivo*, con tooltip; stesso colore e stessa icona ovunque), colonna Analisi
(nascosta di default) con icona e frequenza di taglio, filtro *Solo sospetti* in «Tutte le tracce»,
barra di avanzamento con *Interrompi*. Lo spettrogramma (`ffmpeg showspectrumpic`, scala log,
0 Hz a Nyquist, in cache in `/config/cache/spectrograms`, limitata a 500 MB: i file meno
usati vengono eliminati per primi) si apre dal menu contestuale di una riga
(*Spettrogramma…*) o dal pannello laterale con una sola traccia selezionata: mostra anche le linee
di riferimento a 16, 19,5, 20, 22,05 e 24 kHz, il taglio rilevato e il verdetto.

Limiti: è un'euristica e non blocca mai l'export. Un master digitale filtrato a 20 kHz può
sembrare lossy (confidenza bassa tra 19 e 20 kHz); un vero hi-res con ultrasuoni molto deboli (più
di 80 dB sotto le medie) può risultare non conclusivo; un dithering con noise shaping o un file
con sole immagini di ricampionamento forti può passare per hi-res; un 24 bit con volume abbassato
dopo l'imbottitura non è riconosciuto come falso. Materiale quieto o povero di alte frequenze è
non conclusivo per costruzione.

### FLAC ridotto

Quarta destinazione, `flac_lite`, spenta di default: un FLAC con un tetto di frequenza e di profondità, per i dispositivi che non
reggono l'alta risoluzione. Nel profilo di export ha il proprio blocco (*FLAC ridotto*) con cartella base, template, copertina,
`cover.jpg`, ReplayGain e playlist come le altre destinazioni. I profili esistenti la ricevono disattivata con la migrazione 0019.
Nella pagina Export compare come quarta casella e nei badge e nello storico si chiama «FLAC ridotto».

- Limiti, ciascuno attivabile da solo: frequenza massima (88,2 e 176,4 kHz diventano 44,1 kHz, 96 e 192 kHz diventano 48 kHz, la stessa
  regola degli MP3) e profondità massima 16 bit con dither triangolare. Per tenere la frequenza e ridurre solo la profondità si spegne
  il limite di frequenza, e viceversa. Le frequenze fino a 48 kHz non cambiano mai.
- Un file già entro i limiti si scrive come nella destinazione FLAC: copia con metadati riscritti e frame audio identici (stesso MD5
  dello STREAMINFO). Gli altri passano da `ffmpeg` (ricampionamento con soxr se il binario lo include, riduzione a 16 bit con dither)
  verso l'encoder FLAC di ffmpeg; poi tag e copertine si scrivono con mutagen, come per il FLAC.
- Livello di compressione da 0 a 8 (default 8). Vale solo per i file ricodificati: un file che passa com'è conserva i frame della sorgente.
- Verifica: `flac -t` su ogni file scritto. Per un file ricodificato si controllano anche frequenza, profondità e canali dello
  STREAMINFO, la presenza dell'MD5, la durata (tolleranza 0,1 s), i tag e le immagini. Per un file che passa com'è valgono i controlli del FLAC
  (MD5 uguale alla sorgente).
- L'anteprima segnala quante tracce verranno ricampionate o ridotte. ReplayGain si calcola sulla sorgente.
- La cartella base di default è `flac_lite` dentro una radice di export, ma solo se non contiene né sta dentro le cartelle di default di
  FLAC e MP3 (con una sola radice `/export` è `/export/flac_lite`). Con le radici predefinite (`/export/flac`, `/export/mp3`) non c'è
  nessun default: per attivare FLAC ridotto si sceglie una cartella base, e finché manca il profilo non si salva da attivo e l'anteprima
  risponde «Scegli una cartella base per FLAC ridotto». In nessun caso la cartella base di una destinazione attiva può stare dentro quella di
  un'altra (né contenerla), per tutte le destinazioni: il profilo viene rifiutato e l'anteprima segnala l'errore. Cartelle uguali restano la
  destinazione condivisa di sempre, e due destinazioni che scrivono lo stesso file nella stessa cartella sono un conflitto segnalato dall'anteprima.
- Il controllo delle destinazioni e *Verifica cartella* la riconoscono (`flac -t` sui suoi file), *Applica struttura* offre il suo template e
  l'importazione delle impostazioni la porta con il profilo. Il rilevamento dei doppioni per MD5 resta solo per la destinazione FLAC.
- Requisiti: `ffmpeg` e `flac` nel PATH, come per le altre destinazioni.

### Verifica dopo l'export

Con *Verifica* attiva (per destinazione) ogni file scritto viene riletto prima di essere dato per fatto;
l'elemento passa da *scritto* a verificato oppure verifica fallita (con il dettaglio):

- FLAC: `flac -t` sul file esportato; MD5 dello STREAMINFO uguale a quello della sorgente (se è
  tutto zeri, si confronta l'hash del PCM decodificato di sorgente e uscita); Vorbis comment e immagini
  riletti uguali a quelli attesi (tag dell'overlay, copertina dopo il ridimensionamento).
- MP3: decodifica completa con `ffmpeg -v error` senza errori; durata decodificata entro
  0,1 s + 2 frame MP3 (2 × 1152 campioni) dalla sorgente (delay/padding dell'encoder); tag ID3 riletti:
  versione come da profilo, ID3v1 presente solo se richiesto, stessi frame e valori della mappatura,
  copertina (APIC) presente solo se attesa.
- FLAC ridotto: vedi *FLAC ridotto*.
- `cover.jpg`: riletto e confrontato byte per byte.
- Per una traccia *forzata* il `flac -t` sull'uscita è sostituito dal confronto dell'audio decodificato
  (passando sugli errori) con la sorgente.

Nel report: conteggi *verificati* / *verifiche fallite*, elenco dei fallimenti con il motivo, elenco
delle tracce forzate; durante l'export il file in corso mostra la fase «verifica». Con *Verifica*
disattivata gli elementi restano *scritti*.

### ReplayGain

Opzione per destinazione nel profilo di export (*Impostazioni → Export*): Disattivato (default),
Traccia, Traccia + album. Si scrivono solo dei tag; l'audio non viene mai modificato (niente
`--scale`, niente mp3gain).

- Calcolo: ReplayGain 2.0 (EBU R128, riferimento −18 LUFS) con `ffmpeg ebur128` sulla sorgente FLAC.
  Guadagno di traccia = −18 − loudness integrata, arrotondato a 2 decimali (`-3.21 dB`); picco = true
  peak lineare con 6 decimali (`0.987654`). Il guadagno d'album viene dalla loudness integrata di tutte
  le tracce messe in sequenza (`concat`), non dalla media dei guadagni; il picco d'album è il massimo
  dei picchi di traccia. Se le tracce di un album hanno sample rate o canali diversi, prima del concat
  si convertono al formato più frequente dell'album (a parità, il più alto).
- Che cos'è l'album: l'album così com'è raggruppato nel workspace (overlay), con tutte le sue
  tracce, anche quelle non selezionate per l'export. Per questo il guadagno d'album non cambia se si
  esporta solo una parte dell'album.
- Tag: FLAC `REPLAYGAIN_TRACK_GAIN`, `REPLAYGAIN_TRACK_PEAK` e, in modalità album,
  `REPLAYGAIN_ALBUM_GAIN`, `REPLAYGAIN_ALBUM_PEAK`; MP3 gli stessi nomi come frame `TXXX` (ID3v2.4 e
  2.3). Quando l'opzione è attiva ogni tag ReplayGain dell'overlay (qualsiasi maiuscole/minuscole, più
  `REPLAYGAIN_REFERENCE_LOUDNESS`) viene sostituito da quelli calcolati; in modalità *Traccia* anche
  quelli d'album vengono rimossi, per non lasciare valori incoerenti. Con l'opzione disattivata i tag
  dell'overlay restano come sono. La verifica dopo l'export si aspetta questi tag.
- Tracce silenziose (loudness sotto la soglia assoluta di −70 LUFS) o non misurabili: nessun tag
  ReplayGain per quella traccia e un avviso nel report; l'export non fallisce.
- Cache: le misure sono salvate nel database, per traccia (percorso, dimensione, mtime) e per
  album (insieme delle tracce con dimensione/mtime e formato del concat); se un file cambia, si
  rimisura. Ogni traccia e ogni album si misurano una volta sola anche se servono a entrambe le
  destinazioni. Il calcolo avviene all'inizio dell'export (fase «ReplayGain», con avanzamento),
  occupa gli stessi slot di `MAX_ENCODERS` degli encoder e si interrompe con *Interrompi export…*.
- Report: per album, guadagno minimo e massimo delle tracce, guadagno e picco d'album, avvisi.

### Radici e cartelle base di export

- Radici consentite (`FLACFLOW_EXPORT_ROOTS`, percorsi del container separati da virgola): le
  uniche cartelle in cui FlacFlow può scrivere. Se la variabile non c'è valgono le due variabili
  storiche `FLACFLOW_EXPORT_FLAC` / `FLACFLOW_EXPORT_MP3` (default `/export/flac`, `/export/mp3`).
  Le radici vengono create (se mancano) e controllate all'avvio; l'elenco con eventuali problemi è
  in `/api/config` e in Impostazioni → Export.
- Cartella base di ogni destinazione nel profilo di export: un percorso assoluto del container,
  dentro una radice (percorsi risolti, symlink compresi). Si sceglie con *Sfoglia…* (browser limitato
  alle radici, con «Nuova cartella»); l'anteprima del template mostra il percorso completo. La
  cartella viene creata all'export se manca. I profili esistenti ricevono come base le radici
  storiche (FLAC → `/export/flac`, MP3 → `/export/mp3`).
- Controllo di sovrapposizione: una cartella base (e ogni radice, all'avvio) non può essere
  uguale a, dentro a, né contenere sorgente (`/source`), configurazione (`/config`) o cartella del
  workspace. Il confronto usa i percorsi normalizzati e anche l'identità sul disco (dispositivo +
  inode, risalendo le cartelle): intercetta lo stesso disco montato due volte con nomi diversi
  (`/mnt/user/Music` su `/export` e `/mnt/user/Music/Acquisti` su `/source`). Per ogni cartella in
  cui sta per scrivere, l'anteprima ricontrolla tutte le cartelle antenate. Limite: se la sorgente è
  montata *sotto* la cartella base a più di due livelli e nessun percorso di output la attraversa,
  non è rilevabile; in ogni caso FlacFlow non scrive mai dentro la sorgente.
- Destinazioni condivise: FLAC e MP3 possono avere la stessa cartella base (o cartelle annidate);
  i template restano separati. Lo stesso percorso completo per le due destinazioni è un errore
  bloccante (in pratica non succede, le estensioni differiscono); se entrambe vogliono `cover.jpg`
  nella stessa cartella viene scritto una sola volta (la seconda riga è «condiviso»).
- Storico e pulizia dei temporanei: lo storico salva il percorso assoluto e la cartella base di ogni
  file, solo come informazione. Cambiare la cartella base o il template di un profilo non tocca i file
  già esportati, che restano dove sono. All'avvio i temporanei di export interrotti vengono ripuliti in
  tutte le radici (visita limitata in profondità, senza entrare nella sorgente).
- Importazione impostazioni: le cartelle base sono esportate nel file. Importando su un'altra
  installazione, una cartella base non valida lì (fuori dalle radici o in sovrapposizione) viene
  sostituita dal default della destinazione con un avviso nell'anteprima, così i file restano
  portabili.

Esempi:

- *Stessa cartella per FLAC e MP3*: radice `/export`, base `/export/Musica` per entrambi (template
  diversi se serve: `…/{title}` + estensione).
- *Cartelle separate*: due volumi `/export/flac` e `/export/mp3` (default), oppure una radice e basi
  `/export/FLAC` e `/export/MP3`.
- *Volume unico*: `/mnt/user/Music/Esportati:/export` e `FLACFLOW_EXPORT_ROOTS=/export`.

### Avvisi e errori dell'anteprima di export

- Errori bloccanti: due tracce verso lo stesso file (confronto senza distinzione maiuscole/minuscole,
  come su SMB), tag obbligatori o segmenti di percorso vuoti, file sorgente cambiato o scomparso dopo il
  caricamento, radici di export non scrivibili o sovrapposte alla sorgente.
- Nomi di tag non validi (caratteri non ASCII o `=`) sono errori bloccanti per quella traccia; le
  regole `tag_set` / `tag_from_path` li saltano con un avviso di errore.
- File già esistenti a destinazione (l'unica fonte dei conflitti: lo storico non conta; confronto senza distinzione maiuscole/minuscole, anche sulle
  cartelle: l'anteprima mostra il percorso reale su disco e i nuovi file vanno nelle cartelle già esistenti,
  senza creare gemelle con maiuscole diverse): si sceglie *salta* o *sovrascrivi* (con conferma).
- Album scritto in più cartelle (avviso non bloccante, in evidenza): succede per esempio quando una
  traccia ha un `ARTIST` con più valori e manca `ALBUMARTIST`, e `{albumartist|artist}` produce una
  cartella diversa. L'avviso elenca le cartelle e le tracce responsabili. Il rimedio è impostare
  `ALBUMARTIST` sull'album; quando il primo segmento del template usa solo `albumartist`/`artist` c'è il
  pulsante *Imposta ALBUMARTIST su tutto l'album* (usa il valore più frequente; annullabile con `⌘Z`).

### Confronto con il flusso precedente

La voce Confronto del menu valida FlacFlow rispetto a quello che si faceva prima (MP3 prodotti da altri programmi, FLAC ripuliti con script). Richiede un workspace aperto. Non scrive mai nulla nelle cartelle di export e nei sorgenti.

1. Riferimenti: si trascinano uno o più file `.mp3`/`.flac` (caricati in streaming in `/config/tmp/compare/<sessione>/`, max 300 MB per file; il limite di 25 MB delle immagini non cambia), oppure si scelgono file o intere cartelle nel browser in sola lettura delle radici di `FLACFLOW_EXPORT_ROOTS`. Se è configurata `FLACFLOW_REFERENCE_ROOTS`, accanto alle cartelle di export compare la terza origine «Riferimenti», con lo stesso browser e lo stesso abbinamento automatico; senza radici di riferimento l'origine non si vede. Il formato è verificato dal contenuto, non dall'estensione.
2. Abbinamento alle tracce del workspace: per tag (album + disco + traccia), poi titolo simile (somiglianza ≥ 0,85 dopo aver tolto maiuscole, punteggiatura e suffissi come «(Album Version)»), infine durata (±1,5 s). Ogni riga mostra confidenza e motivo; si può correggere con il menu a tendina con ricerca o escludere. Le coppie con confidenza sotto il 50 % partono escluse.
3. Confronto: si sceglie un profilo di export (per i riferimenti MP3 valgono le impostazioni MP3 del profilo, per i FLAC quelle FLAC, per Opus e AAC quelle della destinazione Opus/AAC, copertina e ReplayGain compresi). Per Opus e AAC il verdetto usa soglie di fedeltà più larghe (ΔSNR 2,0 dB per Opus e 1,5 dB per AAC contro 1,0 dB per l'MP3) e il bitrate medio entro il 15%. FlacFlow produce l'output di ogni traccia con lo stesso codice dell'export, dentro il limite `MAX_ENCODERS`, e lo confronta. Il lavoro gira in background con avanzamento e *Interrompi confronto*.
4. Risultati: riepilogo per album e una riga per traccia con il verdetto; espandendo si vedono le schede *Formato*, *Tag*, *Copertina* e *Audio* (con il grafico dello spettro medio di riferimento, FlacFlow e sorgente). Scarica report JSON salva tutto; Scarta sessione (con conferma) elimina i file temporanei (le sessioni scadono comunque dopo 24 ore e all'avvio i residui vengono eliminati).

Cosa si confronta:

- *Formato MP3*: versione/layer, sample rate, canali e modalità stereo, CRC, Xing (VBR/ABR) o Info (CBR), frame, bitrate minimo/massimo/medio e, dal LAME tag, versione dell'encoder, metodo VBR, livello `-V` (dal campo preset, con ripiego sul campo qualità), `-q`, lowpass, bitrate minimo o ABR, encoder delay e padding, CRC del tag e della musica. *FLAC*: sample rate, bit, canali, campioni, MD5 dello STREAMINFO, vendor.
- *Tag*: versione ID3, codifica del testo, ogni frame (i TXXX per descrizione) o campo Vorbis: uguale / equivalente / diverso / solo nel riferimento / solo in FlacFlow. «Equivalente» segnala differenze solo di forma (data `2020` contro `2020-01-01`, spazi finali, `3` contro `3/12`, valori multipli uniti da `/`); nulla viene normalizzato di nascosto. Anche ID3v1 e APEv2.
- *Copertina*: presenza, formato, dimensioni, peso, tipo, sha256 uguale oppure distanza dell'hash percettivo (aHash/dHash).
- *Audio*: per il FLAC, MD5 uguale. Per l'MP3 si decodificano riferimento, output FlacFlow e sorgente a float32 alla stessa frequenza (stessa regola dell'encoder: 96/192 kHz → 48, 88,2/176,4 → 44,1). ffmpeg rispetta l'encoder delay/padding del LAME tag, poi un allineamento fine per cross-correlazione (FFT, ±4096 campioni, su un segmento di 10 s del brano) assorbe le differenze residue, per esempio un riferimento senza info di gapless. Si misurano loudness integrata (LUFS) e true peak, il residuo del *null test* (riferimento − FlacFlow, in dBFS e rispetto al segnale), la fedeltà rispetto alla sorgente (SNR del residuo di ciascun MP3 contro il FLAC), la frequenza di taglio e lo spettro medio.

Verdetto per traccia: equivalente (stessa modalità/qualità VBR/bitrate minimo o target, sample rate, canali, versione ID3; |ΔSNR| ≤ 1 dB; |ΔLUFS| ≤ 0,2 LU; tag e copertina senza differenze reali), differenze nei metadati (audio equivalente ma tag, copertina o versione ID3 diversi), differenze audio (con le cause, per esempio «qualità VBR diversa»). Le soglie sono costanti in `backend/flacflow/core/compare/verdict.py`. Due MP3 della stessa sorgente non sono mai identici byte per byte (dither, versione di lame): per questo si usa la fedeltà rispetto alla sorgente invece dell'uguaglianza dei file.

### Controllo delle destinazioni

Quando il workspace è caricato parte un lavoro in background (barra dei lavori, con *Interrompi*) che guarda cosa c'è già dove
l'export scriverebbe. Si ripete quando cambiano il profilo, il suo template o le destinazioni scelte nella pagina Export. Con il
profilo predefinito (il primo) usa le sue destinazioni attive. Sono avvisi non bloccanti: compaiono sull'album (colonna
*Destinazioni*, scheda dell'album) e di nuovo nell'anteprima di export. Non viene salvato nulla: i risultati vivono quanto il workspace.

- *Già presente in FLAC / MP3 / Opus / AAC / FLAC ridotto*: la cartella dell'album calcolata dal template contiene già dei file. Il badge elenca
  la cartella e i primi file. Il conflitto vero (stesso file) si decide poi nell'anteprima: salta o sovrascrivi, con conferma.
- *Probabile doppione* (solo destinazione FLAC): nella cartella del primo livello del template (di solito l'artista) si cercano i
  FLAC con lo stesso MD5 audio dello STREAMINFO di una traccia dell'album, ad esempio un album ricomprato con un altro titolo. Si legge
  solo l'intestazione dei file e la ricerca è limitata a 2000 FLAC per cartella cercata: se il limite scatta il badge lo dice
  («ricerca parziale»). I file nella cartella dell'album stesso sono già coperti da *Già presente*.

### Storico degli export

FlacFlow registra ogni file che ha scritto e verificato (destinazione, percorso assoluto, dimensione, mtime, sha256 calcolato sui byte
finali, traccia sorgente, cartella dell'album, workspace, profilo) e gli spostamenti dell'archivio. Si registrano solo i file *verificati*
(o *scritti*, se la verifica è disattivata nel profilo); i file saltati o con verifica fallita non entrano nello storico.

Lo storico è solo informativo: nessuna funzione lo legge per decidere qualcosa (conflitti, pulizia, acquisti, avvisi).

- Export → Storico (con un collegamento da Impostazioni): elenco delle esecuzioni (data, cartella del workspace, profilo,
  file scritti / rimossi per destinazione), espandibile fino ai singoli file. *Dimentica questa esecuzione* e *Svuota storico*
  cancellano solo le voci del database (con conferma): i file esportati non vengono mai toccati.
- Conservazione: in Export → Storico si indica per quanti giorni tenere le voci (predefinito 90, `0` = senza limite). Le voci più
  vecchie si eliminano all'avvio e una volta al giorno (e subito dopo aver salvato un valore più corto). L'impostazione è nel file
  delle impostazioni (`general.history_retention_days`).
- Se un nuovo export sovrascrive un file con lo stesso percorso, la voce vecchia resta ma è segnata «sovrascritto».

### Verifica cartella

Export → *Verifica cartella* controlla una cartella dentro le radici di export (si sceglie con lo stesso selettore di cartelle degli
export, limitato alle radici; accetta anche le cartelle dentro `FLACFLOW_REFERENCE_ROOTS`). Non usa lo storico e non modifica nulla. Per ogni file audio (`.flac`, `.mp3`, `.opus`, `.m4a`):

- decodifica: `flac -t` per i FLAC (che confronta anche l'MD5 dello STREAMINFO; senza MD5 è un avviso), decodifica completa con ffmpeg
  per MP3, Opus e M4A, con tutti gli errori che ffmpeg segnala;
- tag obbligatori: sono quelli della regola *Controlla tag obbligatori* attiva nella pipeline Comune (se ce ne sono più di una, l'unione
  dei loro tag; se la regola manca o è spenta, l'elenco predefinito della regola: `TITLE`, `ARTIST`, `ALBUM`). Per gli MP3 il tag è cercato
  nel frame ID3 corrispondente (`TITLE` → `TIT2`, e così via, altrimenti `TXXX`);
- copertina: incorporata nel file, oppure un file immagine con uno dei nomi di copertina (Impostazioni › Generali) nella cartella;
- manifest: se nella cartella di un album c'è un `flacflow.json`, dimensione e sha256 di ogni file elencato devono coincidere; i file
  mancanti e le differenze sono nel report.

Il report resta in memoria (non è salvato) e si scarica come JSON; la vista mostra prima i file con problemi. Il lavoro usa gli stessi slot
di `MAX_ENCODERS` degli altri, si interrompe con *Interrompi*, mostra l'avanzamento nella barra dei lavori e non parte durante un export.
Se trova errori manda la notifica `audit_problems` («Verifica cartella: problemi trovati»).

### Applica struttura

Strumenti → *Applica struttura* riorganizza una cartella già esportata (o creata a mano) con un template, senza passare dal workspace. Non
usa lo storico: guarda solo i file che ci sono.

1. Si sceglie una cartella dentro le radici di export (le radici di riferimento sono in sola lettura e vengono rifiutate, come la sorgente,
   la cartella di configurazione, la staging e le radici d'archivio; si rifiuta anche una cartella che ne *contiene* una, per esempio
   `/source` montata dentro la cartella scelta, e le cartelle protette sotto la cartella scelta non vengono lette né toccate) e un template: quello di una destinazione di un profilo, oppure uno
   scritto lì (con la stessa validazione in tempo reale delle impostazioni di export). Il percorso è relativo alla cartella scelta.
2. *Analizza cartella* avvia un lavoro in background (barra dei lavori, con i file letti, *Interrompi*) che legge i tag di ogni file `.flac`, `.mp3`, `.opus` e `.m4a` (sottocartelle comprese; i collegamenti simbolici si saltano)
   e calcola il nuovo percorso con lo stesso motore dei template e la stessa sanificazione dell'export. L'estensione di ogni file resta
   quella che ha. `multidisc` e il numero del disco vengono dai tag (`DISCNUMBER`, `DISCTOTAL`) o, in loro assenza, dai dischi distinti
   trovati per lo stesso album e lo stesso album artist nell'insieme analizzato (anche dal nome di una cartella come `CD2`).
3. L'anteprima mostra vecchio → nuovo raggruppato per album, con una spunta per file e per album. Restano fuori, in elenchi a parte: i file
   già al loro posto, quelli con variabili del template mancanti, i conflitti (con un file che esiste e non si sposta, oppure fra due file
   spostati, senza distinguere maiuscole e minuscole) e i file illeggibili.
4. Quando la cartella di un album (o le cartelle dei suoi dischi) finisce in una sola cartella nuova, i file collegati la seguono: immagini
   `.jpg` e `.png`, extra `.pdf`, `.cue`, `.log` e `.txt`, `flacflow.json` e le playlist `.m3u8`. Le playlist e il manifest si riscrivono con
   i nuovi percorsi relativi. Se l'album non si sposta per intero (file deselezionati, conflitti) i file collegati restano dove sono; un file
   collegato che troverebbe il posto occupato non si sposta e il report lo dice.
5. *Applica* avvia un lavoro in background (barra dei lavori, *Interrompi*). Sullo stesso filesystem è una rinomina; fra filesystem diversi
   il file si copia, si verifica (dimensione e sha256) e solo allora si elimina l'originale. Non si sovrascrive mai niente: se la destinazione
   esiste il file non si sposta. Al termine le cartelle rimaste vuote si eliminano fino alla cartella scelta, esclusa.

Se la cartella cambia fra l'anteprima e l'avvio (file aggiunti, tolti o modificati) l'avvio risponde con un errore e va rigenerata l'anteprima. L'avvio non rilegge i tag: usa il piano del lavoro di analisi e controlla di nuovo solo l'elenco dei file.
Il report finale è nella pagina e si scarica come JSON; l'esecuzione compare anche nello storico, solo come informazione. Analisi e spostamento non partono durante
un export o una verifica cartella (e viceversa).

### Pulizia del workspace

Dopo l'export, *Pulisci workspace…* agisce solo sugli album esportati con successo e verificati.
Le modalità sono tre:

| Modo | Effetto |
|---|---|
| Rimuovi dal workspace | I file sorgente restano dove sono; gli album esportati vengono tolti dal workspace |
| Archivia originali | Le cartelle sorgente vengono spostate, senza modificarle, nella cartella d'archivio (vedi sotto); preselezionata se l'archivio è configurato |
| Elimina sorgenti e rimuovi | Cancellazione definitiva, con seconda conferma digitando il numero di file |

(La cartella *Processati* e la modalità «Sposta» non esistono più. Un file di impostazioni importato
che contiene ancora `processed_dir` viene accettato, ma la voce è ignorata con un avviso
nell'anteprima.)

Regole di sicurezza:

- Gli album con tracce forzate (sorgente corrotta esportata su richiesta) si possono lasciare o archiviare
  (spostare non distrugge nulla), ma non eliminare: per loro «Elimina sorgenti e rimuovi» non li riguarda,
  con spiegazione nel dialog.
- Un file conta come esportato solo se è stato scritto e verificato da quell'export (*scritto* basta
  solo se la verifica era disattivata per quella destinazione in quel run; *verifica fallita* non conta
  mai, e blocca l'album anche per «Rimuovi dal workspace»). I file *saltati* perché già
  presenti a destinazione valgono solo per il FLAC, e solo se il FLAC esistente ha lo stesso MD5
  dell'audio (STREAMINFO, non nullo) della sorgente; i file MP3 saltati non sono verificabili.
  Gli album con file saltati non verificati compaiono in un elenco separato con avviso e sono
  ammessi solo a «Rimuovi dal workspace», a meno di spuntare *Includi comunque questi album* (opt-in esplicito).
- Se dopo l'export sono stati modificati tag, copertine, raggruppamento dell'album o il file
  sorgente, l'album è bloccato per «Elimina sorgenti e rimuovi» («modificato dopo l'export: riesporta»); «Rimuovi dal workspace»
  resta sempre possibile.
- Se l'export non conteneva una destinazione FLAC (solo MP3), «Elimina sorgenti e rimuovi» richiede una conferma
  esplicita in più: i FLAC sorgente sarebbero gli unici.
- Una cartella viene eliminata per intero solo se ogni file audio al suo interno è stato
  esportato; l'elenco dei file non FLAC che vengono eliminati con la cartella (immagini, PDF, cue…) è
  mostrato per nome (fino a 200). Altrimenti si toccano solo le tracce esportate.
- Dal workspace vengono dimenticate solo le tracce i cui file sono stati davvero eliminati:
  se un'operazione fallisce, quelle tracce restano.

### Archiviazione degli originali

L'archiviazione conserva gli acquisti «così come sono arrivati», separati dai FLAC/MP3 processati.

- Radici d'archivio: `FLACFLOW_ARCHIVE_ROOTS` (percorsi del container separati da virgola, nessuna di
  default), es. un volume dedicato `/mnt/user/Music/Originali:/archive` con `FLACFLOW_ARCHIVE_ROOTS=/archive`.
  All'avvio vengono create se mancano e controllate (scrivibili, senza sovrapposizioni): `/api/config` e
  Impostazioni → Generali ne mostrano lo stato. Una radice d'archivio non può sovrapporsi a `/source`,
  `/config` né alle radici di export (e viceversa).
- Cartella d'archivio: Impostazioni → Generali → *Archivio degli originali*, con lo stesso browser di
  cartelle degli export (*Nuova cartella* inclusa). Deve stare dentro una radice e fuori da sorgente,
  configurazione, workspace e cartelle base di export, e non può contenerli: il controllo confronta i percorsi
  e anche dispositivo/inode (stessa cartella montata due volte con nomi diversi). Vuota = archiviazione non
  configurata (in *Pulisci workspace…* l'opzione è disattivata con un link alle impostazioni).
  Il file delle impostazioni la include; importata su un'installazione dove non è utilizzabile diventa vuota,
  con un avviso (come le cartelle base).
- Cosa fa «Archivia originali»: per gli album idonei (le stesse regole di *Elimina*: esportati e
  verificati, non modificati dopo l'export) sposta la cartella sorgente intera, o i soli file esportati se
  nella cartella restano altre tracce, in `<cartella d'archivio>/<percorso relativo alla cartella del workspace>`,
  ad esempio `Acquisti/2026-12 OTOTOY/Night Signals` → `<archivio>/2026-12 OTOTOY/Night Signals`.
  Non sovrascrive mai (se il nome esiste aggiunge ` (2)`), non segue i collegamenti simbolici e ricontrolla la
  sovrapposizione subito prima di scrivere. Sullo stesso disco è un unico spostamento; su dischi diversi copia,
  verifica (dimensione e sha256 dei file audio) e solo dopo cancella la sorgente: se qualcosa fallisce la
  copia viene annullata e la sorgente resta dov'era. Le cartelle rimaste vuote vengono rimosse fino alla
  cartella del workspace, esclusa. Fa eccezione la cartella del workspace che è essa stessa la cartella di un album archiviato (l'acquisto): se resta vuota si rimuove. Un contenitore come `Acquisti` resta sempre, come la radice della sorgente e il genitore di uno ZIP. Se la cartella del workspace è essa stessa l'album, i file finiscono
  direttamente nella cartella d'archivio.
- Storico: ogni spostamento è registrato come informazione (percorso originale → percorso in archivio, data,
  esecuzione). Nulla lo rilegge: un archivio aperto in seguito come sorgente è una sorgente come le altre.
  *Dimentica* e la conservazione dello storico cancellano anche queste voci.
- Il report della pulizia elenca ogni spostamento (da → a) e gli eventuali fallimenti con il motivo, nella
  vista dell'esecuzione e in Export › Storico (*Originali archiviati*).

### Archivi ZIP come sorgente

Gli acquisti arrivano spesso come `.zip` (Bandcamp, Qobuz…). Il browser di `/source` mostra i file `.zip`
accanto alle cartelle, con icona, numero di FLAC al loro interno e dimensione decompressa
(letti solo dalla directory centrale dello ZIP: nulla viene estratto per sfogliare).
*Apri come workspace* su uno ZIP:

1. Controlla lo ZIP: file valido, nessun membro cifrato (rifiutato con messaggio), protezione dallo
   *zip-slip* (nomi assoluti, `..`, lettere di unità, barre inverse → ZIP rifiutato), collegamenti simbolici
   ignorati con un avviso, limiti di numero di elementi (`FLACFLOW_ZIP_MAX_ENTRIES`, 20000), dimensione
   decompressa totale (`FLACFLOW_ZIP_MAX_BYTES`, 50 GB) e rapporto di compressione sospetto
   (`FLACFLOW_ZIP_MAX_RATIO`, 200), spazio libero nell'area di staging (dimensione estratta +
   `FLACFLOW_ZIP_FREE_MARGIN`, 512 MiB).
2. Estrae in background, con avanzamento (nel Workspace e nella barra dei lavori) e annullabile (si
   chiude il workspace: la cartella parziale viene rimossa), solo FLAC, immagini (jpg/jpeg/png) e i file
   utili come file extra (pdf, cue, log, txt); il resto viene saltato. La lettura dallo ZIP verifica il CRC di
   ogni membro.
3. Lavora poi sulle copie estratte (tag, integrità, analisi, ReplayGain, confronto, export). Lo ZIP
   non viene mai modificato; se cambia dopo l'apertura (dimensione o data) l'export lo segnala come
   «sorgente cambiata».

L'area di staging è `FLACFLOW_STAGING` (default `/config/staging`). Per ZIP hi-res molto grandi conviene
montare un volume dedicato (es. una cache SSD: `/mnt/cache/flacflow-staging:/staging` con
`FLACFLOW_STAGING=/staging`). Non può sovrapporsi a `/source`. Ogni sotto-cartella è
`<id workspace>-<casuale>` con un file marcatore: all'avvio vengono cancellate solo le cartelle così
fatte che nessun workspace referenzia.

Nello storico e nelle intestazioni la sorgente è
`percorso/dello/zip.zip!percorso/interno.flac` (il `!` non viene mai risolto come percorso reale sotto
`/source`).

Le copie estratte vengono sempre cancellate: alla chiusura del workspace e, nelle tre modalità,
appena nel workspace non resta nessuna traccia (se *Rimuovi dal workspace* lascia album non ancora
esportati, la cartella di staging resta finché servono). *Archivia* ed *Elimina* agiscono sullo ZIP,
che è indivisibile: sono possibili solo se tutti gli album dentro sono esportati e verificati (e lo
ZIP è ancora quello aperto); altrimenti resta solo *Rimuovi dal workspace*, con la spiegazione nel dialog.
*Elimina* chiede di digitare il numero di file (1 ZIP + i file al suo interno, mostrato nel riepilogo).
*Archivia* sposta lo ZIP in `<cartella d'archivio>/<nome>.zip`, **a prescindere dalla sottocartella di
`/source`** da cui proviene (la radice del workspace è la cartella che contiene lo ZIP, come per le
cartelle); se il nome esiste si aggiunge «(2)». Lo spostamento è nel report e, come informazione, nello storico.

Un workspace ZIP sopravvive al riavvio finché la sua cartella di staging esiste; se manca
diventa un errore «Staging mancante: riapri lo ZIP» (non c'è riestrazione automatica: potrebbero essere
decine di GB). Un'estrazione interrotta da un riavvio si chiude con l'errore di caricamento interrotto e
la cartella parziale viene rimossa.

### File extra e manifest di provenienza

Due opzioni del profilo di export, solo per la destinazione FLAC.

- File extra (spenti di default: nessuna estensione selezionata, si abilitano per profilo scegliendo le estensioni). Copia accanto all'album i file con le estensioni scelte
  (`pdf`, `cue`, `log`, `txt`, `jpg`, `png`; `jpg` comprende anche `.jpeg`). Li cerca nella cartella sorgente
  dell'album e nelle sottocartelle disco delle sue tracce (per uno ZIP, nelle copie estratte) e li scrive
  nella cartella dell'album di destinazione (la stessa di `cover.jpg`), mantenendo il percorso relativo
  (`CD1/booklet.pdf` resta `CD1/booklet.pdf`). Un album scritto in più cartelle riceve i file in ciascun
  gruppo, come `cover.jpg`. File nascosti e collegamenti simbolici sono ignorati (massimo 300 file per album).
- I file non vengono rinominati: solo il nome è sanificato con la stessa tabella dei template (e normalizzato
  NFC). Se due nomi danno lo stesso file, se il nome coincide senza distinguere le maiuscole con una traccia, con
  `cover.jpg`, con un altro extra o con il file di un altro album, l'anteprima segnala un errore bloccante.
  Un file già presente segue la scelta salta / sovrascrivi come per le tracce.
- Se `cover.jpg` è attivo e `jpg` è tra le estensioni, l'immagine scelta come copertina della cartella
  (la prima che corrisponde ai nomi in Impostazioni › Generali) non viene copiata anche come extra, per non avere
  due copie della stessa copertina. Le altre immagini (`back.jpg`, scansioni) sì. Con `cover.jpg` spento l'immagine
  viene copiata come ogni altro file.
- La copia passa da un temporaneo con rinomina atomica; la verifica rilegge il file e confronta dimensione e sha256
  con la sorgente. Lo storico registra il file come `extra`. Se la sorgente cambia
  dopo l'anteprima l'export chiede di rigenerarla.
- Un extra fallito rende l'album «non esportato con successo»: la pulizia non lo tocca.

Manifest di provenienza (spento di default). Scrive `flacflow.json` in ogni cartella album di destinazione, UTF-8, indentato e con
l'ordine delle chiavi fisso:

```json
{
  "format": "flacflow-manifest",
  "version": 1,
  "flacflow_version": "0.3.0",
  "exported_at": "2026-12-06T21:00:00Z",
  "provider": "OTOTOY",
  "source": {"kind": "folder", "path": "Acquisti/OTOTOY/Night"},
  "profile": "Standard",
  "album": {"artist": "Yuki", "album": "Night", "date": "2020", "discs": 2, "tracks": 4},
  "files": [
    {"path": "Disc 1/01. Opening.flac", "kind": "track", "size": 123, "sha256": "…", "audio_md5": "…"},
    {"path": "cover.jpg", "kind": "cover", "size": 45, "sha256": "…"}
  ],
  "rules_applied": [{"type": "pipeline", "label": "Pipeline OTOTOY"}]
}
```

`source` vale `{"kind": "zip", "path": "<percorso interno>", "zip": "<percorso dello ZIP>"}` per un archivio.
`path` dei file è relativo alla cartella dell'album, ordinato; `audio_md5` è l'MD5 di STREAMINFO delle sole tracce.
`rules_applied` elenca le pipeline e le modifiche in blocco applicate (e non annullate) alle tracce dell'album, ed è
omesso se non ce ne sono. Il manifest è scritto per ultimo, dopo che tutti i file dell'album sono stati scritti e
verificati in quell'export, con temporaneo e rinomina atomica, riletto e registrato nello storico come `manifest`.
Se anche un solo file dell'album è fallito o è stato saltato (già presente) il manifest non viene scritto e l'export lo
mostra come saltato con il motivo. Un manifest già presente segue la scelta salta / sovrascrivi.

### Nuovi acquisti

Un controllo periodico guarda i primi due livelli di `/source` (solo elenco dei file e date: nessuna estrazione e nessuna
scrittura) e segnala le cartelle e gli ZIP con FLAC da processare che non sono il workspace aperto. Non guarda lo storico:
ciò che è in `/source` è da processare, e la pulizia (*Archivia originali* o *Elimina sorgenti e rimuovi*) lo toglie dall'elenco. Con
*Rimuovi dal workspace* i file restano in `/source` e quindi tornano a comparire.

- L'icona a vassoio nell'intestazione mostra il numero di nuovi acquisti; il pannello elenca nome, tipo (cartella o ZIP),
  dimensione, FLAC, quando è stato trovato, con *Apri come workspace* (disattivato con un messaggio se c'è già un workspace aperto),
  *Ignora* e *Ignora tutti*, e *Controlla ora* per un controllo immediato anche se quello automatico è spento.
- Intervallo in Impostazioni › Generali (default 5 minuti, `0` = spento). Gli acquisti già annunciati (e quelli ignorati) sono
  ricordati solo in memoria: dopo un riavvio del container l'elenco si ricostruisce da `/source` e parte una sola notifica
  riassuntiva, «N acquisti da processare» (se c'è almeno un acquisto e la notifica «nuovi acquisti» è attiva su una destinazione),
  invece di una per ogni cartella. *Ignora* vale fino al prossimo riavvio.
- Un contenitore di primo livello (`Acquisti`, `Bandcamp`) senza FLAC propri non è un acquisto: lo sono le sue cartelle e i suoi
  ZIP. Una cartella toccata da meno di 30 secondi si considera in copia e viene segnalata al controllo successivo. Una cartella
  senza FLAC si riguarda solo se cambia la sua data (o con *Controlla ora*). Gli elementi spariti dalla sorgente vengono dimenticati.

### Modalità automatica

Opzione per provider (Impostazioni › Provider › Modalità automatica), spenta di default, con: interruttore, «esporta anche se ci sono avvisi»,
profilo di export (se non scelto, il primo) e pulizia (Lascia oppure Archivia; l'eliminazione degli originali non esiste in automatico).
Se il profilo scelto viene eliminato, la modalità automatica di quel provider si spegne e FlacFlow lo segnala; un profilo scelto che non esiste
più ferma comunque l'acquisto con un motivo, senza ripiegare su un altro. Il controllo di integrità parte solo dopo che l'acquisto è stato
riconosciuto come automatico.

Quando arriva un nuovo acquisto (dopo l'avvio: quelli già presenti in `/source` al riavvio non partono da soli) e un provider ha la modalità
accesa, un job lo elabora in un workspace interno, che il tuo workspace non vede e non può toccare:

1. apertura e caricamento, controllo di integrità, riconoscimento del provider. Se l'acquisto non è riconosciuto con certezza come un provider
   con la modalità accesa, il job lo lascia a te senza dire niente;
2. regole del provider e della Comune, poi validazione (le verifiche della pipeline) e anteprima di export con il controllo dei percorsi;
3. se non ci sono errori (e avvisi, a meno che il provider li permetta), export con il profilo del provider, verifica dei file, pulizia scelta;
4. notifica «Modalità automatica: acquisto elaborato» e workspace interno scartato.

Non sovrascrive mai: un percorso già occupato, un file corrotto, un errore, un avviso non permesso, un export non riuscito o una pulizia
non riuscita fermano il job. In quel caso la sorgente non viene toccata (prima dell'export non è stato scritto niente), arriva la
notifica «Richiede intervento» con il motivo e l'acquisto resta nella campanella con quel motivo (in memoria, fino al riavvio).
L'esito compare anche nella campanella (in coda, in elaborazione, elaborato, richiede intervento) e nello storico (solo informativo).
Mentre il job lavora la barra dei lavori mostra «Modalità automatica» con la fase.

L'app ha un solo workspace alla volta, quindi il job usa quello stesso spazio, marcato come interno: se un workspace tuo è aperto i job restano
in coda finché lo chiudi, e mentre un job lavora non puoi aprire un workspace (messaggio chiaro), né avviare Verifica cartella o
Applica struttura. L'avvio di ciascuno di questi lavori e la presa del posto da parte del job automatico passano da un unico lock, quindi non possono scavalcarsi. Un job parte solo se non sono in corso un export, una Verifica cartella o un'Applica struttura. Le notifiche
di export e pulizia del workspace interno non partono: ne arriva una sola. I media server vengono avvisati come per ogni export.

### Notifiche

Impostazioni › Notifiche. Si possono aggiungere più destinazioni, ciascuna con il proprio interruttore e gli eventi che le interessano:
export terminato (con conteggi ed errori), export fallito o interrotto, pulizia completata, nuovi acquisti trovati, problemi di integrità trovati, problemi trovati dalla verifica cartella, scansione di un media server non riuscita, acquisto elaborato in automatico, acquisto che richiede intervento, backup non riuscito.

- ntfy: URL del server, argomento, token facoltativo (`Authorization: Bearer`), priorità 1-5.
- Gotify: URL, token dell'applicazione, priorità 0-10.
- Webhook generico: URL, metodo POST, corpo JSON con i segnaposto `{event}`, `{title}`, `{message}`, `{app}`, `{version}` (inseriti già
  protetti per stare dentro le virgolette di un testo JSON) e intestazioni facoltative.
- Sono ammessi solo indirizzi `http://` e `https://`. L'invio avviene in un thread a parte con timeout di 5 secondi e un solo nuovo tentativo
  (non per gli errori 4xx): non rallenta e non blocca mai un export. L'esito dell'ultimo invio è mostrato su ogni destinazione e gli errori
  sono nel log. *Invia notifica di prova* manda un messaggio subito.
- I token e i valori delle intestazioni sono salvati nel database, non sono mai restituiti dall'API (si può solo sostituirli o rimuoverli) e non
  sono nel file delle impostazioni, salvo la casella «Includi i segreti» (spenta di default) in Importa / esporta. Importando un file senza segreti
  una notifica già esistente con lo stesso nome conserva i suoi.

### Media server

Impostazioni › Media server. Dopo un export riuscito FlacFlow chiede ai server configurati di aggiornare la libreria. Si possono
aggiungere più server, ciascuno con il proprio interruttore. Se si cambia schema, host o porta dell'URL, il segreto salvato non viene
riusato: va inserito di nuovo (con l'importazione il server resta spento finché non lo si fa). FlacFlow non segue i reindirizzamenti dei
server: un reindirizzamento è un errore, così le chiavi non finiscono su un altro indirizzo.

- Navidrome: API Subsonic `startScan` con nome utente e password (autenticazione con token e sale, la password non viaggia mai in
  chiaro). Navidrome non ha scansioni parziali: parte una scansione della libreria.
- Jellyfin: chiave API (intestazione `X-Emby-Token`). Scansione parziale con `POST /Library/Media/Updated` e i percorsi degli album
  scritti, oppure libreria completa con `POST /Library/Refresh`.
- Plex: token (`X-Plex-Token`) e uno o più id di sezione. Scansione parziale con `/library/sections/{id}/refresh?path=…` per ogni cartella
  e sezione, oppure sezione completa senza `path`.
- Per ogni server: destinazioni che avviano la scansione (per esempio solo FLAC), mappatura dei percorsi e tempo massimo per richiesta
  (default 10 secondi, un solo nuovo tentativo su errori di rete e 5xx). La mappatura sostituisce il prefisso nel container con quello che
  il server vede (`/export/flac` con `/music/flac`; vale il prefisso più lungo, anche con un percorso Windows come destinazione).
  Senza mappature i percorsi vanno al server come sono. Una cartella che le mappature non coprono, o più di 50 cartelle, fanno fare un refresh completo.
- Le cartelle inviate sono quelle degli album scritti nell'export (la cartella comune delle tracce, dischi compresi) per le
  destinazioni scelte. Se l'export non ha scritto nulla per quelle destinazioni (tutto saltato) non parte niente. Una scansione parte
  anche se qualche file dell'export è in errore, purché l'export sia finito e qualcosa sia stato scritto.
- *Prova* controlla indirizzo e credenziali senza avviare una scansione (`ping` per Navidrome, `/System/Info` per Jellyfin, l'elenco delle
  sezioni per Plex, che segnala gli id inesistenti).
- Le richieste partono in un thread a parte dopo la fine dell'export, un thread per server: un server lento o spento non ritarda né blocca
  l'export, che risulta finito subito. L'esito compare nel report dell'export (scheda *Media server*, aggiornata appena finisce) e sul
  server (ultima richiesta).
- Un errore non è mai un errore dell'export: è un avviso nel report e una notifica con l'evento «Media server: scansione non riuscita»
  (da attivare nelle notifiche).
- Password, chiavi e token sono salvati nel database, non sono mai restituiti dall'API (si possono solo sostituire o rimuovere) e non sono nel
  file delle impostazioni, salvo la casella «Includi i segreti» (spenta di default) in Importa / esporta. Importando un file senza segreti un
  server già esistente con lo stesso nome conserva i suoi, e un server nuovo resta spento finché non li inserisci.

### Impostazioni

I form lunghi (profili di export, profili encoder, sanificazione, generali, indizi dei provider) si salvano con la barra «Modifiche non salvate · Annulla modifiche · Salva» in fondo alla pagina; cambiando scheda o pagina con modifiche pendenti compare un avviso. I campi che si salvano da soli (nome e «usa pipeline Comune» del provider) mostrano un «Salvato» temporaneo.

- Provider: provider, pipeline e pipeline Comune.
- Export: profili di export, profili encoder, tabella di sanificazione dei nomi.
- Media server: Navidrome, Jellyfin e Plex (vedi *Media server*).
- Generali: regex delle cartelle disco (con prova dal vivo su nomi di esempio; deve contenere un
  gruppo `(?P<disc>…)`), nomi delle immagini considerate copertina quando i file non ne hanno una
  incorporata (default `cover, folder, front, albumart, album`), analisi automatica, intervallo del controllo dei nuovi acquisti, conservazione dello storico in giorni. Salvate nel
  database: la variabile `FLACFLOW_DISC_REGEX` fornisce solo il valore iniziale. **Le modifiche valgono
  dal prossimo caricamento di un workspace.**
- Importa / esporta: un unico file JSON (`{"format": "flacflow-settings", "version": 1, …}`) con
  provider e regole (Comune inclusa), profili encoder e di export, sanificazione, notifiche, media server e impostazioni
  generali (i segreti di notifiche e media server solo se richiesti). L'importazione valida tutto (regole, parametri, template, regex), mostra un'anteprima
  di cosa verrà aggiunto / sostituito / rimosso e poi applica in un'unica transazione (o niente).
  - Unisci: le voci con lo stesso nome vengono sostituite, quelle nuove aggiunte, il resto resta; la
    pipeline Comune viene sostituita solo se il file ne contiene (non vuota); la tabella di
    sanificazione viene unita.
  - Sostituisci tutto: provider e profili non presenti nel file vengono eliminati; gli album del
    workspace aperto assegnati a un provider eliminato restano senza provider.
- Backup: backup pianificato e manuale della configurazione (vedi *Backup della configurazione*).
- Notifiche: destinazioni ntfy, Gotify e webhook (vedi *Notifiche*).
- Prova template: editor di template con anteprima su tracce reali.

## Deploy su Unraid con Portainer

Volumi del container:

| Percorso nel container | Contenuto | Esempio Unraid |
|---|---|---|
| `/source` | Album acquistati (letti; modificati solo dalla pulizia: elimina o archivia) | `/mnt/user/Music/Acquisti` |
| `/export/flac` | Destinazione FLAC (radice e cartella base predefinite) | `/mnt/user/Music/FLAC` |
| `/export/mp3` | Destinazione MP3 (radice e cartella base predefinite) | `/mnt/user/Music/MP3` |
| `/config` | Database SQLite, copertine, miniature | `/mnt/user/appdata/flacflow` |
| `/reference` (facoltativo) | Cartelle di riferimento, solo lettura, per Confronto e Verifica cartella | `/mnt/user/Music/Vecchio` (montato con `:ro`) |

In alternativa, un volume unico (es. `/mnt/user/Music/Esportati:/export`) con
`FLACFLOW_EXPORT_ROOTS=/export`: le cartelle base si scelgono poi nei profili di export.

Facoltativo, per «Archivia originali»: un volume dedicato separato dagli export e dalla sorgente, ad
esempio `/mnt/user/Music/Originali:/archive` con `FLACFLOW_ARCHIVE_ROOTS=/archive` (nel `compose.yaml` le
due righe sono già pronte, commentate); la cartella d'archivio si sceglie poi in Impostazioni → Generali.

Facoltativo, per confrontare con file prodotti fuori da FlacFlow: un volume in sola lettura, ad esempio
`/mnt/user/Music/Vecchio:/reference:ro` con `FLACFLOW_REFERENCE_ROOTS=/reference`. FlacFlow non scrive mai
in queste radici: nessun percorso di export, archivio o pulizia le accetta. All'avvio una radice che
coincide o si sovrappone con `/source`, `/config`, la staging degli ZIP, le radici di export o quelle
d'archivio viene ignorata, con un avviso nel log.

Variabili d'ambiente:

| Variabile | Default | Significato |
|---|---|---|
| `PUID` / `PGID` | `99` / `100` | Utente e gruppo con cui gira l'app (Unraid: `nobody:users`); `/config` viene assegnato a loro |
| `UMASK` | `002` | Permessi dei file creati (`002` → file 664, cartelle 775) |
| `MAX_ENCODERS` | `2` | Processi esterni in parallelo (encoder MP3, controlli di integrità, verifiche), condivisi |
| `TZ` | — | Fuso orario, es. `Europe/Rome` |
| `ROOT_PATH` | vuoto | Solo se l'app è servita sotto un sotto-percorso dal proxy |
| `FLACFLOW_EXPORT_ROOTS` | `/export/flac,/export/mp3` | Radici di export consentite (percorsi del container, separati da virgola); vedi *Radici e cartelle base di export* |
| `FLACFLOW_ARCHIVE_ROOTS` | vuoto | Radici d'archivio consentite per «Archivia originali» (percorsi del container, separati da virgola); vedi *Archiviazione degli originali* |
| `FLACFLOW_REFERENCE_ROOTS` | vuoto | Radici di riferimento in sola lettura per Confronto e Verifica cartella (percorsi del container, separati da due punti o da virgola); vedi *Volumi*. Una radice ignorata perché si sovrappone a un'altra non si legge più, ma FlacFlow non vi scrive comunque |
| `FLACFLOW_STAGING` | `/config/staging` | Area dove vengono estratti gli ZIP aperti come workspace; vedi *Archivi ZIP come sorgente* |
| `FLACFLOW_ZIP_MAX_ENTRIES` / `_MAX_BYTES` / `_MAX_RATIO` / `_FREE_MARGIN` | `20000` / 50 GB / `200` / 512 MiB | Limiti di sicurezza all'apertura di uno ZIP (byte per `_MAX_BYTES` e `_FREE_MARGIN`) |
| `FLACFLOW_DISC_REGEX` | regex `CD1`/`Disc 2`/… | Valore iniziale della regex dischi (poi si cambia in Impostazioni → Generali) |
| `FLACFLOW_ALLOWED_HOSTS` | `*` | Elenco (separato da virgole) di header `Host` accettati: protezione da DNS rebinding. **Imposta sempre**, es. `flacflow.home.lan,192.168.1.10` (nome sul proxy Caddy + IP/nome LAN con cui apri la UI); `*` = nessun controllo |

### Immagine e versioni

Le immagini ufficiali sono pubblicate su GHCR da GitHub Actions a ogni release:

```
ghcr.io/gianlucameloni/flacflow:<versione>     # es. 0.4.2 — da usare nei deploy (versione esatta)
ghcr.io/gianlucameloni/flacflow:0.4            # ultima patch della serie 0.4
ghcr.io/gianlucameloni/flacflow:0              # ultima 0.x
ghcr.io/gianlucameloni/flacflow:latest
```

Le immagini sono multi-architettura (`linux/amd64` per Unraid, `linux/arm64`). Nei deploy conviene
fissare sempre la versione esatta e aggiornarla leggendo le note della release.
La versione in esecuzione è visibile accanto al logo e su `/api/version`.

Il progetto segue GitHub Flow: `main` è sempre rilasciabile e ogni
modifica arriva tramite pull request (la CI esegue ruff + pytest, la build del frontend e la build del
container). A ogni merge su `main`, [semantic-release](https://semantic-release.gitbook.io/) legge i
messaggi di commit ([Conventional Commits](https://www.conventionalcommits.org/)) e decide la versione:

| Commit | Effetto |
|---|---|
| `fix: …` | patch (0.4.1 → 0.4.2) |
| `feat: …` | minor (0.4.2 → 0.5.0) |
| `BREAKING CHANGE:` nel corpo o `feat!:` | major (→ 1.0.0) |
| `docs:`, `chore:`, `refactor:`, `test:`, `ci:` | nessuna release |

semantic-release crea poi il tag `vX.Y.Z` e la GitHub Release con le note generate, e pubblica l'immagine. Fino alla 1.0
il progetto resta nella serie 0.x (la base è `v0.1.0`).

Per costruire l'immagine in locale (sviluppo o registry privato):

```sh
podman build -f Containerfile -t flacflow:dev --build-arg FLACFLOW_VERSION=0.0.0-dev .
# per un'altra architettura (Mac ARM → Unraid x86): --platform linux/amd64
```

L'immagine finale pesa circa 360 MB: Python 3.12, `lame`, `flac`, `ffmpeg` statico, nessun
compilatore né `uv`.

### Stack in Portainer

1. In Portainer: *Stacks → Add stack*, incolla il contenuto di `compose.yaml` e imposta in `image:` la
   versione da usare (es. `ghcr.io/gianlucameloni/flacflow:0.4.2`).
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

Imposta anche `FLACFLOW_ALLOWED_HOSTS` con il nome del proxy e l'IP LAN (vedi sopra): senza, una pagina
web ostile potrebbe raggiungere l'app tramite DNS rebinding. Il caricamento di copertine oltre 25 MB
viene respinto in anticipo dal `Content-Length`.

Se Caddy serve l'app sotto un sotto-percorso, imposta `ROOT_PATH`. Lo streaming degli eventi
(avanzamento) usa Server-Sent Events: `reverse_proxy` di Caddy li gestisce senza opzioni particolari.

### Backup della configurazione

Impostazioni › Backup. FlacFlow salva ogni giorno, e su richiesta con «Esegui backup ora», una copia della configurazione in `/config/backups`.
Ogni backup è una coppia di file con la stessa data:

- `flacflow-backup-AAAAMMGG-HHMMSS.db`: copia coerente del database SQLite, fatta con l'API di backup di SQLite, quindi corretta anche con l'app in funzione;
- `flacflow-backup-AAAAMMGG-HHMMSS.json`: le impostazioni nello stesso formato di Importa / esporta.

I file sono scritti con un nome temporaneo e rinominati alla fine: un backup elencato è sempre completo.

- Pianificazione: attiva di default, ogni giorno alle 03:30 nel fuso del container (variabile `TZ`). Orario, attivazione e numero di copie si cambiano nella scheda.
  Il backup non usa lo slot dei lavori e non rallenta export o analisi; due backup non possono girare insieme (una seconda richiesta manuale riceve «409»).
- Conservazione: le ultime N copie (default 7, minimo 1). Dopo ogni backup quelle in più vengono eliminate.
- Segreti: il JSON non contiene i segreti, salvo la casella «Includi i segreti nel backup» (spenta di default). I token delle notifiche e i segreti dei media server
  sono salvati nel database, quindi la copia del database li contiene sempre: proteggi la cartella `backups` come proteggi il database.
- Errori: un backup fallito è scritto nel log, mostrato nella scheda (ultimo esito) e notificato con l'evento «Backup non riuscito» (`backup_failed`).
- La scheda elenca i backup con data e dimensione e permette di scaricare il JSON e il database e di eliminare una copia (con conferma).

Ripristino delle impostazioni: scarica il JSON del backup e importalo da Impostazioni › Importa / esporta.

Ripristino del database (procedura manuale):

1. Ferma il container.
2. Copia il file `.db` scelto da `/config/backups` su `/config/flacflow.db`, sostituendo quello esistente.
3. Elimina `/config/flacflow.db-wal` e `/config/flacflow.db-shm`, se ci sono.
4. Avvia il container. All'avvio le migrazioni portano il database allo schema della versione in uso.

### Backup dei dati

- Copia `/config` (nell'esempio `/mnt/user/appdata/flacflow`): contiene database (impostazioni,
  provider, storico, workspace corrente con le modifiche), copertine e miniature.
- Inoltre, Impostazioni → Importa / esporta → Scarica impostazioni produce un file JSON portabile
  con la sola configurazione (provider, regole, profili, sanificazione, generali): utile per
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
`FLACFLOW_EXPORT_MP3`, `FLACFLOW_EXPORT_ROOTS`, `FLACFLOW_ARCHIVE_ROOTS`, `FLACFLOW_REFERENCE_ROOTS`, `FLACFLOW_STAGING`, `FLACFLOW_CONFIG`, `MAX_ENCODERS`, `ROOT_PATH`, `FLACFLOW_DISC_REGEX`,
`FLACFLOW_ALLOWED_HOSTS` (in `compose.dev.yaml`: `localhost,127.0.0.1`),
`FLACFLOW_STATIC` (frontend compilato; rilevato in automatico in `frontend/dist`).
Documentazione interattiva delle API: `/docs`.

### Container (podman)

```sh
podman build -f Containerfile -t flacflow:dev .
podman compose -f compose.dev.yaml up -d --build   # UI + API su http://localhost:8080
podman compose -f compose.dev.yaml down
```

`compose.dev.yaml` monta `./dev/source`, `./dev/export/*` e `./dev/config` e gira come root (`PUID=0`).
Attenzione: la pulizia «Elimina sorgenti e rimuovi» modifica davvero `dev/source`.
Il container parte come root solo per applicare `PUID`/`PGID`/`UMASK` e subito dopo abbandona i
privilegi (`setpriv`): `/config` viene riassegnato a `PUID:PGID` (ricorsivamente, solo se la proprietà
del database o della cartella è diversa); i gruppi supplementari di root vengono scartati e, se
`PUID` corrisponde a un utente noto dell'immagine, ne vengono inizializzati i gruppi, altrimenti resta
il solo gruppo `PGID`. Le immagini base sono fissate per digest (`@sha256`, vedi `Containerfile`).
All'arresto uvicorn attende al massimo 5 s (`--timeout-graceful-shutdown 5`).

### Note sulla tag grid

- I tag multi-valore si mostrano e si digitano come `a; b` (separatore `; `). Un valore che contiene
  `; ` (o spazi iniziali/finali) non può passare da questa forma testuale: la cella apre allora un
  editor a lista (un campo per valore); lo stesso editor è nel menu contestuale e nel pannello laterale.
  I valori vuoti non vengono mai salvati: un commit vuoto rimuove il tag.
- Gli album svuotati da un'unione / spostamento sono nascosti, non eliminati (l'annullamento li
  riporta).
- Incolla: ogni cella incollata è un solo valore (non viene spezzata su `; `). Un valore su più righe selezionate le riempie tutte; N valori scorrono dall'alto in basso
  sulle righe selezionate (o dalla riga attiva se ne è selezionata una).
