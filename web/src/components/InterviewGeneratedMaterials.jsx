import { useEffect, useRef, useState } from "react";
import { api } from "../lib/api";

const labels = {
  theory: "Теория", code_example: "Пример кода", live_coding: "Live Coding",
  debug: "Исправление ошибок", mini_project: "Мини-проект", hr: "HR-вопрос",
  scenario: "Ситуационный кейс",
};

export default function InterviewGeneratedMaterials({ plan, onUpdate }) {
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");
  const [study, setStudy] = useState(null);
  const [answer, setAnswer] = useState("");
  const [review, setReview] = useState(null);
  const [bulkStatus, setBulkStatus] = useState("");
  const stopBulk = useRef(false);
  useEffect(() => () => { stopBulk.current = true; }, []);
  const topics = [...new Map(plan.tasks.filter((task) => ["lesson", "review"].includes(task.kind))
    .map((task) => [task.topic, task])).values()];
  const needsMaterial = (task) => {
    const pack = plan.generated?.[task.topic];
    return (!pack || pack.missing_kinds?.length > 0) && (pack?.cards.length || 0) < 30;
  };

  async function generate(task) {
    setBusy(task.topic); setError("");
    try {
      const result = await api(`/api/interview-training/plans/${plan.id}/materials/${task.id}/generate`, { method: "POST" });
      onUpdate(result.plan);
    } catch (e) { setError(e.message); }
    finally { setBusy(""); }
  }

  async function generateAll() {
    const pending = topics.filter(needsMaterial);
    if (!pending.length) return;
    stopBulk.current = false;
    setBusy("all"); setError("");
    const failed = [];
    for (const [index, task] of pending.entries()) {
      if (stopBulk.current) break;
      setBulkStatus(`${index + 1} из ${pending.length}: ${task.topic}`);
      try {
        const result = await api(`/api/interview-training/plans/${plan.id}/materials/${task.id}/generate`, { method: "POST" });
        onUpdate(result.plan);
      } catch (e) { failed.push(`${task.topic}: ${e.message}`); }
    }
    setBusy(""); setBulkStatus("");
    if (failed.length) setError(`Не удалось создать материалы: ${failed.join("; ")}`);
  }

  async function remove(topic, cardId = "") {
    const message = cardId ? "Удалить эту карточку и её прогресс повторений?" : "Удалить весь созданный материал темы и прогресс его карточек?";
    if (!window.confirm(message)) return;
    setBusy(topic); setError("");
    try {
      const path = `/api/interview-training/plans/${plan.id}/materials${cardId ? `/${cardId}` : `?topic=${encodeURIComponent(topic)}`}`;
      const result = await api(path, { method: "DELETE" });
      onUpdate(result.plan); setStudy(null); setReview(null);
    } catch (e) { setError(e.message); }
    finally { setBusy(""); }
  }

  async function loadStudy(topic) {
    setBusy(topic); setError("");
    try {
      setStudy({ topic, ...await api(`/api/interview-training/plans/${plan.id}/study?topic=${encodeURIComponent(topic)}`) });
      setAnswer(""); setReview(null);
    } catch (e) { setError(e.message); }
    finally { setBusy(""); }
  }

  async function submitAnswer() {
    if (!study?.card || !answer.trim()) return;
    setBusy(study.topic); setError("");
    try {
      setReview(await api(`/api/interview-training/plans/${plan.id}/study/${study.card.id}`, {
        method: "POST", body: { answer: answer.trim() },
      }));
    } catch (e) { setError(e.message); }
    finally { setBusy(""); }
  }

  return <section className="space-y-4 rounded-2xl border border-white/10 bg-ink-900 p-5">
    <div className="flex flex-wrap items-start justify-between gap-3"><div><h3 className="text-lg font-semibold">Дополнительная подготовка</h3>
      <p className="mt-1 max-w-2xl text-sm text-zinc-400">Создавайте личный разбор и задания по слабым темам отчёта. Ответы на карточки попадают в интервальное повторение. Материал подготовлен ИИ — проверяйте факты и решения.</p></div>
      {topics.some(needsMaterial) && <button className="btn-primary" disabled={!!busy} onClick={generateAll}>
        {bulkStatus || "Создать по всем темам"}</button>}
      {busy === "all" && <button className="btn-ghost" onClick={() => { stopBulk.current = true; setBulkStatus("Останавливаем после текущей темы…"); }}>Остановить</button>}</div>
    {error && <p role="alert" className="rounded-lg bg-rose-500/10 p-3 text-sm text-rose-200">{error}</p>}
    {topics.map((task) => {
      const pack = plan.generated?.[task.topic];
      return <article key={task.topic} className="space-y-3 rounded-xl border border-white/10 bg-ink-950/50 p-4">
        <div className="flex flex-wrap items-center justify-between gap-3"><h4 className="font-medium">{task.topic}</h4>
          <div className="flex flex-wrap gap-2"><button className="btn-ghost" disabled={!!busy || (pack?.cards.length || 0) >= 30} onClick={() => generate(task)}>
            {busy === task.topic ? "Готовим материал…" : pack?.missing_kinds?.length ? "Дополнить виды заданий" : pack ? "Добавить задания" : "Создать материал"}</button>
            {pack && <button className="btn-ghost text-rose-300" disabled={!!busy} onClick={() => remove(task.topic)}>Удалить материал</button>}</div></div>
        {pack && <><details className="rounded-lg bg-white/5 p-3"><summary className="cursor-pointer text-sm text-violet-300">Разбор темы</summary>
          <div className="mt-3 whitespace-pre-wrap text-sm leading-6 text-zinc-200">{pack.lesson}</div>
          {pack.sources?.length > 0 && <div className="mt-3 flex flex-wrap gap-3"><span className="text-xs text-zinc-400">Связанные материалы:</span>{pack.sources.map((source) =>
            <a key={source.url} href={source.url} target="_blank" rel="noopener noreferrer" className="text-xs text-violet-300 hover:text-white">{source.title}</a>)}</div>}</details>
          <p className="text-xs text-zinc-400">{pack.cards.length} личных карточек и заданий</p>
          {pack.missing_kinds?.length > 0 && <p className="text-xs text-amber-300">Осталось создать: {pack.missing_kinds.map((kind) => labels[kind] || kind).join(", ")}</p>}
          <div className="space-y-2">{pack.cards.map((card) => <div key={card.id} className="flex items-start justify-between gap-3 rounded-lg bg-white/5 p-3 text-sm">
            <div><span className="text-xs text-violet-300">{labels[card.kind] || card.kind}</span><p className="mt-1 whitespace-pre-wrap">{card.question}</p></div>
            <button className="shrink-0 text-xs text-rose-300 hover:text-white" disabled={!!busy} onClick={() => remove(task.topic, card.id)}>Удалить</button>
          </div>)}</div>
          {pack.cards.length > 0 && <button className="btn-primary" disabled={!!busy} onClick={() => loadStudy(task.topic)}>Повторять карточки</button>}
          {study?.topic === task.topic && <div className="space-y-3 rounded-xl border border-violet-400/20 bg-violet-400/5 p-4">
            <p className="text-xs text-zinc-400">Всего {study.total} · к повторению {study.due} · новых {study.new} · слабых {study.weak}</p>
            {study.card ? <><p className="text-xs text-violet-300">{labels[study.card.kind] || study.card.kind}</p>
              <p className="whitespace-pre-wrap text-sm font-medium">{study.card.question}</p>
              {!review ? <><textarea className={`w-full rounded-lg border border-white/10 bg-ink-950 p-3 text-sm text-white ${["live_coding", "debug"].includes(study.card.kind) ? "font-mono" : ""}`} rows={6}
                value={answer} onChange={(e) => setAnswer(e.target.value)} placeholder="Ваш ответ или код" aria-label="Ответ на карточку" />
                <button className="btn-primary" disabled={!!busy || !answer.trim()} onClick={submitAnswer}>Проверить ответ</button></>
                : <div className="space-y-2 text-sm"><p>Оценка: {review.score}/100. {review.feedback}</p>
                  <details><summary className="cursor-pointer text-violet-300">Эталон и критерии</summary><p className={`mt-2 whitespace-pre-wrap ${["live_coding", "debug"].includes(study.card.kind) ? "font-mono" : ""}`}>{review.reference}</p></details>
                  <button className="btn-primary" onClick={() => loadStudy(task.topic)}>Следующая карточка</button></div>}</>
              : <p className="text-sm text-emerald-300">На сегодня карточек к повторению нет.</p>}
          </div>}</>}
      </article>;
    })}
  </section>;
}
