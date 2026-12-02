import { type FormEvent, useEffect, useState } from "react";
import { createRoot } from "react-dom/client";
import { AccountSelect } from "./AccountSelect";
import "./styles.css";

type Account = { id: string; balance_paise: string };
type Action = "deposit" | "transfer";
type Write = { path: string; body?: string; key: string };
const storageKey = "monevo-accounts";
const pendingKey = "monevo-pending-write";
const formatRupees = new Intl.NumberFormat("en-IN");

function readStored<T>(key: string, fallback: T): T {
  try {
    return JSON.parse(sessionStorage.getItem(key) ?? "null") ?? fallback;
  } catch {
    return fallback;
  }
}

function rupees(paise: string) {
  const value = BigInt(paise);
  return "₹" + formatRupees.format(value / 100n) + "." + String(value % 100n).padStart(2, "0");
}

function toPaise(input: string) {
  if (!/^\d{1,17}(\.\d{1,2})?$/.test(input)) throw new Error("Enter an amount with up to two decimal places.");
  const [whole, fraction = ""] = input.split(".");
  const value = BigInt(whole) * 100n + BigInt(fraction.padEnd(2, "0"));
  if (value <= 0n || value > 9223372036854775807n) throw new Error("Enter a positive amount within the wallet limit.");
  return value.toString();
}

class RequestError extends Error {
  constructor(message: string, readonly retryable: boolean) {
    super(message);
  }
}

async function request<T>(path: string, write?: Write): Promise<T> {
  const response = await fetch(path, write && {
    method: "POST",
    headers: { "Content-Type": "application/json", "Idempotency-Key": write.key },
    body: write.body,
  });
  // Preserve integer paise before parsing into JavaScript numbers.
  const body = JSON.parse((await response.text()).replace(/("(?:balance_paise|from_balance_paise|to_balance_paise)"\s*:\s*)(\d+)(?=\s*[,}])/g, '$1"$2"'));
  if (!response.ok) throw new RequestError(body.message ?? "The wallet could not complete this request.", response.status >= 500);
  return body;
}

function Wallet() {
  const [ids, setIds] = useState(() => readStored<string[]>(storageKey, []));
  const [selected, setSelected] = useState(() => ids[0] ?? "");
  const [balance, setBalance] = useState<Account>();
  const [action, setAction] = useState<Action>();
  const [amount, setAmount] = useState("");
  const [destination, setDestination] = useState("");
  const [pending, setPending] = useState(() => readStored<Write | null>(pendingKey, null));
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  const [error, setError] = useState("");
  const [refresh, setRefresh] = useState(0);

  useEffect(() => {
    if (!selected) return;
    let active = true;
    request<Account>("/accounts/" + selected + "/balance")
      .then(account => { if (active) setBalance(account); })
      .catch(() => { if (active) setError("Could not load this account balance."); });
    return () => { active = false; };
  }, [selected, refresh]);

  async function submit(write: Write) {
    setBusy(true);
    setError("");
    setNotice("");
    setPending(write);
    sessionStorage.setItem(pendingKey, JSON.stringify(write));
    try {
      const result = await request<Account>(write.path, write);
      if (write.path === "/accounts") {
        const next = Array.from(new Set([...ids, result.id]));
        setIds(next);
        sessionStorage.setItem(storageKey, JSON.stringify(next));
        setSelected(result.id);
        setNotice("Account created.");
      } else {
        setNotice(write.path === "/transfers" ? "Transfer complete." : "Deposit complete.");
      }
      setRefresh(value => value + 1);
      setAction(undefined);
      setAmount("");
      setPending(null);
      sessionStorage.removeItem(pendingKey);
    } catch (failure) {
      if (failure instanceof RequestError && !failure.retryable) {
        setPending(null);
        sessionStorage.removeItem(pendingKey);
        setError(failure.message);
      } else {
        setError("The outcome is unknown. Retry the same request to check it safely.");
      }
    } finally {
      setBusy(false);
    }
  }

  function move(event: FormEvent) {
    event.preventDefault();
    try {
      const paise = toPaise(amount.trim());
      const transfer = action === "transfer";
      void submit({
        path: transfer ? "/transfers" : "/accounts/" + selected + "/deposits",
        body: transfer
          ? '{"amount_paise":' + paise + ',"from_account_id":' + JSON.stringify(selected) + ',"to_account_id":' + JSON.stringify(destination) + '}'
          : '{"amount_paise":' + paise + '}',
        key: crypto.randomUUID(),
      });
    } catch (failure) {
      setError((failure as Error).message);
    }
  }

  const locked = busy || Boolean(pending);
  return <>
    <header className="topbar">
      <div className="brand"><span className="mark">M</span> Monevo Wallet</div>
      <a href="/docs">API docs</a>
    </header>
    <main>
      <div className={selected ? "heading" : "welcome"}>
        {!selected && <div className="welcome-mark" aria-hidden="true">₹</div>}
        <h1>{selected ? "Wallet" : "Create your first account"}</h1>
        {!selected && <p>Keep your balance in rupees, add funds, and transfer between your accounts.</p>}
        <button
          className={selected ? "outline" : undefined}
          disabled={locked}
          onClick={() => void submit({ path: "/accounts", key: crypto.randomUUID() })}
        >
          {busy && pending?.path === "/accounts" ? "Creating account…" : "Create account"}
        </button>
      </div>
      {selected && <section className="balance" aria-label="Wallet balance">
        <div className="balance-header"><p>Available balance</p><span>INR</span></div>
        <strong>{balance?.id === selected ? rupees(balance.balance_paise) : "…"}</strong>
        <div className="account">
          <AccountSelect
            label="Account"
            accounts={ids}
            value={selected}
            disabled={locked}
            onValueChange={id => {
              setSelected(id);
              setAction(undefined);
              setError("");
              setNotice("");
            }}
          />
        </div>
      </section>}
      {selected && <div className="actions">
        <button disabled={locked} onClick={() => { setAction("deposit"); setAmount(""); setError(""); setNotice(""); }}>Deposit</button>
        <button className="outline" disabled={locked || ids.length < 2} onClick={() => { setAction("transfer"); setDestination(ids.find(id => id !== selected) ?? ""); setAmount(""); setError(""); setNotice(""); }}>Transfer</button>
      </div>}
      {selected && ids.length === 1 && <p className="hint">Create a second account to enable transfers.</p>}
      {action && <form onSubmit={move}>
        <h2>{action === "deposit" ? "Deposit funds" : "Transfer funds"}</h2>
        {action === "transfer" && <AccountSelect
          label="To account"
          accounts={ids}
          value={destination}
          onValueChange={setDestination}
          disabled={locked}
          excludedAccount={selected}
        />}
        <label>Amount in ₹<input value={amount} onChange={event => setAmount(event.target.value)} inputMode="decimal" placeholder="0.00" required disabled={locked} /></label>
        <div className="actions"><button disabled={locked}>Confirm {action}</button><button type="button" className="outline" disabled={locked} onClick={() => { setAction(undefined); setError(""); }}>Cancel</button></div>
      </form>}
      {notice && <p className="notice" role="status">{notice}</p>}
      {error && <p className="error" role="alert">{error}</p>}
      {pending && <button disabled={busy} onClick={() => void submit(pending)}>{busy ? "Submitting…" : "Retry pending request"}</button>}
    </main>
  </>;
}

createRoot(document.getElementById("root")!).render(<Wallet />);
