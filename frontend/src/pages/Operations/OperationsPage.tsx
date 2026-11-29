import { useState } from "react";
import { DatasetPicker, useCurrentDataset } from "../../components/common/DatasetPicker";
import { PageHeader } from "../../components/common/PageHeader";
import { Panel } from "../../components/common/Panel";
import { Tabs } from "../../components/common/ui";
import { ENTITIES } from "./entities";
import { ResourceManager } from "./ResourceManager";

export function OperationsPage() {
  const dataset = useCurrentDataset();
  const [tab, setTab] = useState(ENTITIES[0]!.key);
  const entity = ENTITIES.find((e) => e.key === tab) ?? ENTITIES[0]!;
  return (
    <>
      <PageHeader
        title="Port Operations"
        description="Master data and operational records of the selected synthetic dataset: vessels, visits, berths, cranes, yard zones, assignments and maintenance. Every change is validated by the backend."
        actions={<DatasetPicker />}
      />
      {dataset ? (
        <Panel title={entity.label} subtitle={`Dataset #${dataset.id} ${dataset.name}`}>
          {dataset.is_baseline && (
            <p className="mb-3 rounded-md border border-warn/40 bg-warn-bg px-3 py-2 text-xs text-warn">
              This is the locked baseline dataset: it can be viewed but never modified.
            </p>
          )}
          <Tabs tabs={ENTITIES.map((e) => ({ key: e.key, label: e.label }))} active={entity.key} onChange={setTab} label="Entities" />
          <ResourceManager key={`${entity.key}-${dataset.id}`} entity={entity} dataset={dataset} />
        </Panel>
      ) : (
        <Panel title="No dataset selected">
          <p className="text-sm text-muted">Generate or create a dataset in Data &amp; Configuration first.</p>
        </Panel>
      )}
    </>
  );
}
