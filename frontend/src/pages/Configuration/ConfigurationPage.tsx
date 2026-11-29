import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState, type ChangeEvent } from "react";
import { datasetLabel, useEnsureDataset } from "../../components/common/DatasetPicker";
import { Skeleton } from "../../components/common/EmptyState";
import { Icon } from "../../components/common/Icon";
import { PageHeader } from "../../components/common/PageHeader";
import { Panel, SubHeading } from "../../components/common/Panel";
import { StatusPill, Tag, type Tone } from "../../components/common/StatusPill";
import { DataTable, ErrorBanner, Field, Modal, NumberInput, Spinner, btn, inputCls, utc } from "../../components/common/ui";
import { datasetService, generationService } from "../../services/resources";
import type { Dataset, ValidationReport } from "../../types/models";

export const VALIDATION_TONE: Record<string, Tone> = {
  VALID: "ok", VALID_WITH_WARNINGS: "warn", INVALID: "danger", NOT_VALIDATED: "neutral",
};  // prettier-ignore

const EXPORTS = ["vessels", "vessel-visits", "berths", "cranes", "yard-zones", "berth-assignments", "crane-assignments", "maintenance-events", "yard-events"];
const IMPORTS = ["vessels", "vessel-visits"];
const PROFILES = ["normal", "peak", "disruption"];

export function ConfigurationPage() {
  const { datasetId, setDatasetId, ...datasets } = useEnsureDataset();
  const selected = datasets.data?.items.find((d) => d.id === datasetId) ?? null;
  return (
    <>
      <PageHeader
        title="Data & Configuration"
        description="Generate, validate, lock and exchange synthetic datasets. Generation assumptions are fully visible and editable; an edited configuration is stored as profile CUSTOM."
      />
      <div className="grid grid-cols-1 gap-6 xl:grid-cols-3">
        <div className="min-w-0 space-y-6 xl:col-span-2">
          <Panel tone="primary" title="Datasets" subtitle="The selected dataset is used by every page">
            {datasets.isError && <ErrorBanner error={datasets.error} title="Datasets could not be loaded" />}
            {datasets.data && (
              <DataTable<Dataset>
                caption="Datasets"
                rows={datasets.data.items}
                columns={[
                  { key: "id", header: "Id", render: (d) => <span className="tabular-nums text-muted">#{d.id}</span> },
                  { key: "name", header: "Name", render: (d) => <span className="font-semibold text-navy-950">{d.name}</span> },
                  { key: "kind", header: "Kind", render: (d) => <span className="whitespace-nowrap">{d.kind.toLowerCase()}{d.profile ? ` · ${d.profile}` : ""}</span> },
                  { key: "random_seed", header: "Seed", align: "right", render: (d) => d.random_seed ?? "—" },
                  { key: "validation_status", header: "Validation", render: (d) => <StatusPill tone={VALIDATION_TONE[d.validation_status] ?? "neutral"} label={d.validation_status.replaceAll("_", " ").toLowerCase()} /> },
                  { key: "flags", header: "Flags", render: (d) => {
                    const flags = [d.is_baseline && "baseline", d.is_locked && "locked", d.modified_after_generation && "edited"].filter(Boolean) as string[];
                    return flags.length ? (
                      <span className="flex flex-wrap gap-1">
                        {flags.map((f) => <Tag key={f}>{f === "locked" && <Icon name="lock" className="h-3 w-3" />}{f}</Tag>)}
                      </span>
                    ) : "—";
                  } },
                ]}
                actions={(d) => (
                  <button type="button" onClick={() => setDatasetId(d.id)} aria-pressed={d.id === datasetId}
                          className={`inline-flex items-center gap-1 rounded-md px-2 py-1 text-sm font-medium ${d.id === datasetId ? "bg-navy-800 text-white" : "text-accent-700 hover:bg-accent-50"}`}>
                    {d.id === datasetId && <Icon name="check" className="h-3.5 w-3.5" strokeWidth={2.5} />}
                    {d.id === datasetId ? "Selected" : "Select"}
                  </button>
                )}
                empty={<p className="text-center text-sm text-muted">No dataset yet: generate one.</p>}
              />
            )}
          </Panel>
          {selected && <DatasetDetailPanel key={selected.id} datasetId={selected.id} />}
        </div>
        <div className="min-w-0 space-y-6">
          <GeneratePanel onCreated={setDatasetId} />
          <ManualPanel onCreated={setDatasetId} />
        </div>
      </div>
    </>
  );  // prettier-ignore
}

function DatasetDetailPanel({ datasetId }: { datasetId: number }) {
  const client = useQueryClient();
  const detail = useQuery({ queryKey: ["dataset", datasetId], queryFn: ({ signal }) => datasetService.get(datasetId, signal) });
  const [confirmDelete, setConfirmDelete] = useState(false);
  const refresh = () => {
    void client.invalidateQueries({ queryKey: ["datasets"] });
    void client.invalidateQueries({ queryKey: ["dataset", datasetId] });
  };
  const update = useMutation({ mutationFn: (body: Parameters<typeof datasetService.update>[1]) => datasetService.update(datasetId, body), onSuccess: refresh });
  const validate = useMutation({ mutationFn: () => datasetService.validate(datasetId), onSuccess: refresh });
  const remove = useMutation({ mutationFn: () => datasetService.remove(datasetId), onSuccess: () => { setConfirmDelete(false); refresh(); } });  // prettier-ignore

  if (detail.isPending) return <Skeleton label="Loading dataset…" rows={6} />;
  if (detail.isError) return <ErrorBanner error={detail.error} />;
  const d = detail.data;
  return (
    <Panel title={`Dataset #${d.id}: ${d.name}`} subtitle={`${d.kind.toLowerCase()} · created ${utc(d.created_at)} · epoch ${utc(d.start_time)} · horizon ${d.horizon_hours} h`}>
      <div className="mb-5 flex flex-wrap gap-2 rounded-lg border border-line bg-navy-50 p-2">
        <button type="button" className={btn.secondary} onClick={() => validate.mutate()} disabled={validate.isPending}>{validate.isPending ? <Spinner /> : <Icon name="check" className="h-4 w-4" />}{validate.isPending ? "Validating…" : "Re-validate"}</button>
        <button type="button" className={btn.secondary} disabled={d.is_baseline || update.isPending} onClick={() => update.mutate({ is_locked: !d.is_locked })}>
          <Icon name="lock" className="h-4 w-4" />
          {d.is_locked ? "Unlock" : "Lock (read-only)"}
        </button>
        <button type="button" className={btn.secondary} disabled={update.isPending} onClick={() => update.mutate({ is_baseline: !d.is_baseline })}
                title="A baseline is always locked; clearing the flag keeps it locked until you unlock it">
          {d.is_baseline ? "Clear baseline flag" : "Make baseline"}
        </button>
        <button type="button" className={`${btn.danger} sm:ml-auto`} disabled={d.is_baseline || d.is_locked} onClick={() => setConfirmDelete(true)}>Delete</button>
      </div>
      <ErrorBanner error={update.error ?? validate.error} title="Action refused" />
      <div className="grid grid-cols-1 gap-6 lg:grid-cols-2">
        <div>
          <SubHeading>Content</SubHeading>
          <dl className="grid grid-cols-2 gap-x-5 text-sm">
            {Object.entries(d.counts).map(([k, v]) => (
              <div key={k} className="flex justify-between gap-2 border-b border-line/70 py-1"><dt className="text-muted">{k.replaceAll("_", " ")}</dt><dd className="font-semibold tabular-nums text-navy-950">{v}</dd></div>
            ))}
          </dl>
          <SubHeading className="mt-5">CSV export</SubHeading>
          <ul className="flex flex-wrap gap-1.5 text-sm">
            {EXPORTS.map((e) => (
              <li key={e}>
                <a className="inline-flex items-center gap-1 rounded-md border border-line px-2 py-0.5 text-xs font-medium text-accent-700 hover:border-accent-600/40 hover:bg-accent-50" href={datasetService.exportUrl(d.id, e)} download>
                  <Icon name="download" className="h-3.5 w-3.5" />{e}.csv
                </a>
              </li>
            ))}
          </ul>
          {!d.is_locked && <CsvImport datasetId={d.id} onDone={refresh} />}
        </div>
        <div>
          <SubHeading>Validation report</SubHeading>
          <ValidationReportView status={d.validation_status} report={d.validation_report} />
        </div>
      </div>
      <details className="mt-5 rounded-md border border-line px-3 py-2 text-sm">
        <summary className="cursor-pointer font-medium text-accent-700">Generation assumptions (stored configuration)</summary>
        <pre className="mt-2 max-h-96 overflow-auto rounded-md bg-navy-950 p-3 font-mono text-xs leading-relaxed text-navy-100">{JSON.stringify(d.config, null, 2)}</pre>
      </details>
      {confirmDelete && (
        <Modal title={`Delete dataset #${d.id}?`} onClose={() => setConfirmDelete(false)}>
          <p className="text-sm">This permanently deletes the dataset with all its records, simulation runs and optimization runs.</p>
          <ErrorBanner error={remove.error} title="Deletion refused" />
          <div className="mt-4 flex justify-end gap-2">
            <button type="button" className={btn.secondary} onClick={() => setConfirmDelete(false)}>Cancel</button>
            <button type="button" className={btn.danger} onClick={() => remove.mutate()} disabled={remove.isPending}>Delete permanently</button>
          </div>
        </Modal>
      )}
    </Panel>
  );  // prettier-ignore
}

export function ValidationReportView({ status, report }: { status: string; report: ValidationReport | Record<string, unknown> | null }) {
  if (!report) return <p className="text-sm text-muted">Not validated yet.</p>;
  const r = report as ValidationReport;
  return (
    <div className="space-y-2 text-sm">
      <p><StatusPill tone={VALIDATION_TONE[status] ?? VALIDATION_TONE[r.status] ?? "neutral"} label={(r.status ?? status).replaceAll("_", " ").toLowerCase()} />{" "}
        {r.error_count} error(s), {r.warning_count} warning(s)</p>
      {[...(r.errors ?? []).map((i) => ["error", i] as const), ...(r.warnings ?? []).map((i) => ["warning", i] as const)].slice(0, 30).map(([kind, i], n) => (
        <p key={n} className={`text-xs ${kind === "error" ? "text-danger" : "text-warn"}`}><code className="font-mono">{i.code}</code>{i.entity ? ` (${i.entity})` : ""}: <span className="text-ink">{i.message}</span></p>
      ))}
    </div>
  );  // prettier-ignore
}

function CsvImport({ datasetId, onDone }: { datasetId: number; onDone: () => void }) {
  const [entity, setEntity] = useState(IMPORTS[0]!);
  const imp = useMutation({ mutationFn: (csv: string) => datasetService.importCsv(datasetId, entity, csv), onSuccess: onDone });
  const onFile = async (e: ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (file) imp.mutate(await file.text());
    e.target.value = "";
  };
  return (
    <div>
      <SubHeading className="mt-5">CSV import (all-or-nothing)</SubHeading>
      <div className="flex flex-wrap items-center gap-2">
        <label htmlFor="import-entity" className="sr-only">Entity</label>
        <select id="import-entity" className={`${inputCls} w-auto!`} value={entity} onChange={(e) => setEntity(e.target.value)}>
          {IMPORTS.map((i) => <option key={i} value={i}>{i}</option>)}
        </select>
        <label className={`${btn.secondary} cursor-pointer focus-within:ring-2 focus-within:ring-accent-600/30`}>
          {imp.isPending ? <Spinner /> : <Icon name="plus" className="h-4 w-4" />}
          {imp.isPending ? "Importing…" : "Choose CSV file"}
          <input type="file" accept=".csv,text/csv" className="sr-only" onChange={(e) => void onFile(e)} />
        </label>
      </div>
      {imp.data && <p role="status" className="mt-1 text-xs text-ok">{imp.data.inserted} row(s) inserted{imp.data.ignored_columns.length ? `; ignored columns: ${imp.data.ignored_columns.join(", ")}` : ""}.</p>}
      <div className="mt-2"><ErrorBanner error={imp.error} title="Import rejected: nothing was inserted" /></div>
    </div>
  );  // prettier-ignore
}

function GeneratePanel({ onCreated }: { onCreated: (id: number) => void }) {
  const client = useQueryClient();
  const [name, setName] = useState("");
  const [profile, setProfile] = useState("normal");
  const [seed, setSeed] = useState<number | "">(42);
  const [configText, setConfigText] = useState<string | null>(null);
  const [parseError, setParseError] = useState<string | null>(null);
  const profiles = useQuery({ queryKey: ["profiles"], queryFn: ({ signal }) => generationService.profiles(signal) });

  const body = () => {
    let config: unknown;
    if (configText !== null) {
      try { config = JSON.parse(configText); } catch (e) { throw new Error(`Configuration is not valid JSON: ${(e as Error).message}`); }  // prettier-ignore
    }
    return { name: name.trim() || `synthetic-${profile}-${seed}`, profile, ...(seed === "" ? {} : { seed }), ...(config ? { config } : {}) };
  };
  const preview = useMutation({ mutationFn: () => generationService.preview(body()) });
  const generate = useMutation({
    mutationFn: () => generationService.generate(body()),
    onSuccess: (r) => { onCreated(r.dataset.id); setName(""); void client.invalidateQueries({ queryKey: ["datasets"] }); },
  });  // prettier-ignore
  const editConfig = () => {
    const base = profiles.data?.[profile];
    setConfigText(JSON.stringify(base ?? {}, null, 2));
  };
  const onConfigChange = (v: string) => {
    setConfigText(v);
    try { JSON.parse(v); setParseError(null); } catch (e) { setParseError((e as Error).message); }  // prettier-ignore
  };

  return (
    <Panel title="Generate a synthetic dataset" subtitle="Seeded and reproducible; validated before it is stored (invalid data is refused).">
      <div className="space-y-4">
        <Field label="Name" htmlFor="gen-name" hint="empty = synthetic-<profile>-<seed>">
          <input id="gen-name" className={inputCls} value={name} maxLength={120} onChange={(e) => setName(e.target.value)} />
        </Field>
        <div className="grid grid-cols-2 gap-3">
          <Field label="Profile" htmlFor="gen-profile">
            <select id="gen-profile" className={inputCls} value={profile} disabled={configText !== null} onChange={(e) => setProfile(e.target.value)}>
              {PROFILES.map((p) => <option key={p} value={p}>{p}</option>)}
            </select>
          </Field>
          <Field label="Seed" htmlFor="gen-seed"><NumberInput id="gen-seed" value={seed} min={0} step="1" onChange={setSeed} /></Field>
        </div>
        {configText === null ? (
          <button type="button" className={btn.link} onClick={editConfig} disabled={!profiles.data}>Edit the assumptions of “{profile}” (advanced)…</button>
        ) : (
          <div>
            <Field label="Configuration (JSON, stored as profile CUSTOM)" htmlFor="gen-config" hint={parseError ? `JSON error: ${parseError}` : "Validated by the server (ranges and cross-checks)."}>
              <textarea id="gen-config" className={`${inputCls} h-64 font-mono text-xs!`} value={configText} onChange={(e) => onConfigChange(e.target.value)} spellCheck={false} />
            </Field>
            <button type="button" className={btn.link} onClick={() => { setConfigText(null); setParseError(null); }}>Discard edits and use the preset</button>
          </div>
        )}
        <div className="flex flex-wrap gap-2 border-t border-line pt-4">
          <button type="button" className={btn.secondary} disabled={preview.isPending || !!parseError} onClick={() => preview.mutate()}>
            {preview.isPending && <Spinner />}
            {preview.isPending ? "Checking…" : "Preview validation"}
          </button>
          <button type="button" className={btn.primary} disabled={generate.isPending || !!parseError} onClick={() => generate.mutate()}>
            {generate.isPending && <Spinner />}
            {generate.isPending ? "Generating…" : "Generate and store"}
          </button>
        </div>
        <ErrorBanner error={preview.error ?? generate.error} title="Generation refused" />
        {preview.data && !generate.data && (
          <div className="rounded-md border border-line bg-navy-50 p-3">
            <p className="mb-1.5 text-xs font-semibold text-navy-800">Preview (nothing stored)</p>
            <ValidationReportView status={String(preview.data.validation.status)} report={preview.data.validation} />
          </div>
        )}
        {generate.data && <p role="status" className="text-xs font-medium text-ok">Stored as dataset #{generate.data.dataset.id} ({datasetLabel(generate.data.dataset)}) and selected.</p>}
      </div>
    </Panel>
  );  // prettier-ignore
}

function ManualPanel({ onCreated }: { onCreated: (id: number) => void }) {
  const client = useQueryClient();
  const [name, setName] = useState("");
  const create = useMutation({
    mutationFn: () => datasetService.createManual(name.trim()),
    onSuccess: (d) => { onCreated(d.id); setName(""); void client.invalidateQueries({ queryKey: ["datasets"] }); },
  });  // prettier-ignore
  return (
    <Panel title="Empty manual dataset" subtitle="Starts with no records: add berths, cranes, yard zones, vessels and visits in Port Operations, or import vessels / visits by CSV.">
      <div className="flex gap-2">
        <label htmlFor="manual-name" className="sr-only">Dataset name</label>
        <input id="manual-name" className={inputCls} placeholder="Dataset name" value={name} maxLength={120} onChange={(e) => setName(e.target.value)} />
        <button type="button" className={btn.secondary} disabled={!name.trim() || create.isPending} onClick={() => create.mutate()}>Create</button>
      </div>
      <div className="mt-2"><ErrorBanner error={create.error} title="Creation refused" /></div>
    </Panel>
  );  // prettier-ignore
}
