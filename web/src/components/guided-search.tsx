"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import { KnitIcon } from "@/components/knit/knit-icon";
import { useDialogFocusTrap } from "@/components/use-focus-trap";
import type { PreferenceProfile } from "@/lib/contracts";
import { guidedProfile, guidedQuestionsFor, type GuidedCoverage } from "@/lib/guided-questions";
import { track } from "@/lib/usage";

const HINT_SEEN_KEY = "close-knit.guided-hint.v1";

function hintSeen(): boolean {
  try {
    return window.localStorage.getItem(HINT_SEEN_KEY) === "1";
  } catch {
    return true; // storage blocked: it could never be remembered, so it would shake on every visit
  }
}

function rememberHint(): void {
  try {
    window.localStorage.setItem(HINT_SEEN_KEY, "1");
  } catch { /* storage blocked */ }
}

/** The wand's first-time hint: shown once, and never while another card holds the screen. */
export function useGuidedHint(blocked: boolean): { show: boolean; dismiss: () => void } {
  const [seen, setSeen] = useState(true);
  useEffect(() => setSeen(hintSeen()), []);
  const dismiss = useCallback(() => {
    rememberHint();
    setSeen(true);
  }, []);
  return { show: !seen && !blocked, dismiss };
}

export function GuidedHint({ onStart, onLater }: { onStart: () => void; onLater: () => void }) {
  const box = useRef<HTMLDivElement>(null);
  // Any tap elsewhere means the person has their own plan, and the hint must never sit over a card they opened.
  useEffect(() => {
    const away = (event: PointerEvent) => {
      if (!box.current?.contains(event.target as Node)) onLater();
    };
    document.addEventListener("pointerdown", away, true);
    return () => document.removeEventListener("pointerdown", away, true);
  }, [onLater]);
  return (
    <div ref={box} className="guided-hint" role="status" data-testid="guided-hint">
      <strong>Not sure where to start?</strong>
      <p>Answer a few easy questions and we&apos;ll find the areas that fit you.</p>
      <div className="guided-hint__actions">
        <button type="button" className="guided-primary" data-control="guided.hint-start" onClick={onStart}>Help me choose</button>
        <button type="button" className="guided-calm" data-control="guided.hint-later" onClick={onLater}>Later</button>
      </div>
    </div>
  );
}

/** The guided search: the same questions agents ask (lib/guided-questions.ts), ending in an ordinary My match list. */
export function GuidedSearch({ profile, coverage, onClose, onDone }: {
  profile: PreferenceProfile;
  coverage: GuidedCoverage;
  onClose: () => void;
  onDone: (next: PreferenceProfile) => void;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  const [step, setStep] = useState(0);
  const [picks, setPicks] = useState<Record<string, readonly string[]>>({});
  const [budget, setBudget] = useState("");
  const [bedrooms, setBedrooms] = useState("");
  useDialogFocusTrap(true, dialog);
  useEffect(() => {
    dialog.current?.showModal();
  }, []);
  // Travel stays in My match's own Travel to row, which picks a real place; the list opens there at the end.
  const questions = useMemo(() => guidedQuestionsFor(picks, coverage).filter((item) => item.kind !== "place"), [picks, coverage]);
  const index = Math.min(step, questions.length - 1);
  const question = questions[index];
  const chosen = picks[question.id] ?? [];
  const last = index === questions.length - 1;
  const close = () => {
    track("guided_close", { step: question.id, answered: Object.keys(picks).length });
    onClose();
  };
  const finish = () => {
    const amount = Number(budget.replace(/[^0-9]/g, "")) || null;
    const next = guidedProfile(profile, picks, { budget: amount, bedrooms: bedrooms === "" ? null : Number(bedrooms) });
    track("guided_done", { answered: Object.keys(picks).length, budget: amount !== null });
    onDone(next);
  };
  const toggle = (id: string) => setPicks({ ...picks, [question.id]: question.kind !== "many" ? [id]
    : chosen.includes(id) ? chosen.filter((item) => item !== id) : [...chosen.filter((item) => item !== "no-matter"), id] });
  return (
    <dialog ref={dialog} className="guided-search" data-testid="guided-search" aria-labelledby="guided-question"
      onCancel={(event) => { event.preventDefault(); close(); }}>
      <div className="guided-search__top">
        <button type="button" className="guided-link" data-control="guided.back" disabled={index === 0} onClick={() => setStep(index - 1)}>Back</button>
        <span className="guided-search__count">{index + 1} of {questions.length}</span>
        <button type="button" className="guided-link" data-control="guided.close" onClick={close}>Close</button>
      </div>
      <div className="guided-search__bar" aria-hidden="true"><span style={{ width: `${((index + 1) / questions.length) * 100}%` }} /></div>
      <h2 id="guided-question">{question.text}</h2>
      {question.hint && <p className="guided-search__hint">{question.hint}</p>}
      {question.kind === "budget" ? (
        <div className="guided-search__fields">
          <label>Budget<input inputMode="numeric" value={budget} onChange={(event) => setBudget(event.target.value)}
            placeholder={picks.market?.[0] === "rent" ? "2,000 a month" : "600,000"} /></label>
          <label>Bedrooms<input inputMode="numeric" value={bedrooms} onChange={(event) => setBedrooms(event.target.value.replace(/[^0-9]/g, ""))} /></label>
        </div>
      ) : (
        <div className="guided-search__answers">
          {(question.answers ?? []).map((answer) => (
            <button key={answer.id} type="button" className="guided-answer" data-control="guided.answer" data-control-value={answer.id}
              aria-pressed={chosen.includes(answer.id)}
              onClick={() => toggle(answer.id)}>{answer.label}</button>
          ))}
        </div>
      )}
      <div className="guided-search__next">
        {!last && <button type="button" className="guided-calm" data-control="guided.skip" onClick={() => setStep(index + 1)}>Skip</button>}
        <button type="button" className="guided-primary" data-control={last ? "guided.finish" : "guided.next"}
          onClick={last ? finish : () => setStep(index + 1)}>
          {last ? "Show my areas" : "Next"}
        </button>
      </div>
    </dialog>
  );
}

export function GuidedIcon() {
  return <KnitIcon name="wand" colour="var(--icon-yarn, currentColor)" className="map-round__icon" style={{ width: 22, height: 22 }} />;
}
