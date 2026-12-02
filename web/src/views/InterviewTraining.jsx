import { useCallback, useEffect, useState } from "react";
import { BookOpenText, BriefcaseBusiness, ExternalLink, Pencil, Plus, RefreshCw, Trash2 } from "lucide-react";
import { api, serverUrl } from "../lib/api";
import { isDesktop } from "../lib/desktop";
import { Spinner, useToast } from "../components/ui";
import CareerGoals from "../components/CareerGoals";
import TrainingRun from "../components/TrainingRun";
import InterviewCompanies from "../components/InterviewCompanies";
import InterviewQuestions from "../components/InterviewQuestions";
import PreparationPlans from "../components/PreparationPlans";
import InterviewStatistics from "../components/InterviewStatistics";

const list = (value) => value.split(/[,\n]/).map((part) => part.trim()).filter(Boolean);
const joined = (value) => (value || []).join(", ");

function professionForm(profession) {
  return {
    title: profession?.title || "", alternate_titles: joined(profession?.alternate_titles),
    search_queries: joined(profession?.search_queries), excluded_words: joined(profession?.excluded_words),
    specializations: joined(profession?.specializations), region: profession?.region || "",
    grades: joined(profession?.grades), book_id: profession?.book_id || "",
    decks: joined(profession?.decks), sources: joined(profession?.sources || ["hh"]),
  };
}

export default function InterviewTraining({ navigate, user, config }) {
  const [professions, setProfessions] = useState(null);
  const [tab, setTab] = useState("overview");
  const [editing, setEditing] = useState(null);
  const [form, setForm] = useState(professionForm(null));
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [market, setMarket] = useState(null);
  const [marketError, setMarketError] = useState("");
  const [marketBusy, setMarketBusy] = useState(false);
  const [analyzingVacancyId, setAnalyzingVacancyId] = useState(null);
  const [marketProfession, setMarketProfession] = useState("");
  const [settings, setSettings] = useState(null);
  const [hhAuth, setHHAuth] = useState(null);
  const [hhConfig, setHHConfig] = useState(null);
  const [hhSecret, setHHSecret] = useState("");
  const [hhConnecting, setHHConnecting] = useState(false);
  const [hhAuthUrl, setHHAuthUrl] = useState("");
  const [aiSettings, setAiSettings] = useState(null);
  const [scoringSettings, setScoringSettings] = useState(null);
  const [settingsBusy, setSettingsBusy] = useState(false);
  const [goals, setGoals] = useState(null);
  const [sessions, setSessions] = useState(null);
  const [run, setRun] = useState(null);
  const [selectedGoal, setSelectedGoal] = useState("");
  const [includePractice, setIncludePractice] = useState(false);
  const [trainingFormat, setTrainingFormat] = useState("full");
  const [feedbackMode, setFeedbackMode] = useState("training");
  const [selectedSections, setSelectedSections] = useState([]);
  const [starting, setStarting] = useState(false);
  const [planToOpen, setPlanToOpen] = useState(null);
  const toast = useToast();

  const load = useCallback(async () => {
    try { setProfessions((await api("/api/interview-training/professions")).professions); setError(""); }
    catch (e) { setError(e.message); }
  }, []);
  useEffect(() => { load(); }, [load]);
  const activeMarketProfession = marketProfession || professions?.[0]?.id || "";
  const hhCallbackUrl = new URL(serverUrl("/api/interview-training/hh-auth/callback"), window.location.href).href;
  useEffect(() => {
    if (tab !== "market" || !activeMarketProfession) return;
    setMarket(null);
    api(`/api/interview-training/market/${activeMarketProfession}`)
      .then((data) => { setMarket(data); setMarketError(""); })
      .catch((e) => setMarketError(e.message));
  }, [tab, activeMarketProfession]);
  useEffect(() => {
    if (tab !== "market") return;
    api("/api/interview-training/hh-auth/status").then(setHHAuth).catch((e) => setMarketError(e.message));
  }, [tab]);
  useEffect(() => {
    if (tab !== "market" || !hhConnecting) return;
    const timer = window.setInterval(() => {
      api("/api/interview-training/hh-auth/status").then((status) => {
        setHHAuth(status);
        if (status.connected) { setHHConnecting(false); setHHAuthUrl(""); toast("HeadHunter подключён", "success"); }
      }).catch(() => {});
    }, 3000);
    return () => window.clearInterval(timer);
  }, [tab, hhConnecting, toast]);
  useEffect(() => {
    if (tab !== "market" || market?.refresh?.status !== "running" || !activeMarketProfession) return;
    const timer = window.setTimeout(() => {
      api(`/api/interview-training/market/${activeMarketProfession}`)
        .then((data) => setMarket(data)).catch((e) => setMarketError(e.message));
    }, 3000);
    return () => window.clearTimeout(timer);
  }, [tab, activeMarketProfession, market]);
  useEffect(() => {
    if (tab !== "settings" || !user?.is_admin) return;
    Promise.all([api("/api/interview-training/settings"), api("/api/interview-training/ai-settings"),
      api("/api/interview-training/scoring-settings"), api("/api/interview-training/hh-auth/config")])
      .then(([marketData, aiData, scoringData, authData]) => {
        setSettings(marketData); setAiSettings(aiData); setScoringSettings(scoringData); setHHConfig(authData.config);
      }).catch((e) => setError(e.message));
  }, [tab, user?.is_admin]);
  useEffect(() => {
    if (tab === "new") api("/api/interview-training/goals").then((result) => setGoals(result.goals)).catch((e) => setError(e.message));
    if (tab === "history") api("/api/interview-training/sessions").then((result) => setSessions(result.sessions)).catch((e) => setError(e.message));
  }, [tab]);

  async function startTraining(goalId, focusTopic = "", fromPlan = false) {
    setStarting(true);
    setError("");
    try {
      const result = await api("/api/interview-training/sessions", { method: "POST", body: {
        goal_id: goalId, include_practice: focusTopic || fromPlan ? false : includePractice,
        format: focusTopic ? "weak_topics" : fromPlan ? "full" : trainingFormat,
        focus_topic: focusTopic, feedback_mode: feedbackMode,
        sections: focusTopic ? ["technical"] : fromPlan ? [] : selectedSections,
      } });
      setRun(result.session);
      setTab("run");
    } catch (e) { setError(e.message); }
    finally { setStarting(false); }
  }

  async function openTraining(id) {
    try { setRun((await api(`/api/interview-training/sessions/${id}`)).session); setTab("run"); }
    catch (e) { setError(e.message); }
  }

  async function deleteTraining(id) {
    if (!window.confirm("Удалить эту тренировку и её ответы?")) return;
    try {
      await api(`/api/interview-training/sessions/${id}`, { method: "DELETE" });
      setSessions((items) => items.filter((item) => item.id !== id));
      toast("Тренировка удалена", "success");
    } catch (e) { setError(e.message); }
  }

  async function createPlan(body) {
    setError("");
    try { const result = await api("/api/interview-training/plans", { method: "POST", body });
      setPlanToOpen(result.plan); setTab("plan"); toast("План подготовки создан", "success"); }
    catch (e) { setError(e.message); }
  }

  async function saveSettings(event) {
    event.preventDefault();
    setSettingsBusy(true);
    try {
      if (hhConfig.client_id || hhConfig.redirect_uri || hhConfig.user_agent || hhSecret) {
        const authResult = await api("/api/interview-training/hh-auth/config", { method: "PUT", body: { ...hhConfig, client_secret: hhSecret } });
        setHHConfig(authResult.config);
        setHHSecret("");
      }
      const result = await api("/api/interview-training/settings", { method: "PUT", body: settings.settings });
      setSettings((current) => ({ ...current, settings: result.settings }));
      const aiResult = await api("/api/interview-training/ai-settings", { method: "PUT", body: aiSettings.settings });
      setAiSettings((current) => ({ ...current, settings: aiResult.settings }));
      const scoringResult = await api("/api/interview-training/scoring-settings", { method: "PUT", body: scoringSettings.settings });
      setScoringSettings(scoringResult);
      toast("Настройки модуля сохранены", "success");
    } catch (e) { setError(e.message); }
    finally { setSettingsBusy(false); }
  }

  async function connectHH() {
    const popup = isDesktop ? null : window.open("about:blank", "_blank");
    if (popup) popup.opener = null;
    setMarketError("");
    try {
      const { url } = await api("/api/interview-training/hh-auth/start", { method: "POST" });
      setHHAuthUrl(url); setHHConnecting(true);
      if (popup) popup.location.href = url;
      else window.open(url, "_blank");
    } catch (e) { popup?.close(); setMarketError(e.message); }
  }

  async function disconnectHH() {
    if (!window.confirm("Отключить аккаунт HeadHunter от AI Anki?")) return;
    try {
      setHHAuth(await api("/api/interview-training/hh-auth/connection", { method: "DELETE" }));
      setHHConnecting(false); setHHAuthUrl("");
      toast("HeadHunter отключён", "success");
    } catch (e) { setMarketError(e.message); }
  }

  async function refreshMarket() {
    setMarketBusy(true);
    setMarketError("");
    try {
      setMarket(await api(`/api/interview-training/market/${activeMarketProfession}/refresh`, { method: "POST" }));
      toast("Обновление вакансий запущено", "success");
    } catch (e) { setMarketError(e.message); }
    finally { setMarketBusy(false); }
  }

  async function cancelMarketRefresh() {
    if (!market?.refresh?.id) return;
    try { await api(`/api/interview-training/market/${activeMarketProfession}/refresh/${market.refresh.id}`, { method: "DELETE" });
      setMarket(await api(`/api/interview-training/market/${activeMarketProfession}`)); }
    catch (e) { setMarketError(e.message); }
  }

  async function analyzeVacancy(vacancy) {
    setAnalyzingVacancyId(vacancy.external_id); setMarketError("");
    try { await api(`/api/interview-training/market/${activeMarketProfession}/vacancies/${encodeURIComponent(vacancy.external_id)}/analyze`, { method: "POST" });
      setMarket(await api(`/api/interview-training/market/${activeMarketProfession}`)); }
    catch (e) { setMarketError(e.message); }
    finally { setAnalyzingVacancyId(null); }
  }

  function openForm(profession = null) {
    setEditing(profession || { id: null, custom: true });
    setForm(professionForm(profession));
    setError("");
  }

  async function save(event) {
    event.preventDefault();
    setBusy(true);
    setError("");
    const body = {
      title: form.title.trim(), alternate_titles: list(form.alternate_titles),
      search_queries: list(form.search_queries), excluded_words: list(form.excluded_words),
      specializations: list(form.specializations), region: form.region.trim(),
      grades: list(form.grades), book_id: form.book_id.trim(), decks: list(form.decks),
      sources: list(form.sources),
    };
    try {
      if (editing.id) await api(`/api/interview-training/professions/${editing.id}`, { method: "PUT", body });
      else await api("/api/interview-training/professions", { method: "POST", body });
      setEditing(null);
      await load();
      toast("Профессия сохранена", "success");
    } catch (e) { setError(e.message); }
    finally { setBusy(false); }
  }

  async function remove(profession) {
    if (!window.confirm(`Удалить профессию «${profession.title}»?`)) return;
    try {
      await api(`/api/interview-training/professions/${profession.id}`, { method: "DELETE" });
      await load();
      toast("Профессия удалена", "success");
    } catch (e) { setError(e.message); }
  }

  return <div className="space-y-6">
    <header><h1 className="text-3xl font-extrabold tracking-tight">Собеседования</h1>
      <p className="mt-2 max-w-3xl text-sm text-zinc-400">Подготовка к трудоустройству по профессиям и требованиям работодателей.</p></header>
    <nav className="flex flex-wrap gap-2 border-b border-white/10 pb-3" aria-label="Разделы собеседований">
      {[{ id: "overview", label: "Обзор" }, { id: "market", label: "Рынок труда" }, { id: "professions", label: "Профессии" }, { id: "companies", label: "Компании" }, { id: "questions", label: "База вопросов" }, { id: "goals", label: "Карьерные цели" }, { id: "new", label: "Новое собеседование" }, { id: "history", label: "История" }, { id: "plan", label: "План подготовки" }, { id: "statistics", label: "Статистика" }, ...(user?.is_admin ? [{ id: "settings", label: "Настройки модуля" }] : [])].map((item) =>
        <button key={item.id} className={tab === item.id ? "btn-primary" : "btn-ghost"} aria-current={tab === item.id ? "page" : undefined}
          onClick={() => { setTab(item.id); setEditing(null); setError(""); }}>{item.label}</button>)}
    </nav>
    {error && <p role="alert" className="rounded-xl border border-rose-500/20 bg-rose-500/10 p-3 text-sm text-rose-200">{error}</p>}
    {!professions ? <Spinner className="h-6 w-6" /> : tab === "overview" ? <div className="grid gap-4 md:grid-cols-2">
      <section className="rounded-2xl border border-white/10 bg-ink-900 p-6"><BriefcaseBusiness className="h-6 w-6 text-violet-300" />
        <h2 className="mt-4 text-xl font-semibold">Профессии</h2>
        <p className="mt-2 text-sm text-zinc-400">{professions.filter((p) => !p.custom).length} профессий из учебных треков · {professions.filter((p) => p.custom).length} личных</p>
        <button className="btn-primary mt-5" onClick={() => setTab("professions")}>Настроить профессии</button></section>
      <section className="rounded-2xl border border-white/10 bg-ink-900 p-6"><BookOpenText className="h-6 w-6 text-violet-300" />
        <h2 className="mt-4 text-xl font-semibold">Связь с обучением</h2>
        <p className="mt-2 text-sm text-zinc-400">Встроенные профессии связаны с учебниками и колодами AI Anki.</p>
        <button className="btn-ghost mt-5" onClick={() => navigate({ view: "tracks" })}>Открыть учебные треки</button></section>
    </div> : tab === "run" && run ? <TrainingRun session={run} onChange={setRun} onBack={() => setTab("history")} onStartPlan={createPlan} config={config} />
    : tab === "goals" ? <CareerGoals professions={professions} onStart={(goal) => startTraining(goal.id)} />
    : tab === "companies" ? <InterviewCompanies user={user} />
    : tab === "questions" ? <InterviewQuestions professions={professions} user={user} />
    : tab === "plan" ? <PreparationPlans initialPlan={planToOpen} navigate={navigate} onRetake={startTraining} />
    : tab === "statistics" ? <InterviewStatistics onOpen={openTraining} />
    : tab === "new" ? !goals ? <Spinner className="h-6 w-6" /> : <section className="max-w-2xl space-y-5 rounded-2xl border border-white/10 bg-ink-900 p-5">
      <h2 className="text-xl font-semibold">Новое собеседование</h2>
      {goals.length ? <><label className="block text-sm text-zinc-300">Карьерная цель<select value={selectedGoal || goals[0].id} onChange={(e) => setSelectedGoal(e.target.value)}
        className="mt-1 block w-full rounded-lg border border-white/10 bg-ink-950 px-3 py-2 text-white">
        {goals.map((goal) => <option key={goal.id} value={goal.id}>{goal.position || professions.find((p) => p.id === goal.profession_id)?.title} · {goal.grade}</option>)}</select></label>
        <label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={includePractice} onChange={(e) => setIncludePractice(e.target.checked)} />Добавить задачу с кодом, если она есть в треке</label>
        <div className="grid gap-3 sm:grid-cols-2"><label className="text-sm text-zinc-300">Длина собеседования<select value={trainingFormat} onChange={(e) => setTrainingFormat(e.target.value)} className="mt-1 block w-full rounded-lg border border-white/10 bg-ink-950 px-3 py-2 text-white">
          <option value="full">Полное</option><option value="express">Экспресс, до 3 вопросов</option>
          <option value="weak_topics">Повторить слабые темы из отчёта</option></select></label>
          <label className="text-sm text-zinc-300">Обратная связь<select value={feedbackMode} onChange={(e) => setFeedbackMode(e.target.value)} className="mt-1 block w-full rounded-lg border border-white/10 bg-ink-950 px-3 py-2 text-white">
            <option value="training">После каждого ответа</option><option value="realistic">После завершения</option></select></label></div>
        <fieldset className="space-y-2"><legend className="text-sm text-zinc-300">Выбранные секции (пусто — все)</legend><div className="flex flex-wrap gap-x-4 gap-y-2">{[["hr", "HR"], ["technical", "Техническая"], ["practice", "Код"], ["algorithm", "Алгоритмы"], ["debug", "Отладка"], ["review", "Code Review"], ["design", "System Design"]].map(([kind, label]) =>
          <label key={kind} className="flex items-center gap-1 text-sm"><input type="checkbox" checked={selectedSections.includes(kind)} onChange={(e) => setSelectedSections((current) => e.target.checked ? [...current, kind] : current.filter((item) => item !== kind))} />{label}</label>)}</div></fieldset>
        <p className="text-sm text-zinc-400">Сценарий использует требования уже загруженных вакансий и вопросы учебного трека. При отсутствии вакансий тренировка всё равно доступна.</p>
        <button className="btn-primary" disabled={starting} onClick={() => startTraining(selectedGoal || goals[0].id)}>{starting ? "Готовим вопросы…" : "Начать тренировку"}</button></>
        : <><p className="text-sm text-zinc-400">Сначала создайте карьерную цель.</p><button className="btn-primary" onClick={() => setTab("goals")}>Добавить цель</button></>}</section>
    : tab === "history" ? !sessions ? <Spinner className="h-6 w-6" /> : <section className="space-y-4"><h2 className="text-xl font-semibold">История тренировок</h2>
      {sessions.length ? sessions.map((item) => <article key={item.id} className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-white/10 bg-ink-900 p-4">
        <div><h3 className="font-semibold">{item.profession_title} · {item.goal.grade}</h3>
          <p className="mt-1 text-sm text-zinc-400">{new Date(item.started_at).toLocaleString("ru-RU")} · {item.status === "completed" ? `Завершено · ${item.report.score}/100` : `Вопрос ${item.index + 1} из ${item.total}`}</p></div>
        <div className="flex gap-2"><button className="btn-primary" onClick={() => openTraining(item.id)}>{item.status === "completed" ? "Отчёт" : "Продолжить"}</button>
          <button className="btn-ghost" onClick={() => deleteTraining(item.id)}>Удалить</button></div></article>)
        : <p className="rounded-xl border border-white/10 bg-ink-900 p-5 text-sm text-zinc-400">Тренировок пока нет.</p>}</section>
    : tab === "settings" ? !settings || !aiSettings || !scoringSettings || !hhConfig ? <Spinner className="h-6 w-6" /> : <form onSubmit={saveSettings} className="max-w-2xl space-y-4 rounded-2xl border border-white/10 bg-ink-900 p-5">
      <h2 className="text-lg font-semibold">HeadHunter</h2>
      <p className="text-sm text-zinc-400">Данные загружаются через официальный API. Автоматическое обновление запускается при открытии рынка труда, если данные устарели.</p>
      <p className="text-sm text-zinc-400">Зарегистрируйте приложение на dev.hh.ru и укажите в его настройках Redirect URI: <code className="break-all text-violet-300">{hhCallbackUrl}</code>. Каждый пользователь затем подключает свой аккаунт во вкладке «Рынок труда».</p>
      <div className="grid gap-3 sm:grid-cols-2">
        {[["client_id", "Client ID"], ["redirect_uri", "Redirect URI"], ["user_agent", "User-Agent с контактной почтой"]].map(([key, label]) =>
          <label key={key} className="text-sm text-zinc-300">{label}<input className="mt-1 block w-full rounded-lg border border-white/10 bg-ink-950 px-3 py-2 text-white"
            value={hhConfig[key]} onChange={(e) => setHHConfig((current) => ({ ...current, [key]: e.target.value }))} /></label>)}
        <label className="text-sm text-zinc-300">Client Secret<input type="password" autoComplete="off" className="mt-1 block w-full rounded-lg border border-white/10 bg-ink-950 px-3 py-2 text-white"
          value={hhSecret} placeholder={hhConfig.secret_configured ? "Сохранён; оставьте пустым без изменений" : "Укажите Client Secret"}
          onChange={(e) => setHHSecret(e.target.value)} /></label>
      </div>
      <p className="text-xs text-zinc-400">Секрет и токены HH хранятся на сервере и не возвращаются в интерфейс. При смене данных приложения пользователям потребуется подключить HH заново.</p>
      <label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={settings.settings.enabled} onChange={(e) => setSettings((current) => ({ ...current, settings: { ...current.settings, enabled: e.target.checked } }))} />Автоматическое обновление</label>
      {[{ key: "refresh_hours", label: "Интервал обновления, часов", min: 1, max: 168 }, { key: "max_vacancies", label: "Максимум вакансий за обновление", min: 1, max: 100 }].map((item) =>
        <label key={item.key} className="block text-sm text-zinc-300">{item.label}<input type="number" min={item.min} max={item.max} value={settings.settings[item.key]}
          onChange={(e) => setSettings((current) => ({ ...current, settings: { ...current.settings, [item.key]: Number(e.target.value) } }))}
          className="mt-1 block w-44 rounded-lg border border-white/10 bg-ink-950 px-3 py-2 text-white" /></label>)}
      <h2 className="border-t border-white/10 pt-4 text-lg font-semibold">Модели ИИ</h2>
      <p className="text-sm text-zinc-400">Провайдеры подключаются в общих настройках «Модели ИИ». Пустой выбор использует модель пользователя или основную модель сервера.</p>
      {[["scenario_provider", "Генерация вопросов и анализ резюме"], ["evaluation_provider", "Оценка ответов"], ["market_provider", "Анализ описаний вакансий"]].map(([key, label]) =>
        <label key={key} className="block text-sm text-zinc-300">{label}<select value={aiSettings.settings[key]} onChange={(e) => setAiSettings((current) => ({ ...current, settings: { ...current.settings, [key]: e.target.value } }))}
          className="mt-1 block w-full rounded-lg border border-white/10 bg-ink-950 px-3 py-2 text-white"><option value="">Основная модель</option>
          {aiSettings.providers.map((provider) => <option key={provider.id} value={provider.id}>{provider.name} · {provider.model}</option>)}</select></label>)}
      <h2 className="border-t border-white/10 pt-4 text-lg font-semibold">Веса оценивания</h2>
      <p className="text-sm text-zinc-400">Относительный вес каждого ответа в итоговом балле. Значение 1 сохраняет равный вес. Новые значения действуют только для будущих сессий.</p>
      {[["hr_weight", "HR"], ["technical_weight", "Технические вопросы"], ["practice_weight", "Практические задания"]].map(([key, label]) =>
        <label key={key} className="block text-sm text-zinc-300">{label}<input type="number" min="1" max="5" value={scoringSettings.settings[key]}
          onChange={(e) => setScoringSettings((current) => ({ ...current, settings: { ...current.settings, [key]: Number(e.target.value) } }))}
          className="mt-1 block w-24 rounded-lg border border-white/10 bg-ink-950 px-3 py-2 text-white" /></label>)}
      <button className="btn-primary" disabled={settingsBusy}>{settingsBusy ? "Сохраняем…" : "Сохранить настройки"}</button>
    </form> : tab === "market" ? <div className="space-y-5">
      <section className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-white/10 bg-ink-900 p-4">
        <div><h2 className="font-semibold">Аккаунт HeadHunter</h2>
          <p className="mt-1 text-sm text-zinc-400">{hhAuth?.connected ? "Подключён. Вакансии загружаются с вашим токеном HH."
            : hhAuth?.legacy_token_configured ? "На сервере настроен общий токен HH. Можно подключить личный аккаунт."
              : hhAuth?.configured ? "Подключите HH, чтобы загружать вакансии без ограничений анонимного доступа."
                : "Администратор ещё не настроил приложение HeadHunter."}</p>
          {hhConnecting && <p className="mt-1 text-sm text-violet-300">Ожидаем вход в HH в открывшейся вкладке. {hhAuthUrl && <a href={hhAuthUrl} target="_blank" rel="noopener noreferrer" className="underline">Открыть страницу входа</a>}</p>}</div>
        {hhAuth?.connected ? <button className="btn-ghost" onClick={disconnectHH}>Отключить HH</button>
          : hhAuth?.configured ? hhConnecting
            ? <button className="btn-ghost" onClick={() => { setHHConnecting(false); setHHAuthUrl(""); }}>Закрыть ожидание</button>
            : <button className="btn-primary" onClick={connectHH}>Войти через HH</button> : null}
      </section>
      <div className="flex flex-wrap items-end justify-between gap-3"><label className="text-sm text-zinc-300">Профессия
        <select value={activeMarketProfession} onChange={(e) => setMarketProfession(e.target.value)}
          className="mt-1 block min-w-64 rounded-lg border border-white/10 bg-ink-900 px-3 py-2 text-white">
          {professions.map((profession) => <option key={profession.id} value={profession.id}>{profession.title}</option>)}
        </select></label>
        <button className="btn-primary flex items-center gap-2" disabled={!activeMarketProfession || marketBusy || market?.refresh?.status === "running" || (hhAuth?.configured && !hhAuth.connected && !hhAuth.legacy_token_configured)} onClick={refreshMarket}>
          <RefreshCw className={`h-4 w-4 ${marketBusy || market?.refresh?.status === "running" ? "animate-spin" : ""}`} /> {marketBusy || market?.refresh?.status === "running" ? "Загружаем…" : "Обновить вакансии"}</button></div>
      {marketError && <p role="alert" className="rounded-xl border border-rose-500/20 bg-rose-500/10 p-3 text-sm text-rose-200">{marketError}</p>}
      {!market ? <Spinner className="h-6 w-6" /> : <>
        <div className="grid gap-3 sm:grid-cols-3">{[
          ["Вакансий в выборке", market.summary.vacancy_count],
          ["С полной зарплатной вилкой", market.summary.salary_count],
          ["Обновлено", market.refresh?.finished_at ? new Date(market.refresh.finished_at).toLocaleDateString("ru-RU") : "Не обновлялось"],
        ].map(([label, value]) => <div key={label} className="rounded-xl border border-white/10 bg-ink-900 p-4">
          <div className="text-xs text-zinc-400">{label}</div><div className="mt-2 text-xl font-semibold">{value}</div></div>)}</div>
        {market.refresh?.status === "failed" && <p className="rounded-xl bg-amber-400/10 p-3 text-sm text-amber-200">Последнее обновление не удалось: {market.refresh.error}</p>}
        {market.refresh?.status === "cancelled" && <p className="rounded-xl bg-white/5 p-3 text-sm text-zinc-300">Обновление отменено. Ранее загруженные вакансии сохранены.</p>}
        {market.refresh?.status === "running" && <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-violet-400/20 bg-violet-400/5 p-3 text-sm">
          <span>Обработано {market.refresh.processed_count || 0} из {market.refresh.target_count || "заданного лимита"} вакансий</span>
          <button className="btn-ghost" onClick={cancelMarketRefresh}>Остановить обновление</button></div>}
        {market.summary.insufficient_data && <p className="rounded-xl bg-amber-400/10 p-3 text-sm text-amber-200">Данных мало для уверенных выводов. Загрузите вакансии и проверяйте размер каждой выборки.</p>}
        <p className="text-xs text-zinc-500">Период публикаций: {market.summary.period_start?.slice(0, 10) || "нет данных"} — {market.summary.period_end?.slice(0, 10) || "нет данных"}. Грейд определён по названию и опыту, это оценка системы.</p>
        <section className="space-y-3 rounded-2xl border border-white/10 bg-ink-900 p-5"><h2 className="text-lg font-semibold">Зарплаты</h2>
          <p className="text-sm text-zinc-400">{market.summary.salary_method}</p>
          {market.summary.salary_groups.length ? <div className="overflow-x-auto"><table className="w-full text-left text-sm">
            <thead className="text-zinc-400"><tr><th className="p-2">Группа</th><th className="p-2">Выборка</th><th className="p-2">Медиана</th><th className="p-2">25–75%</th><th className="p-2">Достоверность</th></tr></thead>
            <tbody>{market.summary.salary_groups.map((group) => <tr key={`${group.region}-${group.currency}-${group.gross}`} className="border-t border-white/5">
              <td className="p-2">{group.region || "Регион не указан"} · {group.currency} · {group.gross ? "до налога" : "после налога"}</td>
              <td className="p-2">{group.sample_size}</td><td className="p-2">{group.median.toLocaleString("ru-RU")}</td>
              <td className="p-2">{group.p25.toLocaleString("ru-RU")}–{group.p75.toLocaleString("ru-RU")}</td><td className="p-2">{group.confidence}</td></tr>)}</tbody></table></div>
            : <p className="text-sm text-zinc-500">Сопоставимых зарплатных вилок пока нет.</p>}
          {market.summary.grade_salary_groups?.length > 0 && <details><summary className="cursor-pointer text-sm text-violet-300">Зарплаты по грейдам</summary>
            <div className="mt-3 overflow-x-auto"><table className="w-full text-left text-sm"><thead className="text-zinc-400"><tr><th className="p-2">Грейд и группа</th><th className="p-2">Вакансий</th><th className="p-2">Медиана</th><th className="p-2">25–75%</th></tr></thead>
              <tbody>{market.summary.grade_salary_groups.map((group) => <tr key={`${group.grade}-${group.region}-${group.currency}-${group.gross}`} className="border-t border-white/5">
                <td className="p-2">{group.grade} · {group.region || "регион не указан"} · {group.currency} · {group.gross ? "до налога" : "после налога"}</td>
                <td className="p-2">{group.sample_size}</td><td className="p-2">{group.median.toLocaleString("ru-RU")}</td>
                <td className="p-2">{group.p25.toLocaleString("ru-RU")}–{group.p75.toLocaleString("ru-RU")}</td></tr>)}</tbody></table></div></details>}</section>
        <div className="grid gap-3 md:grid-cols-2"><section className="rounded-2xl border border-white/10 bg-ink-900 p-5"><h2 className="font-semibold">Навыки</h2>
          <p className="mt-1 text-xs text-zinc-500">Частота по явно указанным ключевым навыкам, из {market.summary.vacancy_count} вакансий.</p>
          <div className="mt-3 space-y-2">{market.summary.skills.length ? market.summary.skills.map((skill) => <div key={skill.name} className="flex justify-between text-sm"><span>{skill.name}</span><span className="text-zinc-400">{skill.count} · {skill.percent}%</span></div>) : <p className="text-sm text-zinc-500">Навыки не указаны.</p>}</div></section>
          <section className="rounded-2xl border border-white/10 bg-ink-900 p-5"><h2 className="font-semibold">Работодатели</h2>
            <div className="mt-3 space-y-2">{market.summary.companies.length ? market.summary.companies.map((company) => <div key={company.name} className="flex justify-between text-sm"><span>{company.name}</span><span className="text-zinc-400">{company.count}</span></div>) : <p className="text-sm text-zinc-500">Пока нет вакансий.</p>}</div></section></div>
        <div className="grid gap-3 md:grid-cols-3">{[["Грейды", market.summary.grades], ["Регионы", market.summary.regions], ["Опыт", market.summary.experience]].map(([title, values]) => <section key={title} className="rounded-2xl border border-white/10 bg-ink-900 p-5"><h2 className="font-semibold">{title}</h2>
          <div className="mt-3 space-y-1">{Object.entries(values || {}).map(([name, count]) => <div key={name} className="flex justify-between gap-2 text-sm"><span>{name}</span><span className="text-zinc-400">{count}</span></div>)}</div></section>)}</div>
        {market.summary.grade_skills?.length > 0 && <section className="rounded-2xl border border-white/10 bg-ink-900 p-5"><h2 className="font-semibold">Навыки по грейдам</h2>
          <p className="mt-1 text-xs text-zinc-500">Грейд определён по названию и опыту. Частота основана только на явно указанных ключевых навыках.</p>
          <div className="mt-3 grid gap-3 md:grid-cols-2">{market.summary.grade_skills.map((item) => <div key={item.grade} className="rounded-xl bg-white/5 p-3 text-sm"><b>{item.grade}</b> · {item.sample_size} вакансий
            <p className="mt-2 text-zinc-400">{item.skills.length ? item.skills.map((skill) => `${skill.name}: ${skill.count}`).join(" · ") : "Навыки не указаны"}</p></div>)}</div></section>}
        {market.summary.analyzed_count > 0 && <section className="rounded-2xl border border-white/10 bg-ink-900 p-5"><h2 className="font-semibold">Требования из описаний · анализ ИИ</h2>
          <p className="mt-1 text-xs text-zinc-500">Проанализировано {market.summary.analyzed_count} из {market.summary.vacancy_count} вакансий. Вывод модели проверяйте по оригиналу.</p>
          <div className="mt-3 flex flex-wrap gap-2">{market.summary.analyzed_skills.map((skill) => <span key={skill.name} className="rounded-lg bg-white/5 px-2 py-1 text-xs">{skill.name} · {skill.count}</span>)}</div></section>}
        <section className="space-y-3"><h2 className="text-lg font-semibold">Вакансии</h2>{market.vacancies.length ? market.vacancies.map((vacancy) => <article key={`${vacancy.source}:${vacancy.external_id}`} className="rounded-xl border border-white/10 bg-ink-900 p-4">
          <div className="flex items-start justify-between gap-3"><div><h3 className="font-semibold">{vacancy.title}</h3><p className="mt-1 text-sm text-zinc-400">{vacancy.employer} · {vacancy.region} · {vacancy.experience || "опыт не указан"}</p></div>
            {vacancy.url && <a href={vacancy.url} target="_blank" rel="noopener noreferrer" className="text-violet-300" aria-label={`Открыть вакансию ${vacancy.title}`}><ExternalLink className="h-4 w-4" /></a>}</div>
          <p className="mt-2 text-sm text-zinc-400">{vacancy.salary_from != null || vacancy.salary_to != null ? `${vacancy.salary_from?.toLocaleString("ru-RU") || "—"}–${vacancy.salary_to?.toLocaleString("ru-RU") || "—"} ${vacancy.currency || ""} ${vacancy.gross == null ? "" : vacancy.gross ? "до налога" : "после налога"}` : "Зарплата не указана"}</p>
          {vacancy.skills?.length > 0 && <p className="mt-2 text-xs text-zinc-500">{vacancy.skills.join(" · ")}</p>}
          {(vacancy.description || vacancy.requirements || vacancy.responsibilities) && <button className="btn-ghost mt-3 text-xs" disabled={!!analyzingVacancyId} onClick={() => analyzeVacancy(vacancy)}>
            {analyzingVacancyId === vacancy.external_id ? "Анализируем…" : vacancy.ai_analysis ? "Повторить анализ ИИ" : "Анализировать описание"}</button>}
          {vacancy.ai_analysis && <div className="mt-3 rounded-xl border border-violet-400/15 bg-violet-400/5 p-3 text-sm"><b>Вывод ИИ по описанию</b>
            {[["Навыки", vacancy.ai_analysis.skills], ["Требования", vacancy.ai_analysis.requirements], ["Задачи", vacancy.ai_analysis.responsibilities], ["Неясно", vacancy.ai_analysis.uncertainties]].map(([label, items]) => items?.length > 0 && <p key={label} className="mt-2 text-zinc-300">{label}: {items.join(" · ")}</p>)}</div>}
        </article>) : <p className="text-sm text-zinc-500">Здесь появятся вакансии после обновления.</p>}</section>
      </>}
    </div> : <div className="space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-3"><div><h2 className="text-xl font-semibold">Профессии для поиска</h2>
        <p className="text-sm text-zinc-400">Изменения встроенных профессий сохраняются только для вашего аккаунта.</p></div>
        <button className="btn-primary flex items-center gap-2" onClick={() => openForm()}><Plus className="h-4 w-4" /> Своя профессия</button></div>
      {editing && <form onSubmit={save} className="space-y-4 rounded-2xl border border-violet-400/25 bg-ink-900 p-5">
        <h3 className="text-lg font-semibold">{editing.id ? "Параметры профессии" : "Новая профессия"}</h3>
        <div className="grid gap-3 md:grid-cols-2">
          {[
            ["title", "Название", "text"], ["alternate_titles", "Другие названия (через запятую)", "text"],
            ["search_queries", "Поисковые запросы", "text"], ["excluded_words", "Исключающие слова", "text"],
            ["specializations", "Специализации", "text"], ["region", "Регион", "text"],
            ["grades", "Уровни", "text"], ["sources", "Источники", "text"],
            ["book_id", "ID учебника", "text"], ["decks", "Колоды", "text"],
          ].map(([key, label, type]) => <label key={key} className="block text-sm text-zinc-300">{label}
            <input type={type} value={form[key]} required={key === "title"} disabled={!editing.custom && ["title", "book_id", "decks"].includes(key)}
              onChange={(event) => setForm((current) => ({ ...current, [key]: event.target.value }))}
              className="mt-1 w-full rounded-lg border border-white/10 bg-ink-950 px-3 py-2 text-white outline-none focus:border-violet-400 disabled:opacity-50" /></label>)}
        </div>
        <div className="flex gap-2"><button className="btn-primary" disabled={busy}>{busy ? "Сохраняем…" : "Сохранить"}</button>
          <button type="button" className="btn-ghost" onClick={() => setEditing(null)}>Отмена</button></div>
      </form>}
      <div className="grid gap-3 lg:grid-cols-2">{professions.map((profession) => <article key={profession.id} className="rounded-2xl border border-white/10 bg-ink-900 p-5">
        <div className="flex items-start justify-between gap-2"><div><h3 className="text-lg font-semibold">{profession.title}</h3>
          <p className="mt-1 text-xs text-zinc-500">{profession.custom ? "Личная профессия" : "Учебный трек AI Anki"}</p></div>
          <div className="flex gap-1"><button className="btn-icon" title="Изменить" aria-label={`Изменить ${profession.title}`} onClick={() => openForm(profession)}><Pencil className="h-4 w-4" /></button>
            {profession.custom && <button className="btn-icon" title="Удалить" aria-label={`Удалить ${profession.title}`} onClick={() => remove(profession)}><Trash2 className="h-4 w-4" /></button>}</div></div>
        <p className="mt-3 text-sm text-zinc-400">Поиск: {joined(profession.search_queries) || "не задан"}</p>
        {profession.region && <p className="mt-1 text-xs text-zinc-500">Регион: {profession.region}</p>}
        {profession.book_id && <button className="mt-4 flex items-center gap-2 text-sm text-violet-300 hover:text-white" onClick={() => navigate({ view: "textbook", book: profession.book_id })}><BookOpenText className="h-4 w-4" /> Открыть учебник</button>}
      </article>)}</div>
    </div>}
  </div>;
}
