import { closestCenter, DndContext, type DragEndEvent, KeyboardSensor, PointerSensor, useSensor, useSensors } from "@dnd-kit/core";
import {
  arrayMove,
  SortableContext,
  sortableKeyboardCoordinates,
  useSortable,
  verticalListSortingStrategy,
} from "@dnd-kit/sortable";
import { CSS } from "@dnd-kit/utilities";
import { CreditCard, GripVertical } from "lucide-react";
import { useLayoutEffect, useRef, useState, type PointerEvent, type ReactNode } from "react";
import { useTranslation } from "react-i18next";

import {
  getGatewayCatalog,
  listGatewayMarkups,
  listGateways,
  reorderGateways,
  type Gateway,
  type GatewayCatalogEntry,
  type GatewayMarkup,
  type PaymentGatewayType,
} from "@entities/gateways/api";
import { usePermissions } from "@entities/user/use-current-user";
import { getErrorMessage } from "@shared/api/http";
import { toast } from "@shared/lib/toast";
import { useAsyncResource } from "@shared/lib/use-async-resource";
import { ErrorState } from "@shared/ui/glass/EmptyState";
import { Section, SectionRows } from "@shared/ui/glass/Section";
import { Spinner } from "@shared/ui/Spinner";

import { GatewaySettingsCard } from "./GatewaySettingsCard";
import { PaymentEmailField } from "./PaymentEmailField";

interface GatewaysData {
  gateways: Gateway[];
  catalog: GatewayCatalogEntry[];
  // null: not the admin's to see
  markups: GatewayMarkup[] | null;
}

async function loadGatewaysData(canViewMarkups: boolean, signal?: AbortSignal): Promise<GatewaysData> {
  const [gateways, catalog, markups] = await Promise.all([
    listGateways(signal),
    getGatewayCatalog(signal),
    canViewMarkups ? listGatewayMarkups(signal) : null,
  ]);
  return { gateways, catalog, markups };
}

function SortableGateway({
  id,
  enabled,
  onGrab,
  children,
}: {
  id: string;
  enabled: boolean;
  onGrab: (row: HTMLElement) => void;
  children: (handle: ReactNode) => ReactNode;
}) {
  const { attributes, listeners, setNodeRef, setActivatorNodeRef, transform, transition, isDragging } = useSortable({
    id,
    disabled: !enabled,
  });
  const handle = enabled && (
    <button
      ref={setActivatorNodeRef}
      type="button"
      {...attributes}
      {...listeners}
      onPointerDown={(event: PointerEvent<HTMLButtonElement>) => {
        const row = event.currentTarget.closest<HTMLElement>("[data-gateway-row]");
        if (row) onGrab(row);
        listeners?.onPointerDown?.(event);
      }}
      className="flex size-8 shrink-0 cursor-grab touch-none items-center justify-center rounded-full text-muted-foreground transition-colors hover:bg-tint/[0.06] hover:text-foreground active:cursor-grabbing"
    >
      <GripVertical className="size-3.5" />
    </button>
  );
  return (
    <div
      ref={setNodeRef}
      data-gateway-row
      style={{ transform: CSS.Translate.toString(transform), transition }}
      // SectionRows' line sits on this box now: the corner of a 60px Row, folded or open
      className={`rounded-[30px] ${isDragging ? "glass-control relative z-10" : ""}`}
    >
      {children(handle)}
    </div>
  );
}

function scrollParent(node: HTMLElement): HTMLElement {
  for (let parent = node.parentElement; parent; parent = parent.parentElement) {
    if (/auto|scroll/.test(getComputedStyle(parent).overflowY)) return parent;
  }
  return document.documentElement;
}

export function GatewaysSettingsList() {
  const { t } = useTranslation();
  const permissions = usePermissions();
  const canViewMarkups = permissions.includes("GATEWAYS_MARKUPS_VIEW");
  const [state, , setData] = useAsyncResource((signal) => loadGatewaysData(canViewMarkups, signal));
  const canViewShop = permissions.includes("SHOP_SETTINGS_VIEW");
  const canReorder = permissions.includes("GATEWAYS_REORDER");
  // every row folds while one is grabbed: dragging past a fold-out is a long way
  const [folded, setFolded] = useState(false);
  const grabbed = useRef<{ row: HTMLElement; top: number } | null>(null);
  // the grabbed row stays under the pointer while the rows above it fold
  useLayoutEffect(() => {
    if (!folded || !grabbed.current) return;
    const { row, top } = grabbed.current;
    scrollParent(row).scrollTop += row.getBoundingClientRect().top - top;
    grabbed.current = null;
  }, [folded]);
  // fold on press, before the drag measures the rows; the rows stay folded after release
  const handleGrab = (row: HTMLElement) => {
    grabbed.current = { row, top: row.getBoundingClientRect().top };
    setFolded(true);
    window.addEventListener("pointerup", () => setFolded(false), { once: true });
  };
  const sensors = useSensors(
    useSensor(PointerSensor, { activationConstraint: { distance: 4 } }),
    useSensor(KeyboardSensor, { coordinateGetter: sortableKeyboardCoordinates }),
  );

  const handleDragEnd = async ({ active, over }: DragEndEvent) => {
    setFolded(false);
    if (state.kind !== "ready" || !over || active.id === over.id) return;
    const previous = state.data.gateways;
    const types = previous.map((gateway) => gateway.type);
    const reordered = arrayMove(previous, types.indexOf(active.id as PaymentGatewayType), types.indexOf(over.id as PaymentGatewayType));
    setData((prev) => ({ ...prev, gateways: reordered }));
    try {
      const gateways = await reorderGateways(reordered.map((gateway) => gateway.type));
      setData((prev) => ({ ...prev, gateways }));
    } catch (err) {
      setData((prev) => ({ ...prev, gateways: previous }));
      toast.error(getErrorMessage(err, t("settings.gateways.reorderError")));
    }
  };

  return (
    <Section icon={CreditCard} title={t("settings.gateways.title")} description={t("settings.gateways.description")}>
      {canViewShop && <PaymentEmailField />}
      {state.kind === "loading" && <Spinner size="card" />}
      {state.kind === "error" && (
        <ErrorState text={t("common.loadError")} />
      )}
      {state.kind === "ready" && (
        <DndContext
          sensors={sensors}
          collisionDetection={closestCenter}
          // a keyboard drag has no press to fold on
          onDragStart={() => setFolded(true)}
          onDragCancel={() => setFolded(false)}
          onDragEnd={(e) => void handleDragEnd(e)}
        >
          <SortableContext items={state.data.gateways.map((gateway) => gateway.type)} strategy={verticalListSortingStrategy}>
            <SectionRows>
              {state.data.gateways.map((gateway) => {
                const entry = state.data.catalog.find((candidate) => candidate.type === gateway.type);
                return (
                  <SortableGateway key={gateway.type} id={gateway.type} enabled={canReorder} onGrab={handleGrab}>
                    {(dragHandle) => (
                      <GatewaySettingsCard
                        gateway={gateway}
                        fields={entry?.fields ?? []}
                        webhookUrl={entry?.webhook_url ?? null}
                        recommendedElsewhere={
                          state.data.gateways.find((other) => other.is_recommended && other.type !== gateway.type)?.type ??
                          null
                        }
                        onListChanged={(gateways) => setData((prev) => ({ ...prev, gateways }))}
                        markups={state.data.markups}
                        onMarkupsChanged={(markups) => setData((prev) => ({ ...prev, markups }))}
                        // from the latest list: one Save can replace the whole list first
                        onChanged={(updated) =>
                          setData((prev) => ({
                            ...prev,
                            gateways: prev.gateways.map((existing) => (existing.type === updated.type ? updated : existing)),
                          }))
                        }
                        dragHandle={dragHandle}
                        folded={folded}
                      />
                    )}
                  </SortableGateway>
                );
              })}
            </SectionRows>
          </SortableContext>
        </DndContext>
      )}
    </Section>
  );
}
