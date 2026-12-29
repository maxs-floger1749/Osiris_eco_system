import { useEffect, useState } from "react";

type Source = {
  id: string;
  title: string;
  uri?: string | null;
  kind: string;
  description?: string | null;
  status: string;
  created_at: string;
};

type Claim = {
  id: string;
  source_id: string;
  text: string;
  status: "proposed" | "supported" | "disputed" | "rejected";
  confidence_note?: string | null;
  created_at: string;
};

type Stats = {
  sources: number;
  claims: number;
  claims_pending_review: number;
};

const API = import.meta.env.VITE_API_URL ?? "http://localhost:8000";

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(`${API}${path}`, {
    ...init,
    headers: { "Content-Type": "application/json", ...(init?.headers as Record<string, string> | undefined) },
  });
  if (!response.ok) {
    const detail = await response.json().catch(() => null);
    throw new Error(detail?.detail ?? `Ошибка запроса: ${response.status}`);
  }
  return response.json() as Promise<T>;
}

export default function App() {
  const [sources, setSources] = useState<Source[]>([]);
  const [allSources, setAllSources] = useState<Source[]>([]);
  const [claims, setClaims] = useState<Claim[]>([]);
  const [stats, setStats] = useState<Stats>({ sources: 0, claims: 0, claims_pending_review: 0 });
  const [query, setQuery] = useState("");
  const [title, setTitle] = useState("");
  const [uri, setUri] = useState("");
  const [kind, setKind] = useState("open_web");
  const [claimText, setClaimText] = useState("");
  const [claimSource, setClaimSource] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  async function loadAll() {
    const [sourceRows, allSourceRows, claimRows, summary] = await Promise.all([
      request<Source[]>(`/api/v1/sources?q=${encodeURIComponent(query)}`),
      request<Source[]>("/api/v1/sources"),
      request<Claim[]>("/api/v1/claims"),
      request<Stats>("/api/v1/stats"),
    ]);
    setSources(sourceRows);
    setAllSources(allSourceRows);
    setClaims(claimRows);
    setStats(summary);
    if (!claimSource && allSourceRows.length) setClaimSource(allSourceRows[0].id);
  }

  useEffect(() => {
    loadAll().catch((e) => setError(e instanceof Error ? e.message : "Не удалось связаться с API"));
  }, [query]);

  async function addSource(event: React.FormEvent) {
    event.preventDefault();
    setError("");
    setBusy(true);
    try {
      await request<Source>("/api/v1/sources", {
        method: "POST",
        body: JSON.stringify({ title, uri: uri || null, kind }),
      });
      setTitle("");
      setUri("");
      await loadAll();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Не удалось добавить источник");
    } finally {
      setBusy(false);
    }
  }

  async function addClaim(event: React.FormEvent) {
    event.preventDefault();
    if (!claimSource) return;
    setError("");
    setBusy(true);
    try {
      await request<Claim>("/api/v1/claims", {
        method: "POST",
        body: JSON.stringify({ source_id: claimSource, text: claimText }),
      });
      setClaimText("");
      await loadAll();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Не удалось добавить утверждение");
    } finally {
      setBusy(false);
    }
  }

  async function reviewClaim(claim: Claim, status: Claim["status"]) {
    setError("");
    try {
      await request<Claim>(`/api/v1/claims/${claim.id}`, {
        method: "PATCH",
        body: JSON.stringify({ status }),
      });
      await loadAll();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Не удалось обновить статус");
    }
  }

  const sourceName = (id: string) => allSources.find((source) => source.id === id)?.title ?? "Источник";

  return (
    <main className="shell">
      <header className="topbar">
        <div><span className="eyebrow">АНАЛИТИЧЕСКАЯ ПЛАТФОРМА</span><h1>All-Source <span>/ ЕИП</span></h1></div>
        <span className="status"><i /> Реестр подключён</span>
      </header>

      <section className="intro">
        <div><p className="eyebrow">ЕДИНОЕ ИНФОРМАЦИОННОЕ ПРОСТРАНСТВО</p><h2>Рабочая панель</h2>
          <p>Каталог источников, проверка утверждений и контроль происхождения материалов.</p></div>
      </section>

      <section className="metrics">
        <div className="metric"><strong>{stats.sources}</strong><span>источников</span></div>
        <div className="metric"><strong>{stats.claims}</strong><span>утверждений</span></div>
        <div className="metric"><strong>{stats.claims_pending_review}</strong><span>ожидают проверки</span></div>
      </section>

      {error && <p className="error" role="alert">{error}</p>}

      <section className="panel">
        <div className="panel-head"><h3>Добавить источник</h3><span>Каталог материалов</span></div>
        <form onSubmit={addSource} className="source-form">
          <label>Название<input value={title} onChange={e => setTitle(e.target.value)} required minLength={2} maxLength={240} placeholder="Название документа или набора данных" /></label>
          <label>Ссылка<input value={uri} onChange={e => setUri(e.target.value)} maxLength={2000} placeholder="https://…" /></label>
          <label>Тип<select value={kind} onChange={e => setKind(e.target.value)}>
            <option value="open_web">Открытый веб-источник</option><option value="document">Документ</option>
            <option value="public_dataset">Открытый набор данных</option><option value="authorized_archive">Разрешённый архив</option>
          </select></label>
          <button type="submit" disabled={busy}>Добавить запись</button>
        </form>
      </section>

      <section className="panel">
        <div className="panel-head"><h3>Каталог источников</h3><input className="search" value={query} onChange={e => setQuery(e.target.value)} placeholder="Поиск по названию и описанию…" /></div>
        {sources.length === 0 ? <div className="empty">Пока нет записей. Добавьте первый источник выше.</div> :
          <div className="table-wrap"><table><thead><tr><th>Название</th><th>Тип</th><th>Статус</th><th>Создан</th></tr></thead>
            <tbody>{sources.map(s => <tr key={s.id}><td><strong>{s.title}</strong>{s.uri && <a href={s.uri} target="_blank" rel="noreferrer">{s.uri}</a>}</td>
              <td>{s.kind}</td><td><span className="pill">{s.status}</span></td><td>{new Date(s.created_at).toLocaleString("ru-RU")}</td></tr>)}</tbody>
          </table></div>}
      </section>

      <section className="panel">
        <div className="panel-head"><h3>Зафиксировать утверждение</h3><span>С обязательной привязкой к источнику</span></div>
        <form onSubmit={addClaim} className="source-form">
          <label>Источник<select value={claimSource} onChange={e => setClaimSource(e.target.value)} required>
            {allSources.map(source => <option key={source.id} value={source.id}>{source.title}</option>)}
          </select></label>
          <label>Текст утверждения<input value={claimText} onChange={e => setClaimText(e.target.value)} required minLength={5} maxLength={10000} placeholder="Формулировка для последующей проверки" /></label>
          <button type="submit" disabled={busy || !sources.length}>Добавить утверждение</button>
        </form>
      </section>

      <section className="panel">
        <div className="panel-head"><h3>Проверка утверждений</h3><span>{claims.length} записей</span></div>
        {claims.length === 0 ? <div className="empty">Утверждений пока нет.</div> : <div className="table-wrap">
          <table><thead><tr><th>Утверждение</th><th>Источник</th><th>Статус</th><th>Действия</th></tr></thead>
            <tbody>{claims.map(claim => <tr key={claim.id}>
              <td>{claim.text}</td><td>{sourceName(claim.source_id)}</td><td><span className="pill">{claim.status}</span></td>
              <td>{claim.status === "proposed" ? <div className="actions">
                <button type="button" onClick={() => reviewClaim(claim, "supported")}>Подтвердить</button>
                <button type="button" onClick={() => reviewClaim(claim, "disputed")}>Оспорить</button>
                <button type="button" onClick={() => reviewClaim(claim, "rejected")}>Отклонить</button>
              </div> : "—"}</td>
            </tr>)}</tbody>
          </table>
        </div>}
      </section>

      <footer>All-Source / ЕИП · MVP 0.4.0 · Документальная аналитика и проверка данных</footer>
    </main>
  );
}
