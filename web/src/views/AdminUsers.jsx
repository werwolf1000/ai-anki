import { useCallback, useEffect, useState } from "react";
import { Check, RefreshCw, Shield, UserRoundX, X } from "lucide-react";
import { api } from "../lib/api";
import { Spinner, useToast } from "../components/ui";

export default function AdminUsers({ currentUser }) {
  const toast = useToast();
  const [tab, setTab] = useState("requests");
  const [requests, setRequests] = useState(null);
  const [users, setUsers] = useState(null);
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");

  const load = useCallback(async () => {
    try {
      const [pending, accounts] = await Promise.all([
        api("/api/admin/requests"),
        api("/api/admin/users"),
      ]);
      setRequests(pending.requests);
      setUsers(accounts.users);
      setError("");
    } catch (err) {
      setError(err.message);
    }
  }, []);

  useEffect(() => { load(); }, [load]);

  async function act(key, operation, message) {
    setBusy(key);
    try {
      await operation();
      await load();
      toast(message, "success");
    } catch (err) {
      toast(err.message, "error");
    } finally {
      setBusy("");
    }
  }

  function reject(request) {
    if (!window.confirm(`Отклонить заявку «${request.username}»?`)) return;
    act(`request-${request.id}`,
      () => api(`/api/admin/requests/${request.id}`, { method: "DELETE" }),
      "Заявка отклонена");
  }

  function changeRole(user) {
    const action = user.is_admin ? "Снять права администратора" : "Назначить администратором";
    if (!window.confirm(`${action} для «${user.username}»?`)) return;
    act(`user-${user.id}`,
      () => api(`/api/admin/users/${user.id}/role`, { method: "POST", body: { is_admin: !user.is_admin } }),
      "Права пользователя обновлены");
  }

  function changeAccess(user) {
    const action = user.disabled ? "Разблокировать" : "Заблокировать";
    if (!window.confirm(`${action} аккаунт «${user.username}»?`)) return;
    act(`user-${user.id}`,
      () => api(`/api/admin/users/${user.id}/access`, { method: "POST", body: { disabled: !user.disabled } }),
      user.disabled ? "Доступ восстановлен" : "Доступ заблокирован");
  }

  return <div className="space-y-5">
    <header className="flex flex-wrap items-center justify-between gap-3">
      <h1 className="text-3xl font-extrabold tracking-tight">Пользователи</h1>
      <button className="btn-ghost" onClick={load} disabled={!!busy}>
        <RefreshCw className="h-4 w-4" /> Обновить
      </button>
    </header>
    <div className="flex gap-2" role="tablist" aria-label="Управление пользователями">
      <button role="tab" aria-selected={tab === "requests"}
        className={tab === "requests" ? "btn-primary" : "btn-ghost"} onClick={() => setTab("requests")}>
        Заявки на регистрацию {requests?.length ? `(${requests.length})` : ""}
      </button>
      <button role="tab" aria-selected={tab === "users"}
        className={tab === "users" ? "btn-primary" : "btn-ghost"} onClick={() => setTab("users")}>
        Аккаунты {users?.length ? `(${users.length})` : ""}
      </button>
    </div>
    {error && <p role="alert" className="text-sm text-rose-300">{error}</p>}
    {!requests || !users ? (!error && <Spinner />) : tab === "requests" ? (
      <section role="tabpanel" className="glass divide-y divide-white/[0.06] p-5">
        {!requests.length && <p className="text-sm text-zinc-400">Новых заявок нет.</p>}
        {requests.map((request) => <div key={request.id} className="flex flex-wrap items-center justify-between gap-3 py-3 first:pt-0 last:pb-0">
          <div className="min-w-0">
            <div className="font-semibold">{request.display_name || request.username}</div>
            <div className="text-xs text-zinc-400">@{request.username} · {new Date(request.created_at).toLocaleString()}</div>
          </div>
          <div className="flex gap-2">
            <button className="btn-primary" disabled={!!busy} onClick={() => act(`request-${request.id}`,
              () => api(`/api/admin/requests/${request.id}/approve`, { method: "POST" }), "Заявка одобрена")}>
              {busy === `request-${request.id}` ? <Spinner /> : <Check className="h-4 w-4" />} Одобрить
            </button>
            <button className="btn-ghost" disabled={!!busy} onClick={() => reject(request)}>
              <X className="h-4 w-4" /> Отклонить
            </button>
          </div>
        </div>)}
      </section>
    ) : (
      <section role="tabpanel" className="glass divide-y divide-white/[0.06] p-5">
        {users.map((user) => <div key={user.id} className="flex flex-wrap items-center justify-between gap-3 py-3 first:pt-0 last:pb-0">
          <div className="min-w-0">
            <div className="flex items-center gap-2 font-semibold">
              {user.display_name || user.username}
              {user.is_admin && <span className="chip text-[10px]">Администратор</span>}
              {user.disabled && <span className="chip text-[10px] text-rose-300">Заблокирован</span>}
            </div>
            <div className="text-xs text-zinc-400">@{user.username} · {new Date(user.created_at).toLocaleString()}</div>
          </div>
          <div className="flex flex-wrap gap-2">
            <button className="btn-ghost" disabled={!!busy || user.id === currentUser.id}
              onClick={() => changeRole(user)}>
              <Shield className="h-4 w-4" /> {user.is_admin ? "Снять права" : "Сделать админом"}
            </button>
            <button className="btn-ghost" disabled={!!busy || user.id === currentUser.id}
              onClick={() => changeAccess(user)}>
              <UserRoundX className="h-4 w-4" /> {user.disabled ? "Разблокировать" : "Заблокировать"}
            </button>
          </div>
        </div>)}
      </section>
    )}
  </div>;
}
