"""One process-wide lock for the "may I start?" decisions of the jobs that exclude one another.

Export, Verifica cartella, Applica struttura, the opening of a workspace and the claim of the
workspace slot by an automatic job (DESIGN 14.11) each check what else is running and then start.
Without a common lock two of them could both pass the check. Every starter holds ``JOB_SLOT``
for its check-and-start only (never while the job runs), so the pair is atomic. Re-entrant, so a
starter may call another one.
"""

import threading

JOB_SLOT = threading.RLock()
