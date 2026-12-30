import { Subnav } from "@/components/admin/admin-chrome";
import { CARE_KINDS, CARE_KIND_LABELS, type CareKindSummary } from "@/lib/admin-console-api";

/** The parts of Care Studio, one list for every page of it. */
export function CareNav({ active, summary, foodsWaiting }: { active: string; summary?: CareKindSummary[] | null; foodsWaiting?: number }) {
  return <Subnav active={active} items={[
    ...CARE_KINDS.map((k) => ({ key: k, label: CARE_KIND_LABELS[k], href: `/admin/care?kind=${k}`, count: summary?.find((s) => s.kind === k)?.published })),
    { key: "library", label: "Fitness library", href: "/admin/care/fitness-library" },
    { key: "foods", label: "Custom foods", href: "/admin/care/custom-foods", count: foodsWaiting },
  ]} />;
}
