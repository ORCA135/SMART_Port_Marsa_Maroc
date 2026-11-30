import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";
import { Skeleton } from "../../components/common/EmptyState";
import { Icon } from "../../components/common/Icon";
import { DataTable, ErrorBanner, Field, Modal, btn, inputCls } from "../../components/common/ui";
import { resource } from "../../services/resources";
import type { Dataset } from "../../types/models";
import type { EntityDef, FieldDef } from "./entities";

type Row = Record<string, unknown> & { id: number };
type FormValues = Record<string, string>;
const PAGE = 25;

function toInput(field: FieldDef, value: unknown): string {
  if (value === null || value === undefined) return "";
  if (field.type === "datetime") return String(value).slice(0, 16); // UTC, minutes
  return String(value);
}

function fromInput(field: FieldDef, value: string): unknown {
  if (value === "") return null;
  if (field.type === "number") return Number(value);
  if (field.type === "int" || field.type === "reference") return Math.round(Number(value));
  if (field.type === "datetime") return `${value}:00Z`; // the form edits UTC explicitly
  return value;
}

/** Generic list + create/edit/delete screen backed by the real CRUD endpoints. */
export function ResourceManager({ entity, dataset }: { entity: EntityDef; dataset: Dataset }) {
  const client = useQueryClient();
  const [sort, setSort] = useState(entity.defaultSort);
  const [offset, setOffset] = useState(0);
  const [editing, setEditing] = useState<Row | "new" | null>(null);
  const [deleting, setDeleting] = useState<Row | null>(null);
  const locked = dataset.is_locked;

  const list = useQuery({
    queryKey: [entity.path, dataset.id, sort, offset],
    queryFn: ({ signal }) => resource.list<Row>(entity.path, { dataset_id: dataset.id, sort, limit: PAGE, offset }, signal),
  });
  const invalidate = () => {
    void client.invalidateQueries({ queryKey: [entity.path] });
    void client.invalidateQueries({ queryKey: ["datasets"] });
  };
  const remove = useMutation({
    mutationFn: (row: Row) => resource.remove(entity.path, row.id),
    onSuccess: () => { setDeleting(null); invalidate(); },
  });  // prettier-ignore

  return (
    <div>
      <div className="mb-4 flex flex-wrap items-center justify-between gap-2">
        <p className="flex items-center gap-1.5 text-sm text-muted">
          {locked && <Icon name="lock" className="h-4 w-4 text-navy-600" />}
          <span>
            {list.data ? `${list.data.total} ${entity.label.toLowerCase()}` : " "}
            {locked && " · dataset locked (read-only)"}
          </span>
        </p>
        <button type="button" className={btn.primary} disabled={locked} onClick={() => setEditing("new")}>
          <Icon name="plus" className="h-4 w-4" strokeWidth={2} />
          New {entity.label.toLowerCase().replace(/s$/, "")}
        </button>
      </div>
      {list.isError && <ErrorBanner error={list.error} title={`${entity.label} could not be loaded`} />}
      {list.isPending ? (
        <Skeleton label="Loading…" rows={6} />
      ) : list.data ? (
        <DataTable<Row>
          caption={entity.label}
          columns={entity.columns as never}
          rows={list.data.items}
          sort={sort}
          onSort={(s) => { setSort(s); setOffset(0); }}
          total={list.data.total}
          limit={PAGE}
          offset={offset}
          onPage={setOffset}
          empty={<p className="text-center text-sm text-muted">No {entity.label.toLowerCase()} in this dataset.</p>}
          actions={locked ? undefined : (row) => (
            <span className="inline-flex gap-1">
              <button type="button" className="rounded-md px-2 py-1 text-sm font-medium text-accent-700 hover:bg-accent-50" onClick={() => setEditing(row)}>Edit</button>
              <button type="button" className="rounded-md px-2 py-1 text-sm font-medium text-danger hover:bg-danger-bg" onClick={() => setDeleting(row)}>Delete</button>
            </span>
          )}
        />
      ) : null}

      {editing && (
        <Modal title={editing === "new" ? `New ${entity.label.toLowerCase().replace(/s$/, "")}` : `Edit ${entity.label.toLowerCase().replace(/s$/, "")} #${editing.id}`}
               onClose={() => setEditing(null)} wide>
          <ResourceForm entity={entity} dataset={dataset} row={editing === "new" ? null : editing}
                        onDone={() => { setEditing(null); invalidate(); }} />
        </Modal>
      )}
      {deleting && (
        <Modal title={`Delete #${deleting.id}?`} onClose={() => setDeleting(null)}>
          <p className="text-sm text-ink">
            This permanently deletes the record. Records still referenced by others (e.g. a vessel with visits) are
            protected by the database and the deletion will be refused.
          </p>
          <ErrorBanner error={remove.error} title="Deletion refused" />
          <div className="mt-4 flex justify-end gap-2">
            <button type="button" className={btn.secondary} onClick={() => setDeleting(null)}>Cancel</button>
            <button type="button" className={btn.danger} disabled={remove.isPending} onClick={() => remove.mutate(deleting)}>
              Delete
            </button>
          </div>
        </Modal>
      )}
    </div>
  );  // prettier-ignore
}

function ReferenceSelect({ field, datasetId, value, onChange, id, disabled }: {
  field: FieldDef; datasetId: number; value: string; onChange: (v: string) => void; id: string; disabled?: boolean;
}) {  // prettier-ignore
  const ref = field.ref!;
  const options = useQuery({
    queryKey: [ref.path, datasetId, "options"],
    queryFn: ({ signal }) => resource.list<Row>(ref.path, { dataset_id: datasetId, limit: 500, sort: ref.labelKey }, signal),
  });
  return (
    <select id={id} value={value} onChange={(e) => onChange(e.target.value)} className={inputCls} disabled={disabled}>
      <option value="">{options.isPending ? "Loading…" : "—"}</option>
      {options.data?.items.map((o) => (
        <option key={o.id} value={o.id}>{String(o[ref.labelKey])} (#{o.id})</option>
      ))}
    </select>
  );
}

function ResourceForm({ entity, dataset, row, onDone }: { entity: EntityDef; dataset: Dataset; row: Row | null; onDone: () => void }) {
  const initial: FormValues = Object.fromEntries(entity.fields.map((f) => [f.key, toInput(f, row?.[f.key])]));
  const [values, setValues] = useState<FormValues>(initial);
  const save = useMutation({
    mutationFn: () => {
      if (row === null) {
        const body: Record<string, unknown> = { dataset_id: dataset.id };
        for (const f of entity.fields) {
          const v = fromInput(f, values[f.key] ?? "");
          if (v !== null) body[f.key] = v;
        }
        return resource.create(entity.path, body);
      }
      const changes: Record<string, unknown> = {};
      for (const f of entity.fields) {
        if (!f.createOnly && values[f.key] !== initial[f.key]) changes[f.key] = fromInput(f, values[f.key] ?? "");
      }
      return resource.update(entity.path, row.id, changes);
    },
    onSuccess: onDone,
  });
  const submit = (e: FormEvent) => { e.preventDefault(); save.mutate(); };  // prettier-ignore

  return (
    <form onSubmit={submit} className="space-y-4" noValidate>
      <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
        {entity.fields.map((f) => {
          const id = `field-${entity.key}-${f.key}`;
          const disabled = row !== null && f.createOnly;
          const set = (v: string) => setValues((s) => ({ ...s, [f.key]: v }));
          return (
            <Field key={f.key} label={`${f.label}${f.required ? " *" : ""}`} htmlFor={id}
                   hint={disabled ? "Cannot be changed after creation" : f.hint}>
              {f.type === "select" ? (
                <select id={id} value={values[f.key]} onChange={(e) => set(e.target.value)} className={inputCls} disabled={disabled}>
                  <option value="">—</option>
                  {f.options!.map((o) => <option key={o} value={o}>{o}</option>)}
                </select>
              ) : f.type === "reference" ? (
                <ReferenceSelect field={f} datasetId={dataset.id} value={values[f.key] ?? ""} onChange={set} id={id} disabled={disabled} />
              ) : (
                <input id={id} value={values[f.key]} onChange={(e) => set(e.target.value)} className={inputCls} disabled={disabled}
                       type={f.type === "datetime" ? "datetime-local" : f.type === "text" ? "text" : "number"}
                       step={f.type === "int" ? 1 : "any"} />
              )}
            </Field>
          );
        })}
      </div>
      <p className="text-xs text-muted">Times are entered and stored in UTC. Business rules (berth fit, overlaps, crane availability, yard capacity) are checked by the server.</p>
      <ErrorBanner error={save.error} title="The server rejected the change" />
      <div className="flex justify-end gap-2">
        <button type="submit" className={btn.primary} disabled={save.isPending}>{save.isPending ? "Saving…" : "Save"}</button>
      </div>
    </form>
  );  // prettier-ignore
}
