import { type CollisionDetection, DndContext, KeyboardSensor, PointerSensor, closestCenter, useSensor, useSensors } from "@dnd-kit/core";
import { SortableContext, arrayMove, sortableKeyboardCoordinates, useSortable, verticalListSortingStrategy } from "@dnd-kit/sortable";
import { CSS } from "@dnd-kit/utilities";
import { GripVertical } from "lucide-react";
import { useT } from "../i18n";

// Near an edge, keep scrolling inside the menu. Dropping outside cancels.
const columnTarget: CollisionDetection = args => {
  const pointer = args.pointerCoordinates;
  const menu = args.droppableContainers[0]?.node.current?.closest('[role="menu"]');
  if (pointer && menu) {
    const { left, right, top, bottom } = menu.getBoundingClientRect();
    if (pointer.x < left || pointer.x > right || pointer.y < top || pointer.y > bottom) return [];
  }
  return closestCenter(args);
};

interface Column {
  id: string;
  name: string;
  hidden: boolean;
  forced: boolean;
}

interface Props {
  columns: Column[];
  setHidden: (id: string, hidden: boolean) => void;
  setDragging: (dragging: boolean) => void;
  onOrder: (order: string[]) => void;
}

function ColumnRow({ column, setHidden }: { column: Column; setHidden: Props["setHidden"] }) {
  const t = useT();
  const { id, name, hidden, forced } = column;
  const { attributes, listeners, setNodeRef, setActivatorNodeRef, transform, transition, isSorting, isDragging } = useSortable({ id });
  return (
    <div
      ref={setNodeRef}
      data-column-id={id}
      style={{ transform: CSS.Translate.toString(transform && { ...transform, x: 0 }), transition: isSorting ? transition : undefined }}
      className={`relative flex items-center gap-1 px-2 ${isDragging
        ? "z-10 bg-(--surface-selected) shadow-md ring-2 ring-inset ring-(--focus-color)"
        : "hover:bg-(--surface-raised)"}`}
    >
      <button
        type="button"
        ref={setActivatorNodeRef}
        {...attributes}
        {...listeners}
        aria-label={t("workspace.moveColumn", { name })}
        title={t("workspace.moveColumnHelp")}
        className="flex size-8 select-none shrink-0 cursor-grab touch-none items-center justify-center rounded-chip text-zinc-500 active:cursor-grabbing dark:text-zinc-400"
      >
        <GripVertical size={16} aria-hidden />
      </button>
      <label className="flex min-w-0 flex-1 items-center gap-2 py-1.5">
        <input type="checkbox" checked={!hidden} disabled={forced} onChange={e => setHidden(id, !e.target.checked)} />
        <span className="truncate" title={name}>{name}</span>
      </label>
    </div>
  );
}

export function ColumnOrder({ columns, setHidden, setDragging, onOrder }: Props) {
  const t = useT();
  const sensors = useSensors(
    useSensor(PointerSensor, { activationConstraint: { distance: 5 } }),
    useSensor(KeyboardSensor, { coordinateGetter: sortableKeyboardCoordinates }),
  );
  const ids = columns.map(c => c.id);
  const position = (id: string | number, target: string | number) => t("workspace.columnPosition", {
    name: columns.find(c => c.id === id)?.name ?? String(id), position: ids.indexOf(String(target)) + 1, total: ids.length,
  });
  return (
    <DndContext
      sensors={sensors}
      collisionDetection={columnTarget}
      autoScroll={{ canScroll: element => element.getAttribute("role") === "menu" }}
      accessibility={{
        screenReaderInstructions: { draggable: t("workspace.moveColumnHelp") },
        announcements: {
          onDragStart: ({ active }) => position(active.id, active.id),
          onDragOver: ({ active, over }) => over ? position(active.id, over.id) : undefined,
          onDragEnd: ({ active, over }) => over ? position(active.id, over.id) : t("workspace.columnCancelled"),
          onDragCancel: () => t("workspace.columnCancelled"),
        },
      }}
      onDragStart={() => setDragging(true)}
      onDragCancel={() => setDragging(false)}
      onDragEnd={({ active, over }) => {
        setDragging(false);
        if (!over || active.id === over.id) return;
        const from = ids.indexOf(String(active.id)), to = ids.indexOf(String(over.id));
        if (from >= 0 && to >= 0) onOrder(arrayMove(ids, from, to));
      }}
    >
      <SortableContext items={ids} strategy={verticalListSortingStrategy}>
        {columns.map(column => <ColumnRow key={column.id} column={column} setHidden={setHidden} />)}
      </SortableContext>
    </DndContext>
  );
}
