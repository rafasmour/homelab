"use strict";

// Adds bank-neutral entries to one ezBookkeeping account, skipping those the
// account already has. Knows nothing about the bank; see piraeus-statement.cjs.
//
//   entry: { date: "YYYY-MM-DD", type: "expense" | "income", cents, comment }
//
// An entry counts as present when the account has a transaction with the same
// local date, type and amount (hand-entered ones included). Within one such
// key, transactions with the same comment are matched first. Entries are
// dated 12:00 in the process time zone (TZ).

const TYPE = { income: 2, expense: 3 }; // ezBookkeeping transaction types
const CATEGORY_TYPE = { income: 1, expense: 2 }; // ezBookkeeping category types
const BATCH_MAX = 10; // add_batch.json rejects more

function createClient({ baseUrl, token, timezone }) {
  if (!token) throw new Error("No ezBookkeeping API token (EZBOOKKEEPING_API_TOKEN)");
  const root = baseUrl.replace(/\/+$/, "");
  return async function api(method, path, { query, body } = {}) {
    const url = new URL(`${root}/api/v1/${path}`);
    for (const [name, value] of Object.entries(query || {})) url.searchParams.set(name, String(value));
    const response = await fetch(url, {
      method,
      headers: {
        Authorization: `Bearer ${token}`,
        "X-Timezone-Name": timezone,
        Accept: "application/json",
        ...(body ? { "Content-Type": "application/json" } : {}),
      },
      body: body ? JSON.stringify(body) : undefined,
    });
    const text = await response.text();
    let parsed;
    try {
      parsed = JSON.parse(text);
    } catch {
      throw new Error(`${path} returned HTTP ${response.status}: ${text.slice(0, 300)}`);
    }
    if (!response.ok || parsed.success !== true) {
      throw new Error(`${path} failed: ${parsed.errorMessage || parsed.errorCode || `HTTP ${response.status}`}`);
    }
    return parsed.result;
  };
}

/** Flattens nested list results (objects keyed by type, children arrays). */
function flatten(value, childKey) {
  const out = [];
  const visit = (node) => {
    if (Array.isArray(node)) {
      node.forEach(visit);
    } else if (node && typeof node === "object") {
      if ("id" in node && "name" in node) {
        out.push(node);
        if (node[childKey]) visit(node[childKey]);
      } else {
        Object.values(node).forEach(visit);
      }
    }
  };
  visit(value);
  return out;
}

const sameName = (a, b) => a.trim().toLowerCase() === b.trim().toLowerCase();

/** Looks up the account and the two sub-categories once. */
async function resolveTarget(api, { accountName, currency, expenseCategory, incomeCategory }) {
  const accounts = flatten(await api("GET", "accounts/list.json"), "subAccounts").filter((a) => sameName(a.name, accountName));
  if (accounts.length === 0) throw new Error(`ezBookkeeping has no account named "${accountName}" (create it, currency ${currency})`);
  if (accounts.length > 1) throw new Error(`ezBookkeeping has ${accounts.length} accounts named "${accountName}"; rename one`);
  const [account] = accounts;
  if (currency && account.currency !== currency) {
    throw new Error(`account "${account.name}" uses ${account.currency}, the statements are in ${currency}`);
  }

  const categories = flatten(await api("GET", "transaction/categories/list.json"), "subCategories");
  const pick = (name, type) => {
    const match = categories.find(
      (c) => c.type === CATEGORY_TYPE[type] && c.parentId && c.parentId !== "0" && sameName(c.name, name),
    );
    if (!match) throw new Error(`ezBookkeeping has no ${type} sub-category named "${name}"`);
    return match.id;
  };
  return {
    account,
    categoryIds: { expense: pick(expenseCategory, "expense"), income: pick(incomeCategory, "income") },
  };
}

/** 12:00 local time (TZ) on a date, and its UTC offset in minutes. */
function localNoon(date) {
  const [year, month, day] = date.split("-").map(Number);
  const noon = new Date(year, month - 1, day, 12, 0, 0);
  return { time: Math.floor(noon.getTime() / 1000), utcOffset: -noon.getTimezoneOffset() };
}

/** Calendar date of an ezBookkeeping transaction in its own UTC offset. */
function transactionDate(time, utcOffset) {
  return new Date((time + utcOffset * 60) * 1000).toISOString().slice(0, 10);
}

const keyOf = (e) => `${e.date}|${e.type}|${e.cents}`;

/** Entries not yet in `existing` (same shape as entries). */
function newEntries(entries, existing) {
  const existingByKey = new Map();
  for (const tx of existing) {
    if (!existingByKey.has(keyOf(tx))) existingByKey.set(keyOf(tx), []);
    existingByKey.get(keyOf(tx)).push(tx.comment.trim());
  }
  const groups = new Map();
  for (const entry of entries) {
    if (!groups.has(keyOf(entry))) groups.set(keyOf(entry), []);
    groups.get(keyOf(entry)).push(entry);
  }
  const result = [];
  for (const [key, group] of groups) {
    const comments = existingByKey.get(key) || [];
    let remaining = comments.length;
    const unmatched = [];
    for (const entry of group) {
      const index = comments.indexOf(entry.comment.trim());
      if (index >= 0) {
        comments.splice(index, 1);
        remaining -= 1;
      } else {
        unmatched.push(entry);
      }
    }
    result.push(...unmatched.slice(Math.min(remaining, unmatched.length)));
  }
  return result.sort((a, b) => a.date.localeCompare(b.date));
}

async function existingTransactions(api, accountId, entries) {
  const dates = entries.map((e) => e.date).sort();
  // One day of margin on both sides covers any UTC offset.
  const result = await api("GET", "transactions/list/all.json", {
    query: {
      account_ids: accountId,
      start_time: localNoon(dates[0]).time - 36 * 3600,
      end_time: localNoon(dates[dates.length - 1]).time + 36 * 3600,
      trim_account: true,
      trim_category: true,
      trim_tag: true,
    },
  });
  const items = Array.isArray(result) ? result : result?.items || [];
  const typeName = { [TYPE.income]: "income", [TYPE.expense]: "expense" };
  return items
    .filter((tx) => typeName[tx.type] && tx.sourceAccountId === accountId)
    .map((tx) => ({
      date: transactionDate(tx.time, tx.utcOffset),
      type: typeName[tx.type],
      cents: Math.abs(tx.sourceAmount),
      comment: tx.comment || "",
    }));
}

/** Adds the missing entries. Returns { total, present, added }. */
async function importEntries(api, target, entries, { dryRun = false } = {}) {
  if (entries.length === 0) return { total: 0, present: 0, added: 0 };
  const { account, categoryIds } = target;
  const toAdd = newEntries(entries, await existingTransactions(api, account.id, entries));
  const summary = { total: entries.length, present: entries.length - toAdd.length, added: 0 };
  if (dryRun) return summary;

  for (let i = 0; i < toAdd.length; i += BATCH_MAX) {
    const batch = toAdd.slice(i, i + BATCH_MAX).map((entry) => ({
      type: TYPE[entry.type],
      categoryId: categoryIds[entry.type],
      ...localNoon(entry.date),
      sourceAccountId: account.id,
      destinationAccountId: "0",
      sourceAmount: entry.cents,
      destinationAmount: 0,
      hideAmount: false,
      tagIds: [],
      pictureIds: [],
      comment: entry.comment,
    }));
    try {
      await api("POST", "transactions/add_batch.json", { body: { transactions: batch } });
    } catch (error) {
      throw new Error(`added ${summary.added} of ${toAdd.length}, then ${error.message}; re-run to add the rest`);
    }
    summary.added += batch.length;
  }
  return summary;
}

module.exports = { createClient, resolveTarget, importEntries, newEntries, localNoon, transactionDate };
