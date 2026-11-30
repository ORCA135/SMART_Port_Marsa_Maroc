import { useState } from "react";
import { DatasetPicker, useCurrentDataset } from "../../components/common/DatasetPicker";
import { PageHeader } from "../../components/common/PageHeader";
import { Panel } from "../../components/common/Panel";
import { EmptyState } from "../../components/common/EmptyState";
import { Notice, Tabs } from "../../components/common/ui";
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
        <Panel tone="primary" title={entity.label} subtitle={`Dataset #${dataset.id} ${dataset.name}`}>
          {dataset.is_baseline && (
            <Notice tone="warn" className="mb-4">
              This is the locked baseline dataset: it can be viewed but never modified.
            </Notice>
          )}
          <Tabs tabs={ENTITIES.map((e) => ({ key: e.key, label: e.label }))} active={entity.key} onChange={setTab} label="Entities" />
          <ResourceManager key={`${entity.key}-${dataset.id}`} entity={entity} dataset={dataset} />
        </Panel>
      ) : (
        <EmptyState icon="database" title="No dataset selected"
                    description="Generate or create a dataset in Data & Configuration first." />
      )}
    </>
  );
}
