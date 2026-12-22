import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";
import { ChevronsDownUp, ChevronsUpDown, FolderTree, Library, RefreshCw, Search } from "lucide-react";
import { useMemo, useRef, useState } from "react";
import { api } from "../api/client";
import type { PurchaseState, SourceStandaloneItem } from "../api/types";
import { FirstExportGuide } from "../components/FirstExportGuide";
import { usePurchases } from "../components/PurchaseList";
import { SourceCatalogView, TriCheckbox } from "../components/SourceCatalogView";
import { SourceFilesystemView } from "../components/SourceFilesystemView";
import { SourceSelectionBar } from "../components/SourceSelectionBar";
import { toast } from "../components/Toast";
import {
  type CatalogDetails,
  artistInitial,
  catalogOptions,
  filterInitials,
  matchesDetails,
  type CatalogFormatFilter,
  type CatalogGroupBy,
  type CatalogSortBy,
  type CatalogSortDir,
  type CatalogStatusFilter,
  filterCatalogAlbums,
  filterStandaloneItems,
  indexSelection,
  toggleFilteredFolders,
  groupCatalogAlbums,
  matchesStatus,
  pruneSelectedFolders,
  toggleFolderInSelection,
} from "../components/sourceCatalogModel";
import { Alert } from "../components/ui/Alert";
import { Badge } from "../components/ui/Badge";
import { Button } from "../components/ui/Button";
import { PageHeader } from "../components/ui/PageHeader";
import { Spinner } from "../components/ui/Spinner";
import { Segmented, TabPanel } from "../components/ui/Tabs";
import { usePersistentState } from "../hooks/usePersistentState";
import { useT } from "../i18n";
import { fmtDateTime } from "../lib";

type PickerTab = "catalog" | "filesystem";

const errMsg = (e: unknown) => (e instanceof Error ? e.message : String(e));

export function FolderBrowser() {
  const t = useT();
  const qc = useQueryClient();

  const [tab, setTab] = useState<PickerTab>("catalog");
  const [fsPath, setFsPath] = useState("");
  const [search, setSearch] = useState("");
  const [statusFilter, setStatusFilter] = useState<CatalogStatusFilter>("active");
  const [formatFilter, setFormatFilter] = useState<CatalogFormatFilter>("all");
  const [details, setDetails] = useState<CatalogDetails>({ store: [], year: [], codec: [], initials: [] });
  const [genreFilter, setGenreFilter] = useState<string[]>([]);
  const [groupBy, setGroupBy] = usePersistentState<CatalogGroupBy>("flacflow.picker.groupBy", "artist");
  const [sortBy, setSortBy] = usePersistentState<CatalogSortBy>("flacflow.picker.sortBy", "artist");
  const [sortDir, setSortDir] = usePersistentState<CatalogSortDir>("flacflow.picker.sortDir", "asc");
  const [collapsed, setCollapsed] = useState<Set<string>>(() => new Set());

  // Shared selection across Catalog and Filesystem tabs
  const [selectedFolders, setSelectedFolders] = useState<string[]>([]);
  const [selectedStandalone, setSelectedStandalone] = useState<SourceStandaloneItem | null>(null);
  const lastClickedAlbum = useRef<string | null>(null);
  const pickerRef = useRef<HTMLDivElement>(null);

  const queue = usePurchases().data?.queue ?? [];
  const removeQueued = useMutation({
    mutationFn: api.removeQueuedPurchases,
    onSuccess: (view) => qc.setQueryData(["purchases"], view),
    onError: (e) => toast(errMsg(e), "error"),
  });

  const inventory = useQuery({
    queryKey: ["source-catalog"],
    queryFn: () => api.sourceCatalog(false),
    refetchInterval: 60_000,
  });

  const preview = useQuery({
    queryKey: ["source-preview"],
    queryFn: api.sourcePreview,
    enabled: inventory.isFetching && !inventory.data,
    gcTime: 0,
    refetchInterval: 1000,
  });
  const catalog = {
    data: inventory.data ?? preview.data,
    error: inventory.error,
    isLoading: inventory.isLoading && !preview.data?.albums.length && !preview.data?.standalone.length,
  };

  const refresh = useMutation({
    mutationFn: () => api.sourceCatalog(true),
    onSuccess: (v) => {
      // Ignore an older incremental scan even if its response arrives after this refresh.
      void qc.cancelQueries({ queryKey: ["source-catalog"], exact: true });
      qc.setQueryData(["source-catalog"], v);
      void qc.invalidateQueries({ queryKey: ["purchases"] });
      void qc.invalidateQueries({ queryKey: ["browse"] });
      const activeTotal =
        v.albums.filter((a) => matchesStatus(a.state, "active")).length +
        v.standalone.filter((s) => matchesStatus(s.state, "active")).length;
      const found = v.found ?? 0;
      toast(
        found
          ? found === 1
            ? t("common.found1New")
            : t("common.foundNNew", { n: found })
          : activeTotal > 0
            ? t("common.noOtherNew")
            : t("common.noNewPurchases"),
      );
    },
    onError: (e) => toast(errMsg(e), "error"),
  });

  const open = useMutation({
    meta: { inline: true },
    mutationFn: (target: string | string[]) => api.openWorkspace(target),
    onSuccess: () => {
      setSelectedFolders([]);
      setSelectedStandalone(null);
      void qc.invalidateQueries({ queryKey: ["workspace"] });
      void qc.invalidateQueries({ queryKey: ["purchases"] });
      void qc.invalidateQueries({ queryKey: ["source-catalog"] });
    },
  });

  const changeState = useMutation({
    mutationFn: ({ paths, state }: { paths: string[]; state: PurchaseState }) => api.purchaseState(paths, state),
    onSuccess: (_data, vars) => {
      setSelectedFolders((prev) => prev.filter((p) => !vars.paths.includes(p)));
      if (selectedStandalone && vars.paths.includes(selectedStandalone.path)) {
        setSelectedStandalone(null);
      }
      void qc.invalidateQueries({ queryKey: ["source-catalog"] });
      void qc.invalidateQueries({ queryKey: ["purchases"] });
    },
    onError: (e) => toast(errMsg(e), "error"),
  });

  const allAlbums = catalog.data?.albums ?? [];
  const allStandalone = catalog.data?.standalone ?? [];
  const genres = catalog.data?.genres ?? [];

  const counts = useMemo(() => {
    const items = [...allAlbums, ...allStandalone];
    return {
      active: items.filter((i) => matchesStatus(i.state, "active")).length,
      attention: items.filter((i) => i.state === "attention").length,
      held: items.filter((i) => i.state === "deferred" || i.state === "ignored").length,
      total: items.length,
    };
  }, [allAlbums, allStandalone]);

  const options = useMemo(() => catalogOptions(allAlbums, allStandalone), [allAlbums, allStandalone]);
  const { store, year, codec, initials } = details;
  // Compute available initials before applying the letter selection, so other letters stay selectable.
  const candidates = useMemo(() => {
    const filters = { store, year, codec };
    const albums = filterCatalogAlbums(allAlbums, {
      search, status: statusFilter, format: formatFilter, genre: genreFilter,
    }).filter(item => matchesDetails(item, filters));
    const standalone = formatFilter === "all" && !genreFilter.length && !codec.length
      ? filterStandaloneItems(allStandalone, search, statusFilter).filter(item => matchesDetails(item, filters))
      : [];
    return { albums, standalone, available: new Set([...albums, ...standalone].map(artistInitial)) };
  }, [allAlbums, allStandalone, search, statusFilter, formatFilter, genreFilter, store, year, codec]);
  const visibleAlbums = useMemo(() => filterInitials(candidates.albums, initials), [candidates, initials]);
  const visibleStandalone = useMemo(() => filterInitials(candidates.standalone, initials), [candidates, initials]);

  const groups = useMemo(
    () =>
      groupCatalogAlbums(visibleAlbums, groupBy, sortBy, sortDir, {
        unknownArtist: t("workspace.unknownArtist"),
        rootFolder: t("common.source"),
      }),
    [visibleAlbums, groupBy, sortBy, sortDir, t],
  );

  // Ordered visible album paths for Shift+Click range selection
  const orderedVisiblePaths = useMemo(
    () => groups.flatMap((g) => (collapsed.has(g.key) && groupBy !== "none" ? [] : g.albums.map((a) => a.path))),
    [groups, collapsed, groupBy],
  );

  const handleToggleAlbum = (path: string, shiftKey: boolean) => {
    if (selectedStandalone) return;
    if (shiftKey && lastClickedAlbum.current) {
      const a = orderedVisiblePaths.indexOf(lastClickedAlbum.current);
      const b = orderedVisiblePaths.indexOf(path);
      if (a >= 0 && b >= 0) {
        const [lo, hi] = a < b ? [a, b] : [b, a];
        const range = orderedVisiblePaths.slice(lo, hi + 1);
        setSelectedFolders((prev) => pruneSelectedFolders([...prev, ...range]));
        lastClickedAlbum.current = path;
        return;
      }
    }
    lastClickedAlbum.current = path;
    setSelectedFolders((prev) => toggleFolderInSelection(prev, path));
  };

  const selection = useMemo(() => indexSelection(selectedFolders), [selectedFolders]);
  const filteredPaths = useMemo(() => visibleAlbums.map(album => album.path), [visibleAlbums]);
  const picked = selection.summary(filteredPaths);
  const progress = picked.indeterminate ? `${picked.count}/${filteredPaths.length}` : String(filteredPaths.length);
  const toggleLabel = picked.checked ? t("picker.deselectFiltered", { progress }) : t("picker.selectFiltered", { progress });

  const handleToggleGroup = (paths: string[]) => {
    if (selectedStandalone) return;
    lastClickedAlbum.current = null;
    setSelectedFolders(toggleFilteredFolders(selection, paths));
  };

  const handleToggleFolder = (path: string) => {
    if (selectedStandalone) return;
    setSelectedFolders((prev) => toggleFolderInSelection(prev, path));
  };

  const handleSelectStandalone = (item: SourceStandaloneItem) => {
    if (selectedFolders.length > 0) return;
    setSelectedStandalone((prev) => (prev?.path === item.path ? null : item));
  };

  const handleOpenSelected = () => {
    if (open.isPending) return;
    if (selectedStandalone) {
      open.mutate(selectedStandalone.path);
    } else if (selectedFolders.length === 1) {
      open.mutate(selectedFolders[0]!);
    } else if (selectedFolders.length > 1) {
      open.mutate(selectedFolders);
    }
  };

  const handleQuickOpen = (path: string) => {
    if (open.isPending) return;
    open.mutate(path);
  };

  const allGroupKeys = groups.map((g) => g.key);
  const allCollapsed = groupBy !== "none" && allGroupKeys.length > 0 && allGroupKeys.every((k) => collapsed.has(k));

  const toggleAllGroups = () => {
    if (allCollapsed) setCollapsed(new Set());
    else setCollapsed(new Set(allGroupKeys));
  };

  const handleSortChange = (next: CatalogSortBy) => {
    setSortBy(next);
    // Natural default direction for each criterion
    setSortDir(next === "modified" || next === "date" || next === "quality" || next === "size" || next === "tracks" ? "desc" : "asc");
  };

  const hasSelection = selectedFolders.length > 0 || selectedStandalone !== null;

  return (
    <div className={`space-y-4 ${hasSelection ? "pb-20" : ""}`} data-testid="source-picker">
      <PageHeader
        title={t("common.workspace")}
        subtitle={t("workspace.chooseASubfolder")}
        actions={
          <div className="flex flex-wrap items-center gap-2">
            {catalog.data?.last_check && (
              <span className="text-xs text-zinc-500 dark:text-zinc-400">
                {t("common.lastCheck", { when: fmtDateTime(catalog.data.last_check) })}
                {catalog.data.interval_min > 0 && (
                  <>
                    {" · "}
                    <Link
                      to="/settings"
                      search={{ tab: "automation", section: "purchases" }}
                      className="link"
                      data-testid="purchases-interval-link"
                    >
                      {t("common.everyMin", { n: catalog.data.interval_min })}
                    </Link>
                  </>
                )}
              </span>
            )}
            <Button
              size="sm"
              icon={RefreshCw}
              disabled={refresh.isPending}
              onClick={() => refresh.mutate()}
              data-testid="purchases-check"
            >
              {refresh.isPending ? t("common.checking") : t("common.checkNow")}
            </Button>
          </div>
        }
      />

      <FirstExportGuide
        onBrowse={() => {
          setTab("filesystem");
          window.requestAnimationFrame(() => pickerRef.current?.focus());
        }}
      />

      {open.error && <Alert tone="error">{open.error.message}</Alert>}
      {inventory.isFetching && !catalog.isLoading && (
        <p role="status" className="flex items-center gap-2 text-sm">
          <Spinner /> {t("common.updatingCatalog", { n: allAlbums.length })}
        </p>
      )}
      {catalog.error && <Alert tone="error">{catalog.error.message}</Alert>}
      {catalog.data?.error && <Alert tone="warn">{t.msg(catalog.data.error)}</Alert>}

      {queue.length > 0 && (
        <Alert tone="info" title={t("picker.manualQueue")} data-testid="manual-purchase-queue">
          <p>{t("picker.manualQueueHint")}</p>
          <ul className="my-2 max-h-40 overflow-auto">
            {queue.map((path) => (
              <li key={path} className="flex items-center justify-between gap-2">
                <span className="break-all font-mono text-xs">{path}</span>
                <Button size="sm" disabled={removeQueued.isPending} onClick={() => removeQueued.mutate([path])}>
                  {t("common.remove")}
                </Button>
              </li>
            ))}
          </ul>
          {queue.length > 1 && (
            <Button size="sm" disabled={removeQueued.isPending} onClick={() => removeQueued.mutate(queue)}>
              {t("picker.clearQueue")}
            </Button>
          )}
        </Alert>
      )}

      {/* Tab switcher + Search */}
      <div
        ref={pickerRef}
        tabIndex={-1}
        className="flex flex-wrap items-center gap-3 outline-none"
      >
        <Segmented<PickerTab>
          idPrefix="source-picker"
          label={t("picker.modeLabel")}
          value={tab}
          onChange={setTab}
          items={[
            {
              value: "catalog",
              label: (
                <>
                  <Library size={15} aria-hidden />
                  <span>{t("picker.tabCatalog")}</span>
                  {counts.active > 0 && (
                    <Badge tone={tab === "catalog" ? "neutral" : "accent"} className="ml-0.5">
                      {counts.active}
                    </Badge>
                  )}
                </>
              ),
            },
            {
              value: "filesystem",
              label: (
                <>
                  <FolderTree size={15} aria-hidden />
                  <span>{t("picker.tabFilesystem")}</span>
                </>
              ),
            },
          ]}
        />

        {tab === "catalog" && (
          <div className="flex min-w-0 flex-1 basis-64 flex-wrap items-center gap-2 sm:justify-end">
            <div className="relative min-w-0 flex-1 basis-48 sm:max-w-xs">
              <Search
                size={14}
                aria-hidden
                className="pointer-events-none absolute top-1/2 left-2.5 -translate-y-1/2 text-zinc-400"
              />
              <input
                type="search"
                value={search}
                onChange={(e) => setSearch(e.target.value)}
                placeholder={t("picker.searchPlaceholder")}
                aria-label={t("picker.searchPlaceholder")}
                data-testid="catalog-search"
                className="input w-full pl-8 text-sm"
              />
            </div>

            {filteredPaths.length > 0 && (
              <label className="flex items-center gap-1.5 whitespace-nowrap text-xs font-medium has-disabled:opacity-60" data-testid="catalog-toggle-selection"
                title={selectedStandalone ? t("picker.foldersExclusiveHint") : picked.locked ? t("picker.coveredByParent") : undefined}>
                <TriCheckbox
                  checked={picked.checked}
                  indeterminate={picked.indeterminate}
                  disabled={!!selectedStandalone || picked.locked || open.isPending}
                  label={toggleLabel}
                  onChange={() => handleToggleGroup(filteredPaths)}
                />
                {toggleLabel}
              </label>
            )}

            {groupBy !== "none" && groups.length > 1 && (
              <Button
                size="sm"
                variant="ghost"
                icon={allCollapsed ? ChevronsUpDown : ChevronsDownUp}
                onClick={toggleAllGroups}
                data-testid="catalog-toggle-groups"
              >
                {allCollapsed ? t("picker.expandAll") : t("picker.collapseAll")}
              </Button>
            )}
          </div>
        )}
      </div>

      <TabPanel idPrefix="source-picker" value="catalog" active={tab === "catalog"}>
        {catalog.isLoading ? (
          <p className="flex items-center gap-2 py-8 text-sm text-zinc-500 dark:text-zinc-400">
            <Spinner /> {t("common.loading")}
          </p>
        ) : (
          <SourceCatalogView
            groups={groups}
            visibleAlbums={visibleAlbums}
            standalone={visibleStandalone}
            genres={genres}
            options={options}
            available={candidates.available}
            details={details}
            onDetails={setDetails}
            counts={counts}
            statusFilter={statusFilter}
            onStatusFilter={setStatusFilter}
            formatFilter={formatFilter}
            onFormatFilter={setFormatFilter}
            genreFilter={genreFilter}
            onGenreFilter={setGenreFilter}
            groupBy={groupBy}
            onGroupBy={setGroupBy}
            sortBy={sortBy}
            onSortBy={handleSortChange}
            sortDir={sortDir}
            onToggleSortDir={() => setSortDir(sortDir === "asc" ? "desc" : "asc")}
            collapsed={collapsed}
            onToggleCollapse={(key) =>
              setCollapsed((prev) => {
                const next = new Set(prev);
                if (next.has(key)) next.delete(key);
                else next.add(key);
                return next;
              })
            }
            selection={selection}
            selectedStandalone={selectedStandalone}
            onToggleAlbum={handleToggleAlbum}
            onToggleGroup={handleToggleGroup}
            onSelectStandalone={handleSelectStandalone}
            onQuickOpen={handleQuickOpen}
            onInspectInFs={(parentRel) => {
              setFsPath(parentRel);
              setTab("filesystem");
            }}
            onChangeState={(paths, state) => changeState.mutate({ paths, state })}
            busy={open.isPending}
          />
        )}
      </TabPanel>

      <TabPanel idPrefix="source-picker" value="filesystem" active={tab === "filesystem"}>
        <SourceFilesystemView
          path={fsPath}
          standalone={allStandalone}
          onPathChange={setFsPath}
          selection={selection}
          selectedStandalone={selectedStandalone}
          onToggleFolder={handleToggleFolder}
          onSelectStandalone={handleSelectStandalone}
          onQuickOpen={handleQuickOpen}
          busy={open.isPending}
        />
      </TabPanel>

      <SourceSelectionBar
        selection={selection}
        selectedStandalone={selectedStandalone}
        allAlbums={allAlbums}
        onRemoveFolder={(p) => setSelectedFolders((prev) => prev.filter((x) => x !== p))}
        onClear={() => {
          setSelectedFolders([]);
          setSelectedStandalone(null);
        }}
        onOpen={handleOpenSelected}
        onChangeState={(paths, state) => changeState.mutate({ paths, state })}
        opening={open.isPending}
        mutatingState={changeState.isPending}
      />
    </div>
  );
}
