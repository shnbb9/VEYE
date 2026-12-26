"use client";

import { AdvancedPage } from "@/components/admin/advanced-page";
import { AuditTable } from "@/components/admin/audit-table";

/* Sprout's part of the console's record. The whole record is under
   Settings -> Audit log (owner, 26 Dec 2026). */
export default function CompanionAuditPage() {
  return (
    <AdvancedPage active="audit" title="Companion audit" desc="What administrators changed about Sprout: knowledge sources, Companion settings, guided experiences, the daily tip, previews, and conversation and feedback reviews. The whole console's record is under Settings, Audit log. Policy decisions on member messages are kept with each conversation.">
      <AuditTable area="companion" />
    </AdvancedPage>
  );
}
