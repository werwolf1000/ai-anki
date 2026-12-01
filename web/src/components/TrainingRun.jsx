import { lazy, Suspense, useEffect, useRef, useState } from "react";
import { ArrowLeft, Bot, Send } from "lucide-react";
import { api } from "../lib/api";
import { RichText } from "../lib/richtext";
import { Spinner, useToast } from "./ui";
import VoiceButton from "./VoiceButton";

const CodeEditor = lazy(() => import("./CodeEditor"));

export default function TrainingRun({ session, onChange, onBack, config }) {
  const [answer, setAnswer] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const endRef = useRef(null);
  const toast = useToast();
  useEffect(() => { endRef.current?.scrollIntoView({ behavior: "smooth", block: "end" }); }, [session.index]);

  async function send() {
    if (!answer.trim() || busy) return;
    setBusy(true);
    setError("");
    try {
      const result = await api(`/api/interview-training/sessions/${session.id}/answers`, {
        method: "POST", body: { answer: answer.trim() },
      });
      onChange(result.session);
      setAnswer("");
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
      <div className="mt-4 h-1.5 overflow-hidden rounded-full bg-white/5"><div className="h-full bg-violet-400 transition-all" style={{ width: `${100 * session.index / session.total}%` }} /></div>
      <p className="mt-2 text-xs text-zinc-500">{session.status === "completed" ? "Завершено" : `Вопрос ${session.index + 1} из ${session.total}`}</p>
    </header>
    <div className="space-y-4">{session.answers.map((item, index) => <div key={index} className="space-y-2">
      <div className="rounded-2xl border border-white/10 bg-ink-900 p-4"><div className="mb-2 text-xs uppercase text-violet-300">{item.kind} · {item.topic}</div><RichText text={item.question} /></div>
      <div className="ml-auto max-w-[90%] rounded-2xl bg-violet-600/25 p-4 text-sm whitespace-pre-wrap">{item.answer}</div>
      <div className="rounded-xl border border-white/10 bg-ink-900 p-4 text-sm text-zinc-300"><b className="text-white">Оценка {item.score}/100.</b> {item.feedback}</div>
    </div>)}</div>
    {session.status === "completed" ? <section className="space-y-4 rounded-2xl border border-white/10 bg-ink-900 p-5">
      <h3 className="text-xl font-semibold">Отчёт · {session.report.score}/100</h3>
      <p className="text-sm text-zinc-400">{session.report.note}</p>
      <div className="grid gap-3 sm:grid-cols-3">{Object.entries(session.report.section_scores).map(([kind, score]) => <div key={kind} className="rounded-xl bg-white/5 p-3">
        <div className="text-xs text-zinc-400">{kind}</div><div className="mt-1 text-lg font-semibold">{score}/100</div></div>)}</div>
      <h4 className="font-semibold">Компетенции</h4>
      <div className="space-y-2">{session.report.competencies.map((item) => <div key={item.name} className="flex justify-between gap-3 border-b border-white/5 pb-2 text-sm">
        <span>{item.name}</span><span className="text-zinc-400">{item.score}/100 · {item.sample_size} вопрос(ов)</span></div>)}</div>
      {session.report.gaps.length > 0 && <div><h4 className="font-semibold text-amber-300">Темы для подготовки</h4><p className="mt-1 text-sm text-zinc-300">{session.report.gaps.join(", ")}</p></div>}
      <details className="text-sm"><summary className="cursor-pointer text-violet-300">Разбор вопросов и ожидаемых ответов</summary>
        <div className="mt-3 space-y-3">{session.report.questions.map((item, index) => <div key={index} className="rounded-xl bg-white/5 p-3">
          <div className="font-semibold">{index + 1}. {item.question}</div><p className="mt-2 text-zinc-300">Ваш ответ: {item.answer}</p>
          <p className="mt-2 text-zinc-400">Ожидаемые элементы: {item.reference}</p></div>)}</div></details>
    </section> : <section className="space-y-3 rounded-2xl border border-violet-500/20 bg-ink-900 p-5">
      <div className="text-xs uppercase text-violet-300">{session.current_question.kind} · {session.current_question.topic}</div>
      <RichText text={session.current_question.question} codeLanguage={session.current_question.language} />
      {session.current_question.needs_code ? <Suspense fallback={<Spinner className="h-6 w-6" />}>
        <CodeEditor key={session.current_question.index} value={answer} onChange={setAnswer}
          language={session.current_question.language || "python"} theme={config?.code_editor_theme || "dark"}
          onSubmit={send} height={260} /></Suspense> : <textarea rows={5} value={answer} disabled={busy}
            onChange={(e) => setAnswer(e.target.value)} placeholder="Ответьте своими словами…"
            className="w-full resize-y rounded-xl border border-white/10 bg-ink-950 p-3 text-sm text-white outline-none focus:border-violet-400" />}
      {error && <p role="alert" className="text-sm text-rose-300">{error}</p>}
      <div className="flex justify-end gap-2">{!session.current_question.needs_code && config?.asr_enabled &&
        <VoiceButton disabled={busy} context={session.current_question.question} onText={(text) => setAnswer((value) => value ? `${value} ${text}` : text)} onStatus={(message, kind) => toast(message, kind)} />}
        <button className="btn-primary flex items-center gap-2" disabled={busy || !answer.trim()} onClick={send}>
          {busy ? <Spinner /> : <Send className="h-4 w-4" />} Ответить</button></div>
    </section>}
    <div ref={endRef} />
  </div>;
}
