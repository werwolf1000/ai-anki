import { useCallback, useEffect, useState } from "react";
import { ArrowLeft, BookOpenText, Check, Layers, Play, Trash2 } from "lucide-react";
import { api } from "../lib/api";
import { Spinner, useToast } from "./ui";
import InterviewGeneratedMaterials from "./InterviewGeneratedMaterials";

export default function PreparationPlans({ initialPlan, navigate, onRetake }) {
  const [plans, setPlans] = useState(null);
  const [current, setCurrent] = useState(initialPlan || null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const toast = useToast();
  const load = useCallback(() => api("/api/interview-training/plans").then((r) => setPlans(r.plans)).catch((e) => setError(e.message)), []);
  useEffect(() => { load(); }, [load]);
  useEffect(() => { if (initialPlan) setCurrent(initialPlan); }, [initialPlan]);

  async function setDone(task, done) {
    if (busy) return;
    setBusy(true); setError("");
    try {
      const result = await api(`/api/interview-training/plans/${current.id}/tasks/${task.id}`, { method: "PUT", body: { done } });
      setCurrent(result.plan); await load();
    } catch (e) { setError(e.message); }
    finally { setBusy(false); }
  }

  async function remove(plan) {
    if (!window.confirm("Удалить план подготовки? История собеседования останется.")) return;
    try { await api(`/api/interview-training/plans/${plan.id}`, { method: "DELETE" });
      setCurrent(null); await load(); toast("План удалён", "success"); }
    catch (e) { setError(e.message); }
  }

  async function open(plan) {
    setBusy(true); setError("");
    try { setCurrent((await api(`/api/interview-training/plans/${plan.id}`)).plan); }
    catch (e) { setError(e.message); }
    finally { setBusy(false); }
  }

  function openResource(task) {
    if (task.kind === "interview") return onRetake(current.goal_id, "", true);
    if (task.kind === "mini_interview") return onRetake(current.goal_id, task.lesson);
    if (task.kind === "lesson" && task.book_id && task.lesson) return navigate({ view: "textbook", book: task.book_id, lesson: task.lesson });
    if (task.deck_id) return navigate({ view: "decks", deck: task.deck_id, topic: task.lesson || "" });
  }

  const groups = current ? Array.from(new Set(current.tasks.map((task) => task.day))) : [];
  return <section className="space-y-5"><div><h2 className="text-xl font-semibold">План подготовки</h2>
    <p className="text-sm text-zinc-400">Переходите к урокам и колодам, а выполненные шаги отмечайте сами.</p></div>
    {error && <p role="alert" className="rounded-xl bg-rose-500/10 p-3 text-sm text-rose-300">{error}</p>}
    {current ? <div className="space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-3"><button className="btn-ghost flex items-center gap-2" onClick={() => setCurrent(null)}><ArrowLeft className="h-4 w-4" /> Все планы</button>
        <button className="btn-ghost flex items-center gap-2" onClick={() => remove(current)}><Trash2 className="h-4 w-4" /> Удалить план</button></div>
      <div className="rounded-2xl border border-white/10 bg-ink-900 p-5"><h3 className="text-lg font-semibold">{current.profession_title} · {current.days} дней</h3>
        <p className="mt-1 text-sm text-zinc-400">{current.start_date} — {current.target_date || current.tasks.at(-1)?.date} · {current.minutes_per_day} минут в день</p>
        <p className="mt-2 text-sm text-zinc-300">{current.completed_count} из {current.tasks.length} заданий выполнено. {current.note}</p>
        <div className="mt-3 h-2 rounded-full bg-white/5"><div className="h-full rounded-full bg-emerald-400 transition-all" style={{ width: `${100 * current.completed_count / Math.max(1, current.tasks.length)}%` }} /></div></div>
      <InterviewGeneratedMaterials plan={current} onUpdate={setCurrent} />
      {groups.map((day) => <section key={day} className="space-y-2"><h3 className="font-semibold">День {day} · {current.tasks.find((task) => task.day === day)?.date}</h3>
        {current.tasks.filter((task) => task.day === day).map((task) => <div key={task.id} className="flex flex-wrap items-center gap-3 rounded-xl border border-white/10 bg-ink-900 p-4">
          <button className={`flex h-8 w-8 shrink-0 items-center justify-center rounded-lg border ${task.done ? "border-emerald-400/40 bg-emerald-400/15 text-emerald-300" : "border-white/15 text-zinc-400"}`}
            onClick={() => setDone(task, !task.done)} disabled={busy} aria-label={`${task.done ? "Отменить выполнение" : "Отметить выполненным"}: ${task.title}`}>{task.done && <Check className="h-4 w-4" />}</button>
          <div className="min-w-0 flex-1"><p className="text-sm font-medium">{task.title}</p><p className="text-xs text-zinc-500">{task.minutes} минут · {task.topic}{task.videos?.length ? ` · видео: ${task.videos.length}` : ""}</p>
            {task.srs_state && <p className="mt-1 text-xs text-violet-300">Карточек: {task.srs_state.total} · к занятию: {task.srs_state.due} · новых: {task.srs_state.new} · слабых: {task.srs_state.weak}</p>}
            {task.materials?.length > 0 && <div className="mt-2 flex flex-wrap gap-2">{task.materials.map((material, index) => <a key={`${material.url}-${index}`} href={material.url} target="_blank" rel="noopener noreferrer" className="text-xs text-violet-300 hover:text-white">{material.title}</a>)}</div>}</div>
          {(task.book_id || task.deck_id || task.kind === "interview") && <button className="btn-ghost flex items-center gap-2" onClick={() => openResource(task)}
            disabled={task.kind === "mini_interview" && !task.srs_state?.total}
            title={task.kind === "mini_interview" && !task.srs_state?.total ? "В колоде пока нет вопросов по этой теме" : undefined}>
            {task.kind === "lesson" ? <BookOpenText className="h-4 w-4" /> : ["interview", "mini_interview"].includes(task.kind) ? <Play className="h-4 w-4" /> : <Layers className="h-4 w-4" />}
            {task.kind === "interview" ? "Повторить собеседование" : task.kind === "mini_interview" ? task.srs_state?.total ? "Начать мини-собеседование" : "Нет вопросов по теме" : "Открыть"}</button>}</div>)}</section>)}
    </div> : !plans ? <Spinner className="h-6 w-6" /> : plans.length ? <div className="grid gap-3 md:grid-cols-2">{plans.map((plan) => <button key={plan.id} onClick={() => open(plan)} disabled={busy} className="rounded-xl border border-white/10 bg-ink-900 p-5 text-left hover:border-violet-400/40">
      <h3 className="font-semibold">{plan.profession_title}</h3><p className="mt-2 text-sm text-zinc-400">{plan.days} дней · {plan.completed_count}/{plan.tasks.length} заданий</p></button>)}</div>
      : <p className="rounded-xl border border-white/10 bg-ink-900 p-5 text-sm text-zinc-400">Планов пока нет. Завершите тренировку и создайте план из её отчёта.</p>}
  </section>;
}
