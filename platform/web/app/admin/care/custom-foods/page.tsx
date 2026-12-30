"use client";

import { useCallback, useEffect, useState } from "react";
import { ask } from "@/components/confirm-dialog";
import { CareNav } from "@/components/admin/care-nav";
import { Chip, PageHead, fmtDate } from "@/components/admin/admin-chrome";
import { Drawer, Field } from "@/components/admin/drawer";
import { decideCustomFood, getCustomFoods, listCustomFood, unlistCustomFood, type CustomFoodRow, type CustomFoods } from "@/lib/admin-console-api";

/* Care Studio -> Custom foods (owner, 30 Dec 2026): the foods members add
   themselves. A review and not a rating: the team approves a food or does not,
   and the member keeps the label they chose. Which member added it is not shown,
   only how many did. Putting an approved food on the list for everyone is its
   own step, because the lists are Cara's (api/app/food_choices/review.py). */

type Asking = { food: CustomFoodRow; what: "decline" | "list" };

export default function CustomFoodsPage() {
  const [foods, setFoods] = useState<CustomFoods | null>(null);
  const [view, setView] = useState<"waiting" | "reviewed">("waiting");
  const [error, setError] = useState("");
  const [done, setDone] = useState("");
  const [busy, setBusy] = useState(false);
  const [asking, setAsking] = useState<Asking | null>(null);
  const [note, setNote] = useState("");
  const [group, setGroup] = useState("");

  const load = useCallback(() => {
    getCustomFoods().then((now) => { setFoods(now); setError(""); }).catch((reason) => setError(reason instanceof Error ? reason.message : "The foods could not be loaded."));
  }, []);
  useEffect(() => { load(); }, [load]);

  async function run(action: () => Promise<CustomFoods>, said: string) {
    setBusy(true); setError(""); setDone("");
    try { setFoods(await action()); setDone(said); setAsking(null); }
    catch (reason) { setError(reason instanceof Error ? reason.message : "That could not be saved."); setAsking(null); }
    finally { setBusy(false); }
  }

  const which = (food: CustomFoodRow) => ({ category: food.category, name: food.name });
  const approve = (food: CustomFoodRow) => run(() => decideCustomFood({ ...which(food), approve: true, note: "" }), `${food.name} is approved. Members who added it are told.`);
  const open = (food: CustomFoodRow, what: Asking["what"]) => { setNote(""); setGroup(""); setAsking({ food, what }); };

  async function takeOff(food: CustomFoodRow) {
    if (!(await ask({ title: `Take ${food.name} off the list?`, text: "It leaves the list for everyone. Members who chose it keep it as a food of their own.", confirm: "Take off the list", cancel: "Keep it" }))) return;
    await run(() => unlistCustomFood(which(food)), `${food.name} is off the list for everyone.`);
  }

  const rows = foods?.[view] ?? [];
  return (
    <div className="page">
      <PageHead title="Custom foods" desc="Foods that members added to their own Food Choices. Approve them or not, and add an approved one to the list for everyone."
                crumbs={[{ label: "Home", href: "/admin" }, { label: "Care Studio", href: "/admin/care" }, { label: "Custom foods" }]} />
      <CareNav active="foods" foodsWaiting={foods?.waiting.length} />

      <div className="row gap-2 wrap" role="group" aria-label="Show" style={{ marginBottom: "var(--s-5)" }}>
        {(["waiting", "reviewed"] as const).map((key) => (
          <button key={key} type="button" className={`btn btn--sm ${view === key ? "btn--primary" : "btn--secondary"}`} aria-pressed={view === key} onClick={() => { setView(key); setDone(""); }}>
            {key === "waiting" ? "Waiting for review" : "Reviewed"}{foods ? ` (${foods[key].length})` : ""}
          </button>
        ))}
      </div>

      {error && <p className="errorbar" role="alert">{error}</p>}
      {done && <p className="notice notice--quiet" role="status" data-testid="food-note">{done}</p>}

      <div className="card">
        <div className="rows" data-testid="custom-foods">
          {foods === null && !error && <p className="loading-row">Loading…</p>}
          {foods && rows.length === 0 && (
            <p className="t-support" style={{ padding: "var(--s-5)" }}>{view === "waiting" ? "Nothing is waiting. Foods that members add appear here." : "No food has been reviewed yet."}</p>
          )}
          {rows.map((food) => (
            <div key={`${food.category}-${food.name}`} className="rowitem" style={{ gridTemplateColumns: "minmax(0,1fr) auto" }} data-testid="custom-food">
              <div>
                <div className="rowitem__title">{food.name}
                  {food.status === "approved" && <Chip label="Approved" tone="live" />}
                  {food.status === "declined" && <Chip label="Not approved" tone="archived" />}
                  {food.group && <Chip label="On the list for everyone" tone="info" />}
                </div>
                <div className="rowitem__meta">{food.category_label}{food.group ? `, ${food.group}` : ""} · {food.members === 1 ? "added by 1 member" : `added by ${food.members} members`}</div>
                {food.note && <div className="rowitem__meta">Members read: {food.note}</div>}
                {food.decided_at && <div className="rowitem__meta">{fmtDate(food.decided_at)}{food.decided_by ? ` by ${food.decided_by}` : ""}</div>}
              </div>
              <div className="rowitem__side row gap-2 wrap" style={{ justifyContent: "flex-end" }}>
                {food.status === "approved" && !food.group && <button className="btn btn--secondary btn--sm" type="button" disabled={busy} onClick={() => open(food, "list")}>Add to the list for everyone</button>}
                {food.group && <button className="btn btn--ghost btn--sm" type="button" disabled={busy} onClick={() => void takeOff(food)}>Take off the list</button>}
                {food.status !== "approved" && <button className="btn btn--primary btn--sm" type="button" disabled={busy} onClick={() => void approve(food)}>Approve</button>}
                {food.status !== "declined" && !food.group && <button className="btn btn--ghost btn--sm" type="button" disabled={busy} onClick={() => open(food, "decline")}>Do not approve</button>}
              </div>
            </div>
          ))}
        </div>
      </div>

      {asking?.what === "decline" && (
        <Drawer eyebrow={asking.food.category_label} title={`Do not approve ${asking.food.name}`} desc="It stays on the member's own list, marked as not approved." onClose={() => setAsking(null)}
                foot={<><button className="btn btn--ghost" type="button" onClick={() => setAsking(null)}>Cancel</button>
                  <button className="btn btn--primary" type="button" disabled={busy} onClick={() => void run(() => decideCustomFood({ ...which(asking.food), approve: false, note }), `${asking.food.name} is not approved. Members who added it are told.`)}>Do not approve</button></>}>
          <Field id="food-why" label="A line for the member (optional)" hint="For example: this is already on the list as Tofu.">
            <textarea className="input" id="food-why" rows={3} maxLength={200} value={note} onChange={(event) => setNote(event.target.value)} />
          </Field>
        </Drawer>
      )}
      {asking?.what === "list" && (
        <Drawer eyebrow={asking.food.category_label} title={`Add ${asking.food.name} to the list for everyone`} desc="Every member sees it in Food Choices, and Sprout uses it like the other foods on the list." onClose={() => setAsking(null)}
                foot={<><button className="btn btn--ghost" type="button" onClick={() => setAsking(null)}>Cancel</button>
                  <button className="btn btn--primary" type="button" disabled={busy || !group} onClick={() => void run(() => listCustomFood({ ...which(asking.food), group }), `${asking.food.name} is on the list for everyone.`)}>Add to the list</button></>}>
          <Field id="food-group" label="Where does it belong?" hint="The groups are the ones on this list today.">
            <select className="input" id="food-group" value={group} onChange={(event) => setGroup(event.target.value)}>
              <option value="">Choose a group</option>
              {asking.food.groups.map((label) => <option key={label}>{label}</option>)}
            </select>
          </Field>
        </Drawer>
      )}
    </div>
  );
}
