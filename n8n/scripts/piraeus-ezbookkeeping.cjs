#!/usr/bin/env node
"use strict";

// Imports Piraeus Bank e-statement zips into ezBookkeeping.
//
//   node /scripts/piraeus-ezbookkeeping.cjs [--dry-run] ZIP...
//
// Glue only: lib/piraeus-statement.cjs reads a zip into neutral entries and
// lib/ezbookkeeping.cjs adds the missing ones to one account. Zips are
// processed one after another, so overlapping statements (monthly + daily,
// or the same mail twice) never add a transaction twice. A zip that fails is
// reported and kept, the others continue, and the exit code is 1 if any
// failed. Imported zips are deleted unless --dry-run or PIRAEUS_KEEP_ZIP is set.

const { existsSync, unlinkSync } = require("fs");
const { readStatementZip } = require("./lib/piraeus-statement.cjs");
const { createClient, resolveTarget, importEntries } = require("./lib/ezbookkeeping.cjs");

async function main() {
  const args = process.argv.slice(2);
  const dryRun = args.includes("--dry-run");
  const zips = args.filter((arg) => !arg.startsWith("--"));
  if (zips.length === 0) zips.push(process.env.PIRAEUS_ZIP_PATH || "/tmp/piraeus-statement.zip");

  const api = createClient({
    baseUrl: process.env.EZBOOKKEEPING_URL || "http://ezbookkeeping:8080",
    token: process.env.EZBOOKKEEPING_API_TOKEN || "",
    timezone: process.env.TZ || "Europe/Athens",
  });
  const target = await resolveTarget(api, {
    accountName: process.env.PIRAEUS_EZBOOKKEEPING_ACCOUNT || "Piraeus",
    currency: "EUR",
    expenseCategory: process.env.PIRAEUS_EZBOOKKEEPING_EXPENSE_CATEGORY || "Other Expense",
    incomeCategory: process.env.PIRAEUS_EZBOOKKEEPING_INCOME_CATEGORY || "Other Income",
  });
  const readOptions = {
    password: process.env.PIRAEUS_ZIP_PASSWORD || "",
    encoding: (process.env.PIRAEUS_CSV_ENCODING || "").trim(),
  };

  const failed = [];
  const totals = { total: 0, present: 0, added: 0 };
  for (const zip of zips) {
    try {
      if (!existsSync(zip)) throw new Error("file not found");
      const entries = readStatementZip(zip, readOptions);
      const result = await importEntries(api, target, entries, { dryRun });
      for (const key of Object.keys(totals)) totals[key] += result[key];
      const period = entries.length ? `${entries[0].date}..${entries[entries.length - 1].date}` : "no transactions";
      const pending = dryRun ? `, ${result.total - result.present} would be added` : `, ${result.added} added`;
      console.log(`${zip}: ${period}, ${result.total} lines, ${result.present} already present${pending}`);
      if (!dryRun && !process.env.PIRAEUS_KEEP_ZIP) unlinkSync(zip);
    } catch (error) {
      failed.push(zip);
      console.error(`${zip}: FAILED: ${error instanceof Error ? error.message : String(error)}`);
    }
  }

  console.log(
    `${dryRun ? "Dry run: " : ""}${zips.length} statements into "${target.account.name}": ` +
      `${totals.total} lines, ${totals.present} already present, ${dryRun ? totals.total - totals.present + " would be" : totals.added} added, ${failed.length} failed.`,
  );
  if (dryRun && zips.length > 1) console.log("Dry run counts each zip on its own; overlapping zips add fewer lines for real.");
  if (failed.length) process.exit(1);
}

main().catch((error) => {
  console.error(error instanceof Error ? error.message : String(error));
  process.exit(1);
});
