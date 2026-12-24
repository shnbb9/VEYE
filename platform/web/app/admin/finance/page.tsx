import { EmptyState, PageHead } from "@/components/admin/admin-chrome";

/* Finance is locked until Phase 2 (owner, 25 Dec 2026). The sidebar shows it,
   tagged, without a link; an address typed in lands here. The placeholder
   layout Cara approved on 25 Nov 2026 (Revenue and Plans & Members tabs,
   every figure a dash) is in the history of this file, for when Phase 2
   starts. Nothing is built behind it: no prices, plans or payments exist. */

export default function FinancePage() {
  return (
    <div className="page">
      <PageHead title="Finance" desc="Subscriptions, revenue and plan movement." crumbs={[{ label: "Home", href: "/admin" }, { label: "Finance" }]}
                actions={<span className="chip chip--attention" data-testid="finance-phase">Planned for Phase 2</span>} />
      <div className="card" data-testid="finance-locked">
        <div className="card__body">
          <EmptyState icon="wallet" title="Finance is planned for Phase 2"
                      msg="Members join Veye without paying today, so there is nothing to show here yet. This area opens when Phase 2 begins." />
        </div>
      </div>
    </div>
  );
}
