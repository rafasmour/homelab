"use strict";

// Reads a password-protected Piraeus Bank e-statement zip (daily, weekly or
// monthly, CSV format) into bank-neutral entries:
//   { date: "YYYY-MM-DD", type: "expense" | "income", cents, comment }
// Knows nothing about where the entries go; see ezbookkeeping.cjs.

const AdmZip = require("adm-zip");
const iconv = require("iconv-lite");
const { mkdtempSync, readdirSync, readFileSync, rmSync } = require("fs");
const { tmpdir } = require("os");
const { join } = require("path");

const COMMENT_MAX = 255;

function cleanCell(value) {
  const text = String(value || "").trim();
  const wrapped = text.match(/^="(.*)"$/);
  return (wrapped ? wrapped[1] : text).trim();
}

function parseAmount(value) {
  const text = cleanCell(value);
  if (!text) return null;
  const normalized = text.replace(/\./g, "").replace(",", ".");
  const amount = Number(normalized);
  return Number.isFinite(amount) ? amount : null;
}

function classifyNote(note) {
  if (/eur$/i.test(note)) return "amount";
  if (/x{2,}/i.test(note) || /\d{6}x+\d{3,}/i.test(note)) return "card";
  if (/^\d{4}$/.test(note)) return "mcc";
  if (/^PO\d+/i.test(note)) return "reference";
  if (/^[A-Z0-9]{12,}$/i.test(note)) return "reference";
  return "merchant";
}

const GREEK_RE = /[Ͱ-Ͽἀ-῿]/g;

function countGreek(text) {
  return (text.match(GREEK_RE) || []).length;
}

/** Piraeus Greece exports are usually Windows-1253, not UTF-8. */
function decodeCsvBytes(buffer, encoding = "") {
  if (encoding) return iconv.decode(buffer, encoding);
  if (buffer.length >= 3 && buffer[0] === 0xef && buffer[1] === 0xbb && buffer[2] === 0xbf) {
    return iconv.decode(buffer, "utf8");
  }
  const asUtf8 = buffer.toString("utf8");
  if (!asUtf8.includes("�") && countGreek(asUtf8) >= 3) return asUtf8;
  const asWin1253 = iconv.decode(buffer, "win1253");
  return countGreek(asWin1253) >= countGreek(asUtf8) ? asWin1253 : asUtf8;
}

function detectDelimiter(lines) {
  for (const line of lines) {
    if (!/^\d{4}-\d{2}-\d{2}/.test(line)) continue;
    const tabs = line.split("\t").length;
    const semis = line.split(";").length;
    if (semis > tabs) return ";";
    if (tabs > 1) return "\t";
  }
  return ";";
}

/** Statement text -> [{ date, reason, amount (signed), notes[] }]. */
function parseStatement(text) {
  const allLines = text.split(/\r?\n/);
  // Transactions follow the "Opening balance" line; without one, start at the
  // first dated line.
  const opening = allLines.findIndex((line) => /opening balance/i.test(line));
  const firstDated = allLines.findIndex((line) => /^\d{4}-\d{2}-\d{2}/.test(cleanCell(line.split(/[;\t]/)[0])));
  const from = opening >= 0 ? opening + 1 : firstDated >= 0 ? firstDated : 11;
  const lines = allLines.slice(from);
  const delimiter = detectDelimiter(allLines);

  const transactions = [];
  let current = null;

  for (const line of lines) {
    if (!line.trim()) continue;
    const columns = line.split(delimiter).map(cleanCell);
    const date = columns[0] || "";
    const reason = columns[1] || "";
    const credit = parseAmount(columns[3]);
    const debit = parseAmount(columns[4]);

    if (/opening balance/i.test(line)) {
      current = null;
      continue;
    }

    if (/^\d{4}-\d{2}-\d{2}$/.test(date)) {
      const amount = debit !== null ? debit : credit;
      if (amount === null) throw new Error(`Transaction on ${date} has no amount`);
      current = { date, reason, amount, notes: [] };
      transactions.push(current);
      continue;
    }

    const note = columns.find((column) => column) || "";
    if (current && note) current.notes.push(note);
  }

  return transactions;
}

function truncate(text, max) {
  const chars = Array.from(text);
  return chars.length <= max ? text : chars.slice(0, max - 1).join("") + "…";
}

/** Comment: "reason — merchant | reference | card | MCC | other merchants". */
function describe(transaction) {
  const grouped = { merchant: [], reference: [], card: [], mcc: [] };
  for (const note of transaction.notes) {
    const kind = classifyNote(note);
    if (kind !== "amount") grouped[kind].push(note);
  }
  const merchant = grouped.merchant[0];
  const description = merchant ? `${transaction.reason} — ${merchant}` : transaction.reason;
  const notes = ["reference", "card", "mcc"].flatMap((kind) => grouped[kind]).concat(grouped.merchant.slice(1));
  return truncate([description, ...notes].filter(Boolean).join(" | ").trim(), COMMENT_MAX);
}

/** Parsed transactions -> neutral entries (zero amounts dropped). */
function toEntries(transactions) {
  return transactions
    .map((transaction) => ({
      date: transaction.date,
      type: transaction.amount < 0 ? "expense" : "income",
      cents: Math.round(Math.abs(transaction.amount) * 100),
      comment: describe(transaction),
    }))
    .filter((entry) => entry.cents > 0);
}

/** Zip path -> entries. BusyBox unzip cannot open password-protected zips. */
function readStatementZip(zipPath, { password, encoding = "" }) {
  if (!password) throw new Error("No zip password given (PIRAEUS_ZIP_PASSWORD)");
  const workDir = mkdtempSync(join(tmpdir(), "piraeus-"));
  try {
    try {
      // adm-zip: extractAllTo(target, overwrite, keepOriginalPermission, pass)
      new AdmZip(readFileSync(zipPath)).extractAllTo(workDir, true, false, password);
    } catch (error) {
      throw new Error(`cannot extract (wrong password or not a statement zip): ${error.message || error}`);
    }
    const csvName = readdirSync(workDir).find((name) => name.toLowerCase().endsWith(".csv"));
    if (!csvName) throw new Error("the zip has no CSV (is the e-statement format Microsoft excel (.csv)?)");
    return toEntries(parseStatement(decodeCsvBytes(readFileSync(join(workDir, csvName)), encoding)));
  } finally {
    rmSync(workDir, { recursive: true, force: true });
  }
}

module.exports = { readStatementZip, parseStatement, decodeCsvBytes, toEntries };
