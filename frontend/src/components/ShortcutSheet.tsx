import { Keyboard } from "lucide-react";
import { Button } from "./ui/Button";
import { Dialog } from "./ui/Dialog";

interface Group {
  title: string;
  rows: [keys: string, what: string][];
}

export const SHORTCUT_GROUPS: Group[] = [
  {
    title: "Generali",
    rows: [
      ["?", "Apri questo elenco"],
      ["⌘Z", "Annulla modifica (Workspace e album)"],
      ["⇧⌘Z", "Ripeti (Workspace e album)"],
      ["Esc", "Chiudi finestra o menu · deseleziona"],
    ],
  },
  {
    title: "Selezione nella griglia",
    rows: [
      ["Clic", "Seleziona la riga"],
      ["⇧ Clic · ⇧ ↑ ↓", "Seleziona un intervallo"],
      ["⌘ Clic", "Aggiungi o togli una riga"],
      ["⌘A", "Seleziona tutte le righe visibili"],
      ["↑ ↓ ← →", "Sposta la cella attiva"],
    ],
  },
  {
    title: "Modifica",
    rows: [
      ["Doppio clic · Invio · F2", "Modifica la cella"],
      ["Tab · ⇧ Tab", "Conferma e passa alla cella accanto"],
      ["Digitare", "Inizia a modificare sostituendo il valore"],
      ["⌘C · ⌘V", "Copia e incolla una colonna (anche tra album)"],
      ["Canc · ⌫", "Rimuovi il tag della colonna dalle righe selezionate"],
      ["⌘Invio", "Salva l'editor dei valori multipli"],
      ["Doppio clic su Analisi", "Apri lo spettrogramma della traccia"],
      ["Clic destro", "Menu della riga"],
    ],
  },
];

export function ShortcutSheet({ open, onClose }: { open: boolean; onClose: () => void }) {
  return (
    <Dialog open={open} onClose={onClose} title="Scorciatoie da tastiera" size="md" footer={<Button onClick={onClose}>Chiudi</Button>} testId="shortcut-sheet">
      <div className="space-y-4">
        {SHORTCUT_GROUPS.map((g) => (
          <section key={g.title}>
            <h3 className="mb-1 text-xs font-semibold uppercase tracking-wide text-zinc-500 dark:text-zinc-400">{g.title}</h3>
            <dl className="divide-y divide-zinc-100 text-sm dark:divide-zinc-800">
              {g.rows.map(([keys, what]) => (
                <div key={keys} className="flex items-center justify-between gap-4 py-1.5">
                  <dd className="order-2 text-zinc-600 dark:text-zinc-400">{what}</dd>
                  <dt className="order-1 shrink-0">
                    <kbd className="rounded border border-zinc-300 bg-zinc-50 px-1.5 py-0.5 font-sans text-xs dark:border-zinc-700 dark:bg-zinc-800">{keys}</kbd>
                  </dt>
                </div>
              ))}
            </dl>
          </section>
        ))}
        <p className="text-xs text-zinc-500 dark:text-zinc-400">Valori multipli separati da «; ». Le modifiche sono sempre annullabili: ogni azione è un unico passo nella cronologia.</p>
      </div>
    </Dialog>
  );
}

export function ShortcutButton({ onClick }: { onClick: () => void }) {
  return (
    <Button variant="ghost" size="sm" icon={Keyboard} onClick={onClick} title="Scorciatoie da tastiera (?)" data-testid="shortcuts-button">
      Scorciatoie
    </Button>
  );
}
