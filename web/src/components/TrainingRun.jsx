import { lazy, Suspense, useEffect, useRef, useState } from "react";
import { ArrowLeft, Bot, Play, Send, Square, Volume2, VolumeX } from "lucide-react";
import { api } from "../lib/api";
import { RichText } from "../lib/richtext";
import { Spinner, useToast } from "./ui";
import VoiceButton from "./VoiceButton";

const CodeEditor = lazy(() => import("./CodeEditor"));

export default function TrainingRun({ session, onChange, onBack, onStartPlan, config }) {
  const [answer, setAnswer] = useState("");
  const [rawTranscript, setRawTranscript] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [run, setRun] = useState(null);
  const [planDays, setPlanDays] = useState(14);
  const [planMinutes, setPlanMinutes] = useState(60);
  const [planDate, setPlanDate] = useState("");
  const [speaking, setSpeaking] = useState(false);
  const [elapsedSeconds, setElapsedSeconds] = useState(0);
  const endRef = useRef(null);
  const toast = useToast();
  useEffect(() => { endRef.current?.scrollIntoView({ behavior: "smooth", block: "end" }); }, [session.index, session.current_question?.is_follow_up]);
  useEffect(() => () => { if ("speechSynthesis" in window) window.speechSynthesis.cancel(); }, [session.current_question?.index]);
  useEffect(() => {
    if (!session.current_question?.started_at) return;
    const started = new Date(session.current_question.started_at).getTime();
    const tick = () => setElapsedSeconds(Math.max(0, Math.floor((Date.now() - started) / 1000)));
    tick();
    const timer = window.setInterval(tick, 1000);
    return () => window.clearInterval(timer);
  }, [session.current_question?.started_at]);

  function speakQuestion() {
    if (!("speechSynthesis" in window) || !("SpeechSynthesisUtterance" in window)) return;
    if (speaking) { window.speechSynthesis.cancel(); setSpeaking(false); return; }
    const utterance = new window.SpeechSynthesisUtterance(session.current_question.question);
    utterance.lang = "ru-RU";
    utterance.onend = () => setSpeaking(false);
    utterance.onerror = () => setSpeaking(false);
    window.speechSynthesis.cancel();
    window.speechSynthesis.speak(utterance);
    setSpeaking(true);
  }
  useEffect(() => {
    if (!session.current_question?.needs_code) { setRun(null); return; }
    api(`/api/interview-training/sessions/${session.id}/code-runs/latest`)
      .then((result) => { setRun(result.run); if (result.run) setAnswer(result.run.code); })
      .catch((e) => setError(e.message));
  }, [session.id, session.index, session.current_question?.needs_code]);
  useEffect(() => {
    if (!run || !["queued", "running"].includes(run.status)) return;
    const timer = window.setTimeout(() => api(`/api/interview-training/code-runs/${run.id}`)
      .then((result) => setRun(result.run)).catch((e) => setError(e.message)), 1500);
    return () => window.clearTimeout(timer);
  }, [run]);

  async function runCode() {
    if (!answer.trim()) return;
    setError("");
    try {
      const result = await api(`/api/interview-training/sessions/${session.id}/code-runs`, {
        method: "POST", body: { code: answer },
      });
      setRun(result.run);
    } catch (e) { setError(e.message); }
  }

  async function cancelRun() {
    try { setRun((await api(`/api/interview-training/code-runs/${run.id}`, { method: "DELETE" })).run); }
    catch (e) { setError(e.message); }
  }

  async function send() {
    if (!answer.trim() || busy) return;
    setBusy(true);
    setError("");
    try {
      const result = await api(`/api/interview-training/sessions/${session.id}/answers`, {
        method: "POST", body: { answer: answer.trim(), raw_transcript: rawTranscript },
      });
      onChange(result.session);
      setAnswer("");
      setRawTranscript("");
      if (result.session.status === "completed") toast("Тренировка завершена", "success");
    } catch (e) { setError(e.message); }
    finally { setBusy(false); }
  }

  return <div className="mx-auto max-w-4xl space-y-5">
    <button className="btn-ghost flex items-center gap-2" onClick={onBack}><ArrowLeft className="h-4 w-4" /> К истории</button>
    <header className="rounded-2xl border border-white/10 bg-ink-900 p-5">
      <div className="flex items-center gap-3"><Bot className="h-6 w-6 text-violet-300" /><div>
        <h2 className="text-xl font-bold">{session.profession_title}</h2>
        <p className="text-sm text-zinc-400">{session.goal.grade} · {session.goal.position || "Тренировочное собеседование"}</p></div></div>
      <p className="mt-3 text-sm text-zinc-300">{session.salary_signal.note} Выборка: {session.salary_signal.sample_size} сопоставимых вакансий.</p>
      {session.scenario_plan && <details className="mt-3 rounded-xl border border-white/10 p-3 text-sm" open={session.index === 0 ? true : undefined}>
        <summary className="cursor-pointer font-medium">План собеседования · {session.scenario_plan.estimated_minutes} минут · {session.feedback_mode === "realistic" ? "оценка в конце" : "обратная связь после ответа"}</summary>
        <p className="mt-2 text-xs text-zinc-400">{session.scenario_plan.basis}</p>
        {session.scenario_plan.company_context && <div className="mt-2 rounded-lg bg-white/5 p-3 text-xs text-zinc-300">
          <b>Профиль компании «{session.scenario_plan.company_context.name}»</b> · этапы из сохранённого источника: {session.scenario_plan.company_context.stages.join(" → ")}.
          {session.scenario_plan.company_context.source_url?.startsWith("https://") && <a href={session.scenario_plan.company_context.source_url} target="_blank" rel="noopener noreferrer" className="ml-2 text-violet-300">Проверить источник</a>}
        </div>}
        <div className="mt-2 space-y-1">{session.scenario_plan.stages.map((stage) => <p key={stage.kind} className="text-zinc-300">
          {stage.kind}: {stage.question_count} вопрос(ов), ~{stage.minutes} минут · темы: {stage.competencies.join(", ")} · порог {stage.passing_score}/100</p>)}</div></details>}
      <div className="mt-4 h-1.5 overflow-hidden rounded-full bg-white/5"><div className="h-full bg-violet-400 transition-all" style={{ width: `${100 * session.index / session.total}%` }} /></div>
      <p className="mt-2 text-xs text-zinc-500">{session.status === "completed" ? "Завершено" : `Вопрос ${session.index + 1} из ${session.total}`}</p>
    </header>
    <div className="space-y-4">{session.answers.map((item, index) => <div key={index} className="space-y-2">
      <div className="rounded-2xl border border-white/10 bg-ink-900 p-4"><div className="mb-2 text-xs uppercase text-violet-300">{item.kind} · {item.topic}</div><RichText text={item.question} /></div>
      <div className="ml-auto max-w-[90%] rounded-2xl bg-violet-600/25 p-4 text-sm whitespace-pre-wrap">{item.answer}</div>
      {item.raw_transcript && item.raw_transcript !== item.answer && <p className="text-xs text-zinc-500">Исходная расшифровка: {item.raw_transcript}</p>}
      {item.score != null && <div className="rounded-xl border border-white/10 bg-ink-900 p-4 text-sm text-zinc-300"><b className="text-white">Оценка {item.score}/100.</b> {item.feedback}</div>}
    </div>)}</div>
    {session.status === "completed" ? <section className="space-y-4 rounded-2xl border border-white/10 bg-ink-900 p-5">
      <h3 className="text-xl font-semibold">Отчёт · {session.report.score}/100</h3>
      <p className="text-sm text-zinc-400">{session.report.note}</p>
      {session.report.score_weights && <p className="text-xs text-zinc-500">Веса ответов: HR ×{session.report.score_weights.hr_weight}, технические ×{session.report.score_weights.technical_weight}, практика ×{session.report.score_weights.practice_weight}.</p>}
      {session.report.training_outcome && <div className="rounded-xl border border-violet-400/20 bg-violet-400/5 p-3 text-sm">
        <b>{session.report.training_outcome}</b><p className="mt-1 text-zinc-300">{session.report.grade_alignment}</p>
        <p className="mt-1 text-xs text-zinc-400">Надёжность учебной оценки: {session.report.confidence} · {session.report.question_count} вопрос(ов).</p></div>}
      <div className="grid gap-3 sm:grid-cols-3">{Object.entries(session.report.section_scores).map(([kind, score]) => <div key={kind} className="rounded-xl bg-white/5 p-3">
        <div className="text-xs text-zinc-400">{kind}</div><div className="mt-1 text-lg font-semibold">{score}/100</div></div>)}</div>
      <h4 className="font-semibold">Компетенции</h4>
      {session.report.competency_matrix ? <div className="overflow-x-auto"><table className="w-full text-left text-sm"><thead className="text-zinc-400"><tr><th className="p-2">Тема</th><th className="p-2">Результат</th><th className="p-2">Порог</th><th className="p-2">Пробел</th><th className="p-2">Приоритет</th></tr></thead>
        <tbody>{session.report.competency_matrix.map((item) => <tr key={item.name} className="border-t border-white/5"><td className="p-2">{item.name}</td><td className="p-2">{item.observed_score}/100 · {item.sample_size} вопр.</td>
          <td className="p-2">{item.required_score}</td><td className="p-2">{item.gap}</td><td className="p-2">{item.priority}</td></tr>)}</tbody></table></div>
        : <div className="space-y-2">{session.report.competencies.map((item) => <div key={item.name} className="flex justify-between gap-3 border-b border-white/5 pb-2 text-sm"><span>{item.name}</span><span className="text-zinc-400">{item.score}/100 · {item.sample_size} вопрос(ов)</span></div>)}</div>}
      {session.report.gaps.length > 0 && <div><h4 className="font-semibold text-amber-300">Темы для подготовки</h4><p className="mt-1 text-sm text-zinc-300">{session.report.gaps.join(", ")}</p></div>}
      {session.report.critical_gaps?.length > 0 && <p className="text-sm text-rose-300">Критичные пробелы в этой попытке: {session.report.critical_gaps.join(", ")}.</p>}
      <div className="space-y-3 rounded-xl border border-violet-400/20 bg-violet-400/5 p-4"><h4 className="font-semibold">Начать подготовку по результатам</h4>
        <div className="flex flex-wrap gap-3"><label className="text-sm">Срок<select value={planDays} onChange={(e) => setPlanDays(Number(e.target.value))} className="ml-2 rounded-lg border border-white/10 bg-ink-950 px-2 py-1">
          {[7, 14, 30, 60].map((days) => <option key={days} value={days}>{days} дней</option>)}</select></label>
          <label className="text-sm">Минут в день<input type="number" min={15} max={240} value={planMinutes} onChange={(e) => setPlanMinutes(Number(e.target.value))} className="ml-2 w-20 rounded-lg border border-white/10 bg-ink-950 px-2 py-1" /></label>
          <label className="text-sm">Дата интервью<input type="date" value={planDate} onChange={(e) => setPlanDate(e.target.value)} className="ml-2 rounded-lg border border-white/10 bg-ink-950 px-2 py-1" /></label></div>
        <button className="btn-primary" onClick={() => onStartPlan({ session_id: session.id, days: planDays, minutes_per_day: planMinutes, target_date: planDate || null })}>Создать план</button></div>
      <details className="text-sm"><summary className="cursor-pointer text-violet-300">Разбор вопросов и ожидаемых ответов</summary>
        <div className="mt-3 space-y-3">{session.report.questions.map((item, index) => <div key={index} className="rounded-xl bg-white/5 p-3">
          <div className="font-semibold">{index + 1}. {item.question}</div><p className="mt-2 text-zinc-300">Ваш ответ: {item.answer}</p>
          {item.raw_transcript && item.raw_transcript !== item.answer && <p className="mt-2 text-zinc-500">Исходная расшифровка речи: {item.raw_transcript}</p>}
          <p className="mt-2 text-zinc-400">Ожидаемые элементы: {item.reference}</p>
          {item.source_url?.startsWith("https://") && <a href={item.source_url} target="_blank" rel="noopener noreferrer" className="mt-2 inline-block text-violet-300">Источник вопроса</a>}
          {item.run && <pre className="mt-2 overflow-x-auto rounded-lg bg-black/30 p-2 text-xs">Запуск: {item.run.status}{item.run.exit_code != null ? ` · код ${item.run.exit_code}` : ""}{item.has_checks ? ` · тесты ${item.run.passed ? "пройдены" : "не пройдены"}` : ""}{"\n"}{item.run.output || "Вывод пуст"}</pre>}</div>)}</div></details>
    </section> : <section className="space-y-3 rounded-2xl border border-violet-500/20 bg-ink-900 p-5">
      <div className="flex flex-wrap justify-between gap-2 text-xs uppercase text-violet-300"><span>{session.current_question.is_follow_up ? "Уточнение" : session.current_question.kind} · {session.current_question.topic}</span>
        <span aria-live="off">Прошло {Math.floor(elapsedSeconds / 60)}:{String(elapsedSeconds % 60).padStart(2, "0")}</span></div>
      <RichText text={session.current_question.question} codeLanguage={session.current_question.language} />
      {session.current_question.interim_feedback && <p className="rounded-xl bg-violet-400/5 p-3 text-sm text-zinc-300">{session.current_question.interim_feedback}</p>}
      {session.feedback_mode !== "realistic" && session.current_question.source_url?.startsWith("https://") && <a href={session.current_question.source_url} target="_blank" rel="noopener noreferrer" className="text-xs text-violet-300">Источник вопроса</a>}
      {session.current_question.needs_code ? <Suspense fallback={<Spinner className="h-6 w-6" />}>
        <CodeEditor key={session.current_question.index} value={answer} onChange={setAnswer}
          language={session.current_question.language || "python"} theme={config?.code_editor_theme || "dark"}
          onSubmit={send} height={260} /></Suspense> : <textarea rows={5} value={answer} disabled={busy}
            onChange={(e) => setAnswer(e.target.value)} placeholder="Ответьте своими словами…"
            className="w-full resize-y rounded-xl border border-white/10 bg-ink-950 p-3 text-sm text-white outline-none focus:border-violet-400" />}
      {rawTranscript && <p className="text-xs text-zinc-500">Расшифровка сохранится отдельно от исправленного ответа: {rawTranscript}</p>}
      {error && <p role="alert" className="text-sm text-rose-300">{error}</p>}
      {run && <div className="rounded-xl border border-white/10 bg-black/20 p-3 text-xs text-zinc-300">
        <div>Запуск: {run.status}{run.result?.exit_code != null ? ` · код завершения ${run.result.exit_code}` : ""}{session.current_question.has_checks && run.result?.passed != null ? ` · тесты ${run.result.passed ? "пройдены" : "не пройдены"}` : ""}{run.result?.details_hidden ? " · результаты откроются в конце" : ""}{run.code !== answer ? " · код изменён после запуска" : ""}</div>
        <pre className="mt-2 max-h-40 overflow-auto whitespace-pre-wrap">{run.result?.output || "Вывод пока пуст"}</pre></div>}
      <div className="flex justify-end gap-2">{"speechSynthesis" in window && <button className="btn-ghost flex items-center gap-2" onClick={speakQuestion}>
        {speaking ? <VolumeX className="h-4 w-4" /> : <Volume2 className="h-4 w-4" />} {speaking ? "Остановить" : "Озвучить"}</button>}{!session.current_question.needs_code && config?.asr_enabled &&
        <VoiceButton disabled={busy} context={session.current_question.question} onText={(text) => {
          setRawTranscript((value) => value ? `${value} ${text}` : text);
          setAnswer((value) => value ? `${value} ${text}` : text);
        }} onStatus={(message, kind) => toast(message, kind)} />}
        {session.current_question.needs_code && (run && ["queued", "running"].includes(run.status) ?
          <button className="btn-ghost flex items-center gap-2" onClick={cancelRun}><Square className="h-4 w-4" /> Остановить</button> :
          <button className="btn-ghost flex items-center gap-2" disabled={!answer.trim() || busy} onClick={runCode}><Play className="h-4 w-4" /> Запустить код</button>)}
        <button className="btn-primary flex items-center gap-2" disabled={busy || !answer.trim()} onClick={send}>
          {busy ? <Spinner /> : <Send className="h-4 w-4" />} Ответить</button></div>
    </section>}
    <div ref={endRef} />
  </div>;
}
